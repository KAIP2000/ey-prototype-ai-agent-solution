import csv
import io
import json

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from app.agents.runtime import AcmeAgent
from app.api.dependencies import (
    require_dev_config, require_issue_write, require_next_action_write, require_read,
)
from app.auth.context import AuthContext
from app.policies.auth_policies import can_review_approval
from app.db.in_memory import NotFoundError
from app.health import dependency_health
from app.schemas.chat import ChatRequest, ChatResponse
from app.schemas.approval import ApprovalRequest, ApprovalTransition
from app.schemas.customer import Customer
from app.schemas.issue import Issue, IssueSummary, IssueUpdateRequest
from app.schemas.next_action import NextAction, NextActionCreate
from app.schemas.dev_config import (
    CandidateCreate, CandidateDetail, CandidateUpdate, ConfigurationVersion,
    DevOverview, EvaluationRun, PromotionResult,
)
from app.dev.repository import (
    ConflictControlPlaneError, ControlPlaneError, NotFoundControlPlaneError,
)
from app.dev.service import validate_runtime_configuration
from app.tools.gateway import AcmeToolGateway, ToolAuthorizationError
from app.evaluations.evaluator import DatasetEvaluationEngine
from app.evaluations.langsmith import LangSmithDatasetSync
from app.evaluations.repository import EvaluationCenterError
from app.evaluations.schemas import (
    DatasetCreate, DatasetEntryCreate, DatasetImport, EvaluationRunCreate,
    FeedbackCreate, TracePromote,
)

router = APIRouter(prefix="/api")


def gateway(request: Request) -> AcmeToolGateway:
    return request.app.state.gateway


def evaluation_center(request: Request):
    repository = getattr(request.app.state, "evaluation_center", None)
    if repository is None:
        raise HTTPException(
            status_code=503,
            detail="Evaluation Center requires the PostgreSQL runtime",
        )
    return repository


@router.get("/health")
async def health(request: Request) -> dict:
    services = await dependency_health()
    overall = "ok" if all(value in {"ok", "unknown"} for value in services.values()) else "degraded"
    return {"status": overall, "services": services}


@router.get("/me")
async def me(user: AuthContext = Depends(require_read)) -> dict:
    return {"subject": user.subject, "username": user.username, "roles": sorted(user.roles), "allowed_actions": AcmeAgent.allowed_actions(user)}


@router.get("/customers/{customer_id}", response_model=Customer)
async def get_customer(customer_id: int, user: AuthContext = Depends(require_read), tools: AcmeToolGateway = Depends(gateway)) -> Customer:
    try:
        return await tools.invoke(user, "customer.lookup", name_or_id=str(customer_id))
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/customers/{customer_id}/issues", response_model=list[Issue])
async def get_open_issues(customer_id: int, status: str = "open", user: AuthContext = Depends(require_read), tools: AcmeToolGateway = Depends(gateway)) -> list[Issue]:
    if status != "open":
        raise HTTPException(status_code=422, detail="Only status=open is supported in v1")
    return await tools.invoke(user, "issues.open", customer_id=customer_id)


