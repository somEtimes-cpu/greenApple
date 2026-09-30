import os
import subprocess
import sys
from collections.abc import Mapping

import pytest
from pydantic import SecretStr, ValidationError
from sqlalchemy import event

from app.provisioning.settings import ProvisioningSettings, make_engine


def settings(**changes: object) -> ProvisioningSettings:
    values: dict[str, object] = {
        "database_url": SecretStr(
            "postgresql+psycopg://user:private-sentinel@localhost/pei_settings_test"
        ),
        "default_ledger_timezone": "America/Chicago",
    }
    return ProvisioningSettings.model_validate({**values, **changes})


def test_required_provisioning_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("DEFAULT_LEDGER_TIMEZONE", raising=False)
    with pytest.raises(ValueError):
        ProvisioningSettings.from_environment()
    monkeypatch.setenv(
        "DATABASE_URL", "postgresql+psycopg://localhost/pei_settings_test"
    )
    with pytest.raises(ValueError):
        ProvisioningSettings.from_environment()
    monkeypatch.setenv("DEFAULT_LEDGER_TIMEZONE", "America/Chicago")
    assert (
        ProvisioningSettings.from_environment().default_ledger_timezone
        == "America/Chicago"
    )
    monkeypatch.delenv("DATABASE_URL")
    with pytest.raises(ValueError):
        ProvisioningSettings.from_environment()


@pytest.mark.parametrize(
    "zone",
    [
        "",
        " ",
        "x" * 65,
        " UTC",
        "UTC ",
        "private-sentinel",
        "/etc/passwd",
        "../UTC",
        "localtime",
        "posix/UTC",
        "right/UTC",
    ],
)
def test_invalid_default_timezone(zone: str) -> None:
    with pytest.raises(ValidationError) as error:
        settings(default_ledger_timezone=zone)
    assert "private-sentinel" not in str(error.value)


def test_missing_timezone_sources_fail_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.provisioning.settings.available_timezones", lambda: set())
    with pytest.raises(ValueError):
        settings()


@pytest.mark.parametrize(
    "url",
    [
        "private-sentinel",
        "sqlite:///private-sentinel",
        "postgresql://user:private-sentinel@localhost/test",
        "postgresql+psycopg://localhost/",
    ],
)
def test_invalid_database_configuration_is_private(url: str) -> None:
    with pytest.raises(ValueError) as error:
        make_engine(settings(database_url=SecretStr(url)))
    assert "private-sentinel" not in str(error.value)


def test_engine_policy_is_lazy_and_private() -> None:
    engine = make_engine(settings())
    try:
        assert engine.dialect.driver == "psycopg"
        assert engine.hide_parameters and not engine.echo
        assert engine.pool.timeout() == 5  # type: ignore[attr-defined]
        assert engine.get_execution_options() == {}

        @event.listens_for(engine, "do_connect")
        def inspect_connection_policy(
            dialect: object, record: object, args: object, kwargs: dict[str, object]
        ) -> None:
            assert kwargs["connect_timeout"] == 5
            assert kwargs["options"] == "-c timezone=UTC"
            raise RuntimeError("Connection policy inspected without network")

        with pytest.raises(RuntimeError, match="Connection policy inspected"):
            engine.connect()
    finally:
        engine.dispose()


def test_packaged_timezone_data_without_platform_paths() -> None:
    environment: Mapping[str, str] = {**os.environ, "PYTHONTZPATH": ""}
    subprocess.run(
        [
            sys.executable,
            "-c",
            """
from importlib import metadata
from datetime import datetime, timedelta
import zoneinfo
assert "tzdata==2026.4" in metadata.requires("personal-expense-intelligence-backend")
assert metadata.version("tzdata") == "2026.4"
assert zoneinfo.TZPATH == ()
assert "America/Chicago" in zoneinfo.available_timezones()
chicago = zoneinfo.ZoneInfo("America/Chicago")
assert datetime(2026, 1, 15, tzinfo=chicago).utcoffset() == timedelta(hours=-6)
assert datetime(2026, 7, 15, tzinfo=chicago).utcoffset() == timedelta(hours=-5)
""",
        ],
        env=environment,
        check=True,
        capture_output=True,
    )
