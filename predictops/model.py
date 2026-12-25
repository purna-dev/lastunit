"""Reproducible training, explicit input schema and portable model coefficients."""

import csv
import hashlib
import io
import json
import math
import random
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
from openpyxl import load_workbook
from psycopg.types.json import Jsonb
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import f1_score, precision_score, recall_score
from sklearn.preprocessing import StandardScaler

from platform_api.db import pool

FEATURES = ["distance_km", "queue_depth", "rain_mm", "promised_min"]
COLUMNS = ["order_id", "ordered_at", *FEATURES, "late"]
LABELS = ["Distance", "Dispatch queue", "Rainfall", "Promised time"]
RANGES = [(0, 300), (0, 1000), (0, 500), (1, 1440)]
# Include training code and parameters in identity. A changed pipeline creates a new version.
PIPELINE = hashlib.sha256(
    Path(__file__).read_text().replace("\r\n", "\n").encode()
).hexdigest()[:12]
LIMIT = 2 * 1024 * 1024


class StaleReview(Exception):
    """The snapshot or the active model changed since preview."""


def synthetic(n=720):
    rand = random.Random(71)
    rows = []
    for i in range(n):
        distance, queue, rain, promise = (
            rand.randint(1, 28),
            rand.randint(1, 65),
            rand.choice([0, 0, 0, 3, 8, 15, 24]),
            rand.choice([45, 60, 75, 90]),
        )
        actual = 8 + distance * 1.9 + queue * 0.55 + rain * 0.8 + rand.gauss(0, 10)
        t = datetime(2025, 1, 1, tzinfo=UTC) + timedelta(hours=i)
        rows.append(
            [
                f"D{i:05}",
                t.isoformat(),
                distance,
                queue,
                rain,
                promise,
                int(actual > promise),
            ]
        )
    return rows


def sample():
    stream = io.StringIO()
    out = csv.writer(stream)
    out.writerow(COLUMNS)
    out.writerows(synthetic())
    return stream.getvalue()


def extract(buf, ext):
    if len(buf) > LIMIT:
        raise ValueError("Maximum file size is 2 MiB")
    if ext == ".csv":
        yield from csv.reader(io.StringIO(buf.decode("utf-8-sig")), strict=True)
    elif ext == ".xlsx":
        with zipfile.ZipFile(io.BytesIO(buf)) as archive:
            if (
                len(archive.infolist()) > 150
                or sum(z.file_size for z in archive.infolist()) > 10 * LIMIT
            ):
                raise ValueError("Workbook too large when expanded")
        wb = load_workbook(
            io.BytesIO(buf), read_only=True, data_only=False, keep_links=False
        )
        try:
            if (wb.worksheets[0].max_column or 0) > len(COLUMNS):
                raise ValueError("Remove extra spreadsheet columns")
            yield from wb.worksheets[0].iter_rows(
                max_col=len(COLUMNS) + 1, max_row=5002, values_only=True
            )
        finally:
            wb.close()
    else:
        raise ValueError("Choose a CSV or XLSX file")


def parse(buf, ext):
    seen = set()
    data = []
    for i, values in enumerate(extract(buf, ext)):
        row = list(values)
        if ext == ".xlsx" and row[-1] is None:
            row.pop()
        if i == 0:
            if row != COLUMNS:
                raise ValueError("Use the exact sample header and column order")
            continue
        if i > 5000:
            raise ValueError("At most 5,000 rows allowed")
        if len(row) != 7 or any(x is None for x in row):
            raise ValueError(f"Row {i + 1} has missing or extra fields")
        key = str(row[0]).strip()
        if not key or len(key) > 64 or key in seen or key[0] in "=+-@" or "\x00" in key:
            raise ValueError(f"Invalid or duplicate order ID in row {i + 1}")
        seen.add(key)
        try:
            ts = datetime.fromisoformat(str(row[1]))
            stamp = ts.replace(tzinfo=ts.tzinfo or UTC).astimezone(UTC).isoformat()
            x = [float(v) or 0.0 for v in row[2:6]]  # Normalize negative zero.
            if any(not lo <= v <= hi for v, (lo, hi) in zip(x, RANGES)) or str(
                row[-1]
            ) not in ("0", "1"):
                raise ValueError()
        except (ValueError, OverflowError):
            raise ValueError(
                f"Invalid timestamp, feature range or label at row {i + 1}"
            ) from None
        data.append([key, stamp, *x, int(row[-1])])
    if len(data) < 50:
        raise ValueError("At least 50 labelled rows required")
    data.sort(key=lambda row: (row[1], row[0]))
    split = int(len(data) * 0.8)
    if data[split - 1][1] == data[split][1]:
        raise ValueError("Training and evaluation timestamps overlap at the 80% split")
    if any(len({r[-1] for r in part}) < 2 for part in (data[:split], data[split:])):
        raise ValueError(
            "Include late and on-time examples in both chronological partitions"
        )
    return data


