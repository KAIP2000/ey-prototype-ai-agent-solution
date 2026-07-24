import json
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Protocol

from app.dev.defaults import allowed_secret_refs, default_runtime_configuration
from app.schemas.dev_config import (
    CandidateDetail,
    ConfigurationDiff,
    ConfigurationVersion,
    DevOverview,
    EvaluationRun,
    HumanActionEvent,
    HumanActionOverview,
    HumanActionTotals,
    PromotionResult,
    RuntimeConfiguration,
)

UTC = timezone.utc
HUMAN_DECISION_ACTIONS = frozenset({
    "approval.approve", "approval.reject", "approval.request_changes",
})


def in_memory_human_actions(store: Any | None) -> HumanActionOverview:
    if store is None:
        return HumanActionOverview()
    events: list[HumanActionEvent] = []
    totals = HumanActionTotals()
    approvals = {item.id: item for item in store.approvals}
    customers = {item.id: item for item in store.customers}
    for audit in reversed(store.audit_logs):
        action_name = audit.get("action")
        if action_name not in HUMAN_DECISION_ACTIONS:
            continue
        try:
            approval = approvals[int(audit.get("resource", ""))]
        except (KeyError, TypeError, ValueError):
            continue
        customer = customers.get(approval.customer_id)
        if customer is None:
            continue
        action = action_name.removeprefix("approval.")
        if action == "approve" and approval.kind == "customer_outreach":
            if approval.payload.get("delivery_status") == "sent":
                totals.emails_sent += 1
            outcome = "email_sent"
        elif action == "approve":
            if approval.payload.get("execution_status") == "initiated":
                totals.escalations_initiated += 1
            outcome = "escalation_initiated"
        elif action == "reject":
            totals.rejected += 1
            outcome = "rejected"
        else:
            totals.changes_requested += 1
            outcome = "changes_requested"
        if len(events) < 50:
            events.append(HumanActionEvent(
                approval_id=approval.id,
                skill_name=(
                    "customer_outreach_approval"
                    if approval.kind == "customer_outreach"
                    else "escalation_approval"
                ),
                kind=approval.kind,
                action=action,
                outcome=outcome,
                customer_id=customer.id,
                customer_name=customer.name,
                requested_by=approval.created_by,
                acted_by=str(audit["actor"]),
                occurred_at=audit.get("at") or audit.get("created_at"),
                recipient=(
                    approval.payload.get("to")
                    if approval.kind == "customer_outreach" else None
                ),
                subject=(
                    approval.payload.get("subject")
                    if approval.kind == "customer_outreach" else None
                ),
                risk_level=(
                    approval.payload.get("risk_level")
                    if approval.kind == "escalation" else None
                ),
            ))
    return HumanActionOverview(totals=totals, recent=events)


class ControlPlaneError(ValueError):
    pass


class NotFoundControlPlaneError(ControlPlaneError):
    pass


class ConflictControlPlaneError(ControlPlaneError):
    pass


def configuration_diff(
    baseline: RuntimeConfiguration, candidate: RuntimeConfiguration,
) -> ConfigurationDiff:
    before = baseline.model_dump(mode="json")
    after = candidate.model_dump(mode="json")
    changes: list[dict[str, Any]] = []

    def walk(left: Any, right: Any, path: str) -> None:
        if isinstance(left, dict) and isinstance(right, dict):
            for key in sorted(set(left) | set(right)):
                child = f"{path}.{key}" if path else key
                if key not in left:
                    changes.append({"path": child, "before": None, "after": right[key]})
                elif key not in right:
                    changes.append({"path": child, "before": left[key], "after": None})
                else:
                    walk(left[key], right[key], child)
            return
        if left != right:
            changes.append({"path": path, "before": left, "after": right})

    walk(before, after, "")
    return ConfigurationDiff(
        changed_sections=sorted({item["path"].split(".", 1)[0] for item in changes}),
        changes=changes,
    )


