"""Shared PostgreSQL pool. Every connection context is one transaction."""

import os
from pathlib import Path

import redis
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

pool = ConnectionPool(
    os.environ["DATABASE_URL"],
    min_size=1,
    max_size=int(os.getenv("DB_POOL", "8")),
    open=False,
    timeout=8,
    kwargs={"row_factory": dict_row, "connect_timeout": 5},
)
cache = (
    redis.Redis.from_url(
        os.environ["REDIS_URL"], socket_timeout=0.25, socket_connect_timeout=0.25
    )
    if os.getenv("REDIS_URL")
    else None
)


def initialize():
    pool.open(wait=True)
    with pool.connection() as db:
        db.execute("SELECT pg_advisory_xact_lock(447820)")
        db.execute(Path(__file__).with_name("schema.sql").read_text(encoding="utf-8"))


def audit(db, oid, role, text):
    db.execute(
        "INSERT INTO flow.timeline(order_id,role,event) VALUES(%s,%s,%s)",
        (oid, role, text),
    )


def required(row, message="Record not found"):
    if row is None:
        from fastapi import HTTPException

        raise HTTPException(404, message)
    return row
