from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

EvaluationLayer = Literal["router", "skill", "mcp"]
EvaluationStatus = Literal["queued", "running", "passed", "failed", "error"]


class DatasetCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    kind: Literal["router", "skill", "mcp", "flagged"]
    description: str = Field(default="", max_length=2000)


class DatasetEntryCreate(BaseModel):
    inputs: dict[str, Any]
    expected: dict[str, Any] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)


class DatasetSummary(BaseModel):
    id: int
    name: str
    kind: str
    description: str
    version: int
    entry_count: int
    archived: bool
    langsmith_status: str
    updated_at: datetime


class QualityOverview(BaseModel):
    total_evaluations: int = 0
    total_cases: int = 0
    active_baseline: str | None = None
    router_accuracy: float = 0
    skill_accuracy: float = 0
    mcp_accuracy: float = 0
    dataset_count: int = 0
    flagged_responses: int = 0
    average_duration_ms: float = 0
    langsmith_status: str = "not_configured"
    warnings: list[str] = Field(default_factory=list)


class FeedbackCreate(BaseModel):
    rating: Literal["up", "down", "flag"]
    reason: str = Field(default="", max_length=2000)


class TracePromote(BaseModel):
    dataset_id: int
    expected: dict[str, Any] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)


class EvaluationRunCreate(BaseModel):
    layers: list[EvaluationLayer] = Field(
        default_factory=lambda: ["router", "skill", "mcp"],
    )
    create_baseline: bool = False


class DatasetImport(BaseModel):
    format: Literal["json", "csv"] = "json"
    content: str
