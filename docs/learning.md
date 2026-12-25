# LastUnit in 20 days

Start with the compact stack. Each session follows one request from the browser to its durable result. Before each drill, predict the outcome. Afterward, explain what changed, why it was necessary, and when you would choose a different design.

## Day 1 · Run locally on Windows

Use Git, Docker Desktop running Linux containers, and PowerShell. The compact setup runs React, FastAPI, PostgreSQL and a polling worker. Python and Node live inside the build containers.

```powershell
git --version
docker version
docker compose version
```

For the first checkout, open PowerShell in a parent directory where you keep projects.

```powershell
git clone https://github.com/purna-dev/lastunit.git
cd lastunit
```

If you already cloned the project, open its folder instead. Check that you are on `main` and review any local changes before pulling. A fast-forward pull stops if histories diverge.

```powershell
git status -sb
git pull --ff-only origin main
```

Start the stack from the folder that contains `compose.yaml`.

```powershell
docker compose up --build -d --wait
docker compose ps
Invoke-RestMethod http://127.0.0.1:8000/health
```

Expect `ready`. With default settings, both `auth` and `generation` are false. Open the [console](http://127.0.0.1:8000) and [API explorer](http://127.0.0.1:8000/docs). If startup fails, inspect `docker compose logs --tail=60 db api worker`. If Docker cannot connect to its server, start Docker Desktop and wait for the engine before retrying.

### The first race

1. Open the browser's Network panel. Set **Starting stock** to 1, keep the 180-second hold and select **Start sale**.
2. Predict the number of successful requests before clicking **Race 20 buyers** once. Inspect the POST requests ending in `/holds`. A fresh sale should produce one 200 and nineteen 409 responses.
3. Copy the winning buyer ID into **Buyer ID** and choose **Reserve one**. Check that the receipt ID is unchanged and available stock is still zero.
4. Release that unit, use a fresh buyer ID and reserve again. Check the stock equation after each action.
5. Compare the browser with the last three database records. The newest sale appears first.

```powershell
docker compose exec db psql -U demo -d lastunit -c "SELECT id, initial, available FROM flash.sales ORDER BY created DESC LIMIT 3"
docker compose exec db psql -U demo -d lastunit -c "SELECT buyer, status, expires FROM flash.holds ORDER BY created DESC LIMIT 3"
```

**Why did only one buyer win?** A browser count can be old by the time a request arrives. Both servers write to the same PostgreSQL instance. Each allocation holds the sale row lock through the decrement and receipt insert. The database checks availability during the write. The second buyer encounters the committed result. A read-only shortcut can reject new buyers after a sellout. Only the locked path can grant units.

Stop with `docker compose down`. The named database volume survives. Reopen the sale from **Recent sales** next time.

## The remaining sessions

A three-hour session can fit 30 minutes for the concept, 75 for an experiment, 45 for reading or modifying the code, and 30 to explain the result from memory.

| Day | Question | Experiment and proof |
| ---: | --- | --- |
| 2 | What happens after a click? | Follow [the React client](../web/src/api.ts) to [the route](../flashreserve/api.py). Match the response request ID with an API log. |
| 3 | Why keep a unique constraint? | Race the same buyer in [the contention tests](../tests/test_system.py). Find the constraint in [schema.sql](../platform_api/schema.sql). |
| 4 | When does a hold expire? | Set a 10-second window. Watch the sweeper return the unit once. Contrast that with a hold already in checkout. |
| 5 | Why separate reads from writes? | Trace the immutable name cache and the guarded decrement. Identify the authoritative value if Redis disappears. |
| 6 | Does another server double capacity? | Use [distributed mode](../README.md#distributed-mode). Race buyers through port 8080 and inspect both replica logs. |
| 7 | What limits throughput? | Run the [load test](../README.md#test-results-and-limits) at 8 and 32 clients. Record throughput, p95 and the stock balance. Draw the HLD and LLD before checking [the design](architecture.md). |
| 8 | What does HTTP 202 promise? | Submit the same checkout twice. Match one order ID and one claim job in [OrderFlow](../orderflow/api.py). |
| 9 | Why use an outbox? | Pause the payments worker in distributed mode. Verify a pending job survives. Restart it and inspect the timeline. |
| 10 | What if a payment reply disappears? | Run **Lost payment reply**. Verify two payment attempts and one charge. |
| 11 | How do we undo a payment? | Compare **Card declined** with **Failure after payment**. Sketch both paths from [the saga](../orderflow/saga.py). |
| 12 | When should retries stop? | Run **Payment outage**, inspect parked work, replay and count charges. |
| 13 | When can the consumer acknowledge? | Trace [the worker](../orderflow/worker.py) from broker delivery to SQL commit. Explain what a crash before acknowledgement would do. |
| 14 | How do we prove recovery? | Run `python ops/smoke.py` against a clean distributed stack with Python installed. Explain the expected three sales and two restored units. |
| 15 | Which fields are known at checkout? | Download the [PredictOps](../predictops/) sample. Identify the label and explain why it cannot be a feature. |
| 16 | When should we retrain? | Reorder CSV rows, change one distance, then rename an ID. Compare preview counts and version reuse. |
| 17 | Why split by time? | Follow [fit](../predictops/model.py). Explain how fitting the scaler on future rows would affect evaluation. Compare precision, recall and F1. |
| 18 | Where does the answer come from? | Change the delivery promise and ask about risk. Inspect the score, contributions and [retrieved sources](../predictops/assistant.py) with generation disabled. |
| 19 | How do we roll back? | Train one new version, score it and reactivate the original. Check the model version on the next prediction. Rehearse deployment checks locally. |
| 20 | How would we operate this service? | Review [the deployment guide](operations.md#proposed-render-walkthrough), costs and access settings. Once approved, deploy compact mode, run the checks and rehearse rollback. |

**Interview finish.** Walk through a single unit from reservation to a lost payment reply, then explain why a completed checkout alone cannot supply a delivery label. Distinguish what the tests actually measured from capacity or accuracy you would still need to validate.
