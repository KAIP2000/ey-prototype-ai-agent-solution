from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class NextActionCreate(BaseModel):
    issue_id: int
    recommendation: str = Field(min_length=1, max_length=4000)


class NextAction(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    issue_id: int
    recommendation: str
    created_by: str
    created_at: datetime | None = None