@router.get("/issues/{issue_id}/summary", response_model=IssueSummary)
async def issue_summary(issue_id: int, user: AuthContext = Depends(require_read), tools: AcmeToolGateway = Depends(gateway)) -> IssueSummary:
    try:
        return await tools.invoke(user, "issue.summary", issue_id=issue_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.patch("/issues/{issue_id}", response_model=IssueSummary)
async def update_issue(issue_id: int, body: IssueUpdateRequest, user: AuthContext = Depends(require_issue_write), tools: AcmeToolGateway = Depends(gateway)) -> IssueSummary:
    try:
        return await tools.invoke(user, "issue.update", issue_id=issue_id, status=body.status, update_text=body.update_text)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/next-actions", response_model=NextAction)
async def create_next_action(body: NextActionCreate, user: AuthContext = Depends(require_next_action_write), tools: AcmeToolGateway = Depends(gateway)) -> NextAction:
    try:
        return await tools.invoke(user, "next_action.create", issue_id=body.issue_id, recommendation=body.recommendation)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/approvals", response_model=list[ApprovalRequest])
async def list_approvals(
    status: str | None = None, user: AuthContext = Depends(require_read),
    tools: AcmeToolGateway = Depends(gateway),
) -> list[ApprovalRequest]:
    return await tools.invoke(user, "approvals.list", status=status)


@router.get("/approvals/{approval_id}", response_model=ApprovalRequest)
async def get_approval(
    approval_id: int, user: AuthContext = Depends(require_read),
    tools: AcmeToolGateway = Depends(gateway),
) -> ApprovalRequest:
    try:
        return await tools.invoke(user, "approval.lookup", approval_id=approval_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.patch("/approvals/{approval_id}", response_model=ApprovalRequest)
async def transition_approval(
    approval_id: int, body: ApprovalTransition, user: AuthContext = Depends(require_read),
    tools: AcmeToolGateway = Depends(gateway),
) -> ApprovalRequest:
    try:
        if body.action == "edit":
            current = await tools.invoke(user, "approval.lookup", approval_id=approval_id)
            if current.created_by != user.username and "admin" not in user.roles:
                raise HTTPException(status_code=403, detail="Only the creator or an admin can edit this approval")
            return await tools.invoke(user, "approval.edit", approval_id=approval_id, payload=body.payload)
        current = await tools.invoke(user, "approval.lookup", approval_id=approval_id)
        if current.created_by != user.username and not can_review_approval(user):
            raise HTTPException(
                status_code=403,
                detail="Only the creator or an Operations/Admin reviewer can decide this approval",
            )
        return await tools.invoke(
            user, "approval.review", approval_id=approval_id, action=body.action,
            review_note=body.review_note,
        )
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/chat", response_model=ChatResponse)
async def chat(body: ChatRequest, request: Request, user: AuthContext = Depends(require_read)) -> ChatResponse:
    try:
        return await request.app.state.agent.chat(user, body)
    except ToolAuthorizationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc) or "The AI provider could not complete this request.") from exc


@router.post("/feedback/{trace_id}", status_code=201)
async def submit_response_feedback(
    trace_id: str, body: FeedbackCreate, request: Request,
    user: AuthContext = Depends(require_read),
) -> dict:
    if "admin" in user.roles:
        raise HTTPException(status_code=403, detail="Admins review feedback in the Dev dashboard")
    try:
        return await evaluation_center(request).feedback(
            trace_id, user.username, body.rating, body.reason,
        )
    except EvaluationCenterError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


def _dev_error(exc: ControlPlaneError) -> HTTPException:
    if isinstance(exc, NotFoundControlPlaneError):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, ConflictControlPlaneError):
        return HTTPException(status_code=409, detail=str(exc))
    return HTTPException(status_code=422, detail=str(exc))


@router.get("/dev/overview", response_model=DevOverview)
async def dev_overview(
    request: Request, _user: AuthContext = Depends(require_dev_config),
) -> DevOverview:
    return await request.app.state.control_plane.overview()


@router.get("/dev/config/active", response_model=ConfigurationVersion)
async def active_dev_configuration(
    request: Request, _user: AuthContext = Depends(require_dev_config),
) -> ConfigurationVersion:
    return await request.app.state.control_plane.active()


@router.post("/dev/candidates", response_model=CandidateDetail, status_code=201)
async def create_dev_candidate(
    _body: CandidateCreate, request: Request,
    user: AuthContext = Depends(require_dev_config),
) -> CandidateDetail:
    return await request.app.state.control_plane.create_candidate(user.username)


@router.get("/dev/candidates/{candidate_id}", response_model=CandidateDetail)
async def get_dev_candidate(
    candidate_id: int, request: Request,
    _user: AuthContext = Depends(require_dev_config),
) -> CandidateDetail:
    try:
        return await request.app.state.control_plane.candidate(candidate_id)
    except ControlPlaneError as exc:
        raise _dev_error(exc) from exc


