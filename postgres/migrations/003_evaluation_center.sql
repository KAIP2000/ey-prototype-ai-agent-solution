\set ON_ERROR_STOP on

BEGIN;

CREATE TABLE IF NOT EXISTS eval_datasets (
  id BIGSERIAL PRIMARY KEY,
  name TEXT UNIQUE NOT NULL,
  kind TEXT NOT NULL CHECK (kind IN ('router','skill','mcp','flagged')),
  description TEXT NOT NULL DEFAULT '',
  version INTEGER NOT NULL DEFAULT 1 CHECK (version > 0),
  archived BOOLEAN NOT NULL DEFAULT FALSE,
  langsmith_dataset_id TEXT,
  langsmith_status TEXT NOT NULL DEFAULT 'pending'
    CHECK (langsmith_status IN ('pending','synced','error')),
  last_synced_at TIMESTAMPTZ,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS dataset_entries (
  id BIGSERIAL PRIMARY KEY,
  dataset_id BIGINT NOT NULL REFERENCES eval_datasets(id) ON DELETE CASCADE,
  stable_id TEXT NOT NULL,
  inputs JSONB NOT NULL,
  expected JSONB NOT NULL DEFAULT '{}'::jsonb,
  metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
  created_by TEXT NOT NULL DEFAULT 'system',
  archived BOOLEAN NOT NULL DEFAULT FALSE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  UNIQUE(dataset_id, stable_id)
);

CREATE TABLE IF NOT EXISTS dataset_versions (
  id BIGSERIAL PRIMARY KEY,
  dataset_id BIGINT NOT NULL REFERENCES eval_datasets(id) ON DELETE CASCADE,
  version INTEGER NOT NULL,
  action TEXT NOT NULL,
  actor TEXT NOT NULL,
  snapshot JSONB NOT NULL DEFAULT '{}'::jsonb,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS eval_runs (
  id BIGSERIAL PRIMARY KEY,
  run_type TEXT NOT NULL CHECK (run_type IN ('startup','manual','candidate','replay')),
  status TEXT NOT NULL CHECK (status IN ('queued','running','passed','failed','error')),
  layers JSONB NOT NULL,
  runtime_version_id BIGINT REFERENCES runtime_configuration_versions(id),
  summary JSONB,
  langsmith_experiment_id TEXT,
  created_by TEXT NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  started_at TIMESTAMPTZ,
  completed_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS eval_results (
  id BIGSERIAL PRIMARY KEY,
  run_id BIGINT NOT NULL REFERENCES eval_runs(id) ON DELETE CASCADE,
  dataset_entry_id BIGINT NOT NULL REFERENCES dataset_entries(id),
  layer TEXT NOT NULL CHECK (layer IN ('router','skill','mcp')),
  status TEXT NOT NULL CHECK (status IN ('passed','failed','error')),
  score DOUBLE PRECISION NOT NULL CHECK (score >= 0 AND score <= 1),
  duration_ms DOUBLE PRECISION NOT NULL DEFAULT 0,
  expected JSONB NOT NULL,
  actual JSONB NOT NULL,
  metrics JSONB NOT NULL DEFAULT '{}'::jsonb,
  error TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS eval_baselines (
  id BIGSERIAL PRIMARY KEY,
  version TEXT UNIQUE NOT NULL,
  run_id BIGINT UNIQUE NOT NULL REFERENCES eval_runs(id),
  metrics JSONB NOT NULL,
  active BOOLEAN NOT NULL DEFAULT FALSE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE UNIQUE INDEX IF NOT EXISTS eval_baselines_one_active_idx
  ON eval_baselines(active) WHERE active=TRUE;

CREATE TABLE IF NOT EXISTS trace_records (
  id BIGSERIAL PRIMARY KEY,
  trace_id TEXT UNIQUE NOT NULL,
  langsmith_run_id TEXT,
  actor TEXT NOT NULL,
  session_id TEXT NOT NULL,
  prompt TEXT NOT NULL,
  response JSONB NOT NULL,
  router_decision JSONB NOT NULL DEFAULT '{}'::jsonb,
  skill_name TEXT,
  trajectory JSONB NOT NULL DEFAULT '[]'::jsonb,
  citations JSONB NOT NULL DEFAULT '[]'::jsonb,
  token_usage JSONB NOT NULL DEFAULT '{}'::jsonb,
  duration_ms DOUBLE PRECISION,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  expires_at TIMESTAMPTZ NOT NULL DEFAULT NOW() + INTERVAL '30 days'
);

CREATE TABLE IF NOT EXISTS trace_exports (
  id BIGSERIAL PRIMARY KEY,
  trace_id TEXT NOT NULL REFERENCES trace_records(trace_id) ON DELETE CASCADE,
  format TEXT NOT NULL CHECK (format IN ('json','csv')),
  exported_by TEXT NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS response_feedback (
  id BIGSERIAL PRIMARY KEY,
  trace_id TEXT NOT NULL REFERENCES trace_records(trace_id) ON DELETE CASCADE,
  actor TEXT NOT NULL,
  rating TEXT NOT NULL CHECK (rating IN ('up','down','flag')),
  reason TEXT NOT NULL DEFAULT '',
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS flagged_responses (
  id BIGSERIAL PRIMARY KEY,
  trace_id TEXT UNIQUE NOT NULL REFERENCES trace_records(trace_id) ON DELETE CASCADE,
  prompt TEXT NOT NULL,
  response JSONB NOT NULL,
  user_name TEXT NOT NULL,
  reason TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','added','dismissed')),
  resolved_by TEXT,
  resolved_at TIMESTAMPTZ,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS eval_jobs (
  id BIGSERIAL PRIMARY KEY,
  kind TEXT NOT NULL,
  payload JSONB NOT NULL DEFAULT '{}'::jsonb,
  status TEXT NOT NULL DEFAULT 'queued'
    CHECK (status IN ('queued','running','completed','failed')),
  error TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  completed_at TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS eval_runs_status_created_idx ON eval_runs(status,created_at);
CREATE INDEX IF NOT EXISTS eval_results_run_layer_idx ON eval_results(run_id,layer);
CREATE INDEX IF NOT EXISTS dataset_entries_dataset_idx ON dataset_entries(dataset_id,id);
CREATE INDEX IF NOT EXISTS trace_records_created_idx ON trace_records(created_at DESC);
CREATE INDEX IF NOT EXISTS trace_records_actor_idx ON trace_records(actor,created_at DESC);
CREATE INDEX IF NOT EXISTS trace_records_expires_idx ON trace_records(expires_at);
CREATE INDEX IF NOT EXISTS flagged_responses_status_idx
  ON flagged_responses(status,created_at DESC);

COMMIT;
