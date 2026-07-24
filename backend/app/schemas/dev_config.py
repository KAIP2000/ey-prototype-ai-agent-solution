from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, HttpUrl, model_validator


class PromptConfiguration(BaseModel):
    global_system: str = Field(default="", max_length=20_000)
    skill_templates: dict[str, str] = Field(default_factory=dict)


class ModelConfiguration(BaseModel):
    provider: Literal["gemini"] = "gemini"
    enabled: bool = False
    model: str = Field(default="", max_length=200)
    temperature: float = Field(default=0.2, ge=0, le=2)
    max_output_tokens: int = Field(default=2048, ge=64, le=65_536)
    secret_ref: str | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def enabled_model_is_complete(self) -> "ModelConfiguration":
        if self.enabled and (not self.model.strip() or not self.secret_ref):
            raise ValueError("Enabled model configuration requires model and secret_ref")
        return self


class SkillConfiguration(BaseModel):
    enabled: bool = True
    description: str = Field(default="", max_length=2_000)
    trigger_patterns: list[str] = Field(default_factory=list, max_length=20)
    prompt_template: str = Field(default="", max_length=20_000)
    allowed_tools: list[str] = Field(default_factory=list)


class MCPServerConfiguration(BaseModel):
    enabled: bool = True
    url: HttpUrl
    timeout_seconds: float = Field(default=30, ge=1, le=120)
    secret_ref: str | None = Field(default=None, max_length=200)


class ToolConfiguration(BaseModel):
    enabled: bool = True
    timeout_seconds: float = Field(default=30, ge=1, le=120)
    defaults: dict[str, Any] = Field(default_factory=dict)
    skills: list[str] = Field(default_factory=list)


class RuntimeConfiguration(BaseModel):
    prompts: PromptConfiguration = Field(default_factory=PromptConfiguration)
    model: ModelConfiguration = Field(default_factory=ModelConfiguration)
    skills: dict[str, SkillConfiguration]
    mcp_servers: dict[str, MCPServerConfiguration]
    tools: dict[str, ToolConfiguration]


VersionStatus = Literal[
    "active", "draft", "submitted", "eligible", "failed", "superseded",
]
EvaluationStatus = Literal["queued", "running", "passed", "failed", "error"]


class ConfigurationVersion(BaseModel):
    id: int
    version: int
    status: VersionStatus
    revision: int
    parent_version_id: int | None = None
    evaluated_baseline_id: int | None = None
    configuration: RuntimeConfiguration
    created_by: str
    created_at: datetime
    updated_at: datetime


class CandidateCreate(BaseModel):
    name: str | None = Field(default=None, max_length=200)


class CandidateUpdate(BaseModel):
    revision: int = Field(ge=1)
    configuration: RuntimeConfiguration


class ConfigurationDiff(BaseModel):
    changed_sections: list[str]
    changes: list[dict[str, Any]]


class EvaluationRun(BaseModel):
    id: int
    candidate_version_id: int
    baseline_version_id: int
    status: EvaluationStatus
    results: dict[str, Any] | None = None
    created_by: str
    created_at: datetime
    started_at: datetime | None = None
    completed_at: datetime | None = None


class CandidateDetail(BaseModel):
    candidate: ConfigurationVersion
    baseline: ConfigurationVersion
    diff: ConfigurationDiff
    evaluation: EvaluationRun | None = None


class PromotionResult(BaseModel):
    previous_version_id: int
    active_version: ConfigurationVersion
    evaluation_id: int
    promoted_by: str
    promoted_at: datetime


class HumanActionTotals(BaseModel):
    emails_sent: int = 0
    escalations_initiated: int = 0
    rejected: int = 0
    changes_requested: int = 0


class HumanActionEvent(BaseModel):
    approval_id: int
    skill_name: Literal["customer_outreach_approval", "escalation_approval"]
    kind: Literal["customer_outreach", "escalation"]
    action: Literal["approve", "reject", "request_changes"]
    outcome: Literal[
        "email_sent", "escalation_initiated", "rejected", "changes_requested",
    ]
    customer_id: int
    customer_name: str
    requested_by: str
    acted_by: str
    occurred_at: datetime
    recipient: str | None = None
    subject: str | None = None
    risk_level: str | None = None


class HumanActionOverview(BaseModel):
    totals: HumanActionTotals = Field(default_factory=HumanActionTotals)
    recent: list[HumanActionEvent] = Field(default_factory=list)


class DevOverview(BaseModel):
    active_version: ConfigurationVersion
    secret_refs: list[str] = Field(default_factory=list)
    pending_candidates: int
    evaluation_pass_rate: float
    latest_latency_delta_percent: float | None = None
    runtime_errors: int = 0
    skill_usage: list[dict[str, Any]] = Field(default_factory=list)
    human_actions: HumanActionOverview = Field(default_factory=HumanActionOverview)
    recent_audit: list[dict[str, Any]] = Field(default_factory=list)
    recent_promotions: list[dict[str, Any]] = Field(default_factory=list)
