from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

IssueStatus = Literal["open", "in_progress", "resolved", "closed"]
IssuePriority = Literal["low", "medium", "high", "critical"]


class Issue(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    customer_id: int
    title: str
    category: str
    status: IssueStatus
    priority: IssuePriority
    created_at: datetime


class IssueUpdate(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    issue_id: int
    update_text: str
    updated_by: str
    created_at: datetime


class IssueSummary(BaseModel):
    issue: Issue
    updates: list[IssueUpdate]
    latest_status: str


class IssueUpdateRequest(BaseModel):
    status: IssueStatus
    update_text: str = Field(min_length=1, max_length=4000)
