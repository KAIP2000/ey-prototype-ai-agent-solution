\set ON_ERROR_STOP on

BEGIN;

-- This migration is intentionally idempotent. Unlike files in postgres/init,
-- it is applied on every Compose startup so pre-existing demo volumes upgrade.
CREATE TABLE IF NOT EXISTS customer_contacts (
  id SERIAL PRIMARY KEY,
  customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
  name TEXT NOT NULL,
  email TEXT NOT NULL,
  role TEXT NOT NULL,
  is_primary BOOLEAN NOT NULL DEFAULT false
);

CREATE TABLE IF NOT EXISTS subscriptions (
  id SERIAL PRIMARY KEY,
  customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
  arr_usd NUMERIC(12,2) NOT NULL,
  renewal_date DATE NOT NULL,
  churn_risk TEXT NOT NULL CHECK (churn_risk IN ('low', 'medium', 'high'))
);

CREATE TABLE IF NOT EXISTS products (
  id SERIAL PRIMARY KEY,
  name TEXT UNIQUE NOT NULL,
  category TEXT NOT NULL,
  current_version TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS customer_products (
  id SERIAL PRIMARY KEY,
  customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
  product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
  environment TEXT NOT NULL CHECK (environment IN ('production', 'staging', 'development')),
  sla_tier TEXT NOT NULL CHECK (sla_tier IN ('standard', 'gold', 'platinum_24x7')),
  CONSTRAINT customer_product_env_unique UNIQUE(customer_id, product_id, environment)
);

CREATE TABLE IF NOT EXISTS approval_requests (
  id BIGSERIAL PRIMARY KEY,
  kind TEXT NOT NULL CHECK (kind IN ('customer_outreach', 'escalation')),
  customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
  created_by TEXT NOT NULL,
  payload JSONB NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending'
    CHECK (status IN ('pending', 'approved', 'rejected', 'changes_requested')),
  reviewed_by TEXT,
  review_note TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS skill_executions (
  id BIGSERIAL PRIMARY KEY,
  skill_name TEXT NOT NULL,
  actor TEXT NOT NULL,
  input JSONB,
  output JSONB,
  trace_id TEXT,
  duration_ms INTEGER CHECK (duration_ms IS NULL OR duration_ms >= 0),
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Bring foreign-key deletion behavior from the original schema up to date.
DO $migration$
BEGIN
  IF EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conname = 'issues_customer_id_fkey' AND confdeltype <> 'c'
  ) THEN
    ALTER TABLE issues DROP CONSTRAINT issues_customer_id_fkey;
    ALTER TABLE issues ADD CONSTRAINT issues_customer_id_fkey
      FOREIGN KEY (customer_id) REFERENCES customers(id) ON DELETE CASCADE;
  END IF;

  IF EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conname = 'issue_updates_issue_id_fkey' AND confdeltype <> 'c'
  ) THEN
    ALTER TABLE issue_updates DROP CONSTRAINT issue_updates_issue_id_fkey;
    ALTER TABLE issue_updates ADD CONSTRAINT issue_updates_issue_id_fkey
      FOREIGN KEY (issue_id) REFERENCES issues(id) ON DELETE CASCADE;
  END IF;

  IF EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conname = 'next_actions_issue_id_fkey' AND confdeltype <> 'c'
  ) THEN
    ALTER TABLE next_actions DROP CONSTRAINT next_actions_issue_id_fkey;
    ALTER TABLE next_actions ADD CONSTRAINT next_actions_issue_id_fkey
      FOREIGN KEY (issue_id) REFERENCES issues(id) ON DELETE CASCADE;
  END IF;

  IF EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conname = 'user_roles_role_check'
      AND pg_get_constraintdef(oid) NOT LIKE '%operations_user%'
  ) THEN
    ALTER TABLE user_roles DROP CONSTRAINT user_roles_role_check;
    ALTER TABLE user_roles ADD CONSTRAINT user_roles_role_check
      CHECK (role IN ('sales_user', 'support_user', 'operations_user', 'admin'));
  END IF;
END
$migration$;

