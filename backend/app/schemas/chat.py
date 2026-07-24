from typing import Any, Optional

from pydantic import BaseModel, Field

from app.schemas.approval import ApprovalRequest


class ChatRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=200)
    message: str = Field(min_length=1, max_length=8000)
    customer_context: Optional[str] = Field(default=None, max_length=200)


class ChatResponse(BaseModel):
    answer: str
    citations: list[str] = Field(default_factory=list)
    planned_tools: list[str] = Field(default_factory=list)
    tool_calls: list[str] = Field(default_factory=list)
    trace_id: str
    allowed_actions: list[str] = Field(default_factory=list)
    skill_name: str | None = None
    structured_result: dict[str, Any] | None = None
    execution_id: int | None = None
    duration_ms: int | None = None
    approval: ApprovalRequest | None = None
