"""End-to-end contracts against a fresh PostgreSQL database with pgvector."""

import csv
import io
import os
import time
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from threading import Barrier
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook

from flashreserve.api import sweep
from orderflow.saga import handle
from orderflow.worker import poll
from platform_api import main
from platform_api.db import pool
from predictops import assistant
from predictops.model import sample


@pytest.fixture(scope="session")
def api():
    with TestClient(main.app, base_url="http://testserver/api/v1/") as client:
        yield client


def sale(api, stock=1):
    r = api.post("sales", json={"stock": stock})
    assert r.status_code == 201, r.text
    return "sales/" + r.json()["id"]


def race(api, s, n, same=False):
    barrier = Barrier(n, timeout=15)

    def claim(i):
        barrier.wait()
        return api.post(
            s + "/holds", json={"buyer": "alex" if same else "user" + str(i)}
        )

    with ThreadPoolExecutor(max_workers=n) as t:
        return list(t.map(claim, range(n)))


def test_contention(api):
    s = sale(api, 3)
    results = race(api, s, 20)
    assert sum(r.status_code == 200 for r in results) == 3
    assert sum(r.status_code == 409 for r in results) == 17
    state = api.get(s).json()
    assert state["balanced"] and state["available"] == 0 and state["held"] == 3


def test_same_buyer(api):
    s = sale(api)
    rs = race(api, s, 8, True)
    assert len({r.json()["id"] for r in rs}) == 1
    assert api.get(s).json()["held"] == 1


def test_validation(api):
    assert api.post("sales", json={"stock": 0}).status_code == 422
    assert api.post("orders", json={"hold": str(uuid4())}).status_code == 404
    assert (
        api.post("sales/" + str(uuid4()) + "/holds", json={"buyer": "a b"}).status_code
        == 422
    )


def test_release(api):
    s = sale(api)
    h = api.post(s + "/holds", json={"buyer": "a"}).json()
    for _ in range(2):
        assert (
            api.post(s + "/holds/" + h["id"] + "/release").json()["status"]
            == "released"
        )
    assert api.get(s).json()["available"] == 1


def test_expiry(api):
    s = sale(api)
    h = api.post(s + "/holds", json={"buyer": "a"}).json()
    with pool.connection() as db:
        db.execute(
            "UPDATE flash.holds SET expires=now()-interval '1 second' WHERE id=%s",
            (h["id"],),
        )
    sweep()
    sweep()
    assert api.get(s).json()["available"] == 1
    oid = api.post("orders", json={"hold": h["id"]}).json()["id"]
    settle(api, oid)
    result = api.get("orders/" + oid).json()
    assert result["status"] == "expired" and not result["ledger"]


def settle(api, oid):
    for _ in range(14):
        # Advance scheduled retries without a real clock delay in unit runs.
        if not os.getenv("LIVE_WORKERS"):
            with pool.connection() as db:
                db.execute(
                    "UPDATE flow.jobs SET next_run=now() WHERE order_id=%s", (oid,)
                )
            poll()
        else:
            time.sleep(0.55)
        state = api.get("orders/" + oid).json()
        if all(j["state"] != "pending" for j in state["jobs"]):
            return state
    pytest.fail("Order did not settle")


@pytest.mark.parametrize(
    "scenario,final,events,available",
    [
        ("success", "complete", ["charge"], 0),
        ("decline", "cancelled", [], 1),
        ("lost_reply", "complete", ["charge"], 0),
        ("fulfilment_error", "cancelled", ["charge", "refund"], 1),
        ("outage", "complete", ["charge"], 0),
    ],
)
def test_saga(api, scenario, final, events, available):
    s = sale(api)
    h = api.post(s + "/holds", json={"buyer": "asha"}).json()
    body = {"hold": h["id"], "scenario": scenario}
    oid = api.post("orders", json=body).json()["id"]
    assert api.post("orders", json=body).json()["id"] == oid
    state = settle(api, oid)
    if scenario == "outage":
        assert any(j["state"] == "dead" for j in state["jobs"])
        assert state["notification"] is None and state["inventory"] == "processing"
        assert oid in [o["id"] for o in api.get("orders?parked=true").json()]
        assert api.post(s + "/holds/" + h["id"] + "/release").status_code == 409
        # Two operators replay at once. Only one wins the state transition.
        with ThreadPoolExecutor(max_workers=2) as workers:
            replies = workers.map(
                lambda _: api.post("orders/" + oid + "/replay"), range(2)
            )
            assert sorted(r.status_code for r in replies) == [200, 409]
        state = settle(api, oid)
        assert next(j["replays"] for j in state["jobs"] if j["task"] == "pay") == 1
        assert oid not in [o["id"] for o in api.get("orders?parked=true").json()]
    assert state["status"] == final
    assert state["notification"] == final
    assert state["timeline"][-1]["role"] == "notifications"
    assert [r["kind"] for r in state["ledger"]] == events
    if scenario == "lost_reply":
        assert next(j["attempts"] for j in state["jobs"] if j["task"] == "pay") == 2
    state = api.get(s).json()
    assert state["balanced"] and state["available"] == available
    with pool.connection() as db:
        job = db.execute(
            "SELECT id FROM flow.jobs WHERE order_id=%s LIMIT 1", (oid,)
        ).fetchone()
    assert not handle(job["id"])


