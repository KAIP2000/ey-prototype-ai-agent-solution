"""Durable local source of truth for evaluation datasets, runs, traces, and feedback."""

import json
import os
from datetime import datetime, timezone
from typing import Any

from app.evaluations.seeds import seeded_datasets
from app.evaluations.schemas import DatasetCreate, DatasetEntryCreate, QualityOverview
from app.skills.base import sanitize

UTC = timezone.utc


def _json_value(value: Any, default: Any) -> Any:
    if value is None:
        return default
    if isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return default
    return value


class EvaluationCenterError(ValueError):
    pass


class EvaluationCenterRepository:
    def __init__(self, database_url: str | None = None):
        self.database_url = (
            database_url.replace("postgresql+asyncpg://", "postgresql://", 1)
            if database_url else None
        )
        self._pool: Any = None

    async def pool(self):
        if not self.database_url:
            raise EvaluationCenterError("Evaluation persistence requires PostgreSQL")
        if self._pool is None:
            import asyncpg
            self._pool = await asyncpg.create_pool(
                self.database_url, min_size=1, max_size=5,
            )
        return self._pool

    async def close(self) -> None:
        if self._pool is not None:
            await self._pool.close()

    async def seed(self) -> dict[str, int]:
        pool = await self.pool()
        counts: dict[str, int] = {}
        async with pool.acquire() as connection:
            async with connection.transaction():
                await connection.execute(
                    "SELECT pg_advisory_xact_lock(hashtext('acme-evaluation-seed'))",
                )
                for dataset in seeded_datasets():
                    row = await connection.fetchrow(
                        "INSERT INTO eval_datasets(name, kind, description) "
                        "VALUES($1,$2,$3) ON CONFLICT(name) DO UPDATE SET "
                        "description=EXCLUDED.description RETURNING id",
                        dataset["name"], dataset["kind"], dataset["description"],
                    )
                    for position, entry in enumerate(dataset["entries"]):
                        await connection.execute(
                            "INSERT INTO dataset_entries"
                            "(dataset_id, stable_id, inputs, expected, metadata) "
                            "VALUES($1,$2,$3::jsonb,$4::jsonb,$5::jsonb) "
                            "ON CONFLICT(dataset_id,stable_id) DO UPDATE SET "
                            "inputs=EXCLUDED.inputs,expected=EXCLUDED.expected,"
                            "metadata=EXCLUDED.metadata,archived=FALSE,updated_at=NOW()",
                            row["id"], f"seed-{position + 1:03d}",
                            json.dumps(entry["inputs"]), json.dumps(entry["expected"]),
                            json.dumps(entry["metadata"]),
                        )
                    counts[dataset["name"]] = len(dataset["entries"])
        return counts

    async def fail_orphaned_startup_runs(self) -> int:
        pool = await self.pool()
        result = await pool.execute(
            "UPDATE eval_runs SET status='error',completed_at=NOW(),"
            "summary='{\"error\":\"orphaned_startup\"}'::jsonb "
            "WHERE run_type='startup' AND status='running' "
            "AND started_at < NOW() - INTERVAL '1 minute'",
        )
        return int(result.rsplit(" ", 1)[-1])

    async def datasets(self, include_archived: bool = False) -> list[dict[str, Any]]:
        pool = await self.pool()
        rows = await pool.fetch(
            "SELECT d.*, COUNT(e.id) FILTER (WHERE e.archived=FALSE)::int entry_count "
            "FROM eval_datasets d LEFT JOIN dataset_entries e ON e.dataset_id=d.id "
            "WHERE ($1 OR d.archived=FALSE) GROUP BY d.id ORDER BY d.id", include_archived,
        )
        return [dict(row) for row in rows]

    async def dataset(self, dataset_id: int) -> dict[str, Any]:
        pool = await self.pool()
        row = await pool.fetchrow("SELECT * FROM eval_datasets WHERE id=$1", dataset_id)
        if not row:
            raise EvaluationCenterError("Dataset not found")
        entries = await pool.fetch(
            "SELECT * FROM dataset_entries WHERE dataset_id=$1 AND archived=FALSE "
            "ORDER BY id", dataset_id,
        )
        parsed_entries = []
        for item in entries:
            payload = dict(item)
            for key, default in (
                ("inputs", {}), ("expected", {}), ("metadata", {}),
            ):
                payload[key] = _json_value(payload.get(key), default)
            parsed_entries.append(payload)
        return {**dict(row), "entries": parsed_entries}

    async def create_dataset(self, body: DatasetCreate) -> dict[str, Any]:
        pool = await self.pool()
        try:
            row = await pool.fetchrow(
                "INSERT INTO eval_datasets(name,kind,description) VALUES($1,$2,$3) "
                "RETURNING *", body.name, body.kind, body.description,
            )
        except Exception as exc:
            raise EvaluationCenterError("Dataset name already exists") from exc
        return {**dict(row), "entry_count": 0}

    async def archive_dataset(self, dataset_id: int) -> None:
        pool = await self.pool()
        result = await pool.execute(
            "UPDATE eval_datasets SET archived=TRUE, version=version+1, "
            "updated_at=NOW() WHERE id=$1", dataset_id,
        )
        if result.endswith("0"):
            raise EvaluationCenterError("Dataset not found")

    async def add_entry(
        self, dataset_id: int, body: DatasetEntryCreate, actor: str = "system",
    ) -> dict[str, Any]:
        pool = await self.pool()
        async with pool.acquire() as connection:
            async with connection.transaction():
                dataset = await connection.fetchrow(
                    "UPDATE eval_datasets SET version=version+1, updated_at=NOW() "
                    "WHERE id=$1 AND archived=FALSE RETURNING version", dataset_id,
                )
                if not dataset:
                    raise EvaluationCenterError("Dataset not found")
                row = await connection.fetchrow(
                    "INSERT INTO dataset_entries"
                    "(dataset_id,stable_id,inputs,expected,metadata,created_by) "
                    "VALUES($1,gen_random_uuid()::text,$2::jsonb,$3::jsonb,$4::jsonb,$5) "
                    "RETURNING *", dataset_id, json.dumps(sanitize(body.inputs)),
                    json.dumps(sanitize(body.expected)),
                    json.dumps(sanitize(body.metadata)), actor,
                )
                await connection.execute(
                    "INSERT INTO dataset_versions(dataset_id,version,action,actor,snapshot) "
                    "VALUES($1,$2,'entry.add',$3,$4::jsonb)", dataset_id,
                    dataset["version"], actor, json.dumps({"entry_id": row["id"]}),
                )
        return dict(row)

    async def update_entry(
        self, dataset_id: int, entry_id: int, body: DatasetEntryCreate, actor: str,
    ) -> dict[str, Any]:
        pool = await self.pool()
        async with pool.acquire() as connection:
            async with connection.transaction():
                version = await connection.fetchval(
                    "UPDATE eval_datasets SET version=version+1,updated_at=NOW() "
                    "WHERE id=$1 AND archived=FALSE RETURNING version", dataset_id,
                )
                row = await connection.fetchrow(
                    "UPDATE dataset_entries SET inputs=$3::jsonb,expected=$4::jsonb,"
                    "metadata=$5::jsonb,updated_at=NOW() "
                    "WHERE id=$2 AND dataset_id=$1 AND archived=FALSE RETURNING *",
                    dataset_id, entry_id, json.dumps(sanitize(body.inputs)),
                    json.dumps(sanitize(body.expected)),
                    json.dumps(sanitize(body.metadata)),
                )
                if not row:
                    raise EvaluationCenterError("Dataset entry not found")
                await connection.execute(
                    "INSERT INTO dataset_versions(dataset_id,version,action,actor,snapshot) "
                    "VALUES($1,$2,'entry.update',$3,$4::jsonb)", dataset_id, version,
                    actor, json.dumps({"entry_id": entry_id}),
                )
        return dict(row)

    async def archive_entry(self, dataset_id: int, entry_id: int, actor: str) -> None:
        pool = await self.pool()
        async with pool.acquire() as connection:
            async with connection.transaction():
                row = await connection.fetchrow(
                    "UPDATE dataset_entries SET archived=TRUE,updated_at=NOW() "
                    "WHERE id=$1 AND dataset_id=$2 AND archived=FALSE RETURNING id",
                    entry_id, dataset_id,
                )
                if not row:
                    raise EvaluationCenterError("Dataset entry not found")
                version = await connection.fetchval(
                    "UPDATE eval_datasets SET version=version+1,updated_at=NOW() "
                    "WHERE id=$1 RETURNING version", dataset_id,
                )
                await connection.execute(
                    "INSERT INTO dataset_versions(dataset_id,version,action,actor,snapshot) "
                    "VALUES($1,$2,'entry.archive',$3,$4::jsonb)", dataset_id, version,
                    actor, json.dumps({"entry_id": entry_id}),
                )

    async def versions(self, dataset_id: int) -> list[dict[str, Any]]:
        pool = await self.pool()
        rows = await pool.fetch(
            "SELECT * FROM dataset_versions WHERE dataset_id=$1 ORDER BY version DESC",
            dataset_id,
        )
        return [dict(row) for row in rows]

    async def create_run(
        self, actor: str, layers: list[str], run_type: str = "manual",
        runtime_version_id: int | None = None,
    ) -> dict[str, Any]:
        pool = await self.pool()
        row = await pool.fetchrow(
            "INSERT INTO eval_runs(run_type,status,layers,created_by,runtime_version_id) "
            "VALUES($1,'queued',$2::jsonb,$3,$4) RETURNING *",
            run_type, json.dumps(layers), actor, runtime_version_id,
        )
        payload = dict(row)
        payload["layers"] = _json_value(payload.get("layers"), [])
        return payload

    async def claim_run(self, run_id: int | None = None) -> dict[str, Any] | None:
        pool = await self.pool()
        async with pool.acquire() as connection:
            async with connection.transaction():
                row = await connection.fetchrow(
                    "SELECT * FROM eval_runs WHERE status='queued' "
                    "AND ($1::bigint IS NULL OR id=$1) ORDER BY id "
                    "FOR UPDATE SKIP LOCKED LIMIT 1", run_id,
                )
                if not row:
                    return None
                claimed = await connection.fetchrow(
                    "UPDATE eval_runs SET status='running',started_at=NOW() "
                    "WHERE id=$1 RETURNING *", row["id"],
                )
        payload = dict(claimed)
        payload["layers"] = _json_value(payload.get("layers"), [])
        return payload

    async def complete_run(
        self, run_id: int, status: str, summary: dict[str, Any],
        results: list[dict[str, Any]], create_baseline: bool = False,
    ) -> dict[str, Any]:
        pool = await self.pool()
        async with pool.acquire() as connection:
            async with connection.transaction():
                for item in results:
                    await connection.execute(
                        "INSERT INTO eval_results"
                        "(run_id,dataset_entry_id,layer,status,score,duration_ms,"
                        "expected,actual,metrics,error) "
                        "VALUES($1,$2,$3,$4,$5,$6,$7::jsonb,$8::jsonb,$9::jsonb,$10)",
                        run_id, item["dataset_entry_id"], item["layer"], item["status"],
                        item["score"], item["duration_ms"],
                        json.dumps(item["expected"]), json.dumps(item["actual"]),
                        json.dumps(item["metrics"]), item.get("error"),
                    )
                row = await connection.fetchrow(
                    "UPDATE eval_runs SET status=$2,summary=$3::jsonb,completed_at=NOW() "
                    "WHERE id=$1 RETURNING *", run_id, status, json.dumps(summary),
                )
                if create_baseline and status == "passed":
                    existing = await connection.fetchval(
                        "SELECT COUNT(*) FROM eval_baselines",
                    )
                    version = f"v1.0.{existing}"
                    await connection.execute(
                        "UPDATE eval_baselines SET active=FALSE WHERE active=TRUE",
                    )
                    await connection.execute(
                        "INSERT INTO eval_baselines(version,run_id,metrics,active) "
                        "VALUES($1,$2,$3::jsonb,TRUE)",
                        version, run_id, json.dumps(summary),
                    )
        payload = dict(row)
        payload["layers"] = _json_value(payload.get("layers"), [])
        payload["summary"] = _json_value(payload.get("summary"), {})
        return payload

    async def run(self, run_id: int) -> dict[str, Any]:
        pool = await self.pool()
        row = await pool.fetchrow("SELECT * FROM eval_runs WHERE id=$1", run_id)
        if not row:
            raise EvaluationCenterError("Evaluation run not found")
        results = await pool.fetch(
            "SELECT r.*,e.stable_id,e.metadata entry_metadata "
            "FROM eval_results r JOIN dataset_entries e ON e.id=r.dataset_entry_id "
            "WHERE r.run_id=$1 ORDER BY r.id", run_id,
        )
        payload = dict(row)
        payload["layers"] = _json_value(payload.get("layers"), [])
        payload["summary"] = _json_value(payload.get("summary"), None)
        parsed_results = []
        for item in results:
            result = dict(item)
            for key, default in (
                ("expected", {}), ("actual", {}), ("metrics", {}),
                ("entry_metadata", {}),
            ):
                result[key] = _json_value(result.get(key), default)
            parsed_results.append(result)
        return {**payload, "results": parsed_results}

    async def runs(self, layer: str | None = None) -> list[dict[str, Any]]:
        pool = await self.pool()
        rows = await pool.fetch(
            "SELECT * FROM eval_runs WHERE ($1::text IS NULL OR layers ? $1) "
            "ORDER BY id DESC LIMIT 100", layer,
        )
        output = []
        for row in rows:
            item = dict(row)
            item["layers"] = _json_value(item.get("layers"), [])
            item["summary"] = _json_value(item.get("summary"), None)
            output.append(item)
        return output

    async def baselines(self) -> list[dict[str, Any]]:
        pool = await self.pool()
        output = []
        for row in await pool.fetch("SELECT * FROM eval_baselines ORDER BY id DESC"):
            item = dict(row)
            item["metrics"] = _json_value(item.get("metrics"), {})
            output.append(item)
        return output

    async def promote_baseline(self, run_id: int) -> dict[str, Any]:
        pool = await self.pool()
        async with pool.acquire() as connection:
            async with connection.transaction():
                run = await connection.fetchrow(
                    "SELECT * FROM eval_runs WHERE id=$1 AND status='passed'", run_id,
                )
                if not run:
                    raise EvaluationCenterError("Only a passing run can become a baseline")
                existing = await connection.fetchval("SELECT COUNT(*) FROM eval_baselines")
                version = f"v1.0.{existing}"
                await connection.execute(
                    "UPDATE eval_baselines SET active=FALSE WHERE active=TRUE",
                )
                row = await connection.fetchrow(
                    "INSERT INTO eval_baselines(version,run_id,metrics,active) "
                    "VALUES($1,$2,$3,TRUE) RETURNING *",
                    version, run_id, run["summary"],
                )
        return dict(row)

    async def overview(self) -> QualityOverview:
        pool = await self.pool()
        stats = await pool.fetchrow(
            "SELECT "
            "(SELECT COUNT(*) FROM eval_runs) runs,"
            "(SELECT COUNT(*) FROM eval_datasets WHERE archived=FALSE) datasets,"
            "(SELECT COUNT(*) FROM flagged_responses WHERE status='open') flags,"
            "(SELECT ROUND(AVG(duration_ms)::numeric,2) FROM eval_results) avg_ms",
        )
        baseline = await pool.fetchrow(
            "SELECT version,metrics FROM eval_baselines WHERE active=TRUE LIMIT 1",
        )
        metrics = baseline["metrics"] if baseline else {}
        if isinstance(metrics, str):
            metrics = json.loads(metrics)
        agent_run = await pool.fetchrow(
            "SELECT id,status,summary FROM eval_runs "
            "WHERE layers ? 'agent' ORDER BY id DESC LIMIT 1",
        )
        agent_summary = (
            _json_value(agent_run["summary"], {}) if agent_run else {}
        )
        sync_state = await pool.fetchval(
            "SELECT CASE WHEN COUNT(*) FILTER (WHERE langsmith_status='synced')="
            "COUNT(*) THEN 'synced' ELSE 'pending' END FROM eval_datasets "
            "WHERE archived=FALSE",
        )
        if not os.getenv("LANGSMITH_API_KEY"):
            sync_state = "not_configured"
        return QualityOverview(
            total_evaluations=int(stats["runs"]),
            total_cases=int(metrics.get("total_cases", 0)),
            active_baseline=baseline["version"] if baseline else None,
            router_accuracy=float(metrics.get("router_accuracy", 0)),
            skill_accuracy=float(metrics.get("skill_accuracy", 0)),
            mcp_accuracy=float(metrics.get("mcp_accuracy", 0)),
            agent_accuracy=(
                float(agent_summary["agent_accuracy"])
                if "agent_accuracy" in agent_summary else None
            ),
            agent_run_id=int(agent_run["id"]) if agent_run else None,
            agent_status=str(agent_run["status"]) if agent_run else None,
            dataset_count=int(stats["datasets"]),
            flagged_responses=int(stats["flags"]),
            average_duration_ms=float(stats["avg_ms"] or 0),
            langsmith_status=sync_state or "pending",
            warnings=list(metrics.get("warnings", [])),
        )

    async def record_trace(
        self, trace_id: str, actor: str, session_id: str, prompt: str,
        response: dict[str, Any], router_decision: dict[str, Any] | None = None,
    ) -> None:
        pool = await self.pool()
        await pool.execute(
            "INSERT INTO trace_records"
            "(trace_id,actor,session_id,prompt,response,router_decision,skill_name,"
            "trajectory,citations,duration_ms) "
            "VALUES($1,$2,$3,$4,$5::jsonb,$6::jsonb,$7,$8::jsonb,$9::jsonb,$10) "
            "ON CONFLICT(trace_id) DO NOTHING",
            trace_id, actor, session_id, str(sanitize(prompt)),
            json.dumps(sanitize(response)), json.dumps(sanitize(router_decision or {})),
            response.get("skill_name"), json.dumps(response.get("tool_calls", [])),
            json.dumps(response.get("citations", [])), response.get("duration_ms"),
        )

    async def traces(self) -> list[dict[str, Any]]:
        pool = await self.pool()
        rows = await pool.fetch(
            "SELECT * FROM trace_records WHERE expires_at>NOW() "
            "ORDER BY created_at DESC LIMIT 200",
        )
        return [self._trace_payload(row) for row in rows]

    async def trace(self, trace_id: str) -> dict[str, Any]:
        pool = await self.pool()
        row = await pool.fetchrow(
            "SELECT * FROM trace_records WHERE trace_id=$1", trace_id,
        )
        if not row:
            raise EvaluationCenterError("Trace not found")
        return self._trace_payload(row)

    @staticmethod
    def _trace_payload(row: Any) -> dict[str, Any]:
        payload = dict(row)
        for key, default in (
            ("response", {}), ("router_decision", {}), ("trajectory", []),
            ("citations", []), ("token_usage", {}),
        ):
            payload[key] = _json_value(payload.get(key), default)
        return payload

    async def feedback(
        self, trace_id: str, actor: str, rating: str, reason: str,
    ) -> dict[str, Any]:
        pool = await self.pool()
        trace = await pool.fetchrow(
            "SELECT * FROM trace_records WHERE trace_id=$1 AND actor=$2",
            trace_id, actor,
        )
        if not trace:
            raise EvaluationCenterError("Trace not found")
        row = await pool.fetchrow(
            "INSERT INTO response_feedback(trace_id,actor,rating,reason) "
            "VALUES($1,$2,$3,$4) RETURNING *", trace_id, actor, rating, reason,
        )
        if rating in {"down", "flag"}:
            await pool.execute(
                "INSERT INTO flagged_responses"
                "(trace_id,prompt,response,user_name,reason) "
                "VALUES($1,$2,$3::jsonb,$4,$5) ON CONFLICT(trace_id) "
                "DO UPDATE SET reason=EXCLUDED.reason,status='open'",
                trace_id, trace["prompt"], json.dumps(trace["response"]), actor, reason,
            )
        return dict(row)

    async def flags(self) -> list[dict[str, Any]]:
        pool = await self.pool()
        output = []
        for row in await pool.fetch(
            "SELECT * FROM flagged_responses ORDER BY created_at DESC LIMIT 200",
        ):
            item = dict(row)
            item["response"] = _json_value(item.get("response"), {})
            output.append(item)
        return output

    async def dismiss_flag(self, flag_id: int, actor: str) -> None:
        pool = await self.pool()
        await pool.execute(
            "UPDATE flagged_responses SET status='dismissed',resolved_by=$2,"
            "resolved_at=NOW() WHERE id=$1", flag_id, actor,
        )

    async def resolve_flag(self, trace_id: str, actor: str) -> None:
        pool = await self.pool()
        await pool.execute(
            "UPDATE flagged_responses SET status='added',resolved_by=$2,"
            "resolved_at=NOW() WHERE trace_id=$1", trace_id, actor,
        )

    async def purge_expired_traces(self) -> int:
        pool = await self.pool()
        result = await pool.execute("DELETE FROM trace_records WHERE expires_at<=NOW()")
        return int(result.rsplit(" ", 1)[-1])
