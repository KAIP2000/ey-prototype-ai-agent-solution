from typing import FrozenSet, Optional

from pydantic import BaseModel, Field


class AuthContext(BaseModel):
    """Normalized identity used by routes, tools, and audit events."""

    subject: str
    username: str
    email: Optional[str] = None
    roles: FrozenSet[str] = Field(default_factory=frozenset)

    @property
    def is_authenticated(self) -> bool:
        return bool(self.subject)
