"""Transactional outbox and state machine. Task handlers execute in independently runnable workers."""

from flashreserve.api import expire
from platform_api.db import audit, pool

ROLES = {
    "claim": "inventory",
    "pay": "payments",
    "ship": "inventory",
    "refund": "payments",
    "release": "inventory",
    "notify": "notifications",
}
EXPECTED = {
    "claim": "queued",
    "pay": "paying",
    "ship": "paid",
    "refund": "refunding",
    "release": "releasing",
}
LIMIT = 3


def enqueue(db, oid, task):
    db.execute(
        """INSERT INTO flow.jobs(order_id,task,role) VALUES(%s,%s,%s)
               ON CONFLICT(order_id,task) DO NOTHING""",
        (oid, task, ROLES[task]),
    )


def retry(db, job, reason):
    attempts = job["attempts"] + 1
    state = "dead" if attempts >= LIMIT else "pending"
    db.execute(
        """UPDATE flow.jobs SET attempts=%s,state=%s,published_until=NULL,
               next_run=clock_timestamp()+make_interval(secs=>%s) WHERE id=%s""",
        (attempts, state, 2 ** (attempts - 1), job["id"]),
    )
    audit(
        db,
        job["order_id"],
        job["role"],
        reason + (" · parked for replay" if state == "dead" else " · retry scheduled"),
    )


def handle(job_id, role=None):
    # A delivered ID is specific. Wait for its publisher to commit before acknowledging it.
    with pool.connection() as db:
        job = db.execute(
            """SELECT * FROM flow.jobs WHERE id=%s AND state='pending'
          AND next_run<=now() FOR UPDATE""",
            (job_id,),
        ).fetchone()
        if not job or (role and job["role"] != role):
            return False
        try:
            with (
                db.transaction()
            ):  # Savepoint prevents any partial changes after a handler error.
                step(db, job)
        except Exception:
            import logging

            logging.getLogger(__name__).exception("Task %s failed", job_id)
            retry(db, job, "Worker error")
        return True


def step(db, job):
    oid, task, role = job["order_id"], job["task"], job["role"]
    order = db.execute(
        "SELECT * FROM flow.orders WHERE id=%s FOR UPDATE", (oid,)
    ).fetchone()
    scenario = order["scenario"]
    if task in EXPECTED and order["status"] != EXPECTED[task]:
        raise RuntimeError("Unexpected state for task")

    def move(status, message, following):
        db.execute("UPDATE flow.orders SET status=%s WHERE id=%s", (status, oid))
        audit(db, oid, role, message)
        enqueue(db, oid, following)

    if role == "inventory":
        sale = db.execute(
            "SELECT sale FROM flash.holds WHERE id=%s", (order["hold"],)
        ).fetchone()["sale"]
        db.execute("SELECT id FROM flash.sales WHERE id=%s FOR UPDATE", (sale,))
        expire(db, sale)

        def change(old, new):
            return db.execute(
                """UPDATE flash.holds SET status=%s WHERE id=%s AND status=%s
                              RETURNING id""",
                (new, order["hold"], old),
            ).fetchone()

        if task == "claim":
            if change("held", "processing"):
                move("paying", "Unit locked for checkout", "pay")
            else:
                move("expired", "Hold expired or released before checkout", "notify")
        elif task == "ship":
            if scenario == "fulfilment_error":
                move("refunding", "Fulfilment unavailable after charge", "refund")
            else:
                if not change("processing", "sold"):
                    raise RuntimeError("Missing unit")
                move("complete", "Sale completed", "notify")
        elif task == "release":
            if not change("processing", "released"):
                raise RuntimeError("Hold already released")
            db.execute(
                "UPDATE flash.sales SET available=available+1 WHERE id=%s", (sale,)
            )
            move("cancelled", "Unit returned to inventory", "notify")
    elif task == "pay":
        if scenario == "decline":
            move("releasing", "Payment declined", "release")
        elif (
            scenario == "outage"
            and not db.execute(
                "SELECT 1 FROM flow.timeline WHERE order_id=%s AND event='Operator replayed the parked task'",
                (oid,),
            ).fetchone()
        ):
            return retry(db, job, "Simulated payment outage")
        else:
            # The ledger stands in for the provider's durable idempotency record.
            fresh = db.execute(
                """INSERT INTO flow.ledger(order_id,kind) VALUES(%s,'charge')
                ON CONFLICT DO NOTHING RETURNING kind""",
                (oid,),
            ).fetchone()
            if scenario == "lost_reply" and fresh:
                return retry(db, job, "Charge recorded, reply lost")
            move(
                "paid",
                "Payment captured"
                if fresh
                else "Existing charge verified without charging twice",
                "ship",
            )
    elif task == "refund":
        db.execute(
            "INSERT INTO flow.ledger(order_id,kind) VALUES(%s,'refund') ON CONFLICT DO NOTHING",
            (oid,),
        )
        move("releasing", "Refund recorded", "release")
    elif task == "notify":
        db.execute(
            "INSERT INTO flow.notifications VALUES(%s,%s) ON CONFLICT DO NOTHING",
            (oid, order["status"]),
        )
        audit(db, oid, role, "Receipt delivered to the demo inbox")
    else:
        raise RuntimeError("Unknown task")
    db.execute(
        "UPDATE flow.jobs SET state='done',attempts=attempts+1 WHERE id=%s",
        (job["id"],),
    )
