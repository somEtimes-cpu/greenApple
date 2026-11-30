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
from contextlib import ExitStack, contextmanager, redirect_stderr, redirect_stdout
from datetime import date
from decimal import Decimal
from functools import wraps
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Literal, cast
from uuid import UUID, uuid4

import anyio
import httpx
import pytest
import uvicorn
from _pytest.logging import LogCaptureHandler
from _pytest.outcomes import Failed, Skipped
from acceptance_process import assert_browser_artifacts_private, run_acceptance_command
from fastapi import FastAPI
from sqlalchemy import insert, select, update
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
from app.models import (
    AuditEvent,
    Category,
    Ledger,
    PaymentMethod,
    Transaction,
    TransactionAllocation,
)

_MUTATION = re.compile(
    r"/api/v1/ledgers/([0-9a-f-]{36})/transactions"
    r"(?:/([0-9a-f-]{36})(/void)?)?"
)


def _publish_safe_output(output: StringIO) -> None:
    for line in output.getvalue().splitlines():
        if (
            re.fullmatch(
                r"Browser acceptance: (?:passed|failed|timedout|interrupted); "
                r'\{(?:(?:"(?:passed|failed|timedOut|skipped|interrupted)":\d+),?)*\}',
                line,
            )
            or re.fullmatch(
                r"browser_acceptance_failed(?: at [a-z-]+\.spec\.ts:\d+)? "
                r"presentation=-?\d+ assertion=(?:failed|ambiguous_locator|"
                r"scalar_(?:true|false|[0-9]+)_(?:true|false|[0-9]+))",
                line,
            )
            or line == "browser_runner_failed"
        ):
            print(line)


