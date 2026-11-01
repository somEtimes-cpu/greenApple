import os
import re
from typing import Literal, Self
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, model_validator


class AuthSettings(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    provider: Literal["supabase"]
    issuer: str
    audience: str = Field(min_length=1)
    jwks_url: str
    allowed_algorithms: frozenset[str] = frozenset({"ES256", "RS256"})
    require_aal2_for_enrolled: bool = True
    clock_skew_seconds: int = Field(default=30, ge=0, le=60)
    jwks_ttl_seconds: int = Field(default=300, ge=30, le=600)
    jwks_refresh_cooldown_seconds: int = Field(default=30, ge=5, le=60)
    jwks_connect_timeout_seconds: float = Field(
        default=2, gt=0, le=10, allow_inf_nan=False
    )
    jwks_timeout_seconds: float = Field(default=5, gt=0, le=10, allow_inf_nan=False)

    @model_validator(mode="after")
    def validate_policy(self) -> Self:
        for value in (self.issuer, self.jwks_url):
            url = urlsplit(value)
            if (
                url.scheme != "https"
                or not url.hostname
                or url.username is not None
                or url.password is not None
                or "?" in value
                or "#" in value
                or any(c.isspace() or ord(c) < 32 for c in value)
                or "\\" in value
            ):
                raise ValueError("invalid auth URL")
            _ = url.port  # Reject malformed/out-of-range ports at initialization.
        if (
            not self.issuer.endswith("/auth/v1")
            or self.jwks_url != self.issuer + "/.well-known/jwks.json"
            or not self.audience.strip()
            or not self.allowed_algorithms
            or not self.allowed_algorithms <= {"ES256", "RS256"}
            or self.jwks_refresh_cooldown_seconds > self.jwks_ttl_seconds
            or self.jwks_connect_timeout_seconds > self.jwks_timeout_seconds
        ):
            raise ValueError("invalid auth policy")
        return self

    @classmethod
    def from_environment(cls) -> Self:
        values: dict[str, object] = {}
        for name in cls.model_fields:
            raw = os.environ.get(f"AUTH_{name.upper()}")
            if raw is None:
                continue
            if name == "allowed_algorithms":
                values[name] = frozenset(raw.split(","))
            elif name == "require_aal2_for_enrolled":
                if raw.lower() not in {"true", "false"}:
                    raise ValueError("invalid boolean auth setting")
                values[name] = raw.lower() == "true"
            elif name.endswith("_seconds"):
                if not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", raw):
                    raise ValueError("invalid numeric auth setting")
                values[name] = float(raw) if "timeout" in name else int(raw)
            else:
                values[name] = raw
        return cls.model_validate(values)
