"""Checkout commands and trace queries. Only one order may reference a hold."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from platform_api.db import audit, pool, required

from .saga import enqueue

router = APIRouter(prefix="/orders", tags=["OrderFlow"])


class Checkout(BaseModel):
    hold: UUID
    scenario: Literal[
        "success", "decline", "lost_reply", "fulfilment_error", "outage"
    ] = "success"


@router.post("", status_code=202)
def submit(body: Checkout):
    with pool.connection() as db:
        # No inventory mutation here. The worker checks the deadline before it takes ownership.
        required(
            db.execute(
                "SELECT id FROM flash.holds WHERE id=%s", (body.hold,)
            ).fetchone(),
            "Unknown hold",
        )
        fresh = db.execute(
            """INSERT INTO flow.orders(hold,scenario) VALUES(%s,%s)
            ON CONFLICT(hold) DO NOTHING RETURNING *""",
            (body.hold, body.scenario),
        ).fetchone()
        if not fresh:
            old = db.execute(
                "SELECT * FROM flow.orders WHERE hold=%s", (body.hold,)
            ).fetchone()
            if old["scenario"] != body.scenario:
                raise HTTPException(409, "That hold already has a checkout")
            return old
        audit(db, fresh["id"], "orders", "Checkout accepted")
        enqueue(db, fresh["id"], "claim")
        return fresh


@router.get("")
def recent(parked: bool = False):
    with pool.connection() as db:
        return db.execute(
            """SELECT o.*,h.buyer,s.name,s.id sale, (p.order_id IS NOT NULL) stalled
          FROM flow.orders o JOIN flash.holds h ON h.id=o.hold JOIN flash.sales s ON s.id=h.sale
          LEFT JOIN (SELECT DISTINCT order_id FROM flow.jobs WHERE state='dead') p ON p.order_id=o.id
          WHERE NOT %s OR p.order_id IS NOT NULL
          ORDER BY CASE WHEN %s THEN o.created END ASC, o.created DESC, o.id DESC LIMIT 50""",
            (parked, parked),
        ).fetchall()


@router.get("/{oid}")
def inspect(oid: UUID):
    with pool.connection() as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        order = required(
            db.execute(
                """SELECT o.*,h.buyer,h.status AS inventory,s.name,s.id sale,n.message AS notification
           FROM flow.orders o JOIN flash.holds h ON h.id=o.hold JOIN flash.sales s ON s.id=h.sale
           LEFT JOIN flow.notifications n ON n.order_id=o.id
           WHERE o.id=%s""",
                (oid,),
            ).fetchone()
        )
        order["timeline"] = db.execute(
            "SELECT * FROM flow.timeline WHERE order_id=%s ORDER BY seq", (oid,)
        ).fetchall()
        order["ledger"] = db.execute(
            "SELECT kind,created FROM flow.ledger WHERE order_id=%s ORDER BY created",
            (oid,),
        ).fetchall()
        order["jobs"] = db.execute(
            "SELECT task,state,attempts,replays FROM flow.jobs WHERE order_id=%s ORDER BY id",
            (oid,),
        ).fetchall()
        return order


@router.post("/{oid}/replay")
def replay(oid: UUID):
    with pool.connection() as db:
        updated = db.execute(
            """UPDATE flow.jobs SET state='pending', attempts=0, replays=replays+1, next_run=now(),
           published_until=NULL WHERE order_id=%s AND state='dead' RETURNING task""",
            (oid,),
        ).fetchone()
        if not updated:
            raise HTTPException(409, "No parked task for this order")
        audit(db, oid, "orders", "Operator replayed the parked task")
        return updated
