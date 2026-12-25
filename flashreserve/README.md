# FlashReserve

A limited sale holds one unit per buyer. Two API processes can take orders for the same SKU. The database arbitrates the last unit, even if the storefront is one refresh behind.

[Run the stack](../README.md#run-it-locally) · [Inventory console](http://127.0.0.1:8000/#FlashReserve) · [Implementation](api.py)

## Exercise the API

Use the local [interactive API](http://127.0.0.1:8000/docs) or send these requests under `/api/v1`. Replace `{sale}` and `{hold}` with the UUIDs in the responses.

| Method and route | JSON body | Result |
| --- | --- | --- |
| POST /sales | `{"name":"Studio headphones","stock":1,"ttl":60}` | 201 with the sale ID |
| POST /sales/{sale}/holds | `{"buyer":"asha"}` | Asha's receipt |
| Repeat the same request | Same body | Same receipt ID, no extra decrement |
| POST /sales/{sale}/holds | `{"buyer":"ravi"}` | 409 when Asha holds the last item |
| POST /sales/{sale}/holds/{hold}/release | `{}` | Returns the unit once |
| GET /sales/{sale} | None | Counts and up to 120 recent receipts |

Stock ranges from 1 to 10,000 units. The hold window ranges from 10 to 3,600 seconds. A buyer ID is a case-sensitive demo identifier. Reuse always returns the original receipt, including its terminal status. A new attempt after a release requires a different buyer ID or a new sale.

## Why two buyers cannot win

Read `reserve()` from top to bottom. Each transaction locks its sale row, reclaims expired holds, checks whether this buyer already has a receipt, then updates the count.

```sql
UPDATE flash.sales SET available = available - 1
WHERE id = %s AND available > 0 RETURNING available;
```

A returned row containing zero is a success. An empty result rejects the request. Receipt insertion and decrement commit together. The unique pair of sale and buyer provides a database-level backstop.

**Conservation rule** — initial = available + held + processing + sold. The API combines held and processing in the held count. Expired and released rows retain history without consuming stock.

PostgreSQL serializes writes for a single hot sale. This makes correctness simple to inspect, but traffic to one row queues behind the lock. Redis only caches the immutable item name for five minutes. The console polls a single-statement inventory snapshot every 1.4 seconds in a visible tab. The ledger can briefly show zero seconds while waiting for the sweeper.

## Reproduce the race

Run `docker compose exec api python ops/load.py --requests 10000 --clients 32 --stock 100` after starting compact mode. The script creates a fresh sale, uses a distinct buyer per request and fails on an inconsistent count or unexpected status. Its target is fixed to the local application. See the [recorded measurements](../README.md#test-results-and-limits).

**Interview drill.** Which operations still need the sale lock if the stock decrement already has a guard? Consider retry, expiry and checkout claiming a hold at the same instant.
