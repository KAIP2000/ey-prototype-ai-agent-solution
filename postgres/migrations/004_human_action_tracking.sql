\set ON_ERROR_STOP on

BEGIN;

-- Human approval decisions are queried independently from generic tool audit events.
CREATE INDEX IF NOT EXISTS audit_logs_action_created_idx
  ON audit_logs(action, created_at DESC);

COMMIT;