def fit(data):
    split = int(len(data) * 0.8)
    x = np.array([r[2:6] for r in data])
    y = np.array([r[-1] for r in data])
    scaler = StandardScaler().fit(x[:split])
    model = LogisticRegression(max_iter=500, random_state=1).fit(
        scaler.transform(x[:split]), y[:split]
    )
    pred = model.predict(scaler.transform(x[split:]))
    scores = {
        "rows": len(data),
        "train": split,
        "test": len(y) - split,
        "late_rate": float(y.mean()),
    }
    for label, metric in [
        ("precision", precision_score),
        ("recall", recall_score),
        ("f1", f1_score),
    ]:
        scores[label] = round(float(metric(y[split:], pred, zero_division=0)), 4)
    return scores, {
        "mean": scaler.mean_.tolist(),
        "scale": scaler.scale_.tolist(),
        "weights": model.coef_[0].tolist(),
        "bias": float(model.intercept_[0]),
    }


def identity(data):
    return hashlib.sha256(
        json.dumps([PIPELINE, data], separators=(",", ":")).encode()
    ).hexdigest()


def preview(data):
    """Compare full snapshots by order ID. Expose counts, never historical rows."""
    fingerprint = identity(data)
    with pool.connection() as db:
        current = db.execute(
            """SELECT version,dataset,
                  (SELECT version FROM ops.models WHERE fingerprint=%s) AS reuse
               FROM ops.models JOIN ops.active USING(version)""",
            (fingerprint,),
        ).fetchone()
    previous = {r[0]: r[1:] for r in current["dataset"]}
    incoming = {r[0]: r[1:] for r in data}
    shared = previous.keys() & incoming.keys()
    updated = sum(previous[k] != incoming[k] for k in shared)
    return {
        "base_version": current["version"],
        "fingerprint": fingerprint,
        "reuse": current["reuse"],
        "added": len(incoming) - len(shared),
        "removed": len(previous) - len(shared),
        "updated": updated,
        "unchanged": len(shared) - updated,
    }


def lock_registry(db):
    db.execute("SELECT pg_advisory_xact_lock(83804)")


def train(data, source, base_version=None, reviewed=None):
    fingerprint = identity(data)
    with pool.connection() as db:
        lock_registry(db)
        active = db.execute("SELECT version FROM ops.active").fetchone()
        if source == "Synthetic" and active:
            # A different replica may have finished bootstrapping during startup.
            return dict(active, skipped=True)
        if (base_version is not None or reviewed is not None) and (
            not active or active["version"] != base_version or fingerprint != reviewed
        ):
            raise StaleReview
        row = db.execute(
            "SELECT version FROM ops.models WHERE fingerprint=%s", (fingerprint,)
        ).fetchone()
        skipped = bool(row)
        if not row:
            scores, params = fit(data)
            row = db.execute(
                """INSERT INTO ops.models(fingerprint,pipeline,source,metrics,params,dataset)
                          VALUES(%s,%s,%s,%s,%s,%s) RETURNING version""",
                (
                    fingerprint,
                    PIPELINE,
                    source,
                    Jsonb(scores),
                    Jsonb(params),
                    Jsonb(data),
                ),
            ).fetchone()
        activate(db, row["version"])
        return dict(row, skipped=skipped)


def activate(db, version):
    # All writers, including manual rollbacks, take the registry lock first.
    db.execute(
        """INSERT INTO ops.active VALUES(true,%s)
              ON CONFLICT(singleton) DO UPDATE SET version=excluded.version""",
        (version,),
    )


def score(params, x):
    effects = [
        (v - m) / s * w
        for v, m, s, w in zip(x, params["mean"], params["scale"], params["weights"])
    ]
    z = max(-700, min(700, params["bias"] + sum(effects)))
    return {
        "risk": round(1 / (1 + math.exp(-z)), 5),
        "effects": dict(zip(LABELS, [round(v, 3) for v in effects])),
    }
