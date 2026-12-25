# LastUnit · Architecture

## 1. Product boundary

An operator runs a limited sale, chooses a checkout scenario for a hold and investigates a delivery forecast. The first two systems share a receipt ID. The third consumes historical outcomes, so merely placing an order cannot create a training label. The initial design treats everyone with an operator key as a trusted member of one workspace.

| Requirement | Mechanism | How to falsify it |
| --- | --- | --- |
| One active promise per unit | Sale row lock, guarded decrement and one transaction | Race more buyers than units and check conservation |
| Stable result for repeated clicks | Unique buyer per sale, unique order per hold | Submit eight identical requests concurrently |
| Recovery from a missing acknowledgement | Ledger uniqueness, resumable job and retry | Drop a simulated payment reply |
| Failure after payment | Compensating refund followed by release | Assert exactly one charge and refund |
| Reproducible scoring | Canonical data, stored parameters and a version pointer | Reorder an upload, change one row, roll back |

## 2. High-level design

```mermaid
flowchart TD
    UI["Browser · React / TypeScript"] --> N["Nginx"]
    N --> A["API replica A"]
    N --> B["API replica B"]
    A --> D[("PostgreSQL")]
    B --> D
    A --> C[("Redis · product name")]
    B --> C
    D --> R["Outbox relay"]
    R --> Q["RabbitMQ"]
    Q --> I["Inventory worker"]
    Q --> P["Payments simulator"]
    Q --> T["Notifications worker"]
    I --> D
    P --> D
    T --> D
    E["Expiry sweeper"] --> D
```

The diagram shows the distributed Compose configuration. Compact mode removes the proxy, second API process, cache and broker. One process handles all worker roles by polling the same task rows. The HTTP routes, state transitions and constraints stay the same.

Each replica serves the compiled browser app and versioned JSON API. The UI caches the selected sale locally, stores the active order and optional demo key in session storage, fetches a fresh snapshot after writes and polls visible tabs. A request sequence number discards superseded results. A short poll interval trades database reads for a simple recovery path after a disconnected tab.

## 3. Low-level design

| File | Ownership |
| --- | --- |
| [main.py](../platform_api/main.py) | API assembly, shared operator and viewer key checks, request IDs, static assets |
| [db.py](../platform_api/db.py) | Bounded connection pool, bootstrap lock, transaction scope |
| [schema.sql](../platform_api/schema.sql) | Checks, uniqueness, foreign keys, partial indexes and pgvector |
| [inventory handlers](../flashreserve/api.py) | Claims, releases, expiry, metadata caching and consistent reads |
| [checkout handlers](../orderflow/api.py) | Idempotent acceptance, trace queries and manual replay |
| [saga handlers](../orderflow/saga.py) | State transitions, effects, compensation and retry schedule |
| [transport](../orderflow/worker.py) | Polling, AMQP publication, acknowledgement and restart |
| [model pipeline](../predictops/model.py) | Parsing, snapshot identity, chronological evaluation and inference |
| [assistant](../predictops/assistant.py) | Retrieval, evidence formatting, optional external generation and fallback |

### Data model

```mermaid
erDiagram
    SALES ||--o{ HOLDS : allocates
    HOLDS ||--o| ORDERS : starts
    ORDERS ||--|{ JOBS : schedules
    ORDERS ||--|{ TIMELINE : records
    ORDERS ||--o{ LEDGER : charges
    ORDERS ||--o| NOTIFICATIONS : delivers
    MODELS ||--o{ PREDICTIONS : scores
    MODELS ||--o| ACTIVE : selects
```

Sales and holds live under `flash`. The `flow` schema owns order side effects. The `ops` schema owns model versions, scores and runbooks. There is one PostgreSQL trust boundary. This avoids distributed transactions across separate databases but creates a shared availability dependency.

### What happens when two buyers see the last unit?

```mermaid
sequenceDiagram
    participant A as Buyer A
    participant D as PostgreSQL
    participant B as Buyer B
    A->>D: Lock sale and reclaim expired units
    B->>D: Request lock on same sale
    A->>D: Decrement one and insert receipt
    A->>D: Commit
    D-->>A: One new receipt
    D-->>B: Lock acquired on current row
    B->>D: Guarded update matches zero rows
    D-->>B: Roll back and report sold out
```

The transaction can abort at any point before commit. The other buyer can win if the first writer rolls back. The selected winner depends on lock acquisition, with no fairness guarantee tied to client click time. Inventory changes acquire the sale before updating a hold. The sweeper skips locked rows and revisits them later.

### How does recovery work?

```mermaid
stateDiagram-v2
    [*] --> queued
    queued --> expired : missing active hold
    queued --> paying : claim
    paying --> paid : charge verified
    paying --> releasing : decline
    paid --> complete : fulfilment
    paid --> refunding : fulfilment fails
    refunding --> releasing : refund
    releasing --> cancelled : restore unit
    complete --> [*]
    cancelled --> [*]
    expired --> [*]
```

Job state is independent of order state. A parked payment leaves its order in `paying`. A crash after a broker publish and before the relay commits may deliver the same job ID twice. A worker locks the pending row, applies its effect, marks the task done and schedules the next task in one transaction. The consumer acknowledges after that transaction finishes. The second delivery observes no pending work.

### How does a reviewed model become active?

The training dataset is a complete snapshot. Preview sorts the records and compares them with the active dataset by order ID. It returns counts and the identities of the active model and proposed snapshot. It does not train or mutate the registry.

```mermaid
sequenceDiagram
    participant UI as Console
    participant API as PredictOps
    participant DB as PostgreSQL
    UI->>API: Preview spreadsheet
    API->>DB: Read active snapshot and matching version
    DB-->>API: Version, rows, possible reuse
    API-->>UI: Row counts, base version, fingerprint
    UI->>API: Submit file with review values
    API->>DB: Lock registry and read active version
    alt Active version or fingerprint changed
        API-->>UI: 409, review again
    else Matches review
        API->>DB: Reuse model or save fitted parameters
        API->>DB: Switch active version and commit
        API-->>UI: Version and reuse flag
    end
```

Manual rollback takes the same registry lock. Concurrent predictions read the parameters and version together and record the version they actually used. Training runs synchronously on at most 5,000 rows. A larger workload would need asynchronous training, evaluation gates and a short promotion transaction.

## 4. Capacity and limits

The target of 10,000 attempts over ten seconds is an average of 1,000 requests per second. The [observed local run](../README.md#test-results-and-limits) fell short. To investigate, compare single-sale traffic with requests spread over many sale IDs. Track p95 latency, database lock waits, API pool wait time, server CPU and the count invariant together. A faster run that drops requests or allocates extra units fails.

The next engineering steps are controlled admission per sale, shorter lock duration, migration tooling, identity-based access, an operator audit trail and a reconciliation process for external payments. The local demo includes request logs and per-order traces. It does not provide a durable cross-region failover design or a production monitoring service.