@router.patch("/dev/candidates/{candidate_id}", response_model=CandidateDetail)
async def update_dev_candidate(
    candidate_id: int, body: CandidateUpdate, request: Request,
    user: AuthContext = Depends(require_dev_config),
) -> CandidateDetail:
    try:
        validate_runtime_configuration(body.configuration)
        return await request.app.state.control_plane.update_candidate(
            candidate_id, body.revision, body.configuration, user.username,
        )
    except ControlPlaneError as exc:
        raise _dev_error(exc) from exc


@router.post(
    "/dev/candidates/{candidate_id}/submit",
    response_model=EvaluationRun, status_code=202,
)
async def submit_dev_candidate(
    candidate_id: int, request: Request,
    user: AuthContext = Depends(require_dev_config),
) -> EvaluationRun:
    try:
        detail = await request.app.state.control_plane.candidate(candidate_id)
        validate_runtime_configuration(detail.candidate.configuration)
        run = await request.app.state.control_plane.submit_candidate(
            candidate_id, user.username,
        )
        if request.app.state.evaluation_inline:
            await request.app.state.evaluation_runner.process_next()
            run = await request.app.state.control_plane.evaluation(run.id)
        return run
    except ControlPlaneError as exc:
        raise _dev_error(exc) from exc


@router.get("/dev/evaluations/{evaluation_id:int}", response_model=EvaluationRun)
async def get_dev_evaluation(
    evaluation_id: int, request: Request,
    _user: AuthContext = Depends(require_dev_config),
) -> EvaluationRun:
    try:
        return await request.app.state.control_plane.evaluation(evaluation_id)
    except ControlPlaneError as exc:
        raise _dev_error(exc) from exc


@router.post(
    "/dev/candidates/{candidate_id}/promote", response_model=PromotionResult,
)
async def promote_dev_candidate(
    candidate_id: int, request: Request,
    user: AuthContext = Depends(require_dev_config),
) -> PromotionResult:
    try:
        return await request.app.state.control_plane.promote(candidate_id, user.username)
    except ControlPlaneError as exc:
        raise _dev_error(exc) from exc


@router.get("/dev/versions", response_model=list[ConfigurationVersion])
async def list_dev_versions(
    request: Request, _user: AuthContext = Depends(require_dev_config),
) -> list[ConfigurationVersion]:
    return await request.app.state.control_plane.versions()


@router.get("/dev/evaluations/summary/overview")
async def evaluation_overview(
    request: Request, _user: AuthContext = Depends(require_dev_config),
) -> dict:
    return (await evaluation_center(request).overview()).model_dump(mode="json")


@router.get("/dev/evaluations/runs")
async def list_quality_runs(
    request: Request, layer: str | None = None,
    _user: AuthContext = Depends(require_dev_config),
) -> list[dict]:
    return await evaluation_center(request).runs(layer)


@router.get("/dev/evaluations/runs/{run_id}")
async def get_quality_run(
    run_id: int, request: Request,
    _user: AuthContext = Depends(require_dev_config),
) -> dict:
    try:
        return await evaluation_center(request).run(run_id)
    except EvaluationCenterError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/dev/evaluations/runs", status_code=202)
async def launch_quality_run(
    body: EvaluationRunCreate, request: Request,
    user: AuthContext = Depends(require_dev_config),
) -> dict:
    repository = evaluation_center(request)
    active = await request.app.state.control_plane.active()
    run = await repository.create_run(
        user.username, body.layers, "manual", active.id,
    )
    # Manual runs are bounded and execute inline so the dashboard immediately
    # receives a terminal result; startup uses the dedicated bootstrap service.
    await DatasetEvaluationEngine(repository).execute(
        run["id"], active.configuration, body.create_baseline,
    )
    return await repository.run(run["id"])


@router.get("/dev/evaluations/baselines")
async def list_quality_baselines(
    request: Request, _user: AuthContext = Depends(require_dev_config),
) -> list[dict]:
    return await evaluation_center(request).baselines()


