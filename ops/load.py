"""Measure one local sale. Each request is a different buyer."""

import argparse
import asyncio
import math
import os
import time
from collections import Counter

import httpx


async def run(count, concurrency, stock):
    key = os.getenv("OPERATOR_TOKEN")
    headers = {"Authorization": "Bearer " + key} if key else {}
    async with httpx.AsyncClient(
        base_url="http://127.0.0.1:8000/api/v1/",
        headers=headers,
        limits=httpx.Limits(
            max_connections=concurrency, max_keepalive_connections=concurrency
        ),
        timeout=30,
        trust_env=False,
    ) as client:
        new = await client.post("sales", json={"stock": stock, "ttl": 3600})
        new.raise_for_status()
        path = "sales/" + new.json()["id"]
        outcomes = Counter()
        durations = []
        buyers = iter(range(count))

        async def client_loop():
            for buyer in buyers:
                t = time.perf_counter()
                try:
                    response = await client.post(
                        path + "/holds", json={"buyer": f"user-{buyer}"}
                    )
                    outcomes[response.status_code] += 1
                except httpx.HTTPError:
                    outcomes["network_error"] += 1
                durations.append((time.perf_counter() - t) * 1000)

        start = time.perf_counter()
        await asyncio.gather(*(client_loop() for _ in range(concurrency)))
        elapsed = time.perf_counter() - start
        state = (await client.get(path)).raise_for_status().json()
        durations.sort()
        print(
            f"Requests {count} | clients {concurrency} | {elapsed:.2f}s | {count / elapsed:.1f} req/s"
        )
        print(
            " | ".join(
                f"p{p} {durations[math.ceil(p * count / 100) - 1]:.1f}ms"
                for p in (50, 95, 99)
            )
        )
        print(
            dict(outcomes),
            "available",
            state["available"],
            "held",
            state["held"],
            "balanced",
            state["balanced"],
        )
        if not (
            state["balanced"]
            and state["held"] == outcomes[200] == min(count, stock)
            and outcomes[409] == max(0, count - stock)
        ):
            raise SystemExit("Mismatch. Inspect the sale before using these results.")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--requests", type=int, default=1000)
    p.add_argument("--clients", type=int, default=24)
    p.add_argument("--stock", type=int, default=100)
    args = p.parse_args()
    if not (
        1 <= args.requests <= 10000
        and 1 <= args.clients <= 100
        and 1 <= args.stock <= 10000
    ):
        p.error("Use 1–10000 requests, 1–100 clients, 1–10000 units")
    asyncio.run(run(args.requests, args.clients, args.stock))
