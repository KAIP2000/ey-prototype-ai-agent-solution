from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class EscalationSummary(BaseModel):
    executive_summary: str = Field(min_length=1)
    risk_level: Literal["low", "medium", "high", "critical"]
    recommended_next_action: str = Field(min_length=1)
    missing_information: list[str]