def test_concurrent_checkout_one_order_one_charge(api):
    s = sale(api)
    hold = api.post(s + "/holds", json={"buyer": "retry"}).json()["id"]
    barrier = Barrier(8, timeout=12)

    def submit(_):
        barrier.wait()
        return api.post("orders", json={"hold": hold})

    with ThreadPoolExecutor(max_workers=8) as workers:
        replies = list(workers.map(submit, range(8)))
    assert all(r.status_code == 202 for r in replies)
    ids = {r.json()["id"] for r in replies}
    assert len(ids) == 1
    assert (
        api.post("orders", json={"hold": hold, "scenario": "decline"}).status_code
        == 409
    )
    state = settle(api, ids.pop())
    assert [j["task"] for j in state["jobs"]] == ["claim", "pay", "ship", "notify"]
    assert [r["kind"] for r in state["ledger"]] == ["charge"]
    assert state["notification"] == "complete"
    assert api.get(s).json()["balanced"]


@pytest.mark.skipif(
    bool(os.getenv("LIVE_WORKERS")), reason="requires a paused claim worker"
)
def test_released_before_worker_claim(api):
    s = sale(api)
    hold = api.post(s + "/holds", json={"buyer": "changed-mind"}).json()["id"]
    oid = api.post("orders", json={"hold": hold}).json()["id"]
    assert api.post(f"{s}/holds/{hold}/release").status_code == 200
    trace = settle(api, oid)
    assert trace["notification"] == "expired" and trace["ledger"] == []
    assert api.get(s).json()["available"] == 1


@pytest.mark.skipif(
    bool(os.getenv("LIVE_WORKERS")), reason="seeds archived orders for pagination"
)
def test_parked_order_stays_reachable_beyond_recent_list(api):
    s = sale(api)
    hold = api.post(s + "/holds", json={"buyer": "stuck"}).json()
    oid = api.post("orders", json={"hold": hold["id"], "scenario": "outage"}).json()[
        "id"
    ]
    settle(api, oid)
    with pool.connection() as db:
        db.execute(
            """WITH more AS (
                INSERT INTO flash.holds(sale,buyer,status,expires)
                SELECT %s, 'recent-' || n, 'expired', now()
                FROM generate_series(1,50) AS n RETURNING id
            ) INSERT INTO flow.orders(hold,scenario,status)
              SELECT id,'success','expired' FROM more""",
            (hold["sale"],),
        )
    assert oid not in {o["id"] for o in api.get("orders").json()}
    parked = api.get("orders?parked=true").json()
    assert any(o["id"] == oid for o in parked) and all(o["stalled"] for o in parked)
    assert api.post("orders/" + oid + "/replay").status_code == 200
    assert settle(api, oid)["notification"] == "complete"


def test_training_and_rollback(api):
    old = next(m for m in api.get("models").json() if m["active"])
    data = sample().splitlines()

    def upload(buf, name="test.csv"):
        return api.post("models/train", files={"file": (name, buf)})

    assert upload("bad,header").status_code == 422
    assert upload("\n".join(data + [data[-1]])).status_code == 422
    assert upload("\n".join([data[0]] + data[:0:-1])).json()["skipped"]
    rows = list(csv.reader(io.StringIO(sample())))
    rows[1][2] = "33"
    workbook = Workbook()
    for row in rows:
        workbook.active.append(row)
    buf = BytesIO()
    workbook.save(buf)
    result = upload(buf.getvalue(), "test.xlsx").json()
    assert not result["skipped"]
    assert api.post(f"models/{old['version']}/activate").status_code == 200
    assert (
        next(m for m in api.get("models").json() if m["active"])["version"]
        == old["version"]
    )