class ControlPlaneRepository(Protocol):
    async def bootstrap(self) -> ConfigurationVersion: ...
    async def active(self) -> ConfigurationVersion: ...
    async def create_candidate(self, actor: str) -> CandidateDetail: ...
    async def candidate(self, candidate_id: int) -> CandidateDetail: ...
    async def update_candidate(
        self, candidate_id: int, revision: int, configuration: RuntimeConfiguration,
        actor: str,
    ) -> CandidateDetail: ...
    async def submit_candidate(self, candidate_id: int, actor: str) -> EvaluationRun: ...
    async def evaluation(self, evaluation_id: int) -> EvaluationRun: ...
    async def claim_evaluation(self) -> EvaluationRun | None: ...
    async def complete_evaluation(
        self, evaluation_id: int, status: str, results: dict[str, Any],
    ) -> EvaluationRun: ...
    async def promote(self, candidate_id: int, actor: str) -> PromotionResult: ...
    async def versions(self) -> list[ConfigurationVersion]: ...
    async def overview(self) -> DevOverview: ...


@dataclass
class InMemoryControlPlane:
    operation_store: Any | None = None
    version_rows: list[ConfigurationVersion] = field(default_factory=list)
    evaluations: list[EvaluationRun] = field(default_factory=list)
    promotions: list[dict[str, Any]] = field(default_factory=list)
    audit: list[dict[str, Any]] = field(default_factory=list)

    async def bootstrap(self) -> ConfigurationVersion:
        if self.version_rows:
            return await self.active()
        now = datetime.now(UTC)
        row = ConfigurationVersion(
            id=1, version=1, status="active", revision=1,
            configuration=default_runtime_configuration(), created_by="system",
            created_at=now, updated_at=now,
        )
        self.version_rows.append(row)
        return row

    async def active(self) -> ConfigurationVersion:
        if not self.version_rows:
            return await self.bootstrap()
        row = next((item for item in self.version_rows if item.status == "active"), None)
        if row is None:
            raise ConflictControlPlaneError("No active runtime configuration")
        return row.model_copy(deep=True)

    def _version(self, candidate_id: int) -> ConfigurationVersion:
        row = next((item for item in self.version_rows if item.id == candidate_id), None)
        if row is None:
            raise NotFoundControlPlaneError("Configuration version not found")
        return row

    def _latest_evaluation(self, candidate_id: int) -> EvaluationRun | None:
        rows = [item for item in self.evaluations if item.candidate_version_id == candidate_id]
        return rows[-1] if rows else None

    async def _detail(self, row: ConfigurationVersion) -> CandidateDetail:
        baseline = self._version(row.parent_version_id or row.id)
        return CandidateDetail(
            candidate=row.model_copy(deep=True),
            baseline=baseline.model_copy(deep=True),
            diff=configuration_diff(baseline.configuration, row.configuration),
            evaluation=(
                self._latest_evaluation(row.id).model_copy(deep=True)
                if self._latest_evaluation(row.id) else None
            ),
        )

    async def create_candidate(self, actor: str) -> CandidateDetail:
        active = await self.active()
        now = datetime.now(UTC)
        row = ConfigurationVersion(
            id=len(self.version_rows) + 1,
            version=max(item.version for item in self.version_rows) + 1,
            status="draft", revision=1, parent_version_id=active.id,
            configuration=active.configuration.model_copy(deep=True),
            created_by=actor, created_at=now, updated_at=now,
        )
        self.version_rows.append(row)
        self._audit(actor, "dev.candidate.create", str(row.id))
        return await self._detail(row)

    async def candidate(self, candidate_id: int) -> CandidateDetail:
        return await self._detail(self._version(candidate_id))

    async def update_candidate(
        self, candidate_id: int, revision: int, configuration: RuntimeConfiguration,
        actor: str,
    ) -> CandidateDetail:
        row = self._version(candidate_id)
        if row.status != "draft":
            raise ConflictControlPlaneError("Only draft candidates can be edited")
        if row.revision != revision:
            raise ConflictControlPlaneError("Candidate revision is stale")
        updated = row.model_copy(update={
            "configuration": configuration.model_copy(deep=True),
            "revision": row.revision + 1,
            "updated_at": datetime.now(UTC),
        })
        self.version_rows[self.version_rows.index(row)] = updated
        self._audit(actor, "dev.candidate.update", str(row.id))
        return await self._detail(updated)

    async def submit_candidate(self, candidate_id: int, actor: str) -> EvaluationRun:
        row = self._version(candidate_id)
        if row.status != "draft":
            raise ConflictControlPlaneError("Only draft candidates can be submitted")
        active = await self.active()
        submitted = row.model_copy(update={
            "status": "submitted", "evaluated_baseline_id": active.id,
            "updated_at": datetime.now(UTC),
        })
        self.version_rows[self.version_rows.index(row)] = submitted
        now = datetime.now(UTC)
        run = EvaluationRun(
            id=len(self.evaluations) + 1, candidate_version_id=row.id,
            baseline_version_id=active.id, status="queued", created_by=actor, created_at=now,
        )
        self.evaluations.append(run)
        self._audit(actor, "dev.candidate.submit", str(row.id))
        return run.model_copy(deep=True)

    async def evaluation(self, evaluation_id: int) -> EvaluationRun:
        run = next((item for item in self.evaluations if item.id == evaluation_id), None)
        if run is None:
            raise NotFoundControlPlaneError("Evaluation not found")
        return run.model_copy(deep=True)

    async def claim_evaluation(self) -> EvaluationRun | None:
        run = next((item for item in self.evaluations if item.status == "queued"), None)
        if run is None:
            return None
        updated = run.model_copy(update={
            "status": "running", "started_at": datetime.now(UTC),
        })
        self.evaluations[self.evaluations.index(run)] = updated
        return updated.model_copy(deep=True)

    async def complete_evaluation(
        self, evaluation_id: int, status: str, results: dict[str, Any],
    ) -> EvaluationRun:
        run = await self.evaluation(evaluation_id)
        if status not in {"passed", "failed", "error"}:
            raise ControlPlaneError("Invalid terminal evaluation status")
        updated = run.model_copy(update={
            "status": status, "results": deepcopy(results),
            "completed_at": datetime.now(UTC),
        })
        old = next(item for item in self.evaluations if item.id == evaluation_id)
        self.evaluations[self.evaluations.index(old)] = updated
        candidate = self._version(run.candidate_version_id)
        candidate_status = "eligible" if status == "passed" else "failed"
        candidate_updated = candidate.model_copy(update={
            "status": candidate_status, "updated_at": datetime.now(UTC),
        })
        self.version_rows[self.version_rows.index(candidate)] = candidate_updated
        return updated.model_copy(deep=True)

    async def promote(self, candidate_id: int, actor: str) -> PromotionResult:
        candidate = self._version(candidate_id)
        if candidate.status != "eligible":
            raise ConflictControlPlaneError("Only eligible candidates can be promoted")
        evaluation = self._latest_evaluation(candidate_id)
        if evaluation is None or evaluation.status != "passed":
            raise ConflictControlPlaneError("A passing evaluation is required")
        active = await self.active()
        if evaluation.baseline_version_id != active.id:
            raise ConflictControlPlaneError(
                "The active baseline changed; clone and evaluate a new candidate",
            )
        now = datetime.now(UTC)
        previous = self._version(active.id)
        promoted = candidate.model_copy(update={"status": "active", "updated_at": now})
        self.version_rows[self.version_rows.index(previous)] = previous.model_copy(
            update={"status": "superseded", "updated_at": now},
        )
        self.version_rows[self.version_rows.index(candidate)] = promoted
        record = {
            "previous_version_id": active.id, "new_version_id": promoted.id,
            "evaluation_id": evaluation.id, "promoted_by": actor,
            "diff": configuration_diff(
                active.configuration, promoted.configuration,
            ).model_dump(mode="json"),
            "promoted_at": now.isoformat(),
        }
        self.promotions.append(record)
        self._audit(actor, "dev.candidate.promote", str(candidate_id))
        return PromotionResult(
            previous_version_id=active.id, active_version=promoted,
            evaluation_id=evaluation.id, promoted_by=actor, promoted_at=now,
        )

    async def versions(self) -> list[ConfigurationVersion]:
        return [item.model_copy(deep=True) for item in reversed(self.version_rows)]

    async def overview(self) -> DevOverview:
        active = await self.active()
        completed = [
            item for item in self.evaluations
            if item.status in {"passed", "failed", "error"}
        ]
        passed = sum(item.status == "passed" for item in completed)
        latest_results = completed[-1].results if completed else None
        return DevOverview(
            active_version=active,
            secret_refs=sorted(allowed_secret_refs()),
            pending_candidates=sum(
                item.status in {"draft", "submitted", "eligible"} for item in self.version_rows
            ),
            evaluation_pass_rate=(passed / len(completed) * 100) if completed else 0,
            latest_latency_delta_percent=(
                latest_results.get("latency_delta_percent")
                if isinstance(latest_results, dict) else None
            ),
            human_actions=in_memory_human_actions(self.operation_store),
            recent_audit=list(reversed(self.audit[-10:])),
            recent_promotions=list(reversed(self.promotions[-10:])),
        )

    def _audit(self, actor: str, action: str, resource: str) -> None:
        self.audit.append({
            "actor": actor, "action": action, "resource": resource,
            "created_at": datetime.now(UTC).isoformat(),
        })


