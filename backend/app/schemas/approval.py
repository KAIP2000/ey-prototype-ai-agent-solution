from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

ApprovalKind = Literal["customer_outreach", "escalation"]
ApprovalStatus = Literal["pending", "approved", "rejected", "changes_requested"]
ApprovalAction = Literal["approve", "reject", "request_changes", "edit"]


class ApprovalRequest(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    kind: ApprovalKind
    customer_id: int
    created_by: str
    payload: dict[str, Any]
    status: ApprovalStatus
    reviewed_by: str | None = None
    review_note: str | None = None
    created_at: datetime
    updated_at: datetime


class ApprovalTransition(BaseModel):
    action: ApprovalAction
    review_note: str | None = Field(default=None, max_length=4000)
    payload: dict[str, Any] | None = None

    @model_validator(mode="after")
    def validate_action_fields(self):
        if self.action in {"reject", "request_changes"} and not (self.review_note or "").strip():
            raise ValueError("review_note is required when rejecting or requesting changes")
        if self.action == "edit" and self.payload is None:
            raise ValueError("payload is required when editing")
        return self
