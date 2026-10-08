"""Private test-instance instrumentation; production identity and writes stay real.

PYTEST_DONT_REWRITE
"""

import json
import logging
import os
import re
import secrets
import socket
import stat
import threading
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from uuid import UUID

import anyio
import httpx
import pytest
import uvicorn
from _pytest.logging import LogCaptureHandler
from _pytest.outcomes import Failed
from acceptance_process import assert_browser_artifacts_private, run_acceptance_command
from fastapi import FastAPI
from starlette.responses import JSONResponse
from starlette.types import Message, Receive, Scope, Send
from transaction_api_support import (
    AggregateSetup,
    CreationWitness,
    observe_mutation,
    snapshot_aggregate_database,
)
from transaction_api_support import _prepare as prepare_aggregate

from app.main import create_app

_MUTATION = re.compile(
    r"/api/v1/ledgers/([0-9a-f-]{36})/transactions"
    r"(?:/([0-9a-f-]{36})(/void)?)?"
)


class FinancialWrapper:
    def __init__(self, app: FastAPI, actors: dict[str, UUID]) -> None:
        self.app, self.actors = app, actors
        self.secret = secrets.token_urlsafe(32)
        self.witnesses: list[CreationWitness] = []
        self.active = 0
        self.held, self.release = threading.Event(), threading.Event()
        self._condition = threading.Condition()
        self._hold = False
        self.control: Callable[[str], JSONResponse] | None = None

    def __repr__(self) -> str:
        return "<private real-app financial observation wrapper>"

    def hold_next(self) -> None:
        with self._condition:
            self.held.clear()
            self.release.clear()
            self._hold = True

    def wait_idle(self) -> None:
        with self._condition:
            if not self._condition.wait_for(lambda: self.active == 0, timeout=10):
                raise ValueError("Actual application workers have not finished")

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = dict(scope["headers"])
        path, method = scope["path"], scope["method"]
        if path.startswith("/api/v1/_financial/"):
            response = JSONResponse({"error": "unavailable"}, status_code=404)
            if (
                secrets.compare_digest(
                    headers.get(b"x-financial-control", b""), self.secret.encode()
                )
                and method == "POST"
            ):
                if self.control is not None:
                    response = self.control(path)
                elif path == "/api/v1/_financial/desktop-chromium/release":
                    self.release.set()
                    response = JSONResponse({"released": True})
            await response(scope, receive, send)
            return
        actor = self.actors.get(headers.get(b"authorization", b"").decode())
        match = _MUTATION.fullmatch(path)
        mutation = (
            actor is not None
            and match is not None
            and (
                (method == "POST" and match[2] is None)
                or (method == "PATCH" and match[2] is not None and match[3] is None)
                or (method == "POST" and match[3] == "/void")
            )
        )
        with self._condition:
            self.active += 1
            hold = mutation and self._hold
            if mutation:
                self._hold = False

        async def observed_send(message: Message) -> None:
            if hold and message["type"] == "http.response.start":
                self.held.set()
                if not await anyio.to_thread.run_sync(lambda: self.release.wait(20)):
                    raise RuntimeError("Owned response gate timed out")
            await send(message)

        try:
            # A cancelled/disconnected client cannot release hooks around a live worker.
            with anyio.CancelScope(shield=True):
                if mutation and match is not None and actor is not None:
                    with observe_mutation(
                        self.app.state.provisioning_engine
                    ) as witness:
                        witness.expect_identity(
                            ledger_id=UUID(match[1]),
                            user_id=actor,
                            transaction_id=UUID(match[2]) if match[2] else None,
                            event_type="transaction.voided"
                            if match[3]
                            else (
                                "transaction.updated"
                                if method == "PATCH"
                                else "transaction.created"
                            ),
                        )
                        try:
                            await self.app(scope, receive, observed_send)
                        finally:
                            self.witnesses.append(witness)
                else:
                    await self.app(scope, receive, observed_send)
        finally:
            with self._condition:
                self.active -= 1
                self._condition.notify_all()