CREATE INDEX IF NOT EXISTS issues_customer_status_idx ON issues(customer_id, status);
CREATE INDEX IF NOT EXISTS issue_updates_issue_created_idx ON issue_updates(issue_id, created_at);
CREATE INDEX IF NOT EXISTS audit_logs_created_idx ON audit_logs(created_at DESC);
CREATE INDEX IF NOT EXISTS customer_products_cust_idx ON customer_products(customer_id);
CREATE INDEX IF NOT EXISTS customer_contacts_cust_idx ON customer_contacts(customer_id);
CREATE INDEX IF NOT EXISTS approval_requests_status_created_idx
  ON approval_requests(status, created_at DESC);
CREATE INDEX IF NOT EXISTS approval_requests_customer_idx
  ON approval_requests(customer_id, created_at DESC);
CREATE INDEX IF NOT EXISTS skill_executions_skill_created_idx
  ON skill_executions(skill_name, created_at DESC);
CREATE INDEX IF NOT EXISTS skill_executions_actor_created_idx
  ON skill_executions(actor, created_at DESC);
CREATE INDEX IF NOT EXISTS skill_executions_trace_idx ON skill_executions(trace_id);

-- Additive demo fixtures: never replace data already present in an existing volume.
INSERT INTO customer_contacts (id, customer_id, name, email, role, is_primary) VALUES
  (1, 1, 'Jane Smith', 'jane.smith@clientx.example', 'CTO', true),
  (2, 1, 'Priya Patel', 'priya.patel@clientx.example', 'Procurement', false),
  (3, 2, 'Luis Romero', 'luis.romero@clienty.example', 'Lead Admin', true),
  (4, 3, 'Nora Chen', 'nora.chen@clientz.example', 'VP Engineering', false)
ON CONFLICT DO NOTHING;

INSERT INTO subscriptions (id, customer_id, arr_usd, renewal_date, churn_risk) VALUES
  (1, 1, 450000.00, '2026-08-07', 'medium'),
  (2, 2, 180000.00, '2027-01-15', 'low'),
  (3, 3, 300000.00, '2026-09-30', 'high')
ON CONFLICT DO NOTHING;

INSERT INTO products (id, name, category, current_version) VALUES
  (1, 'Billing API', 'Billing API', '3.4'),
  (2, 'Cloud Infrastructure', 'Cloud Infrastructure', '2026.7'),
  (3, 'Payments Gateway', 'Payments', '5.2')
ON CONFLICT DO NOTHING;

INSERT INTO customer_products (id, customer_id, product_id, environment, sla_tier) VALUES
  (1, 1, 1, 'production', 'platinum_24x7'),
  (2, 1, 2, 'production', 'gold'),
  (3, 2, 3, 'production', 'standard'),
  (4, 3, 2, 'production', 'platinum_24x7')
ON CONFLICT DO NOTHING;

INSERT INTO next_actions (id, issue_id, recommendation, created_by, created_at)
SELECT 1, 2, 'Assign a senior reliability engineer and publish the RCA timeline.',
       'operations.demo', '2026-07-13T12:00:00Z'
WHERE NOT EXISTS (SELECT 1 FROM next_actions WHERE id = 1);

INSERT INTO user_roles (username, role) VALUES ('operations.demo', 'operations_user')
ON CONFLICT DO NOTHING;

SELECT setval('customer_contacts_id_seq', GREATEST(1, (SELECT COALESCE(MAX(id), 1) FROM customer_contacts)), true);
SELECT setval('subscriptions_id_seq', GREATEST(1, (SELECT COALESCE(MAX(id), 1) FROM subscriptions)), true);
SELECT setval('products_id_seq', GREATEST(1, (SELECT COALESCE(MAX(id), 1) FROM products)), true);
SELECT setval('customer_products_id_seq', GREATEST(1, (SELECT COALESCE(MAX(id), 1) FROM customer_products)), true);
SELECT setval('next_actions_id_seq', GREATEST(1, (SELECT COALESCE(MAX(id), 1) FROM next_actions)), true);

COMMIT;
