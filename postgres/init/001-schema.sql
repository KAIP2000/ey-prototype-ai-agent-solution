-- Core customer and business data
CREATE TABLE customers (
  id SERIAL PRIMARY KEY,
  name TEXT UNIQUE NOT NULL,
  account_tier TEXT NOT NULL,
  owner TEXT NOT NULL
);

CREATE TABLE customer_contacts (
  id SERIAL PRIMARY KEY,
  customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
  name TEXT NOT NULL,
  email TEXT NOT NULL,
  role TEXT NOT NULL,
  is_primary BOOLEAN NOT NULL DEFAULT false
);

CREATE TABLE subscriptions (
  id SERIAL PRIMARY KEY,
  customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
  arr_usd NUMERIC(12,2) NOT NULL,
  renewal_date DATE NOT NULL,
  churn_risk TEXT NOT NULL CHECK (churn_risk IN ('low', 'medium', 'high'))
);

-- Product and SLA context
CREATE TABLE products (
  id SERIAL PRIMARY KEY,
  name TEXT UNIQUE NOT NULL,
  category TEXT NOT NULL,
  current_version TEXT NOT NULL
);

CREATE TABLE customer_products (
  id SERIAL PRIMARY KEY,
  customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
  product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
  environment TEXT NOT NULL CHECK (environment IN ('production', 'staging', 'development')),
  sla_tier TEXT NOT NULL CHECK (sla_tier IN ('standard', 'gold', 'platinum_24x7')),
  CONSTRAINT customer_product_env_unique UNIQUE(customer_id, product_id, environment)
);

-- Issues and ticketing
CREATE TABLE issues (
  id SERIAL PRIMARY KEY,
  customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
  title TEXT NOT NULL,
  category TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('open', 'in_progress', 'resolved', 'closed')),
  priority TEXT NOT NULL CHECK (priority IN ('low', 'medium', 'high', 'critical')),
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE issue_updates (
  id SERIAL PRIMARY KEY,
  issue_id INTEGER NOT NULL REFERENCES issues(id) ON DELETE CASCADE,
  update_text TEXT NOT NULL,
  updated_by TEXT NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE next_actions (
  id SERIAL PRIMARY KEY,
  issue_id INTEGER NOT NULL REFERENCES issues(id) ON DELETE CASCADE,
  recommendation TEXT NOT NULL,
  created_by TEXT NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- RBAC, governance, and durable human approvals
CREATE TABLE user_roles (
  id SERIAL PRIMARY KEY,
  username TEXT NOT NULL,
  role TEXT NOT NULL CHECK (role IN ('sales_user', 'support_user', 'operations_user', 'admin')),
  CONSTRAINT username_role_unique UNIQUE(username, role)
);

CREATE TABLE audit_logs (
  id BIGSERIAL PRIMARY KEY,
  actor TEXT NOT NULL,
  action TEXT NOT NULL,
  resource TEXT NOT NULL,
  request_id TEXT,
  metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE approval_requests (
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

CREATE TABLE skill_executions (
  id BIGSERIAL PRIMARY KEY,
  skill_name TEXT NOT NULL,
  actor TEXT NOT NULL,
  input JSONB,
  output JSONB,
  trace_id TEXT,
  duration_ms INTEGER CHECK (duration_ms IS NULL OR duration_ms >= 0),
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Versioned agent runtime control plane
CREATE TABLE runtime_configuration_versions (
  id BIGSERIAL PRIMARY KEY,
  version INTEGER UNIQUE NOT NULL,
  status TEXT NOT NULL
    CHECK (status IN ('active', 'draft', 'submitted', 'eligible', 'failed', 'superseded')),
  revision INTEGER NOT NULL DEFAULT 1 CHECK (revision > 0),
  parent_version_id BIGINT REFERENCES runtime_configuration_versions(id),
  evaluated_baseline_id BIGINT REFERENCES runtime_configuration_versions(id),
  configuration JSONB NOT NULL,
  created_by TEXT NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE runtime_active_configuration (
  singleton BOOLEAN PRIMARY KEY DEFAULT TRUE CHECK (singleton),
  version_id BIGINT UNIQUE NOT NULL REFERENCES runtime_configuration_versions(id),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE runtime_evaluation_runs (
  id BIGSERIAL PRIMARY KEY,
  candidate_version_id BIGINT NOT NULL REFERENCES runtime_configuration_versions(id),
  baseline_version_id BIGINT NOT NULL REFERENCES runtime_configuration_versions(id),
  status TEXT NOT NULL CHECK (status IN ('queued', 'running', 'passed', 'failed', 'error')),
  results JSONB,
  created_by TEXT NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  started_at TIMESTAMPTZ,
  completed_at TIMESTAMPTZ
);

CREATE TABLE runtime_promotions (
  id BIGSERIAL PRIMARY KEY,
  previous_version_id BIGINT NOT NULL REFERENCES runtime_configuration_versions(id),
  new_version_id BIGINT NOT NULL REFERENCES runtime_configuration_versions(id),
  evaluation_id BIGINT NOT NULL REFERENCES runtime_evaluation_runs(id),
  promoted_by TEXT NOT NULL,
  diff JSONB NOT NULL DEFAULT '{}'::jsonb,
  promoted_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Performance indexes
CREATE INDEX issues_customer_status_idx ON issues(customer_id, status);
CREATE INDEX issue_updates_issue_created_idx ON issue_updates(issue_id, created_at);
CREATE INDEX audit_logs_created_idx ON audit_logs(created_at DESC);
CREATE INDEX audit_logs_action_created_idx ON audit_logs(action, created_at DESC);
CREATE INDEX customer_products_cust_idx ON customer_products(customer_id);
CREATE INDEX customer_contacts_cust_idx ON customer_contacts(customer_id);
CREATE INDEX approval_requests_status_created_idx ON approval_requests(status, created_at DESC);
CREATE INDEX approval_requests_customer_idx ON approval_requests(customer_id, created_at DESC);
CREATE INDEX skill_executions_skill_created_idx ON skill_executions(skill_name, created_at DESC);
CREATE INDEX skill_executions_actor_created_idx ON skill_executions(actor, created_at DESC);
CREATE INDEX skill_executions_trace_idx ON skill_executions(trace_id);
CREATE INDEX runtime_versions_status_idx
  ON runtime_configuration_versions(status, updated_at DESC);
CREATE INDEX runtime_evaluations_queue_idx
  ON runtime_evaluation_runs(status, created_at);
CREATE INDEX runtime_promotions_created_idx
  ON runtime_promotions(promoted_at DESC);

-- Evaluation Center schema is also applied idempotently by migrations/003_evaluation_center.sql
-- during Compose startup. Fresh databases receive it through the migration service.
