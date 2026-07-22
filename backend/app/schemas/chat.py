from typing import Optional

from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=200)
    message: str = Field(min_length=1, max_length=8000)
    customer_context: Optional[str] = Field(default=None, max_length=200)


class ChatResponse(BaseModel):
    answer: str
    citations: list[str] = Field(default_factory=list)
    tool_calls: list[str] = Field(default_factory=list)
    trace_id: str
    allowed_actions: list[str] = Field(default_factory=list)
