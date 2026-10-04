"""Explicit mandatory acceptance entry point, outside the portable test glob."""

import json
import os
import socket
import stat
import threading
from collections.abc import Callable
from contextlib import AbstractContextManager, ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import httpx
import uvicorn
from acceptance_process import assert_browser_artifacts_private, run_acceptance_command
from conftest import SigningKey
from fastapi import FastAPI
from sqlalchemy import Engine, func, select
from tenant_support import TenantScenario
from test_ledger_access_http import add_ledger_probes

from app.auth.settings import AuthSettings
from app.main import create_app
from app.models import Category, Ledger, LedgerMembership, User
from app.provisioning.settings import ProvisioningSettings

if not os.environ.get("PEI_TEST_DATABASE_URL"):
    raise RuntimeError("Browser backend acceptance requires a guarded test database")

PRIVATE_PASSWORD = "synthetic-password-private-sentinel"


def test_browser_failure_output_and_artifacts_are_private(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[2]
    private = PRIVATE_PASSWORD
    with TemporaryDirectory(prefix="browser-privacy-", dir=tmp_path) as storage:
        result = run_acceptance_command(
            [
                "pnpm",
                "--filter",
                "frontend",
                "exec",
                "playwright",
                "test",
                "--config",
                "playwright.privacy.config.ts",
                "--output",
                storage,
            ],
            cwd=root,
            env=dict(os.environ),
        )
        output = result.stdout + result.stderr
        if private in output:
            raise AssertionError("Browser failure output must remain private")
        if result.returncode == 0 or '"failed":6' not in output:
            raise AssertionError("All privacy controls must fail in both viewports")
        assert_browser_artifacts_private(Path(storage), [private])


def test_browser_backend_session_flow(
    tmp_path: Path,
    auth_settings: AuthSettings,
    provisioning_settings: ProvisioningSettings,
    provisioning_engine: Engine,
    signing_keys: list[SigningKey],
    wall_clock: list[float],
    token_for: Callable[..., str],
    tenant_scenario: Callable[[], AbstractContextManager[TenantScenario]],
) -> None:
    root = Path(__file__).resolve().parents[2]
    production = create_app(
        auth_settings=auth_settings, provisioning_settings=provisioning_settings
    )
    assert not any("/_test/" in path for path in production.openapi()["paths"])
    app = create_app(
        auth_settings=auth_settings,
        provisioning_settings=provisioning_settings,
        auth_transport=httpx.MockTransport(
            lambda _: httpx.Response(200, json={"keys": [signing_keys[0].jwk()]})
        ),
    )
    probes = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)
    add_ledger_probes(probes)
    app.include_router(probes.router, prefix="/api/v1")
    ready = threading.Event()

    class ReadyServer(uvicorn.Server):
        async def startup(self, sockets: list[socket.socket] | None = None) -> None:
            await super().startup(sockets)
            if self.started:
                ready.set()

    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    origin = f"http://127.0.0.1:{listener.getsockname()[1]}"
    server = ReadyServer(uvicorn.Config(app, log_level="critical", access_log=False))
    thread = threading.Thread(
        target=server.run, kwargs={"sockets": [listener]}, daemon=True
    )
    private_file = tmp_path / "signed-synthetic-actors.json"
    output_storage = TemporaryDirectory(prefix="browser-output-", dir=tmp_path)
    subjects: list[str] = []
    private_values: list[str] = [PRIVATE_PASSWORD]
    thread.start()
    try:
        assert ready.wait(10), "Test API readiness failed"
        with ExitStack() as ownership:
            scenario = ownership.enter_context(tenant_scenario())
            projects: dict[str, Any] = {}
            for project in ("desktop-chromium", "mobile-chromium"):
                actors = []
                for label in ("a", "b"):
                    subject = ownership.enter_context(
                        scenario.reserve_personal_provisioning()
                    )
                    subjects.append(subject)
                    token = token_for(
                        subject=subject,
                        email="same@example.invalid",
                        display_name="Same",
                    )
                    private_values.extend([token, f"synthetic-refresh-{subject}-1"])
                    actors.append(
                        {
                            "id": subject,
                            "email": "same@example.invalid",
                            "loginEmail": f"{label}@example.invalid",
                            "displayName": "Same",
                            "ledgerId": "00000000-0000-4000-8000-000000000001",
                            "ledgerName": "Personal",
                            "accessToken": token,
                            "expiresAt": int(wall_clock[0]) + 3600,
                        }
                    )
                pair = scenario.commit_pair(shared_roles=("viewer", "editor"))
                projects[project] = {
                    "actors": actors,
                    "roles": {
                        "token": token_for(subject=pair.a.subject),
                        "editorToken": token_for(subject=pair.b.subject),
                        "shared": str(pair.shared_ledger_id),
                        "owned": str(pair.a.ledger_id),
                        "foreign": str(pair.b.ledger_id),
                    },
                }
                private_values.extend(
                    [
                        projects[project]["roles"]["token"],
                        projects[project]["roles"]["editorToken"],
                    ]
                )
            with provisioning_engine.connect() as connection:
                absent = (
                    connection.scalar(
                        select(func.count())
                        .select_from(User)
                        .where(User.auth_subject.in_(subjects))
                    )
                    == 0
                )
            assert absent, "Browser subjects must be absent before first login"
            fixture = {
                "provider": auth_settings.issuer.removesuffix("/auth/v1"),
                "backend": origin,
                "clock": int(wall_clock[0]) * 1000,
                "projects": projects,
            }
            descriptor = os.open(
                private_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600
            )
            with os.fdopen(descriptor, "w") as stream:
                json.dump(fixture, stream)
            if os.name == "posix":
                assert stat.S_IMODE(private_file.stat().st_mode) & 0o077 == 0
            publishable_key = "sb_publishable_synthetic_test_only"
            environment: dict[str, str] = {
                **os.environ,
                "NEXT_PUBLIC_SUPABASE_URL": auth_settings.issuer.removesuffix(
                    "/auth/v1"
                ),
                "NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY": publishable_key,
                "PEI_BACKEND_ORIGIN": origin,
                "PEI_BROWSER_FIXTURE_PATH": str(private_file),
                "NEXT_TELEMETRY_DISABLED": "1",
            }
            commands = [
                ["pnpm", "--filter", "frontend", "build"],
                [
                    "pnpm",
                    "--filter",
                    "frontend",
                    "exec",
                    "playwright",
                    "test",
                    "--config",
                    "playwright.backend.config.ts",
                    "--output",
                    output_storage.name,
                ],
                [
                    "pnpm",
                    "--filter",
                    "frontend",
                    "exec",
                    "vitest",
                    "run",
                    "tests/unit/role-authority.test.tsx",
                ],
            ]
            for command in commands:
                result = run_acceptance_command(
                    command,
                    cwd=root,
                    env=environment,
                )
                output = result.stdout + result.stderr
                if "playwright" in command:
                    assert_browser_artifacts_private(
                        Path(output_storage.name), private_values
                    )
                assert all(value not in output for value in private_values), (
                    "Acceptance output must be credential-free"
                )
                for line in output.splitlines():
                    if line.startswith("Browser acceptance:") or line.startswith(
                        "browser_acceptance_failed"
                    ):
                        print(line)
                if result.returncode != 0:
                    # Do not let pytest's assertion rewriting render the
                    # CompletedProcess (and its captured child output).
                    raise AssertionError("Frontend backend acceptance child failed")
            with provisioning_engine.connect() as connection:
                for subject in subjects:
                    user_ids = list(
                        connection.scalars(
                            select(User.id).where(User.auth_subject == subject)
                        )
                    )
                    assert len(user_ids) == 1
                    memberships = connection.execute(
                        select(LedgerMembership.ledger_id, LedgerMembership.role).where(
                            LedgerMembership.user_id == user_ids[0]
                        )
                    ).all()
                    assert len(memberships) == 1 and memberships[0].role == "owner"
                    ledger = connection.execute(
                        select(
                            Ledger.name, Ledger.timezone, Ledger.base_currency
                        ).where(Ledger.id == memberships[0].ledger_id)
                    ).one()
                    assert ledger == ("Personal", "America/Chicago", "USD")
                    assert (
                        connection.scalar(
                            select(func.count())
                            .select_from(Category)
                            .where(Category.ledger_id == memberships[0].ledger_id)
                        )
                        == 21
                    )
    finally:
        try:
            private_file.unlink(missing_ok=True)
            server.should_exit = True
            thread.join(5)
            if thread.is_alive():
                server.force_exit = True
                thread.join(5)
            listener.close()
            assert not private_file.exists(), "Private fixture deletion failed"
            assert not thread.is_alive(), "Test API shutdown failed"
        finally:
            # Remove even crash/timeout leftovers independently of API teardown.
            output_storage.cleanup()
