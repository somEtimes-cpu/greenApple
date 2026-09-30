import os
from typing import Self
from zoneinfo import ZoneInfo, available_timezones

from pydantic import BaseModel, ConfigDict, SecretStr, field_validator
from sqlalchemy import Engine, create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError


def validate_timezone(value: str) -> str:
    if (
        not value
        or len(value) > 64
        or value != value.strip()
        or value.startswith(("/", "posix/", "right/"))
        or ".." in value.split("/")
        or value == "localtime"
        or value not in available_timezones()
    ):
        raise ValueError("Invalid ledger timezone")
    try:
        ZoneInfo(value)
    except (ValueError, KeyError):
        raise ValueError("Invalid ledger timezone") from None
    return value


class ProvisioningSettings(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True, hide_input_in_errors=True)

    database_url: SecretStr
    default_ledger_timezone: str

    _timezone = field_validator("default_ledger_timezone")(validate_timezone)

    @classmethod
    def from_environment(cls) -> Self:
        try:
            return cls(
                database_url=SecretStr(os.environ["DATABASE_URL"]),
                default_ledger_timezone=os.environ["DEFAULT_LEDGER_TIMEZONE"],
            )
        except (KeyError, ValueError):
            raise ValueError("Invalid provisioning configuration") from None


def make_engine(settings: ProvisioningSettings) -> Engine:
    try:
        url = make_url(settings.database_url.get_secret_value())
        if url.drivername != "postgresql+psycopg" or not url.database:
            raise ValueError
        return create_engine(
            url,
            isolation_level="READ COMMITTED",
            hide_parameters=True,
            echo=False,
            pool_timeout=5,
            connect_args={"connect_timeout": 5, "options": "-c timezone=UTC"},
        )
    except (ValueError, TypeError, ArgumentError):
        raise ValueError("Invalid provisioning database configuration") from None