class FinancialBrowserSetup:
    def __repr__(self) -> str:
        return "<redacted financial browser setup>"

    def __init__(self, aggregate: AggregateSetup) -> None:
        self.aggregate = aggregate
        self._stack = ExitStack()
        self._reconciled = 0

    def start(self, request: pytest.FixtureRequest) -> None:
        self.settings = request.getfixturevalue("auth_settings")
        keys = request.getfixturevalue("signing_keys")
        self.clock = int(request.getfixturevalue("wall_clock")[0]) * 1000
        self.app = create_app(
            auth_settings=self.settings,
            provisioning_settings=request.getfixturevalue("provisioning_settings"),
            auth_transport=httpx.MockTransport(
                lambda _: httpx.Response(200, json={"keys": [keys[0].jwk()]})
            ),
        )
        self.tokens = {
            label: self.aggregate.token_for(subject=tenant.subject)
            for label, tenant in (
                ("a", self.aggregate.pair.a),
                ("b", self.aggregate.pair.b),
            )
        }
        self.wrapper = FinancialWrapper(
            self.app,
            {
                f"Bearer {self.tokens[label]}": tenant.user_id
                for label, tenant in (
                    ("a", self.aggregate.pair.a),
                    ("b", self.aggregate.pair.b),
                )
            },
        )
        self.storage = self._stack.enter_context(
            TemporaryDirectory(prefix="pei-financial-")
        )
        self.fixture_file = Path(self.storage) / "actors.json"
        self.output_dir = Path(self.storage) / "output"
        self.private_values = list(self.tokens.values())
        self.projects: dict[str, Any] = {}
        ready = threading.Event()

        class ReadyServer(uvicorn.Server):
            async def startup(self, sockets: list[socket.socket] | None = None) -> None:
                await super().startup(sockets)
                if self.started:
                    ready.set()

        listener = socket.socket()
        self._stack.callback(listener.close)
        try:
            listener.bind(("127.0.0.1", 0))
            self.origin = f"http://127.0.0.1:{listener.getsockname()[1]}"
            self.server = ReadyServer(
                uvicorn.Config(
                    self.wrapper,
                    log_level="critical",
                    access_log=False,
                )
            )
            self.thread = threading.Thread(
                target=self.server.run,
                kwargs={"sockets": [listener]},
                daemon=True,
            )
            self.thread.start()
            if not ready.wait(10):
                raise RuntimeError("Owned financial API readiness failed")
            self.client = self._stack.enter_context(
                httpx.Client(
                    base_url=self.origin,
                    timeout=30,
                    trust_env=False,
                )
            )
        except BaseException:
            raise

    def path(self, target: UUID | None = None, *, actor: str = "a") -> str:
        tenant = self.aggregate.pair.a if actor == "a" else self.aggregate.pair.b
        return f"/api/v1/ledgers/{tenant.ledger_id}/transactions" + (
            f"/{target}" if target else ""
        )

    def purchase(self) -> dict[str, Any]:
        return {
            "direction": "outflow",
            "transaction_kind": "purchase",
            "amount": "0.3000",
            "currency": "USD",
            "occurred_on": "2026-10-08",
            "notes": "private-financial-note-sentinel",
            "allocations": [
                {
                    "category_id": str(self.aggregate.categories["a"][0]),
                    "amount": "0.3000",
                }
            ],
        }

    def call(
        self,
        method: str,
        path: str,
        *,
        token: str | None = None,
        actor: str = "a",
        **kwargs: Any,
    ) -> httpx.Response:
        bearer = token if token is not None else self.tokens[actor]
        response = self.client.request(
            method,
            path,
            headers={"Authorization": f"Bearer {bearer}"},
            **kwargs,
        )
        self.wrapper.wait_idle()
        return response

    def snapshot(self) -> Any:
        return snapshot_aggregate_database(self.aggregate.engine)

    def reconcile(self) -> None:
        if self.wrapper.active:
            raise ValueError("Cannot reconcile while actual application workers run")
        pending = tuple(self.wrapper.witnesses[self._reconciled :])
        self.aggregate.ownership.reconcile_batch(pending)
        self._reconciled = len(self.wrapper.witnesses)

    def stop(self) -> None:
        self.wrapper.release.set()
        self.server.should_exit = True
        if self.thread.ident is not None:
            self.thread.join(10)
            if self.thread.is_alive():
                raise ValueError("Actual financial API worker shutdown failed")
        self.wrapper.wait_idle()
        self.reconcile()

    def close(self) -> None:
        if hasattr(self, "thread"):
            self.stop()
        # Financial deletion is unreachable until actual workers and hooks finish.
        try:
            self._stack.close()
        finally:
            self.aggregate._stack.close()

    def run_browser(self) -> None:
        root = Path(__file__).resolve().parents[2]
        fixture = {
            "provider": self.settings.issuer.removesuffix("/auth/v1"),
            "clock": self.clock,
            "projects": self.projects,
            "control": self.wrapper.secret,
        }
        fd = os.open(self.fixture_file, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "w") as stream:
            json.dump(fixture, stream)
        if stat.S_IMODE(self.fixture_file.stat().st_mode) & 0o077:
            raise ValueError("Private financial fixture permissions invalid")
        publishable_key = "sb_publishable_synthetic_test_only"
        environment = {
            **os.environ,
            "NEXT_PUBLIC_SUPABASE_URL": fixture["provider"],
            "NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY": publishable_key,
            "PEI_BACKEND_ORIGIN": self.origin,
            "PEI_BROWSER_FIXTURE_PATH": str(self.fixture_file),
            "NEXT_TELEMETRY_DISABLED": "1",
        }
        try:
            for command in (
                ["pnpm", "--filter", "frontend", "build"],
                [
                    "pnpm",
                    "--filter",
                    "frontend",
                    "exec",
                    "playwright",
                    "test",
                    "--config",
                    "playwright.transactions.config.ts",
                    "--output",
                    str(self.output_dir),
                ],
            ):
                result = run_acceptance_command(command, cwd=root, env=environment)
                output = result.stdout + result.stderr
                if any(
                    value in output
                    for value in [
                        *self.private_values,
                        self.wrapper.secret,
                        "private-financial-note-sentinel",
                    ]
                ):
                    raise ValueError("Financial acceptance output violated privacy")
                if "playwright" in command:
                    assert_browser_artifacts_private(
                        self.output_dir, self.private_values
                    )
                for line in output.splitlines():
                    if line.startswith(
                        ("Browser acceptance:", "browser_acceptance_failed")
                    ):
                        print(line)
                if result.returncode:
                    raise ValueError("Real financial browser acceptance child failed")
        finally:
            self.fixture_file.unlink(missing_ok=True)


@contextmanager
def financial_setup(request: pytest.FixtureRequest) -> Iterator[FinancialBrowserSetup]:
    setup = None
    failed = False
    try:
        setup = FinancialBrowserSetup(prepare_aggregate(request))
        try:
            setup.start(request)
        except BaseException:
            setup.close()
            raise
    except (Exception, Failed):
        failed = True
    if failed:
        _clear_logs()
        raise AssertionError("Private financial browser setup failed") from None
    assert setup is not None
    try:
        yield setup
    finally:
        failed = False
        try:
            setup.close()
        except (Exception, Failed):
            failed = True
        if failed:
            _clear_logs()
            raise AssertionError("Private financial browser cleanup failed") from None


def _clear_logs() -> None:
    for handler in logging.getLogger().handlers:
        if isinstance(handler, LogCaptureHandler):
            handler.clear()
