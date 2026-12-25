import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator


class RoleOut(BaseModel):
    key: str
    name: str
    description: str


class MemberOut(BaseModel):
    id: uuid.UUID
    full_name: str
    email: str
    roles: list[RoleOut]
    # active: usando; invited: convite enviado (ainda vale); invite_expired: o link venceu;
    # inactive: desativado.
    status: Literal["active", "invited", "invite_expired", "inactive"]
    is_you: bool
    last_login_at: datetime | None
    invited_at: datetime | None
    invite_expires_at: datetime | None


class InviteRequest(BaseModel):
    full_name: str = Field(min_length=2, max_length=200)
    email: str = Field(min_length=3, max_length=320)
    role: str = Field(min_length=1, max_length=64)

    @field_validator("full_name")
    @classmethod
    def _name(cls, value: str) -> str:
        value = " ".join(value.split())
        if len(value) < 2:
            raise ValueError("Informe o nome da pessoa.")
        return value


class RoleChangeRequest(BaseModel):
    role: str = Field(min_length=1, max_length=64)