def test_inference_and_retrieval(api, monkeypatch):
    body = {"distance_km": 23, "queue_depth": 45, "rain_mm": 15, "promised_min": 50}
    a = api.post("models/predict", json=body).json()
    assert 0 < a["risk"] <= 1 and len(a["effects"]) == 4
    assert (
        api.post("models/predict", json=dict(body, distance_km=-1)).status_code == 422
    )
    monkeypatch.delenv("LLM_MODEL", raising=False)
    result = api.post(
        "models/ask", json=dict(body, question="Why is the queue high?")
    ).json()
    assert result["mode"] == "local retrieval" and len(result["references"]) == 2
    monkeypatch.setenv("LLM_MODEL", "mock")
    monkeypatch.setenv("LLM_BASE_URL", "http://127.0.0.1:1")
    fallback = api.post(
        "models/ask", json=dict(body, question="What can change?")
    ).json()
    assert fallback["mode"] == "local fallback"

    class Reply:
        def raise_for_status(self):
            pass

        def json(self):
            return {"choices": [{"message": {"content": "Check dispatch."}}]}

    monkeypatch.setattr(assistant.httpx, "post", lambda *a, **kw: Reply())
    llm = api.post("models/ask", json=dict(body, question="What can change?")).json()
    assert llm["mode"] == "language model" and llm["answer"] == "Check dispatch."


def test_access(api, monkeypatch):
    monkeypatch.setattr(main, "KEY", "test-write")
    monkeypatch.setattr(main, "VIEW", "test-view")
    assert api.get("orders").status_code == 401
    headers = {"Authorization": "Bearer test-view"}
    assert api.get("orders", headers=headers).status_code == 200
    assert api.post("sales", json={"stock": 1}, headers=headers).status_code == 403
    assert (
        api.post(
            "sales", json={"stock": 1}, headers={"Authorization": "Bearer test-write"}
        ).status_code
        == 201
    )


@pytest.mark.skipif(
    bool(os.getenv("LIVE_WORKERS")), reason="isolates the relay's transaction"
)
def test_consumer_waits_for_relay_commit(api):
    """A fast broker delivers while the outbox relay still holds a row lock."""
    s = sale(api)
    h = api.post(s + "/holds", json={"buyer": "early"}).json()
    oid = api.post("orders", json={"hold": h["id"]}).json()["id"]
    with ThreadPoolExecutor(max_workers=1) as threads:
        with pool.connection() as relay:
            row = relay.execute(
                "SELECT id FROM flow.jobs WHERE order_id=%s FOR UPDATE", (oid,)
            ).fetchone()
            result = threads.submit(handle, row["id"], "inventory")
            deadline = time.monotonic() + 5
            while not result.done() and time.monotonic() < deadline:
                if relay.execute(
                    "SELECT 1 FROM pg_stat_activity WHERE pg_backend_pid()=ANY(pg_blocking_pids(pid))"
                ).fetchone():
                    break
                time.sleep(0.02)
            assert not result.done(), (
                "worker skipped a job that the relay was publishing"
            )
        assert result.result(timeout=6) is True
    assert settle(api, oid)["status"] == "complete"


def test_sold_out_does_not_queue_behind_sale_lock(api):
    s = sale(api)
    original = api.post(s + "/holds", json={"buyer": "first"}).json()
    with ThreadPoolExecutor(max_workers=1) as threads, pool.connection() as db:
        db.execute(
            "SELECT id FROM flash.sales WHERE id=%s FOR UPDATE", (original["sale"],)
        )
        waiting = threads.submit(api.post, s + "/holds", json={"buyer": "next"})
        assert waiting.result(timeout=3).status_code == 409
    assert api.post(s + "/holds", json={"buyer": "first"}).json() == original


