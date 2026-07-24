\set ON_ERROR_STOP on

BEGIN;

ALTER TABLE eval_datasets
  DROP CONSTRAINT IF EXISTS eval_datasets_kind_check;
ALTER TABLE eval_datasets
  ADD CONSTRAINT eval_datasets_kind_check
  CHECK (kind IN ('router','skill','mcp','agent','flagged'));

ALTER TABLE eval_results
  DROP CONSTRAINT IF EXISTS eval_results_layer_check;
ALTER TABLE eval_results
  ADD CONSTRAINT eval_results_layer_check
  CHECK (layer IN ('router','skill','mcp','agent'));

COMMIT;
