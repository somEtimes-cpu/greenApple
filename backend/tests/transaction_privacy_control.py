"""Disposable native-pytest controls for actual transaction test callers.

Only fixed classifications cross the capture boundary. This is a test plugin,
not an alternate production path; each mutation lives in its child process/DB.
"""

import hashlib
import json
import logging
import os
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from _pytest.logging import LogCaptureHandler
from sqlalchemy import CheckConstraint, Engine, select, text, update
from test_payment_method_schema_postgres import inventory, owned_database
from test_transaction_schema_postgres import SchemaSetup

from app.db.base import Base
from app.db.transaction_amount import TransactionAmount
from app.models import Category, Transaction

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = "backend/tests/test_transaction_schema_postgres.py::"
HISTORY = "backend/tests/test_transaction_migrations_postgres.py::"
API = "backend/tests/test_transaction_relationships_postgres.py::"
UNIT = "backend/tests/test_transaction_amount.py::"
TARGETS = {
    "unit": UNIT + "test_binding_cases[valid]",
    "unit_failure": UNIT + "test_binding_cases[invalid]",
    "round_trip": SCHEMA + "test_typed_money_round_trip[core]",
    "binding": SCHEMA + "test_typed_invalid_binds_never_reach_driver[core-float]",
    "sql": SCHEMA + "test_text_and_required_fields",
    "history": HISTORY + "test_populated_predecessor_upgrade_exact_downgrade",
    "api": API + "test_referenced_method_deactivation_preserves_transaction[card]",
    "passing": SCHEMA + "test_typed_money_round_trip[core]",
    "matrix": SCHEMA + "test_direction_kind_status_matrix[confirmed-purchase-inflow]",
    "nan": SCHEMA + "test_raw_numeric_storage_boundary",
    "float_guard": SCHEMA + "test_typed_invalid_binds_never_reach_driver[core-float]",
    "scale_guard": SCHEMA
    + "test_typed_invalid_binds_never_reach_driver[core-excess_scale]",
    "global_fk": API + "test_same_ledger_method_references",
    "history_mutant": HISTORY + "test_populated_predecessor_upgrade_exact_downgrade",
    "boundary_mutant": SCHEMA + "test_typed_money_round_trip[core]",
}
MUTANTS = {
    "matrix",
    "nan",
    "float_guard",
    "scale_guard",
    "global_fk",
    "history_mutant",
    "boundary_mutant",
}
_state_key = pytest.StashKey["Control"]()


