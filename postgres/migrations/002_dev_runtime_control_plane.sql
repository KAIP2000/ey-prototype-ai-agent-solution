\set ON_ERROR_STOP on

BEGIN;

CREATE TABLE IF NOT EXISTS runtime_configuration_versions (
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

CREATE TABLE IF NOT EXISTS runtime_active_configuration (
  singleton BOOLEAN PRIMARY KEY DEFAULT TRUE CHECK (singleton),
  version_id BIGINT UNIQUE NOT NULL REFERENCES runtime_configuration_versions(id),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS runtime_evaluation_runs (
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

CREATE TABLE IF NOT EXISTS runtime_promotions (
  id BIGSERIAL PRIMARY KEY,
  previous_version_id BIGINT NOT NULL REFERENCES runtime_configuration_versions(id),
  new_version_id BIGINT NOT NULL REFERENCES runtime_configuration_versions(id),
  evaluation_id BIGINT NOT NULL REFERENCES runtime_evaluation_runs(id),
  promoted_by TEXT NOT NULL,
  diff JSONB NOT NULL DEFAULT '{}'::jsonb,
  promoted_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE runtime_promotions
  ADD COLUMN IF NOT EXISTS diff JSONB NOT NULL DEFAULT '{}'::jsonb;

CREATE INDEX IF NOT EXISTS runtime_versions_status_idx
  ON runtime_configuration_versions(status, updated_at DESC);
CREATE INDEX IF NOT EXISTS runtime_evaluations_queue_idx
  ON runtime_evaluation_runs(status, created_at);
CREATE INDEX IF NOT EXISTS runtime_promotions_created_idx
  ON runtime_promotions(promoted_at DESC);

COMMIT;