def private_financial_failures[**P](test: Callable[P, None]) -> Callable[P, None]:
    @wraps(test)
    def checked(*args: P.args, **kwargs: P.kwargs) -> None:
        outcome = "passed"
        stdout, stderr = StringIO(), StringIO()
        try:
            with redirect_stdout(stdout), redirect_stderr(stderr):
                test(*args, **kwargs)
        except KeyboardInterrupt:
            outcome = "interrupted"
        except SystemExit:
            outcome = "exit"
        except Skipped:
            outcome = "skipped"
        except (Exception, Failed):
            outcome = "failed"
        # Private work/cleanup/capture frames unwind before native reports exist.
        _publish_safe_output(stdout)
        _publish_safe_output(stderr)
        if outcome != "passed":
            _clear_logs()
        if outcome == "interrupted":
            raise KeyboardInterrupt("Private financial test interrupted") from None
        if outcome == "exit":
            raise SystemExit(1) from None
        if outcome == "skipped":
            pytest.skip("Private financial test skipped")
        if outcome == "failed":
            raise AssertionError("Private financial assertion failed") from None

    setattr(checked, "_private_transaction_test", True)
    return checked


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
            TemporaryDirectory(prefix="greenapple-financial-")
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

    def prepare_projects(self) -> None:
        scenario = self.aggregate.scenario
        self._project_pairs: dict[str, Any] = {}
        self._snapshots: dict[str, Any] = {}
        self._provenance: dict[str, Any] = {}
        for name in ("desktop-chromium", "mobile-chromium"):
            pair = scenario.commit_pair(shared_roles=("editor", "viewer"))
            self._project_pairs[name] = pair
            assert pair.shared_ledger_id is not None
            actors: list[dict[str, Any]] = []
            for label, tenant, title in (
                ("a", pair.a, "Capture ledger"),
                ("b", pair.b, "Other capture ledger"),
            ):
                token = self.aggregate.token_for(subject=tenant.subject)
                self.wrapper.actors[f"Bearer {token}"] = tenant.user_id
                self.private_values.append(token)
                actors.append(
                    {
                        "id": tenant.subject,
                        "email": "same@example.invalid",
                        "loginEmail": f"{label}@example.invalid",
                        "displayName": "Same",
                        "ledgerId": str(tenant.ledger_id),
                        "ledgerName": title,
                        "accessToken": token,
                        "expiresAt": self.clock // 1000 + 3600,
                    }
                )
            categories: dict[str, dict[str, str]] = {}
            with self.aggregate.engine.begin() as connection:
                for ledger, title in (
                    (pair.a.ledger_id, "Capture ledger"),
                    (pair.b.ledger_id, "Other capture ledger"),
                    (pair.shared_ledger_id, "Team ledger"),
                ):
                    connection.execute(
                        update(Ledger).where(Ledger.id == ledger).values(name=title)
                    )
                for label, ledger in (
                    ("a", pair.a.ledger_id),
                    ("b", pair.b.ledger_id),
                    ("shared", pair.shared_ledger_id),
                ):
                    categories[label] = {
                        key: str(
                            scenario.insert_category(
                                connection,
                                ledger_id=ledger,
                                name=title,
                                direction_scope=cast(
                                    Literal["outflow", "inflow", "both"], scope
                                ),
                                is_system=key == "fallback",
                            )
                        )
                        for key, title, scope in (
                            ("ordinary", "Ordinary", "both"),
                            ("outflow", "Outflow only", "outflow"),
                            ("inflow", "Inflow only", "inflow"),
                            ("fallback", "Unclassified", "both"),
                            ("historical", "Historical", "both"),
                        )
                    }
            methods = {
                "cash": str(
                    self.aggregate.payments.commit_method(
                        ledger_id=pair.a.ledger_id, type="cash"
                    )
                ),
                "card": str(
                    self.aggregate.payments.commit_method(
                        ledger_id=pair.a.ledger_id,
                        type="card",
                        nickname="Everyday",
                        network="visa",
                        last_four="1234",
                    )
                ),
                "historical": str(
                    self.aggregate.payments.commit_method(
                        ledger_id=pair.a.ledger_id,
                        type="card",
                        nickname="Historical",
                        last_four="5678",
                    )
                ),
                "shared": str(
                    self.aggregate.payments.commit_method(
                        ledger_id=pair.shared_ledger_id, type="cash"
                    )
                ),
            }
            project: dict[str, Any] = {
                "actors": actors,
                "categories": categories,
                "methods": methods,
                "records": {},
                "shared": str(pair.shared_ledger_id),
            }
            self.projects[name] = project

            def seed(actor: int = 0, **overrides: Any) -> UUID:
                payload = {
                    "direction": "outflow",
                    "transaction_kind": "purchase",
                    "amount": "1.0000",
                    "currency": "USD",
                    "occurred_on": "2000-01-01",
                    "merchant_display_name": "Seed history",
                    "allocations": [
                        {
                            "category_id": categories["a" if actor == 0 else "b"][
                                "ordinary"
                            ],
                            "amount": "1.0000",
                        }
                    ],
                    **overrides,
                }
                response = self.call(
                    "POST",
                    f"/api/v1/ledgers/{actors[actor]['ledgerId']}/transactions",
                    token=actors[actor]["accessToken"],
                    json=payload,
                )
                witness = self.wrapper.witnesses[-1]
                if (
                    response.status_code != 201
                    or witness.outcome != "committed"
                    or witness.target is None
                ):
                    raise ValueError("Acknowledged browser fixture creation failed")
                return witness.target

            for _ in range(51):
                seed()
            project["records"]["inactive"] = str(
                seed(
                    payment_method_id=methods["historical"],
                    allocations=[
                        {
                            "category_id": categories["a"]["historical"],
                            "amount": "1.0000",
                        }
                    ],
                )
            )
            project["records"]["foreign"] = str(seed(actor=1))
            self.reconcile()
            with self.aggregate.engine.begin() as connection:
                connection.execute(
                    update(Category)
                    .where(Category.id == UUID(categories["a"]["historical"]))
                    .values(is_active=False)
                )
                connection.execute(
                    update(PaymentMethod)
                    .where(PaymentMethod.id == UUID(methods["historical"]))
                    .values(active=False)
                )
            deficient = self.aggregate.commit_parent(
                ledger_id=pair.a.ledger_id,
                created_by_user_id=pair.a.user_id,
                amount=Decimal("2"),
                occurred_on=date(2000, 1, 2),
            )
            many = self.aggregate.commit_parent(
                ledger_id=pair.a.ledger_id,
                created_by_user_id=pair.a.user_id,
                amount=Decimal("101"),
                occurred_on=date(2000, 1, 2),
                notes="legacy-note-" * 7000,
            )
            self.private_values.append("legacy-note-")
            allocation_ids = set()
            with self.aggregate.engine.begin() as connection:
                for index in range(101):
                    category = scenario.insert_category(
                        connection,
                        ledger_id=pair.a.ledger_id,
                        name=f"Legacy category {index:03}",
                        direction_scope="both",
                    )
                    key = uuid4()
                    connection.execute(
                        insert(TransactionAllocation).values(
                            id=key,
                            ledger_id=pair.a.ledger_id,
                            transaction_id=many,
                            category_id=category,
                            amount=Decimal("1"),
                            source="model",
                            confidence=Decimal("0.7500"),
                            user_confirmed=False,
                        )
                    )
                    allocation_ids.add(key)
            with self.aggregate.engine.connect() as observer:
                found = set(
                    observer.scalars(
                        select(TransactionAllocation.id).where(
                            TransactionAllocation.ledger_id == pair.a.ledger_id,
                            TransactionAllocation.transaction_id == many,
                        )
                    )
                )
                if found != allocation_ids:
                    raise ValueError("Independent legacy allocation observation failed")
            self.aggregate.ownership.allocations.update(allocation_ids)
            project["records"].update(deficient=str(deficient), many=str(many))
            self._provenance[name + "-legacy"] = self._allocation_rows(many)
        self.wrapper.control = self._control

    def _latest(self, name: str) -> UUID:
        ledger = UUID(self.projects[name]["actors"][0]["ledgerId"])
        self.reconcile()
        targets = [
            w.target
            for w in self.wrapper.witnesses
            if w.ledger_id == ledger and w.parents and w.outcome == "committed"
        ]
        if not targets or targets[-1] not in self.aggregate.ownership.parents:
            raise ValueError("No exact owned browser operation")
        assert targets[-1] is not None
        return targets[-1]

    def _allocation_rows(self, target: UUID) -> tuple[Any, ...]:
        with self.aggregate.engine.connect() as observer:
            return tuple(
                observer.execute(
                    select(TransactionAllocation)
                    .where(TransactionAllocation.transaction_id == target)
                    .order_by(TransactionAllocation.category_id)
                )
            )

    def _control(self, path: str) -> JSONResponse:
        parts = path.split("/")
        if len(parts) != 6 or parts[4] not in self.projects:
            return JSONResponse({"error": "unavailable"}, status_code=404)
        name, action = parts[4:]
        project, pair = self.projects[name], self._project_pairs[name]
        if self.wrapper.active:
            return JSONResponse({"error": "worker_active"}, status_code=409)
        result: dict[str, Any] = {}
        if action == "snapshot":
            self._snapshots[name] = self.snapshot()
            result = {"captured": True}
        elif action == "unchanged":
            result = {
                "unchanged": name in self._snapshots
                and self._snapshots[name] == self.snapshot()
            }
        elif action == "observe":
            self.reconcile()
            ledger = UUID(project["actors"][0]["ledgerId"])
            result = {
                "created": sum(
                    bool(w.parents)
                    and w.outcome == "committed"
                    and w.ledger_id == ledger
                    for w in self.wrapper.witnesses
                )
            }
        elif action in {"downgrade", "restore", "revoke"}:
            assert pair.shared_ledger_id is not None
            if action == "revoke":
                self.aggregate.scenario.commit_membership_removal(
                    user_id=pair.a.user_id, ledger_id=pair.shared_ledger_id
                )
            else:
                self.aggregate.scenario.commit_role_change(
                    user_id=pair.a.user_id,
                    ledger_id=pair.shared_ledger_id,
                    role="viewer" if action == "downgrade" else "editor",
                )
            result = {"changed": True}
        elif action == "annotate":
            target = self._latest(name)
            with self.aggregate.engine.begin() as connection:
                connection.execute(
                    update(TransactionAllocation)
                    .where(
                        TransactionAllocation.transaction_id == target,
                        TransactionAllocation.id.in_(
                            self.aggregate.ownership.allocations
                        ),
                    )
                    .values(
                        source="model",
                        confidence=Decimal("0.7500"),
                        user_confirmed=False,
                    )
                )
            self._provenance[name] = self._allocation_rows(target)
            result = {"annotated": True}
        elif action in {"provenance", "retained-pair"}:
            current = self._allocation_rows(self._latest(name))
            before = self._provenance.get(name, ())
            if action == "retained-pair":
                ordinary = UUID(project["categories"]["a"]["ordinary"])
                before = tuple(row for row in before if row.category_id == ordinary)
                current = tuple(row for row in current if row.category_id == ordinary)
            result = {"preserved": bool(before) and current == before}
        elif action == "legacy-provenance":
            result = {
                "preserved": self._allocation_rows(UUID(project["records"]["many"]))
                == self._provenance[name + "-legacy"]
            }
        elif action == "journey":
            target = self._latest(name)
            with self.aggregate.engine.connect() as observer:
                row = observer.execute(
                    select(Transaction).where(Transaction.id == target)
                ).one()
                allocations = set(
                    observer.execute(
                        select(
                            TransactionAllocation.category_id,
                            TransactionAllocation.amount,
                        ).where(TransactionAllocation.transaction_id == target)
                    )
                )
                events = sorted(
                    observer.scalars(
                        select(AuditEvent.event_type).where(
                            AuditEvent.resource_id == target
                        )
                    )
                )
            result = {
                "valid": row.amount == Decimal("0.4000")
                and row.status == "voided"
                and row.notes == "Reviewed note"
                and allocations
                == {
                    (UUID(project["categories"]["a"]["ordinary"]), Decimal("0.1000")),
                    (UUID(project["categories"]["a"]["fallback"]), Decimal("0.3000")),
                }
                and events
                == [
                    "transaction.created",
                    "transaction.updated",
                    "transaction.updated",
                    "transaction.updated",
                    "transaction.voided",
                ]
            }
        elif action == "edges":
            self.reconcile()
            ledger = UUID(project["actors"][0]["ledgerId"])
            keys = {
                w.target
                for w in self.wrapper.witnesses
                if w.ledger_id == ledger and w.parents and w.outcome == "committed"
            }
            with self.aggregate.engine.connect() as observer:
                rows = list(
                    observer.execute(
                        select(Transaction).where(Transaction.id.in_(keys))
                    )
                )
                zero = [row for row in rows if row.amount == Decimal("0")]
                zero_allocations = list(
                    observer.scalars(
                        select(TransactionAllocation.id).where(
                            TransactionAllocation.transaction_id.in_(
                                [row.id for row in zero]
                            )
                        )
                    )
                )
            result = {
                "valid": not zero_allocations
                and {row.transaction_kind for row in zero}
                == {
                    "purchase",
                    "income",
                    "refund",
                    "reimbursement",
                    "transfer",
                    "adjustment",
                }
                and any(
                    row.amount == Decimal("999999999999999.9999")
                    and row.notes is None
                    and row.occurred_at is None
                    and row.payment_method_id is None
                    for row in rows
                )
                and any(
                    row.transaction_kind == "purchase"
                    and row.payment_method_id == UUID(project["methods"]["cash"])
                    for row in zero
                )
            }
        else:
            return JSONResponse({"error": "unavailable"}, status_code=404)
        return JSONResponse(result, headers={"cache-control": "no-store"})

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
            "GREENAPPLE_BACKEND_ORIGIN": self.origin,
            "GREENAPPLE_BROWSER_FIXTURE_PATH": str(self.fixture_file),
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
                        (
                            "Browser acceptance:",
                            "browser_acceptance_failed",
                            "browser_runner_failed",
                        )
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
