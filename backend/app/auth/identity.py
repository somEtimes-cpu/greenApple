from datetime import UTC, datetime
from typing import Literal, Protocol

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator


class ExternalIdentity(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    issuer: str
    subject: str = Field(min_length=1, max_length=255)
    expires_at: AwareDatetime
    # Last time a credential was presented; a token refresh does not move it.
    authenticated_at: AwareDatetime | None = None
    assurance_level: Literal["aal1", "aal2"] = "aal1"
    email: str | None = Field(default=None, max_length=320)
    email_verified: bool = False
    display_name: str | None = Field(default=None, max_length=255)

    @field_validator("subject")
    @classmethod
    def nonblank_subject(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("subject must not be blank")
        return value

    @field_validator("expires_at")
    @classmethod
    def utc_expiration(cls, value: datetime) -> datetime:
        return value.astimezone(UTC)


class IdentityVerifier(Protocol):
    async def verify(self, bearer_token: str) -> ExternalIdentity: ...


class AuthenticationError(Exception):
    def __init__(
        self,
        code: Literal[
            "authentication_required",
            "invalid_request",
            "invalid_token",
            "mfa_required",
        ] = "invalid_token",
    ) -> None:
        self.code = code
        super().__init__(code)


class IdentityProviderUnavailable(Exception):
    def __init__(self, retry_after_seconds: int) -> None:
        self.retry_after_seconds = retry_after_seconds
        super().__init__("identity_provider_unavailable")


def require_aal2(identity: ExternalIdentity) -> None:
    if identity.assurance_level != "aal2":
        raise AuthenticationError("mfa_required")
