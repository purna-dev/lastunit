CREATE EXTENSION IF NOT EXISTS vector;
CREATE SCHEMA IF NOT EXISTS flash;
CREATE SCHEMA IF NOT EXISTS flow;
CREATE SCHEMA IF NOT EXISTS ops;

CREATE TABLE IF NOT EXISTS flash.sales (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  name text NOT NULL, initial integer NOT NULL CHECK (initial BETWEEN 1 AND 10000),
  available integer NOT NULL CHECK (available BETWEEN 0 AND initial),
  ttl integer NOT NULL CHECK (ttl BETWEEN 10 AND 3600),
  created timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS flash.holds (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  sale uuid NOT NULL REFERENCES flash.sales(id),
  buyer text NOT NULL,
  status text NOT NULL CHECK(status IN ('held','expired','released','processing','sold')),
  expires timestamptz NOT NULL,
  created timestamptz NOT NULL DEFAULT now(),
  UNIQUE(sale,buyer)
);
CREATE INDEX IF NOT EXISTS due_holds ON flash.holds(expires) WHERE status='held';
CREATE INDEX IF NOT EXISTS sale_expiry ON flash.holds(sale,expires) WHERE status='held';
CREATE INDEX IF NOT EXISTS recent_sales ON flash.sales(created DESC,id DESC);
CREATE INDEX IF NOT EXISTS sale_ledger ON flash.holds(sale,created DESC,id DESC);
CREATE TABLE IF NOT EXISTS flow.orders (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  hold uuid NOT NULL UNIQUE REFERENCES flash.holds(id),
  scenario text NOT NULL CHECK (scenario IN ('success','decline','lost_reply','fulfilment_error','outage')),
  status text NOT NULL DEFAULT 'queued' CHECK(status IN
    ('queued','paying','paid','refunding','releasing','cancelled','complete','expired')),
  created timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS flow.jobs (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  order_id uuid NOT NULL REFERENCES flow.orders(id),
  task text NOT NULL, role text NOT NULL,
  state text NOT NULL DEFAULT 'pending' CHECK(state IN ('pending','done','dead')),
  next_run timestamptz NOT NULL DEFAULT now(), attempts smallint NOT NULL DEFAULT 0,
  published_until timestamptz, UNIQUE(order_id,task)
);
CREATE INDEX IF NOT EXISTS job_schedule ON flow.jobs(next_run) WHERE state='pending';
-- Existing Compose volumes can upgrade in place without losing their jobs.
ALTER TABLE flow.jobs ADD COLUMN IF NOT EXISTS replays integer NOT NULL DEFAULT 0;
CREATE INDEX IF NOT EXISTS parked_jobs ON flow.jobs(order_id) WHERE state='dead';
CREATE INDEX IF NOT EXISTS recent_orders ON flow.orders(created DESC,id DESC);
CREATE TABLE IF NOT EXISTS flow.timeline (
  seq bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  order_id uuid NOT NULL REFERENCES flow.orders(id),
  event text NOT NULL, role text NOT NULL, created timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX IF NOT EXISTS order_history ON flow.timeline(order_id,seq);
CREATE TABLE IF NOT EXISTS flow.ledger (
  order_id uuid NOT NULL REFERENCES flow.orders(id),
  kind text NOT NULL CHECK (kind IN ('charge','refund')),
  created timestamptz NOT NULL DEFAULT clock_timestamp(),
  PRIMARY KEY (order_id,kind)
);
CREATE TABLE IF NOT EXISTS flow.notifications (
  order_id uuid PRIMARY KEY REFERENCES flow.orders(id), message text NOT NULL
);
CREATE TABLE IF NOT EXISTS ops.models (
  version integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  fingerprint text NOT NULL UNIQUE, pipeline text NOT NULL, source text NOT NULL,
  metrics jsonb NOT NULL, params jsonb NOT NULL, dataset jsonb NOT NULL,
  created timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS ops.active (
  singleton boolean PRIMARY KEY CHECK(singleton), version integer NOT NULL REFERENCES ops.models
);
CREATE TABLE IF NOT EXISTS ops.runbooks (
  title text PRIMARY KEY, advice text NOT NULL, embedding vector(256) NOT NULL
);
CREATE TABLE IF NOT EXISTS ops.predictions (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  version integer NOT NULL REFERENCES ops.models, risk double precision NOT NULL,
  created timestamptz NOT NULL DEFAULT now()
);
