from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.account import CustomerContact, Product, Subscription
from app.schemas.approval import ApprovalRequest
from app.schemas.customer import Customer
from app.schemas.issue import Issue, IssueSummary
from app.schemas.next_action import NextAction


class SkillExecution(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    skill_name: str
    actor: str
    input: dict[str, Any] | None = None
    output: dict[str, Any] | None = None
    trace_id: str | None = None
    duration_ms: int | None = None
    created_at: datetime


class Customer360Result(BaseModel):
    customer: Customer
    contacts: list[CustomerContact]
    products: list[Product]
    subscriptions: list[Subscription]
    open_issues: list[Issue]
    total_arr_usd: Decimal


class ExecutiveBriefingResult(BaseModel):
    customer: Customer
    talking_points: list[str]
    risks: list[str]
    key_contacts: list[CustomerContact]
    recommended_topics: list[str]


class HealthFactor(BaseModel):
    factor: str
    penalty: int = Field(ge=0, le=100)
    detail: str


class CustomerHealthResult(BaseModel):
    customer: Customer
    score: int = Field(ge=0, le=100)
    classification: Literal["green", "amber", "red"]
    factors: list[HealthFactor]
    recommendation: str


class IssueTriageResult(BaseModel):
    summary: IssueSummary
    next_actions: list[NextAction]
    recommendation: str
    estimated_priority: Literal["low", "medium", "high", "critical"]


class ApprovalSkillResult(BaseModel):
    approval: ApprovalRequest
    summary: str


class SkillRunResult(BaseModel):
    skill_name: str
    result: dict[str, Any]
    execution_id: int
    trace_id: str
    duration_ms: int
    citations: list[str] = Field(default_factory=list)
    tool_calls: list[str] = Field(default_factory=list)
