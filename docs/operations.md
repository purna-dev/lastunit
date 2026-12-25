# Running and maintaining LastUnit

## Choose a topology

| Mode | Components | Good starting point |
| --- | --- | --- |
| Compact | API with bundled React UI, PostgreSQL with pgvector, one worker | Local learning and a small hosted demo |
| Distributed | Two API replicas, Nginx, Redis, PostgreSQL, RabbitMQ, relay, expiry sweeper and three consumers | Failure drills and broker delivery tests |

For an 8 GB laptop, begin with the [compact setup](../README.md#run-it-locally). Keep only one configuration running at a time. Local defaults bind published ports to loopback. The Compose credentials belong to disposable local services. Use private connection strings from the hosting provider for any remote system.

## Develop without Docker

Use Python 3.12, Node 24 and a dedicated PostgreSQL 16 database that supports the vector extension. The database user needs schema creation privileges. A database administrator can install the extension in advance. Use a fresh database for this project. Its tables differ from the original one-day exercise.

From the project root in PowerShell, create a virtual environment and start the backend.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt pytest
$env:DATABASE_URL = "postgresql://USER:PASSWORD@127.0.0.1:5432/lastunit"
.\.venv\Scripts\python.exe -m uvicorn platform_api.main:app --reload
```

Open a second terminal at the same root. Set the same database variable. The worker processes expiry, checkout, retries and the notification inbox.

```powershell
$env:DATABASE_URL = "postgresql://USER:PASSWORD@127.0.0.1:5432/lastunit"
.\.venv\Scripts\python.exe -m orderflow.worker all
```

Use a third terminal for React. The Vite server proxies backend requests to port 8000.

```sh
cd web
npm ci
npm run dev
```

On macOS or Linux use `python3.12 -m venv .venv`, `source .venv/bin/activate` and `export DATABASE_URL='...'`. Replace the PowerShell executable path with `python` in each activated terminal.

## Automated checks

Run `python -m pytest -q` in the project root with the dependencies and pytest installed. Set `DATABASE_URL` to a **separate disposable database** without running workers. The suite creates real sales, writes model versions, advances due times, and forces a held unit to expire. It expects local auth defaults and the generated sample. Never point these tests at real orders.

- `python -m pytest -q -k consumer_waits` runs the early-delivery regression. A second connection tries to consume a job while the relay holds its row lock. It must wait and complete exactly once.
- `python -m pytest -q -k saga` exercises every simulated checkout path.
- With dedicated polling workers on a separate test database, set `LIVE_WORKERS=true` to run the tests against worker processes. Three tests that require paused workers or isolated transaction control skip in this mode.
- From `web`, `npm run build` runs TypeScript checks and writes the browser bundle to `dist`.
- Optional browser test with a fresh compact stack at port 8000, demo auth off and no external LLM configured. Install Playwright with `python -m pip install playwright`, then run `python -m playwright install chromium` and `python tests/console_smoke.py`. This creates example orders and reactivates the sample model.
- The [GitHub workflow](../.github/workflows/verify.yml) checks API contracts and runs container smoke tests for both modes. The compact job exercises the browser at 1360 and 390 pixels, including snapshot preview, training and model rollback. The distributed check enters through Nginx, repeats each checkout command and verifies the ledger, notification and inventory across all five scenarios. It also scores a delivery with the active model.

## Environment

| Variable | Where | Purpose |
| --- | --- | --- |
| `DATABASE_URL` | API and workers | Same PostgreSQL database for all roles |
| `DB_POOL` | Each Python process | Connection limit per process, default 8 |
| `OPERATOR_TOKEN` | API | Enables access control. Set a distinct, high-entropy value for hosted demos |
| `VIEWER_TOKEN` | API | Optional key for GET routes when operator access is configured |
| `REDIS_URL` | API | Optional cache for immutable sale descriptions |
| `AMQP_URL` | Relay and broker consumers | Enables RabbitMQ. Leave unset for compact mode |
| `LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY` | API | Optional chat service. Leave all unset for the local evidence path |
| `PORT`, `WEB_WORKERS` | Docker web process | Defaults to port 8000 and one process |

The operator key authorizes all business actions, including model changes. The viewer can see orders, receipts and aggregate model data. Keys are entered in the console and kept in session storage. API clients use a Bearer header. Health, API schema and the static bundle are discoverable without a key. This is a shared demo workspace and has no per-user identity management. Never put secrets into the frontend, repository, screenshots or shell history.

## Proposed Render walkthrough

This is a deployment plan. Creating the GitHub repository does not create cloud resources. Review provider billing, database backups and idle behavior before starting. A worker and database may incur ongoing charges.

1. Create a PostgreSQL instance with pgvector support and enable `CREATE EXTENSION IF NOT EXISTS vector;` in the target database.
2. Connect the repository root to a Docker web service. Use the root Dockerfile and default command. Set the internal database URL, `OPERATOR_TOKEN`, `WEB_WORKERS=1` and a small `DB_POOL`. Choose `/health` as the check path. API startup refuses an empty operator key when the Render environment flag is set.
3. Use the same commit for a Docker background worker. Override the Docker command with `python -m orderflow.worker all`. Give it the same internal database URL. Omit the AMQP setting. Budget the sum of API and worker connection pools against the database limit.
4. The API serves the React bundle directly, so the first deployment needs one public web origin. Limit access to trusted testers. Add rate limits and a request size limit at the edge before sharing a public endpoint. Use synthetic data and leave the external model disabled until consent and cost controls are in place.
5. Verify `/health`, unauthenticated access rejection, a duplicate receipt, a lost reply, an expired hold, a refund, scoring and CSV reuse. Inspect the database and worker logs before declaring the deployment healthy.
6. For a code rollback, redeploy the same known-good revision to both services. For a model rollback use **Activate** in the registry. Database changes require a separate migration and backup plan.

[Docker service configuration](https://render.com/docs/docker) · [Background workers](https://render.com/docs/background-workers) · [PostgreSQL extensions](https://render.com/docs/postgresql-extensions)

## Troubleshooting

| Symptom | Check |
| --- | --- |
| Sale missing after switching databases | Create a new sale. The previous UUID may still be in browser storage. |
| Order stays queued | Check `docker compose logs worker` and confirm the API and worker share a database. |
| Payment outage stays parked | Use **Restore and replay** on that order. Retained stock is intentional. |
| Inventory briefly shows zero seconds | The next sweep or reservation reconciles expired units. |
| Spreadsheet rejected | Match the exact seven-column header. Ensure both label values occur on each side of the time split. |
| Guidance says local fallback | Check endpoint settings and provider availability. Local retrieval remains usable. |
| Hosted login fails | Use the access-key icon and re-enter the key. Check the viewer and operator keys differ. |

Request logs include a random request ID, route, status and elapsed time. The response includes `X-Request-ID`. For checkout debugging, the order's event timeline and worker attempts are more useful than a single HTTP log.
