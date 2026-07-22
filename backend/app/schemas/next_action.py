from pydantic import BaseModel, Field


class NextActionCreate(BaseModel):
    issue_id: int
    recommendation: str = Field(min_length=1, max_length=4000)


class NextAction(BaseModel):
    id: int
    issue_id: int
    recommendation: str
    created_by: str

