from fastapi import APIRouter, Depends, HTTPException, Request

from app.agents.runtime import AcmeAgent
from app.api.dependencies import require_issue_write, require_next_action_write, require_read
from app.auth.context import AuthContext
from app.db.in_memory import NotFoundError
from app.health import dependency_health
from app.schemas.chat import ChatRequest, ChatResponse
from app.schemas.customer import Customer
from app.schemas.issue import Issue, IssueSummary, IssueUpdateRequest
from app.schemas.next_action import NextAction, NextActionCreate
from app.tools.gateway import AcmeToolGateway

router = APIRouter(prefix="/api")


def gateway(request: Request) -> AcmeToolGateway:
    return request.app.state.gateway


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


@router.post("/chat", response_model=ChatResponse)
async def chat(body: ChatRequest, request: Request, user: AuthContext = Depends(require_read)) -> ChatResponse:
    return await request.app.state.agent.chat(user, body)