class PostgresControlPlane:
    def __init__(self, database_url: str):
        self.database_url = database_url.replace(
            "postgresql+asyncpg://", "postgresql://", 1,
        )
        self._pool: Any = None

    async def _connection_pool(self):
        if self._pool is None:
            import asyncpg
            self._pool = await asyncpg.create_pool(self.database_url, min_size=1, max_size=5)
        return self._pool

    async def close(self) -> None:
        if self._pool is not None:
            await self._pool.close()

    @staticmethod
    def _version_from_row(row: Any) -> ConfigurationVersion:
        payload = dict(row)
        configuration = payload.pop("configuration")
        if isinstance(configuration, str):
            configuration = json.loads(configuration)
        return ConfigurationVersion(
            **payload, configuration=RuntimeConfiguration.model_validate(configuration),
        )

    @staticmethod
    def _evaluation_from_row(row: Any) -> EvaluationRun:
        payload = dict(row)
        results = payload.get("results")
        if isinstance(results, str):
            payload["results"] = json.loads(results)
        return EvaluationRun(**payload)

    async def bootstrap(self) -> ConfigurationVersion:
        pool = await self._connection_pool()
        async with pool.acquire() as connection:
            async with connection.transaction():
                await connection.execute(
                    "SELECT pg_advisory_xact_lock(hashtext('acme-runtime-bootstrap'))",
                )
                active_id = await connection.fetchval(
                    "SELECT version_id FROM runtime_active_configuration WHERE singleton = TRUE",
                )
                if active_id is None:
                    configuration = default_runtime_configuration().model_dump(mode="json")
                    row = await connection.fetchrow(
                        "INSERT INTO runtime_configuration_versions"
                        "(version, status, revision, configuration, created_by) "
                        "VALUES(1, 'active', 1, $1::jsonb, 'system') RETURNING *",
                        json.dumps(configuration),
                    )
                    await connection.execute(
                        "INSERT INTO runtime_active_configuration(singleton, version_id) "
                        "VALUES(TRUE, $1) ON CONFLICT(singleton) DO NOTHING", row["id"],
                    )
                    active_id = row["id"]
                row = await connection.fetchrow(
                    "SELECT * FROM runtime_configuration_versions WHERE id = $1", active_id,
                )
        return self._version_from_row(row)

    async def active(self) -> ConfigurationVersion:
        pool = await self._connection_pool()
        row = await pool.fetchrow(
            "SELECT v.* FROM runtime_active_configuration a "
            "JOIN runtime_configuration_versions v ON v.id = a.version_id "
            "WHERE a.singleton = TRUE",
        )
        if row is None:
            return await self.bootstrap()
        return self._version_from_row(row)

    async def _fetch_version(self, version_id: int) -> ConfigurationVersion:
        pool = await self._connection_pool()
        row = await pool.fetchrow(
            "SELECT * FROM runtime_configuration_versions WHERE id = $1", version_id,
        )
        if row is None:
            raise NotFoundControlPlaneError("Configuration version not found")
        return self._version_from_row(row)

    async def _latest_evaluation(self, candidate_id: int) -> EvaluationRun | None:
        pool = await self._connection_pool()
        row = await pool.fetchrow(
            "SELECT * FROM runtime_evaluation_runs WHERE candidate_version_id = $1 "
            "ORDER BY id DESC LIMIT 1", candidate_id,
        )
        return self._evaluation_from_row(row) if row else None

    async def _detail(self, candidate: ConfigurationVersion) -> CandidateDetail:
        baseline = await self._fetch_version(candidate.parent_version_id or candidate.id)
        return CandidateDetail(
            candidate=candidate, baseline=baseline,
            diff=configuration_diff(baseline.configuration, candidate.configuration),
            evaluation=await self._latest_evaluation(candidate.id),
        )

    async def create_candidate(self, actor: str) -> CandidateDetail:
        pool = await self._connection_pool()
        async with pool.acquire() as connection:
            async with connection.transaction():
                active_id = await connection.fetchval(
                    "SELECT version_id FROM runtime_active_configuration "
                    "WHERE singleton = TRUE FOR UPDATE",
                )
                active = await connection.fetchrow(
                    "SELECT * FROM runtime_configuration_versions WHERE id = $1", active_id,
                )
                next_version = await connection.fetchval(
                    "SELECT COALESCE(MAX(version), 0) + 1 FROM runtime_configuration_versions",
                )
                active_configuration = active["configuration"]
                if not isinstance(active_configuration, str):
                    active_configuration = json.dumps(active_configuration)
                row = await connection.fetchrow(
                    "INSERT INTO runtime_configuration_versions"
                    "(version, status, revision, parent_version_id, configuration, created_by) "
                    "VALUES($1, 'draft', 1, $2, $3::jsonb, $4) RETURNING *",
                    next_version, active_id, active_configuration, actor,
                )
                await self._write_audit(connection, actor, "dev.candidate.create", str(row["id"]))
        return await self._detail(self._version_from_row(row))

    async def candidate(self, candidate_id: int) -> CandidateDetail:
        return await self._detail(await self._fetch_version(candidate_id))

    async def update_candidate(
        self, candidate_id: int, revision: int, configuration: RuntimeConfiguration,
        actor: str,
    ) -> CandidateDetail:
        pool = await self._connection_pool()
        row = await pool.fetchrow(
            "UPDATE runtime_configuration_versions SET configuration = $3::jsonb, "
            "revision = revision + 1, updated_at = NOW() "
            "WHERE id = $1 AND status = 'draft' AND revision = $2 RETURNING *",
            candidate_id, revision, json.dumps(configuration.model_dump(mode="json")),
        )
        if row is None:
            current = await self._fetch_version(candidate_id)
            detail = (
                "Candidate revision is stale" if current.status == "draft"
                else "Only draft candidates can be edited"
            )
            raise ConflictControlPlaneError(detail)
        async with pool.acquire() as connection:
            await self._write_audit(
                connection, actor, "dev.candidate.update", str(candidate_id),
            )
        return await self._detail(self._version_from_row(row))

    async def submit_candidate(self, candidate_id: int, actor: str) -> EvaluationRun:
        pool = await self._connection_pool()
        async with pool.acquire() as connection:
            async with connection.transaction():
                active_id = await connection.fetchval(
                    "SELECT version_id FROM runtime_active_configuration "
                    "WHERE singleton = TRUE FOR UPDATE",
                )
                row = await connection.fetchrow(
                    "UPDATE runtime_configuration_versions SET status = 'submitted', "
                    "evaluated_baseline_id = $2, updated_at = NOW() "
                    "WHERE id = $1 AND status = 'draft' RETURNING *",
                    candidate_id, active_id,
                )
                if row is None:
                    raise ConflictControlPlaneError(
                        "Only draft candidates can be submitted",
                    )
                evaluation = await connection.fetchrow(
                    "INSERT INTO runtime_evaluation_runs"
                    "(candidate_version_id, baseline_version_id, status, created_by) "
                    "VALUES($1, $2, 'queued', $3) RETURNING *",
                    candidate_id, active_id, actor,
                )
                await self._write_audit(
                    connection, actor, "dev.candidate.submit", str(candidate_id),
                )
        return self._evaluation_from_row(evaluation)

    async def evaluation(self, evaluation_id: int) -> EvaluationRun:
        pool = await self._connection_pool()
        row = await pool.fetchrow(
            "SELECT * FROM runtime_evaluation_runs WHERE id = $1", evaluation_id,
        )
        if row is None:
            raise NotFoundControlPlaneError("Evaluation not found")
        return self._evaluation_from_row(row)

    async def claim_evaluation(self) -> EvaluationRun | None:
        pool = await self._connection_pool()
        async with pool.acquire() as connection:
            async with connection.transaction():
                row = await connection.fetchrow(
                    "SELECT * FROM runtime_evaluation_runs "
                    "WHERE status = 'queued' OR "
                    "(status = 'running' AND started_at < NOW() - INTERVAL '10 minutes') "
                    "ORDER BY id FOR UPDATE SKIP LOCKED LIMIT 1",
                )
                if row is None:
                    return None
                updated = await connection.fetchrow(
                    "UPDATE runtime_evaluation_runs SET status = 'running', "
                    "started_at = NOW() WHERE id = $1 RETURNING *", row["id"],
                )
        return self._evaluation_from_row(updated)

    async def complete_evaluation(
        self, evaluation_id: int, status: str, results: dict[str, Any],
    ) -> EvaluationRun:
        if status not in {"passed", "failed", "error"}:
            raise ControlPlaneError("Invalid terminal evaluation status")
        pool = await self._connection_pool()
        async with pool.acquire() as connection:
            async with connection.transaction():
                row = await connection.fetchrow(
                    "UPDATE runtime_evaluation_runs SET status = $2, results = $3::jsonb, "
                    "completed_at = NOW() WHERE id = $1 AND status = 'running' RETURNING *",
                    evaluation_id, status, json.dumps(results),
                )
                if row is None:
                    raise ConflictControlPlaneError("Evaluation is not running")
                await connection.execute(
                    "UPDATE runtime_configuration_versions SET status = $2, updated_at = NOW() "
                    "WHERE id = $1",
                    row["candidate_version_id"],
                    "eligible" if status == "passed" else "failed",
                )
        return self._evaluation_from_row(row)

    async def promote(self, candidate_id: int, actor: str) -> PromotionResult:
        pool = await self._connection_pool()
        async with pool.acquire() as connection:
            async with connection.transaction():
                active_id = await connection.fetchval(
                    "SELECT version_id FROM runtime_active_configuration "
                    "WHERE singleton = TRUE FOR UPDATE",
                )
                candidate = await connection.fetchrow(
                    "SELECT * FROM runtime_configuration_versions WHERE id = $1 FOR UPDATE",
                    candidate_id,
                )
                active = await connection.fetchrow(
                    "SELECT * FROM runtime_configuration_versions WHERE id = $1",
                    active_id,
                )
                if candidate is None:
                    raise NotFoundControlPlaneError("Configuration version not found")
                evaluation = await connection.fetchrow(
                    "SELECT * FROM runtime_evaluation_runs "
                    "WHERE candidate_version_id = $1 ORDER BY id DESC LIMIT 1",
                    candidate_id,
                )
                if (
                    candidate["status"] != "eligible" or evaluation is None
                    or evaluation["status"] != "passed"
                ):
                    raise ConflictControlPlaneError(
                        "Only candidates with a passing evaluation can be promoted",
                    )
                if evaluation["baseline_version_id"] != active_id:
                    raise ConflictControlPlaneError(
                        "The active baseline changed; clone and evaluate a new candidate",
                    )
                await connection.execute(
                    "UPDATE runtime_configuration_versions SET status = 'superseded', "
                    "updated_at = NOW() WHERE id = $1", active_id,
                )
                promoted = await connection.fetchrow(
                    "UPDATE runtime_configuration_versions SET status = 'active', "
                    "updated_at = NOW() WHERE id = $1 RETURNING *", candidate_id,
                )
                await connection.execute(
                    "UPDATE runtime_active_configuration SET version_id = $1, "
                    "updated_at = NOW() WHERE singleton = TRUE", candidate_id,
                )
                promotion = await connection.fetchrow(
                    "INSERT INTO runtime_promotions"
                    "(previous_version_id, new_version_id, evaluation_id, promoted_by, diff) "
                    "VALUES($1, $2, $3, $4, $5::jsonb) RETURNING *",
                    active_id, candidate_id, evaluation["id"], actor,
                    json.dumps(configuration_diff(
                        self._version_from_row(active).configuration,
                        self._version_from_row(candidate).configuration,
                    ).model_dump(mode="json")),
                )
                await self._write_audit(
                    connection, actor, "dev.candidate.promote", str(candidate_id),
                )
        return PromotionResult(
            previous_version_id=active_id,
            active_version=self._version_from_row(promoted),
            evaluation_id=evaluation["id"], promoted_by=actor,
            promoted_at=promotion["promoted_at"],
        )

    async def versions(self) -> list[ConfigurationVersion]:
        pool = await self._connection_pool()
        rows = await pool.fetch(
            "SELECT * FROM runtime_configuration_versions ORDER BY version DESC LIMIT 100",
        )
        return [self._version_from_row(row) for row in rows]

    async def overview(self) -> DevOverview:
        pool = await self._connection_pool()
        active = await self.active()
        stats = await pool.fetchrow(
            "SELECT "
            "(SELECT COUNT(*) FROM runtime_configuration_versions "
            " WHERE status IN ('draft','submitted','eligible')) AS pending, "
            "(SELECT COUNT(*) FROM runtime_evaluation_runs "
            " WHERE status = 'passed') AS passed, "
            "(SELECT COUNT(*) FROM runtime_evaluation_runs "
            " WHERE status IN ('passed','failed','error')) AS completed",
        )
        latest = await pool.fetchrow(
            "SELECT results FROM runtime_evaluation_runs "
            "WHERE status IN ('passed','failed','error') ORDER BY id DESC LIMIT 1",
        )
        usage = await pool.fetch(
            "SELECT skill_name, COUNT(*)::int AS executions, "
            "ROUND(AVG(duration_ms))::int AS average_duration_ms "
            "FROM skill_executions WHERE created_at > NOW() - INTERVAL '7 days' "
            "GROUP BY skill_name ORDER BY executions DESC",
        )
        human_totals = await pool.fetchrow(
            "SELECT "
            "COUNT(*) FILTER (WHERE l.action = 'approval.approve' "
            " AND a.kind = 'customer_outreach' "
            " AND a.payload->>'delivery_status' = 'sent')::int AS emails_sent, "
            "COUNT(*) FILTER (WHERE l.action = 'approval.approve' "
            " AND a.kind = 'escalation' "
            " AND a.payload->>'execution_status' = 'initiated')::int "
            " AS escalations_initiated, "
            "COUNT(*) FILTER (WHERE l.action = 'approval.reject')::int AS rejected, "
            "COUNT(*) FILTER (WHERE l.action = 'approval.request_changes')::int "
            " AS changes_requested "
            "FROM audit_logs l JOIN approval_requests a ON l.resource = a.id::text "
            "WHERE l.action IN "
            "('approval.approve', 'approval.reject', 'approval.request_changes')",
        )
        human_events = await pool.fetch(
            "SELECT a.id AS approval_id, a.kind, a.customer_id, c.name AS customer_name, "
            "a.created_by AS requested_by, l.actor AS acted_by, l.created_at AS occurred_at, "
            "a.payload->>'to' AS recipient, a.payload->>'subject' AS subject, "
            "a.payload->>'risk_level' AS risk_level, l.action "
            "FROM audit_logs l "
            "JOIN approval_requests a ON l.resource = a.id::text "
            "JOIN customers c ON c.id = a.customer_id "
            "WHERE l.action IN "
            "('approval.approve', 'approval.reject', 'approval.request_changes') "
            "ORDER BY l.created_at DESC, l.id DESC LIMIT 50",
        )
        errors = await pool.fetchval(
            "SELECT COUNT(*) FROM skill_executions "
            "WHERE created_at > NOW() - INTERVAL '7 days' "
            "AND output->>'status' = 'failed'",
        )
        audits = await pool.fetch(
            "SELECT actor, action, resource, created_at FROM audit_logs "
            "ORDER BY created_at DESC LIMIT 10",
        )
        promotions = await pool.fetch(
            "SELECT previous_version_id, new_version_id, evaluation_id, promoted_by, diff, "
            "promoted_at FROM runtime_promotions ORDER BY promoted_at DESC LIMIT 10",
        )
        results = latest["results"] if latest else None
        if isinstance(results, str):
            results = json.loads(results)
        completed = int(stats["completed"] or 0)
        recent_human_actions = []
        for row in human_events:
            action = row["action"].removeprefix("approval.")
            outcome = (
                "email_sent"
                if action == "approve" and row["kind"] == "customer_outreach"
                else "escalation_initiated"
                if action == "approve"
                else "rejected"
                if action == "reject"
                else "changes_requested"
            )
            recent_human_actions.append(HumanActionEvent(
                approval_id=row["approval_id"],
                skill_name=(
                    "customer_outreach_approval"
                    if row["kind"] == "customer_outreach"
                    else "escalation_approval"
                ),
                kind=row["kind"],
                action=action,
                outcome=outcome,
                customer_id=row["customer_id"],
                customer_name=row["customer_name"],
                requested_by=row["requested_by"],
                acted_by=row["acted_by"],
                occurred_at=row["occurred_at"],
                recipient=row["recipient"],
                subject=row["subject"],
                risk_level=row["risk_level"],
            ))
        return DevOverview(
            active_version=active, secret_refs=sorted(allowed_secret_refs()),
            pending_candidates=int(stats["pending"] or 0),
            evaluation_pass_rate=(
                int(stats["passed"] or 0) / completed * 100 if completed else 0
            ),
            latest_latency_delta_percent=(
                results.get("latency_delta_percent") if isinstance(results, dict) else None
            ),
            runtime_errors=int(errors or 0),
            skill_usage=[dict(row) for row in usage],
            human_actions=HumanActionOverview(
                totals=HumanActionTotals(
                    emails_sent=int(human_totals["emails_sent"] or 0),
                    escalations_initiated=int(
                        human_totals["escalations_initiated"] or 0,
                    ),
                    rejected=int(human_totals["rejected"] or 0),
                    changes_requested=int(human_totals["changes_requested"] or 0),
                ),
                recent=recent_human_actions,
            ),
            recent_audit=[
                {**dict(row), "created_at": row["created_at"].isoformat()} for row in audits
            ],
            recent_promotions=[
                {**dict(row), "promoted_at": row["promoted_at"].isoformat()}
                for row in promotions
            ],
        )

    @staticmethod
    async def _write_audit(
        connection: Any, actor: str, action: str, resource: str,
    ) -> None:
        await connection.execute(
            "INSERT INTO audit_logs(actor, action, resource, metadata) "
            "VALUES($1, $2, $3, '{}'::jsonb)", actor, action, resource,
        )