@router.post("/dev/evaluations/runs/{run_id}/baseline", status_code=201)
async def promote_quality_baseline(
    run_id: int, request: Request,
    _user: AuthContext = Depends(require_dev_config),
) -> dict:
    try:
        return await evaluation_center(request).promote_baseline(run_id)
    except EvaluationCenterError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/dev/evaluations/datasets")
async def list_quality_datasets(
    request: Request, _user: AuthContext = Depends(require_dev_config),
) -> list[dict]:
    return await evaluation_center(request).datasets()


@router.post("/dev/evaluations/datasets", status_code=201)
async def create_quality_dataset(
    body: DatasetCreate, request: Request,
    _user: AuthContext = Depends(require_dev_config),
) -> dict:
    try:
        return await evaluation_center(request).create_dataset(body)
    except EvaluationCenterError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/dev/evaluations/datasets/{dataset_id}")
async def get_quality_dataset(
    dataset_id: int, request: Request,
    _user: AuthContext = Depends(require_dev_config),
) -> dict:
    try:
        return await evaluation_center(request).dataset(dataset_id)
    except EvaluationCenterError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.delete("/dev/evaluations/datasets/{dataset_id}", status_code=204)
async def archive_quality_dataset(
    dataset_id: int, request: Request,
    _user: AuthContext = Depends(require_dev_config),
) -> Response:
    await evaluation_center(request).archive_dataset(dataset_id)
    return Response(status_code=204)


@router.post("/dev/evaluations/datasets/{dataset_id}/entries", status_code=201)
async def add_quality_entry(
    dataset_id: int, body: DatasetEntryCreate, request: Request,
    user: AuthContext = Depends(require_dev_config),
) -> dict:
    return await evaluation_center(request).add_entry(dataset_id, body, user.username)


@router.put("/dev/evaluations/datasets/{dataset_id}/entries/{entry_id}")
async def update_quality_entry(
    dataset_id: int, entry_id: int, body: DatasetEntryCreate, request: Request,
    user: AuthContext = Depends(require_dev_config),
) -> dict:
    return await evaluation_center(request).update_entry(
        dataset_id, entry_id, body, user.username,
    )


@router.delete(
    "/dev/evaluations/datasets/{dataset_id}/entries/{entry_id}", status_code=204,
)
async def archive_quality_entry(
    dataset_id: int, entry_id: int, request: Request,
    user: AuthContext = Depends(require_dev_config),
) -> Response:
    await evaluation_center(request).archive_entry(dataset_id, entry_id, user.username)
    return Response(status_code=204)


@router.get("/dev/evaluations/datasets/{dataset_id}/versions")
async def quality_dataset_versions(
    dataset_id: int, request: Request,
    _user: AuthContext = Depends(require_dev_config),
) -> list[dict]:
    return await evaluation_center(request).versions(dataset_id)


@router.post("/dev/evaluations/datasets/{dataset_id}/import")
async def import_quality_dataset(
    dataset_id: int, body: DatasetImport, request: Request,
    user: AuthContext = Depends(require_dev_config),
) -> dict:
    repository = evaluation_center(request)
    if body.format == "json":
        rows = json.loads(body.content)
    else:
        rows = list(csv.DictReader(io.StringIO(body.content)))
        rows = [{
            "inputs": json.loads(row["inputs"]),
            "expected": json.loads(row.get("expected") or "{}"),
            "metadata": json.loads(row.get("metadata") or "{}"),
        } for row in rows]
    if not isinstance(rows, list):
        raise HTTPException(status_code=422, detail="Import content must contain a list")
    for row in rows:
        await repository.add_entry(
            dataset_id, DatasetEntryCreate.model_validate(row), user.username,
        )
    return {"imported": len(rows)}


