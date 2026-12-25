import uuid
from typing import Literal

from pydantic import BaseModel, Field, field_validator


class LoginRequest(BaseModel):
    # Sem validação de formato de e-mail no login: qualquer entrada inválida resulta no mesmo
    # erro genérico de credenciais.
    email: str = Field(min_length=1, max_length=320)
    password: str = Field(min_length=1, max_length=1024)


class TokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"  # noqa: S105
    expires_in: int


class OrganizationSummary(BaseModel):
    id: uuid.UUID
    name: str
    slug: str


class RoleSummary(BaseModel):
    key: str
    name: str


class MeResponse(BaseModel):
    id: uuid.UUID
    email: str
    full_name: str
    organization: OrganizationSummary
    roles: list[RoleSummary]
    permissions: list[str]


class MessageResponse(BaseModel):
    message: str


class AuthConfigResponse(BaseModel):
    signup_enabled: bool
    dev_mailbox_url: str | None = None


class SignupRequest(BaseModel):
    full_name: str = Field(min_length=2, max_length=200)
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=1024)
    organization_name: str = Field(min_length=2, max_length=200)

    @field_validator("full_name", "organization_name")
    @classmethod
    def _strip(cls, value: str) -> str:
        value = " ".join(value.split())
        if len(value) < 2:
            raise ValueError("Informe ao menos 2 caracteres.")
        return value


class TokenRequest(BaseModel):
    token: str = Field(min_length=16, max_length=128)


class EmailRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)


class VerifyEmailResponse(BaseModel):
    status: Literal["verified", "already_verified"]
    email: str


class ResetPasswordRequest(BaseModel):
    token: str = Field(min_length=16, max_length=128)
    new_password: str = Field(min_length=1, max_length=1024)


class ResetTokenInfo(BaseModel):
    email: str


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=1024)
    new_password: str = Field(min_length=1, max_length=1024)