@dataclass(repr=False)
class Control:
    path: Path
    case: str
    strings: set[str] = field(default_factory=set)
    scalars: set[str] = field(default_factory=set)
    patch: pytest.MonkeyPatch = field(default_factory=pytest.MonkeyPatch)
    undo: list[Callable[[], None]] = field(default_factory=list)
    armed: bool = False
    restored: bool = False

    def __repr__(self) -> str:
        return "<private native transaction control>"

    def remember(self, value: object) -> None:
        if isinstance(value, UUID):
            self.strings.update((str(value), value.hex))
        elif isinstance(value, Decimal):
            if value.is_finite() and not value.is_zero():
                if len(str(value)) < 6:
                    # Generic constants also occur in pytest implementation
                    # source. Detect their monetary repr, not arbitrary '-1'.
                    self.strings.update((repr(value), f'Decimal("{value}")'))
                else:
                    self.strings.update((str(value), format(value, "f")))
        elif isinstance(value, float):
            # Invalid typed-write input, not a conversion used for arithmetic.
            self.strings.add(str(value))
        elif isinstance(value, str):
            if len(value) >= 10:
                self.strings.add(value)
            elif value.isascii() and value.isdigit() and len(value) == 4:
                self.scalars.add(value)
        elif isinstance(value, Mapping):
            for entry in value.values():
                self.remember(entry)
        elif isinstance(value, Sequence):
            for entry in value:
                self.remember(entry)

    def save(self) -> None:
        # Parent created this owner-only file; updates preserve its permissions.
        with self.path.open("w", encoding="utf-8") as stream:
            json.dump(
                {
                    "strings": sorted(self.strings),
                    "scalars": sorted(self.scalars),
                    "armed": self.armed,
                    "restored": self.restored,
                },
                stream,
            )


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--pei-transaction-case", default="passing")
    parser.addoption("--pei-transaction-record", default=None)


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_call(item: pytest.Item) -> None:
    record = item.config.getoption("--pei-transaction-record")
    if record is None:
        return
    case = str(item.config.getoption("--pei-transaction-case"))
    state = Control(Path(record), case)
    item.stash[_state_key] = state
    from transaction_support import ensure, snapshot_database

    if case in {"unit", "unit_failure"}:
        import transaction_support

        original_binding = TransactionAmount.process_bind_param
        original_ensure = transaction_support.ensure
        calls = 0

        def observe_binding(
            self: TransactionAmount, value: object, dialect: Any
        ) -> Decimal | None:
            if case == "unit_failure":
                state.remember(value)
                state.armed = True
                state.save()
                return value  # type: ignore[return-value]
            result = original_binding(self, value, dialect)
            state.remember(value)
            state.remember(result)
            state.save()
            return result

        def unit_mismatch(condition: bool) -> None:
            nonlocal calls
            calls += 1
            if calls == 9:
                state.armed = True
                state.save()
                original_ensure(False)
            original_ensure(condition)

        state.patch.setattr(TransactionAmount, "process_bind_param", observe_binding)
        state.patch.setattr(transaction_support, "ensure", unit_mismatch)
        state.save()
        return

    arguments = getattr(item, "funcargs")
    setup = arguments.get("transaction_setup")
    if setup is not None:
        engine = setup.scenario.engine
        state.remember(snapshot_database(engine).rows)
    else:
        scenario, pair, client, token_for = arguments["category_http_setup"]
        engine = scenario.engine
        state.remember(snapshot_database(engine).rows)

        def token(**kwargs: Any) -> str:
            result: str = token_for(**kwargs)
            state.remember(result)
            return result

        arguments["category_http_setup"] = (scenario, pair, client, token)
    state.remember(engine.url.render_as_string(hide_password=False))
    module = getattr(item, "module")

    # Capture actual operation-generated IDs and financial input inside work.
    import test_transaction_schema_postgres as schema

    original_values = schema.values

    def values(*args: Any, **kwargs: Any) -> dict[str, Any]:
        data = original_values(*args, **kwargs)
        state.remember(data)
        return data

    state.patch.setattr(schema, "values", values)

    if case in {"round_trip", "boundary_mutant"}:
        original_ensure = module.ensure
        calls = 0

        def mismatch(condition: bool) -> None:
            nonlocal calls
            calls += 1
            if calls == 5:
                state.armed = True
                state.save()
                logging.error("%s", "Private transaction log sentinel")
                state.remember("Private transaction log sentinel")
                state.save()
                original_ensure(False)
            original_ensure(condition)

        state.patch.setattr(module, "ensure", mismatch)
        if case == "boundary_mutant":
            original = getattr(item, "obj")
            setattr(item, "obj", original.__wrapped__)
            state.undo.append(lambda: setattr(item, "obj", original))
    elif case == "binding":
        original_ensure = module.ensure

        def mismatch_binding(condition: bool) -> None:
            state.armed = True
            state.save()
            original_ensure(False)

        state.patch.setattr(module, "ensure", mismatch_binding)
    elif case == "sql":
        original_rejected = module.rejected

        def mismatch_sql(*args: Any, **kwargs: Any) -> None:
            original_rejected(*args, **kwargs)
            state.armed = True
            state.save()
            ensure(False)

        state.patch.setattr(module, "rejected", mismatch_sql)
    elif case in {"history", "history_mutant"}:
        original_snapshot = module.snapshot_database
        calls = 0

        def changed_history(engine: Engine, **kwargs: Any) -> Any:
            nonlocal calls
            calls += 1
            if calls == 2:
                with engine.begin() as connection:
                    key = connection.scalar(
                        select(Category.id).order_by(Category.id).limit(1)
                    )
                    connection.execute(
                        update(Category)
                        .where(Category.id == key)
                        .values(name="Changed private category")
                    )
                state.armed = True
            result = original_snapshot(engine, **kwargs)
            state.remember(result.rows)
            state.save()
            return result

        state.patch.setattr(module, "snapshot_database", changed_history)
    elif case == "api":
        original_unchanged = module.unchanged

        def changed_fact(engine: Engine, before: Any) -> None:
            state.remember(before.rows)
            state.remember(snapshot_database(engine).rows)
            with engine.begin() as connection:
                key = connection.scalar(
                    select(Transaction.id).order_by(Transaction.id).limit(1)
                )
                connection.execute(
                    update(Transaction)
                    .where(Transaction.id == key)
                    .values(notes="Changed private history")
                )
                state.remember(list(connection.execute(select(Transaction))))
            state.armed = True
            state.save()
            original_unchanged(engine, before)

        state.patch.setattr(module, "unchanged", changed_fact)
    elif case in {"matrix", "nan", "global_fk"}:
        constraint = {
            "matrix": "ck_transactions_direction_kind",
            "nan": "ck_transactions_amount_bounds",
            "global_fk": "fk_transactions_ledger_payment_method",
        }[case]
        before_inventory = inventory(engine)
        with engine.begin() as connection:
            original_definition = connection.execute(
                text(
                    "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                    "WHERE conname=:name"
                ),
                {"name": constraint},
            ).scalar_one()
            if case == "matrix":
                # pg_get_constraintdef's array casts are not text-idempotent on
                # reparsing this IN expression. Use the identical approved
                # declaration, then still require exact catalog restoration.
                original_definition = (
                    "CHECK ("
                    + str(
                        next(
                            value.sqltext
                            for value in Base.metadata.tables[
                                "transactions"
                            ].constraints
                            if isinstance(value, CheckConstraint)
                            and value.name == constraint
                        )
                    )
                    + ")"
                )
            connection.execute(
                text(f"ALTER TABLE transactions DROP CONSTRAINT {constraint}")
            )
            if case == "nan":
                connection.execute(
                    text(
                        f"ALTER TABLE transactions ADD CONSTRAINT {constraint} "
                        "CHECK (amount >= 0)"
                    )
                )
            elif case == "global_fk":
                connection.execute(
                    text(
                        f"ALTER TABLE transactions ADD CONSTRAINT {constraint} "
                        "FOREIGN KEY (payment_method_id) REFERENCES payment_methods(id)"
                    )
                )

        def restore() -> None:
            with engine.begin() as connection:
                if case != "matrix":
                    connection.execute(
                        text(f"ALTER TABLE transactions DROP CONSTRAINT {constraint}")
                    )
                connection.execute(
                    text(
                        f"ALTER TABLE transactions ADD CONSTRAINT {constraint} "
                        f"{original_definition}"
                    )
                )
            ensure(inventory(engine) == before_inventory)

        state.undo.append(restore)
        state.armed = True
    elif case in {"float_guard", "scale_guard"}:

        def bypass(self: TransactionAmount, value: object, dialect: object) -> object:
            state.armed = True
            state.save()
            return value

        state.patch.setattr(TransactionAmount, "process_bind_param", bypass)
    state.save()


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_teardown(item: pytest.Item) -> None:
    state = item.stash.get(_state_key, None)
    if state is None:
        return
    try:
        for undo in reversed(state.undo):
            undo()
    finally:
        state.patch.undo()
        state.restored = True
        state.save()