@router.get("/dev/evaluations/datasets/{dataset_id}/export")
async def export_quality_dataset(
    dataset_id: int, request: Request, format: str = "json",
    _user: AuthContext = Depends(require_dev_config),
) -> Response:
    detail = await evaluation_center(request).dataset(dataset_id)
    rows = [{
        "inputs": entry["inputs"], "expected": entry["expected"],
        "metadata": entry["metadata"],
    } for entry in detail["entries"]]
    if format == "csv":
        stream = io.StringIO()
        writer = csv.DictWriter(stream, fieldnames=["inputs", "expected", "metadata"])
        writer.writeheader()
        writer.writerows([
            {key: json.dumps(row[key]) for key in writer.fieldnames} for row in rows
        ])
        return Response(stream.getvalue(), media_type="text/csv")
    return Response(
        json.dumps(rows, indent=2, default=str), media_type="application/json",
    )


@router.post("/dev/evaluations/sync")
async def sync_quality_datasets(
    request: Request, _user: AuthContext = Depends(require_dev_config),
) -> dict:
    return await LangSmithDatasetSync(evaluation_center(request)).push_all()


@router.post("/dev/evaluations/datasets/{dataset_id}/pull")
async def pull_quality_dataset(
    dataset_id: int, request: Request,
    user: AuthContext = Depends(require_dev_config),
) -> dict:
    return await LangSmithDatasetSync(evaluation_center(request)).pull(
        dataset_id, user.username,
    )


@router.get("/dev/evaluations/traces")
async def list_quality_traces(
    request: Request, _user: AuthContext = Depends(require_dev_config),
) -> list[dict]:
    return await evaluation_center(request).traces()


@router.post("/dev/evaluations/traces/{trace_id}/replay")
async def replay_quality_trace(
    trace_id: str, request: Request,
    _user: AuthContext = Depends(require_dev_config),
) -> dict:
    from app.agents.runtime import AcmeAgent
    from app.db.in_memory import InMemoryAcmeStore
    from app.dev.runtime import ConfiguredToolGateway
    from app.memory.session_memory import SessionMemory
    from app.tools.gateway import AcmeToolGateway
    trace = await evaluation_center(request).trace(trace_id)
    active = await request.app.state.control_plane.active()
    agent = AcmeAgent(
        ConfiguredToolGateway(AcmeToolGateway(InMemoryAcmeStore()), active.configuration),
        memory=SessionMemory(), runtime_config=active.configuration,
    )
    response = await agent.chat(
        AuthContext(
            subject="replay-admin", username="replay.admin",
            roles=frozenset({"admin"}),
        ),
        ChatRequest(session_id=f"replay-{trace_id}", message=trace["prompt"]),
    )
    return response.model_dump(mode="json")


@router.post("/dev/evaluations/traces/{trace_id}/dataset", status_code=201)
async def promote_trace_to_dataset(
    trace_id: str, body: TracePromote, request: Request,
    user: AuthContext = Depends(require_dev_config),
) -> dict:
    repository = evaluation_center(request)
    trace = await repository.trace(trace_id)
    entry = await repository.add_entry(
        body.dataset_id,
        DatasetEntryCreate(
            inputs={"message": trace["prompt"]}, expected=body.expected,
            metadata={**body.metadata, "source_trace_id": trace_id},
        ),
        user.username,
    )
    await repository.resolve_flag(trace_id, user.username)
    return entry


@router.get("/dev/evaluations/traces/{trace_id}/export")
async def export_quality_trace(
    trace_id: str, request: Request,
    _user: AuthContext = Depends(require_dev_config),
) -> Response:
    trace = await evaluation_center(request).trace(trace_id)
    return Response(
        json.dumps(trace, indent=2, default=str), media_type="application/json",
    )


@router.get("/dev/evaluations/flags")
async def list_quality_flags(
    request: Request, _user: AuthContext = Depends(require_dev_config),
) -> list[dict]:
    return await evaluation_center(request).flags()


@router.post("/dev/evaluations/flags/{flag_id}/dismiss", status_code=204)
async def dismiss_quality_flag(
    flag_id: int, request: Request,
    user: AuthContext = Depends(require_dev_config),
) -> Response:
    await evaluation_center(request).dismiss_flag(flag_id, user.username)
    return Response(status_code=204)
