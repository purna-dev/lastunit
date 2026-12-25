"""HTTP boundary. Optional shared demo keys separate viewers from operators."""

import logging
import os
import secrets
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from psycopg_pool import PoolTimeout

from flashreserve.api import router as flash
from orderflow.api import router as orders
from predictops.api import bootstrap
from predictops.api import router as models

from .db import initialize, pool


@asynccontextmanager
async def lifespan(app):
    if os.getenv("RENDER") and not KEY:
        raise RuntimeError("Set OPERATOR_TOKEN before exposing this demo")
    await run_in_threadpool(initialize)
    await run_in_threadpool(bootstrap)
    yield
    pool.close()


app = FastAPI(title="LastUnit", version="1.0", lifespan=lifespan)
log = logging.getLogger("uvicorn.error")
KEY = os.getenv("OPERATOR_TOKEN", "")
VIEW = os.getenv("VIEWER_TOKEN", "")


@app.middleware("http")
async def access(request: Request, call_next):
    start = time.monotonic()
    trace = uuid.uuid4().hex
    path = request.url.path
    if KEY and path.startswith("/api/"):
        supplied = request.headers.get("Authorization", "").encode()
        operator = secrets.compare_digest(supplied, ("Bearer " + KEY).encode())
        viewer = bool(VIEW) and secrets.compare_digest(
            supplied, ("Bearer " + VIEW).encode()
        )
        if not operator and not (viewer and request.method == "GET"):
            return JSONResponse(
                {
                    "detail": "Operator access required"
                    if viewer
                    else "Access key required"
                },
                403 if viewer else 401,
            )
    response = await call_next(request)
    response.headers["X-Request-ID"] = trace
    response.headers["X-Content-Type-Options"] = "nosniff"
    if path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
        log.info(
            "trace=%s method=%s path=%s status=%s ms=%.1f",
            trace,
            request.method,
            path,
            response.status_code,
            1000 * (time.monotonic() - start),
        )
    return response


@app.exception_handler(PoolTimeout)
async def busy(request, exc):
    return JSONResponse(
        {"detail": "Database busy. Retry shortly."}, 503, headers={"Retry-After": "1"}
    )


@app.get("/health")
def health():
    with pool.connection() as db:
        db.execute("SELECT 1")
    return {
        "status": "ready",
        "auth": bool(KEY),
        "generation": bool(os.getenv("LLM_BASE_URL") and os.getenv("LLM_MODEL")),
    }


for router in (flash, orders, models):
    app.include_router(router, prefix="/api/v1")

dist = Path(__file__).resolve().parents[1] / "web" / "dist"
if dist.is_dir():
    app.mount("/", StaticFiles(directory=dist, html=True), name="console")
