# LastUnit

[![Verify LastUnit](https://github.com/purna-dev/lastunit/actions/workflows/verify.yml/badge.svg)](https://github.com/purna-dev/lastunit/actions/workflows/verify.yml)

**What happens when 20 people try to buy the last 12 units?** Run a sale, break checkout on purpose, then inspect how the system recovers. A third project trains and evaluates a delivery-delay model against a labelled order history.

LastUnit is a public portfolio project built with **React, TypeScript, FastAPI and PostgreSQL**. It runs as a small local stack or with separate workers behind a broker. Payments, notifications and sample data are simulated. No external model account is required.

| Project | Try it | Engineering question |
| --- | --- | --- |
| [FlashReserve](flashreserve/) | Race 20 buyers for 12 units | How do replicas agree on who gets stock? |
| [OrderFlow](orderflow/) | Lose a payment reply and replay a parked job | How can a retry succeed without a second charge? |
| [PredictOps](predictops/) | Change a delivery promise and retrain from a spreadsheet | How do we avoid leakage and explain a prediction? |

[Windows setup and 20-day learning plan](docs/learning.md) · [HLD and LLD](docs/architecture.md) · [Operations](docs/operations.md)

## Run it locally

Start with the compact version on a laptop. Install Docker with Compose v2 and Git, then run these commands.

```sh
git clone https://github.com/purna-dev/lastunit.git
cd lastunit
docker compose up --build -d --wait
```

Open [the console](http://127.0.0.1:8000) or [the OpenAPI explorer](http://127.0.0.1:8000/docs). The first build downloads dependencies. On a fresh database, startup trains a reproducible model on 720 synthetic orders. The console, API and static fonts share one origin. The database stays inside the Compose network.

### Five-minute walkthrough

1. In **FlashReserve**, choose **Start sale** with the defaults. Reserve one unit for `asha` twice. Both requests return the same receipt. Click **Race 20 buyers**. With 11 units left and no expiry during the race, 11 contenders win.
2. In the ledger, select **Lost payment reply** and check out a held unit. **OrderFlow** shows the retry and a single charge. Go back, choose **Failure after payment** for another held unit and watch the refund restore one unit.
3. Select **Payment outage** on a third hold. After three failed payment attempts, choose **Restore and replay**. A parked job deliberately retains stock until the operator resolves it.
4. In **PredictOps**, estimate risk with the default inputs. Increase the delivery promise from 60 to 90 minutes and compare. Select **Ask** to inspect the retrieved runbooks.
5. Download **Sample CSV**, select it and choose **Preview changes**. Reuse the existing model. Change one distance to 42 km, preview again and train. Compare held-out scores and activate the previous version.

Stop with `docker compose down`. Data persists in a named volume. To practice from scratch, create a new sale.

## Design

```mermaid
flowchart TD
    UI["React console"] --> HTTP["FastAPI · /api/v1"]
    HTTP --> F["FlashReserve"]
    HTTP --> O["OrderFlow"]
    HTTP --> M["PredictOps"]
    F --> DB[("PostgreSQL + pgvector")]
    O --> DB
    M --> DB
    DB --> J["Durable jobs"]
    J --> W["Inventory, payment and notification workers"]
    W --> DB
    M -. optional .-> L["Language model"]
```

The compact stack uses one API container and one background worker. The distributed configuration adds Nginx, a second API replica, Redis, RabbitMQ, a relay and dedicated worker processes. They share one PostgreSQL cluster with separate schemas. OrderFlow consumes real FlashReserve holds. PredictOps uses its own uploaded or synthetic history because checkout has no real delivery outcomes.

### Distributed mode

Stop the compact worker before switching transports. Use the same pair of Compose files for startup, logs and shutdown.

```sh
docker compose down
docker compose -f compose.yaml -f compose.distributed.yaml up --build -d --wait
```

Open [the load-balanced console](http://127.0.0.1:8080). Port 8000 still points at the first replica for direct comparisons.

```sh
docker compose -f compose.yaml -f compose.distributed.yaml down
```

## Test results and limits

Local runs used two Uvicorn processes, PostgreSQL 16 and a fresh sale each time. The HTTP client and server ran on the same machine. Each run used a one-hour hold window and excluded Nginx, the UI and the checkout workers.

| Revision | Unique requests | Concurrent clients | Held | Sold out | Errors | Elapsed | p95 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Original baseline | 10,000 | 32 | 100 | 9,900 | 0 | 31.47 s | 212.1 ms |
| Sold-out check | 10,000 | 32 | 100 | 9,900 | 0 | 33.14 s | 285.9 ms |

A separate back-to-back run with the same inputs took 36.84 s on the baseline and 35.67 s with the sold-out check. Both kept the stock balanced. The sold-out check avoids waiting on a locked sale in a regression test. These shared-machine timings do not establish a consistent end-to-end throughput gain. The 1,000 requests per second goal remains open. This test had 32 requests in flight at a time. It does not establish capacity for 10,000 simultaneous connections.

Run a fresh local check inside the compact stack.

```sh
docker compose exec api python ops/load.py --requests 10000 --clients 32 --stock 100
```

For a comparable two-process run, set `WEB_WORKERS=2` when running Uvicorn directly. See [the developer guide](docs/operations.md) for isolated tests, deployment preparation and troubleshooting.

## Reading the code

- [Architecture and trade-offs](docs/architecture.md) covers high-level design, low-level design, transaction boundaries and failure handling.
- [Schema](platform_api/schema.sql) defines inventory, outbox, receipt, payment and model invariants.
- [Integration tests](tests/test_system.py) exercise real PostgreSQL transactions and failure cases.
- [React console](web/src/) includes the request client, polling and model registry.
- [Operations guide](docs/operations.md) explains startup, optional access keys and the proposed Render deployment.

**Demo boundary.** The local defaults have no login. Keep the server on loopback. Before exposing a hosted demo, set an operator key, restrict access and upload only de-identified records. There is no real payment or messaging provider. The default model learns from generated data, and its metrics describe that dataset only.
