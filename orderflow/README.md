# OrderFlow

OrderFlow coordinates inventory, simulated payments and a receipt inbox. The order row describes current state. A timeline records each business event, including declined charges and retries. No external purchase, email or SMS occurs.

[Run the stack](../README.md#run-it-locally) · [Order trace](http://127.0.0.1:8000/#OrderFlow) · [Saga](saga.py) · [Workers](worker.py)

## Try all five checkout paths

Reserve one fresh unit per scenario in FlashReserve. Select the scenario above the ledger, then click **Checkout** on a held receipt.

| Scenario | What to check in the timeline | Final stock effect |
| --- | --- | --- |
| `success` | One charge, sale completed, inbox updated | One sold |
| `decline` | No charge, hold released | Available again |
| `lost_reply` | Charge recorded, reply lost, retry finds existing charge | One sold, one charge |
| `fulfilment_error` | A charge, a failed fulfilment and a refund | Available again |
| `outage` | Three failed attempts, parked task, manual replay | Held until replay, then sold |

**Recovery.** In the outage exercise, open **Show parked orders**, select the order and choose **Restore and replay** after the third failure. The button increments a durable replay count and requeues the same job. The simulator reads that count to decide whether payments have recovered. Two simultaneous replays produce one success and one conflict. Replays on orders without parked work return 409.

## API contract

Send `POST /api/v1/orders` with `{"hold":"<receipt UUID>","scenario":"lost_reply"}`. The HTTP 202 response acknowledges acceptance. The inventory worker can still reject an expired or released hold. A repeat of the same body returns the existing order. A different scenario on that receipt returns 409.

`GET /api/v1/orders` lists the newest 50 orders. Add `?parked=true` to get the 50 oldest orders awaiting intervention, independently of recent traffic. The FlashReserve ledger also links each receipt to its order. `GET /api/v1/orders/{id}` returns the saga, ledger, inventory state, attempts, replay counts and demo inbox result in one repeatable-read snapshot. `POST /api/v1/orders/{id}/replay` revives parked work. The current attempt counter resets on replay while the timeline preserves the earlier failures.

## Failure boundaries

1. The order and the first task are written together. Every handler records the next task in the same transaction as its state change.
2. Compact workers poll PostgreSQL. Distributed workers receive job IDs from a durable RabbitMQ queue. The relay uses publisher confirmations and a 20-second lease. If delivery is lost, an unfinished job becomes publishable again.
3. The relay selects batches with `SKIP LOCKED`. A consumer waits on the specific delivered row with `FOR UPDATE` so an early delivery cannot be discarded while the relay holds the lock. A duplicate delivery of a completed job is harmless. The simulated provider has a unique ledger entry for each order and operation kind.
4. Ordinary handler errors roll back to a savepoint before a retry is scheduled. Repeated failures move to a durable dead state in PostgreSQL. A service crash before commit leaves the original task pending.
5. A hold in processing no longer expires. This prevents releasing stock while payment is uncertain. Operators must resolve parked work or the unit remains unavailable.

This is an **at-least-once** design. For a real provider, use the order ID as an external idempotency key, then reconcile the provider's transaction status after a timeout. A local SQL transaction cannot roll back a remote API call.

## Restart drill

In distributed mode, stop the payment worker, create an order, observe the paying state and restart it.

```sh
docker compose -f compose.yaml -f compose.distributed.yaml stop payments
docker compose -f compose.yaml -f compose.distributed.yaml start payments
```

Check the number of charges after recovery. The [automated smoke test](../ops/smoke.py) runs all five paths, resubmits each checkout, checks receipts and balances the sale. Run `python ops/smoke.py` with a fresh distributed stack.