def test_reclaim_without_sweeper_and_find_older_receipt(api):
    s = sale(api)
    old = api.post(s + "/holds", json={"buyer": "first"}).json()
    with pool.connection() as db:
        db.execute(
            "UPDATE flash.holds SET expires=now()-interval '1 second' WHERE id=%s",
            (old["id"],),
        )
    assert api.post(s + "/holds", json={"buyer": "next"}).status_code == 200
    state = api.get(s, params={"buyer": "first"}).json()
    assert [h["status"] for h in state["receipts"]] == ["expired"]
    assert state["held"] == 1 and state["available"] == 0 and state["balanced"]
    assert api.get(s, params={"buyer": "unknown"}).json()["receipts"] == []
    assert api.get("sales").json()[0]["id"] == old["sale"]


def test_exact_lookup_beyond_ledger_window(api):
    s = sale(api)
    old = api.post(s + "/holds", json={"buyer": "oldest"}).json()
    with pool.connection() as db:
        db.execute(
            """INSERT INTO flash.holds (sale, buyer, status, expires)
               SELECT %s, 'archive-' || n, 'released', now()
               FROM generate_series(1,120) AS n""",
            (old["sale"],),
        )
    recent = api.get(s).json()["receipts"]
    assert len(recent) == 120 and all(r["id"] != old["id"] for r in recent)
    result = api.get(s, params={"buyer": "oldest"}).json()
    assert result["receipts"][0]["id"] == old["id"] and result["balanced"]


def test_snapshot_review_and_stale_training(api):
    def upload(path, data, **params):
        return api.post(
            "models/" + path, params=params, files={"file": ("orders.csv", data)}
        )

    def active():
        return next(m for m in api.get("models").json() if m["active"])["version"]

    before = active()
    source = sample().splitlines()
    unchanged = upload("preview", "\n".join([source[0], *reversed(source[1:])]))
    assert unchanged.status_code == 200
    assert unchanged.json()["reuse"] == before
    assert unchanged.json()["unchanged"] == 720

    # Replacing an ID removes one record and adds one. Editing its fields updates it.
    source[1] = source[1].replace("D00000", "replacement")
    cells = source[2].split(",")
    cells[2] = "42"
    source[2] = ",".join(cells)
    changed = "\n".join(source)
    comparison = upload("preview", changed).json()
    assert [comparison[k] for k in ("added", "updated", "removed", "unchanged")] == [
        1,
        1,
        1,
        718,
    ]
    assert comparison["reuse"] is None and active() == before
    review = {
        "base_version": comparison["base_version"],
        "reviewed": comparison["fingerprint"],
    }
    assert upload("train", sample(), **review).status_code == 409
    assert active() == before

    result = upload("train", changed, **review).json()
    assert not result["skipped"] and active() == result["version"]
    # A second open tab must not overwrite this operator's selection after a rollback.
    stale = upload("preview", changed).json()
    assert api.post(f"models/{before}/activate").status_code == 200
    conflict = upload(
        "train",
        changed,
        base_version=stale["base_version"],
        reviewed=stale["fingerprint"],
    )
    assert conflict.status_code == 409 and active() == before
    assert upload("preview", changed).json()["reuse"] == result["version"]


def test_invalid_upload_never_activates(api):
    start = api.get("models").json()
    lines = sample().splitlines()
    one_class = "\n".join([lines[0], *(r.rsplit(",", 1)[0] + ",0" for r in lines[1:])])
    bad_id = sample().replace("D00000", "bad\x00id")
    for data in (bad_id, one_class, b"hi", b"f" * (2 * 1024 * 1024 + 1)):
        for route in ("preview", "train"):
            reply = api.post(f"models/{route}", files={"file": ("orders.csv", data)})
            assert reply.status_code == 422
    assert api.get("models").json() == start


def test_simultaneous_identical_uploads_create_one_version(api):
    current = next(r["version"] for r in api.get("models").json() if r["active"])
    data = sample().replace("D00000", "concurrent-version")
    barrier = Barrier(4, timeout=12)

    def train(_):
        barrier.wait()
        return api.post("models/train", files={"file": ("orders.csv", data)}).json()

    with ThreadPoolExecutor(max_workers=4) as threads:
        replies = list(threads.map(train, range(4)))
    assert len({r["version"] for r in replies}) == 1
    assert sum(not r["skipped"] for r in replies) == 1
    assert api.post(f"models/{current}/activate").status_code == 200
