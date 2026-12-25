"""Run with python -m orderflow.worker [all|relay|inventory|payments|notifications]."""

import logging
import os
import sys
import time

import pika

from flashreserve.api import sweep
from platform_api.db import initialize, pool

from .saga import ROLES, handle

BROKER = os.getenv("AMQP_URL")
ROUTES = sorted(set(ROLES.values()))


def pending(db, role=None):
    return db.execute(
        """SELECT id,role FROM flow.jobs WHERE state='pending' AND next_run<=now()
       AND (published_until IS NULL OR published_until<now())
       AND (%s::text IS NULL OR role=%s) ORDER BY next_run,id LIMIT 32 FOR UPDATE SKIP LOCKED""",
        (role, role),
    ).fetchall()


def poll(role=None):
    with pool.connection() as db:
        jobs = pending(db, role)
    for job in jobs:
        handle(job["id"], role)
    return len(jobs)


def broker_loop(role):
    connection = pika.BlockingConnection(pika.URLParameters(BROKER))
    try:
        channel = connection.channel()
        for name in ROUTES:
            channel.queue_declare(queue="lastunit." + name, durable=True)
        if role == "relay":
            channel.confirm_delivery()
            while True:
                with pool.connection() as db:
                    for job in pending(db):
                        channel.basic_publish(
                            exchange="",
                            routing_key="lastunit." + job["role"],
                            body=str(job["id"]).encode(),
                            properties=pika.BasicProperties(delivery_mode=2),
                            mandatory=True,
                        )
                        # Lost acknowledgements or lost messages cause another delivery after the lease.
                        db.execute(
                            "UPDATE flow.jobs SET published_until=now()+interval '20 seconds' WHERE id=%s",
                            (job["id"],),
                        )
                connection.sleep(0.2)
        else:

            def receive(ch, method, props, body):
                if not body.isdigit() or len(body) > 18:
                    ch.basic_reject(method.delivery_tag, requeue=False)
                    return
                handle(int(body), role)
                ch.basic_ack(method.delivery_tag)

            channel.basic_qos(prefetch_count=1)
            channel.basic_consume(queue="lastunit." + role, on_message_callback=receive)
            channel.start_consuming()
    finally:
        if connection.is_open:
            connection.close()


def main():
    initialize()
    role = sys.argv[1] if len(sys.argv) > 1 else "all"
    if (
        role not in ["all", "relay", "sweep", *ROUTES]
        or (BROKER and role == "all")
        or (not BROKER and role == "relay")
    ):
        raise SystemExit(
            "Set AMQP_URL for relay and separate workers. Omit it for all."
        )
    while True:
        try:
            if role in ("sweep", "all"):
                sweep()
            if role == "sweep":
                time.sleep(1)
            elif BROKER:
                broker_loop(role)
            elif not poll(None if role == "all" else role):
                time.sleep(0.35)
        except Exception:
            logging.getLogger(__name__).exception(
                "Worker disconnected. Reconnecting in two seconds"
            )
            time.sleep(2)


if __name__ == "__main__":
    main()