def _capture(
    parent: Engine, *, case: str, trace: str, target: str, expect_failures: bool
) -> str:
    # All raw reports/needles/config/SQL frames finish before a caller asserts.
    with (
        owned_database(parent) as engine,
        tempfile.TemporaryDirectory(prefix="pei022-private-") as name,
    ):
        directory = Path(name)
        directory.chmod(0o700)
        record, report = directory / "sentinels.json", directory / "junit.xml"
        for path in (record, report):
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            os.close(descriptor)
        environment = dict(os.environ)
        environment["PEI_TEST_DATABASE_URL"] = engine.url.render_as_string(
            hide_password=False
        )
        environment["PYTHONDONTWRITEBYTECODE"] = "1"
        environment["PYTHONPATH"] = (
            str(ROOT / "backend/tests") + os.pathsep + str(ROOT / "backend")
        )
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                target,
                "-p",
                "transaction_privacy_control",
                "-p",
                "transaction_support",
                "-p",
                "no:cacheprovider",
                "--showlocals",
                "--tb=long",
                "-vv",
                "-o",
                "verbosity_assertions=3",
                "-o",
                "verbosity_test_cases=3",
                "--junitxml=" + str(report),
                "--pei-transaction-case=" + case,
                "--pei-transaction-record=" + str(record),
                *(["--full-trace"] if trace == "full" else []),
            ],
            cwd=ROOT,
            env=environment,
            capture_output=True,
            text=True,
            timeout=90,
        )
        if not report.is_file() or not record.is_file():
            return "missing_report"
        xml = report.read_text(encoding="utf-8")
        if any(path.stat().st_mode & 0o077 for path in (record, report)):
            return "unsafe_report_permissions"
        cases = ET.fromstring(xml).findall(".//testcase")
        expected_name = target.split("::")[-1].split("[")[0]
        expected_count = (
            36 if expected_name == "test_same_ledger_method_references" else 1
        )
        if len(cases) != expected_count or any(
            node.attrib.get("name", "").split("[")[0] != expected_name for node in cases
        ):
            return "wrong_regression_identity"
        failures = [node for node in cases if node.find("failure") is not None]
        errors = [
            node
            for node in cases
            if node.find("error") is not None or node.find("skipped") is not None
        ]
        if not cases or errors or result.returncode != (1 if expect_failures else 0):
            print("Native runner counts:", len(cases), len(errors), result.returncode)
            print(
                "Schema restoration assertion:",
                any(
                    "ensure(inventory(engine) == before_inventory)"
                    in ET.tostring(node, encoding="unicode")
                    for node in errors
                ),
            )
            return "runner_error"
        if expect_failures and len(failures) != len(cases):
            return "wrong_failure"
        if any(
            "Private transaction assertion failed"
            not in ET.tostring(node, encoding="unicode")
            for node in failures
        ):
            return "wrong_failure"
        sentinels = json.loads(record.read_text(encoding="utf-8"))
        if not sentinels["restored"] or (expect_failures and not sentinels["armed"]):
            return "unarmed_or_unrestored"
        blobs = (result.stdout, result.stderr, xml)
        disclosed = any(
            secret in blob for secret in sentinels["strings"] for blob in blobs
        ) or any(
            re.search(r"(?<![\w.])" + re.escape(secret) + r"(?![\w.])", blob)
            for secret in sentinels["scalars"]
            for blob in blobs
        )
        if disclosed:
            if case == "boundary_mutant" and not any(
                re.fullmatch(r"[0-9a-f-]{32,36}", secret) and secret in blob
                for secret in sentinels["strings"]
                for blob in blobs
            ):
                return "wrong_disclosure"
            print(
                "Private scan classes:",
                {
                    "url": any(
                        "://" in secret and secret in blob
                        for secret in sentinels["strings"]
                        for blob in blobs
                    ),
                    "uuid": any(
                        re.fullmatch(r"[0-9a-f-]{32,36}", secret) and secret in blob
                        for secret in sentinels["strings"]
                        for blob in blobs
                    ),
                    "other": any(
                        "://" not in secret
                        and not re.fullmatch(r"[0-9a-f-]{32,36}", secret)
                        and secret in blob
                        for secret in sentinels["strings"]
                        for blob in blobs
                    ),
                },
            )
            for handler in logging.getLogger().handlers:
                if isinstance(handler, LogCaptureHandler):
                    handler.clear()
            return "disclosed"
        return "private"


def run_control(setup: SchemaSetup, case: str, trace: str) -> str:
    # Never let private subprocess/URL/report exceptions escape this boundary.
    try:
        files = [
            ROOT / "backend/app/db/transaction_amount.py",
            ROOT / "backend/app/models/transaction.py",
            ROOT / "backend/alembic/versions/20261006_0004_transactions.py",
            ROOT / "backend/tests/transaction_support.py",
        ]
        before = [hashlib.sha256(path.read_bytes()).digest() for path in files]
        outcome = _capture(
            setup.scenario.engine,
            case=case,
            trace=trace,
            target=TARGETS[case],
            expect_failures=case != "passing",
        )
        expected = "disclosed" if case == "boundary_mutant" else "private"
        if outcome != expected:
            return outcome
        if case in MUTANTS:
            green = _capture(
                setup.scenario.engine,
                case="passing",
                trace=trace,
                target=TARGETS[case],
                expect_failures=False,
            )
            if green != "private" or before != [
                hashlib.sha256(path.read_bytes()).digest() for path in files
            ]:
                return "restoration_failed"
            return "detected_and_restored"
        return outcome
    except Exception as error:
        print("Native control exception class:", type(error).__name__)
        return "runner_error"
