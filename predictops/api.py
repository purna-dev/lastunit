"""Train, version, roll back, score and investigate delivery risk."""

import csv
import zipfile
from pathlib import Path
from xml.etree.ElementTree import ParseError

from defusedxml.common import DefusedXmlException
from fastapi import APIRouter, HTTPException, Response, UploadFile
from openpyxl.utils.exceptions import InvalidFileException
from pydantic import BaseModel, Field

from platform_api.db import pool, required

from . import assistant, model

router = APIRouter(prefix="/models", tags=["PredictOps"])


class Inputs(BaseModel):
    distance_km: float = Field(ge=0, le=300)
    queue_depth: float = Field(ge=0, le=1000)
    rain_mm: float = Field(ge=0, le=500)
    promised_min: float = Field(ge=1, le=1440)


class Question(Inputs):
    question: str = Field(min_length=2, max_length=400, pattern=r"\S")


def bootstrap():
    with pool.connection() as db:
        assistant.seed(db)
        exists = db.execute("SELECT version FROM ops.active").fetchone()
    if not exists:
        model.train(model.sample().encode(), ".csv", "Synthetic")


@router.get("")
def models():
    with pool.connection() as db:
        return db.execute("""SELECT m.version,m.source,m.fingerprint,m.pipeline,m.metrics,m.created,
        (m.version=a.version) active,count(p.id) predictions,avg(p.risk) mean_risk
        FROM ops.models m CROSS JOIN ops.active a LEFT JOIN ops.predictions p ON m.version=p.version
        GROUP BY m.version,a.version ORDER BY m.version DESC""").fetchall()


@router.get("/sample.csv")
def sample():
    return Response(
        model.sample(),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=orders.csv"},
    )


@router.post("/train")
def train(file: UploadFile):
    try:
        return model.train(
            file.file.read(model.LIMIT + 1),
            Path(file.filename or "").suffix.lower(),
            "Upload",
        )
    except (ValueError, UnicodeError) as exc:
        raise HTTPException(422, str(exc)[:130]) from None
    except (
        InvalidFileException,
        ParseError,
        DefusedXmlException,
        zipfile.BadZipFile,
        KeyError,
        IndexError,
        TypeError,
        csv.Error,
        RuntimeError,
        OSError,
    ):
        raise HTTPException(422, "Invalid spreadsheet") from None


@router.post("/{version}/activate")
def activate(version: int):
    with pool.connection() as db:
        required(
            db.execute(
                "SELECT version FROM ops.models WHERE version=%s", (version,)
            ).fetchone()
        )
        model.activate(db, version)
        return {"version": version}


@router.post("/predict")
def predict(body: Inputs):
    with pool.connection() as db:
        row = required(
            db.execute(
                "SELECT version,params FROM ops.models JOIN ops.active USING(version)"
            ).fetchone()
        )
        result = model.score(
            row["params"], [getattr(body, key) for key in model.FEATURES]
        )
        db.execute(
            "INSERT INTO ops.predictions(version,risk) VALUES(%s,%s)",
            (row["version"], result["risk"]),
        )
        return {**result, "version": row["version"]}


@router.post("/ask")
def ask(body: Question):
    return assistant.graph.invoke({"query": body.question, "prediction": predict(body)})
