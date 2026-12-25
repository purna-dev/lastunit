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
| GET /sales | None | Reopen one of the latest 20 sales |
| GET /sales/{sale} | None | Counts and up to 120 recent receipts |
| GET /sales/{sale}?buyer=asha | None | Find an exact buyer, including older receipts. Totals cover the entire sale. |

Stock ranges from 1 to 10,000 units. The hold window ranges from 10 to 3,600 seconds. A buyer ID is a case-sensitive demo identifier. Reuse always returns the original receipt, including its terminal status. A new attempt after a release requires a different buyer ID or a new sale.

## Why two buyers cannot win

Read `reserve()` from top to bottom. First, a single PostgreSQL snapshot can **reject** a new buyer if stock is zero and no hold is due for expiry. That read takes no sale row lock. A release that commits later can make a future request succeed. A buyer with an existing receipt always bypasses this shortcut.

All allocations still lock the sale, reclaim expired holds, check for a prior receipt and conditionally decrement the count. The extra read trades one query when inventory is available for fewer lock waiters during a sold-out burst.

```sql
UPDATE flash.sales SET available = available - 1
WHERE id = %s AND available > 0 RETURNING available;
```

A returned row containing zero is a success. An empty result rejects the request. Receipt insertion and decrement commit together. The unique pair of sale and buyer provides a database-level backstop.

**Conservation rule** — initial = available + held + processing + sold. The API combines held and processing in the held count. Expired and released rows retain history without consuming stock.

PostgreSQL serializes writes for a single hot sale. Redis only caches the immutable item name for five minutes. A visible console waits 1.4 seconds after each inventory response before polling again. The ledger can briefly show zero seconds while waiting for the sweeper.

## Reproduce the race

Run `docker compose exec api python ops/load.py --requests 10000 --clients 32 --stock 100` after starting compact mode. The script creates a fresh sale, uses a distinct buyer per request and fails on an inconsistent count or unexpected status. Its target is fixed to the local application. See the [recorded measurements](../README.md#test-results-and-limits).

**Interview drill.** Which operations still need the sale lock if the stock decrement already has a guard? Consider retry, expiry and checkout claiming a hold at the same instant.
