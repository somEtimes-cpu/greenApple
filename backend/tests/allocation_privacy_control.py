"""Native allocation callers, disposable defects, and payload-free outcomes only."""

import hashlib
import inspect
import json
import logging
import os
import re
import subprocess
import sys
import tempfile
import textwrap
import xml.etree.ElementTree as ET
from copy import deepcopy
from dataclasses import dataclass, field
from decimal import Context, Decimal, localcontext
from pathlib import Path
from threading import RLock
from typing import Any
from uuid import UUID

import pytest
from _pytest.raises import RaisesExc
from allocation_support import AllocationSetup, snapshot_allocation_database
from pydantic import ValidationError
from pydantic_core import SchemaValidator
from sqlalchemy import Engine, delete, select, text, update
from sqlalchemy.exc import DBAPIError, StatementError
from test_payment_method_schema_postgres import inventory, owned_database
from transaction_privacy_control import Control

from app import allocation_contracts as contracts
from app import allocation_service as service
from app.db.transaction_amount import TransactionAmount
from app.models import Transaction, TransactionAllocation

ROOT = Path(__file__).resolve().parents[2]
PREFIX = "backend/tests/test_allocation_"
TARGETS = {
    "input": PREFIX + "contracts.py::test_strict_allocation_input",
    "binding": PREFIX + "schema_postgres.py::test_allocation_money_boundaries[core]",
    "sql": PREFIX + "schema_postgres.py::test_allocation_raw_boundaries",
    "primitive": PREFIX + "service_postgres.py::test_exact_replacement_and_noop",
    "rollback": PREFIX
    + "composition_postgres.py::test_pure_failure_requires_outer_rollback",
    "history": PREFIX
    + "isolation_postgres.py::test_category_and_void_history_preserved",
    "migration": PREFIX
    + "migrations_postgres.py::test_allocation_upgrade_and_exact_downgrade",
    "passing": PREFIX + "contracts.py::test_confidence_exactness",
    "transaction_fk": PREFIX
    + "relationships_postgres.py::test_allocation_pair_fks_and_uniqueness",
    "category_fk": PREFIX
    + "relationships_postgres.py::test_allocation_pair_fks_and_uniqueness",
    "unique": PREFIX
    + "relationships_postgres.py::test_allocation_duplicate_and_dangling_references",
    "zero": PREFIX + "schema_postgres.py::test_allocation_raw_boundaries",
    "nan": PREFIX + "schema_postgres.py::test_allocation_raw_boundaries",
    "float_bind": PREFIX + "schema_postgres.py::test_allocation_money_boundaries[core]",
    "scale_bind": PREFIX + "schema_postgres.py::test_allocation_money_boundaries[core]",
    "float_confidence": PREFIX + "contracts.py::test_confidence_exactness[float]",
    "scale_confidence": PREFIX + "contracts.py::test_confidence_exactness[scale]",
    "sum": PREFIX + "service_postgres.py::test_exact_balance_rejects_caller_set",
    "prelock": PREFIX
    + "concurrency_postgres.py::test_amount_direction_edit_and_replacement_serialize"
    "[edit_first-amount]",
    "order": PREFIX + "concurrency_postgres.py::"
    "test_category_locks_follow_uuid_order_for_opposite_inputs",
    "share": PREFIX
    + "concurrency_postgres.py::test_category_deactivation_and_selection_serialize"
    "[selection_first]",
    "inactive": PREFIX
    + "service_postgres.py::test_category_selection_and_retention[source]",
    "scope": PREFIX + "service_postgres.py::test_scope_for_all_legal_kinds_and_statuses"
    "[confirmed-purchase-outflow]",
    "fallback": PREFIX
    + "service_postgres.py::test_selected_fallback_contract[ordinary_source]",
    "remainder": PREFIX
    + "service_postgres.py::test_exact_balance_rejects_caller_set[under]",
    "parent_scope": PREFIX
    + "isolation_postgres.py::test_missing_equals_foreign_with_complete_preservation"
    "[transaction-a]",
    "category_scope": PREFIX
    + "isolation_postgres.py::test_missing_equals_foreign_with_complete_preservation"
    "[category-a]",
    "commit": PREFIX
    + "composition_postgres.py::test_failure_after_provisional_return_rolls_back",
    "boundary": PREFIX + "schema_postgres.py::test_allocation_money_boundaries[core]",
    "owner_catches": PREFIX
    + "composition_postgres.py::test_pure_failure_requires_outer_rollback",
}
PRIVACY = {
    "input",
    "binding",
    "sql",
    "primitive",
    "rollback",
    "history",
    "migration",
    "passing",
}
_key = pytest.StashKey["AllocationControl"]()


@dataclass(repr=False)
class AllocationControl(Control):
    detected: bool = False
    completed: list[bool] = field(default_factory=list)
    generated: set[UUID] = field(default_factory=set)
    lock: Any = field(default_factory=RLock)

    def __repr__(self) -> str:
        return "<private native allocation control>"

    def remember(self, value: object) -> None:
        with self.lock:
            if type(value) is float:
                self.scalars.add(str(value))
            else:
                super().remember(value)

    def save(self) -> None:
        # Concurrent lock-order workers share one recorder. Serialize complete
        # updates so reports cannot race into partial/interleaved JSON.
        with self.lock, self.path.open("w", encoding="utf-8") as stream:
            json.dump(
                dict(
                    strings=sorted(self.strings),
                    scalars=sorted(self.scalars),
                    armed=self.armed,
                    restored=self.restored,
                    completed=self.completed,
                ),
                stream,
            )


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--pei-allocation-case", default="passing")
    parser.addoption("--pei-allocation-record", default=None)


def replace_function(
    state: AllocationControl, module: Any, name: str, old: str, new: str
) -> None:
    function = getattr(module, name)
    source = textwrap.dedent(inspect.getsource(function))
    if source.count(old) != 1:
        raise RuntimeError("Mutation anchor mismatch")
    namespace = dict(function.__globals__)
    exec(
        compile(
            source.replace(old, new), "<disposable allocation sensitivity>", "exec"
        ),
        namespace,
    )
    state.patch.setattr(module, name, namespace[name])
    state.armed = True


def schema_defect(state: AllocationControl, engine: Engine) -> None:
    case = state.case
    before = inventory(engine)
    if case == "unique":
        name = "ux_transaction_allocations_ledger_transaction_category"
        with engine.begin() as connection:
            original = connection.scalar(
                text("SELECT pg_get_indexdef(oid) FROM pg_class WHERE relname=:name"),
                {"name": name},
            )
            connection.execute(text("DROP INDEX " + name))

        def restore_index() -> None:
            with engine.begin() as connection:
                connection.execute(text(original))
            if inventory(engine) != before:
                raise AssertionError("Schema restoration mismatch")

        state.undo.append(restore_index)
    else:
        target = case.removesuffix("_fk")
        name = (
            "fk_transaction_allocations_ledger_" + target
            if case.endswith("_fk")
            else "ck_transaction_allocations_amount_bounds"
        )
        with engine.begin() as connection:
            original = connection.scalar(
                text(
                    "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                    "WHERE conname=:name"
                ),
                {"name": name},
            )
            connection.execute(
                text("ALTER TABLE transaction_allocations DROP CONSTRAINT " + name)
            )
            definition = (
                "FOREIGN KEY ("
                + target
                + "_id) REFERENCES "
                + ("transactions" if target == "transaction" else "categories")
                + "(id)"
                if case.endswith("_fk")
                else (
                    "CHECK (amount >= 0 AND amount <= 999999999999999.9999)"
                    if case == "zero"
                    else "CHECK (amount > 0)"
                )
            )
            connection.execute(
                text(
                    "ALTER TABLE transaction_allocations ADD CONSTRAINT "
                    + name
                    + " "
                    + definition
                )
            )

        def restore_constraint() -> None:
            with engine.begin() as connection:
                connection.execute(
                    text("ALTER TABLE transaction_allocations DROP CONSTRAINT " + name)
                )
                connection.execute(
                    text(
                        "ALTER TABLE transaction_allocations ADD CONSTRAINT "
                        + name
                        + " "
                        + original
                    )
                )
            if inventory(engine) != before:
                raise AssertionError("Schema restoration mismatch")

        state.undo.append(restore_constraint)
    state.armed = True


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_call(item: pytest.Item) -> None:
    record = item.config.getoption("--pei-allocation-record")
    if record is None:
        return
    state = AllocationControl(
        Path(record), str(item.config.getoption("--pei-allocation-case"))
    )
    if state.path.stat().st_size:
        previous = json.loads(state.path.read_text(encoding="utf-8"))
        state.strings.update(previous["strings"])
        state.scalars.update(previous["scalars"])
        state.completed.extend(previous["completed"])
    item.stash[_key] = state
    case = state.case
    module = getattr(item, "module")
    arguments = getattr(item, "funcargs")
    setup = arguments.get("allocation_setup") or arguments.get("transaction_setup")
    engine = setup.scenario.engine if setup is not None else None
    if engine is not None:
        state.remember(snapshot_allocation_database(engine).rows)
        state.remember(engine.url.render_as_string(hide_password=False))
    if isinstance(setup, AllocationSetup):
        original_token = setup.token_for

        def token(**kwargs: Any) -> str:
            result = original_token(**kwargs)
            state.remember(result)
            state.save()
            return result

        state.patch.setattr(setup, "token_for", token)

    import test_allocation_contracts as unit
    import test_allocation_schema_postgres as schema
    import test_transaction_schema_postgres as predecessor_schema
    from transaction_support import ensure

    # Collect the actual generated input/row values, never request parameters or
    # SQL representations. These private needles are deleted with the child DB.
    original_values = schema.allocation_values

    def values(*args: Any, **kwargs: Any) -> Any:
        result = original_values(*args, **kwargs)
        state.remember(result)
        state.save()
        return result

    state.patch.setattr(schema, "allocation_values", values)
    if hasattr(module, "row_values"):
        original_rows = module.row_values

        def row_values(*args: Any, **kwargs: Any) -> Any:
            result = original_rows(*args, **kwargs)
            state.remember(result)
            state.save()
            return result

        state.patch.setattr(module, "row_values", row_values)
    original_binder = TransactionAmount.process_bind_param

    def observed_bind(self: TransactionAmount, value: Any, dialect: Any) -> Any:
        state.remember(value)
        state.save()
        return original_binder(self, value, dialect)

    state.patch.setattr(TransactionAmount, "process_bind_param", observed_bind)
    original_input = unit.input_values

    def input_values() -> Any:
        result = original_input()
        state.remember(result)
        state.remember((Decimal("0.73121"), Decimal("0.7312000"), 0.7))
        state.save()
        return result

    state.patch.setattr(unit, "input_values", input_values)
    original_load = service._load_set

    def load(*args: Any, **kwargs: Any) -> Any:
        result = original_load(*args, **kwargs)
        for row in result:
            state.remember(dict(row))
            state.generated.add(row["id"])
        state.save()
        return result

    state.patch.setattr(service, "_load_set", load)

    # Observe the native missing-exception signal without changing its behavior.
    original_exit = RaisesExc.__exit__

    def exit_expected(self: Any, kind: Any, value: Any, traceback: Any) -> Any:
        if kind is None:
            state.detected = True
            state.save()
        result = original_exit(self, kind, value, traceback)
        if (case == "input" and kind is ValidationError) or (
            case == "binding" and kind is StatementError
        ):
            state.armed = state.detected = True
            state.save()
            ensure(False)
        return result

    state.patch.setattr(RaisesExc, "__exit__", exit_expected)
    original_ensure = module.ensure

    def observe_ensure(condition: bool) -> None:
        if not condition and case not in {
            "order",
            "prelock",
            "share",
            "transaction_fk",
            "category_fk",
            "unique",
            "zero",
            "nan",
        }:
            state.detected = True
            state.save()
        original_ensure(condition)

    state.patch.setattr(module, "ensure", observe_ensure)
    state.patch.setattr(predecessor_schema, "ensure", observe_ensure)
    if case in {"transaction_fk", "category_fk", "unique", "zero", "nan"}:
        rejected = module.rejected

        def observe_rejection(connection: Any, action: Any, **kwargs: Any) -> None:
            def work() -> Any:
                result = action()
                state.detected = True
                state.save()
                return result

            rejected(connection, work, **kwargs)

        state.patch.setattr(module, "rejected", observe_rejection)
    if case == "order":
        original_order = module.assert_acquisition_order

        def observe_order(traces: list[list[UUID]], expected: tuple[UUID, ...]) -> None:
            if all(
                len(trace) == len(expected) and set(trace) == set(expected)
                for trace in traces
            ) and any(tuple(trace) != expected for trace in traces):
                state.detected = True
                state.save()
            original_order(traces, expected)

        state.patch.setattr(module, "assert_acquisition_order", observe_order)
    elif case == "share":
        original_blocked = module.blocked

        def observe_wait(setup: Any, pid: int, holder: int, future: Any) -> bool:
            result = original_blocked(setup, pid, holder, future)
            if (
                not result
                and future.done()
                and future.exception(timeout=1) is None
                and future.result(timeout=1).status_code == 204
            ):
                state.detected = True
                state.save()
            return bool(result)

        state.patch.setattr(module, "blocked", observe_wait)
    elif case == "prelock":
        original_worker = module.replacement_worker

        def observe_worker(*args: Any, **kwargs: Any) -> Any:
            result = original_worker(*args, **kwargs)
            if result == "committed":
                state.detected = True
                state.save()
            return result

        state.patch.setattr(module, "replacement_worker", observe_worker)

    if case in {"primitive", "boundary"}:
        calls = 0

        def force(condition: bool) -> None:
            nonlocal calls
            calls += 1
            if calls == 1:
                state.armed = state.detected = True
                state.remember("Private allocation captured-log sentinel")
                state.save()
                logging.error("%s", "Private allocation captured-log sentinel")
                original_ensure(False)
            original_ensure(condition)

        state.patch.setattr(module, "ensure", force)
        if case == "boundary":
            original = getattr(item, "obj")
            setattr(item, "obj", original.__wrapped__)
            state.undo.append(lambda: setattr(item, "obj", original))
    elif case == "sql":
        original_rejected = module.rejected

        def force_sql(*args: Any, **kwargs: Any) -> None:
            original_rejected(*args, **kwargs)
            state.armed = state.detected = True
            state.save()
            ensure(False)

        state.patch.setattr(module, "rejected", force_sql)
    elif case in {"rollback", "history", "migration"}:
        reader_name = "snapshot_allocation_database"
        reader = getattr(module, reader_name)
        calls = 0

        def mismatch_history(target: Engine) -> Any:
            nonlocal calls
            calls += 1
            if calls == 2:
                with target.begin() as connection:
                    key = connection.scalar(
                        select(Transaction.id).order_by(Transaction.id).limit(1)
                    )
                    connection.execute(
                        update(Transaction)
                        .where(Transaction.id == key)
                        .values(notes="Private changed allocation history")
                    )
                state.armed = True
            result = reader(target)
            state.remember(result.rows)
            state.save()
            return result

        # Migration's first comparison is its FIRST allocation snapshot, after
        # the predecessor-only snapshot. Change that read, not the baseline.
        if case == "migration":
            calls = 1
        state.patch.setattr(module, reader_name, mismatch_history)
    elif case in {"transaction_fk", "category_fk", "unique", "zero", "nan"}:
        if engine is None:
            raise RuntimeError("Native control requires owned database")
        schema_defect(state, engine)
    elif case in {"float_bind", "scale_bind"}:
        binder = TransactionAmount.process_bind_param

        def bypass(self: TransactionAmount, value: Any, dialect: Any) -> Any:
            if (case == "float_bind" and type(value) is float) or (
                case == "scale_bind" and value == Decimal("1.00001")
            ):
                state.remember(value)
                state.armed = True
                state.save()
                return value
            return binder(self, value, dialect)

        state.patch.setattr(TransactionAmount, "process_bind_param", bypass)
    elif case == "float_confidence":
        core = deepcopy(contracts.AllocationInput.__pydantic_core_schema__)
        core["schema"]["fields"]["confidence"]["schema"]["schema"]["schema"][
            "strict"
        ] = False
        # Pydantic core otherwise reuses the class's prebuilt strict validator.
        state.patch.delattr(contracts.AllocationInput, "__pydantic_validator__")
        state.patch.setattr(
            contracts.AllocationInput, "__pydantic_validator__", SchemaValidator(core)
        )
        state.armed = True
    elif case == "scale_confidence":
        validator = contracts._exact_decimal

        def rounding(value: Decimal, maximum: Decimal, *, positive: bool) -> Decimal:
            if maximum == 1:
                with localcontext(Context(prec=19)):
                    return value.quantize(Decimal("0.0001"))
            return validator(value, maximum, positive=positive)

        state.patch.setattr(contracts, "_exact_decimal", rounding)
        state.armed = True
    elif case == "sum":
        state.patch.setattr(service, "_require_total", lambda *args, **kwargs: None)
        state.armed = True
    elif case == "prelock":
        original_parent = service._lock_parent

        def stale(connection: Any, access: Any, key: UUID) -> Any:
            row = (
                connection.execute(
                    select(Transaction).where(
                        Transaction.ledger_id == access.ledger_id, Transaction.id == key
                    )
                )
                .mappings()
                .one_or_none()
            )
            original_parent(connection, access, key)
            return row

        state.patch.setattr(service, "_lock_parent", stale)
        state.armed = True
    elif case == "order":
        state.patch.setattr(service, "_ordered_inputs", lambda rows: rows)
        state.armed = True
    elif case == "share":
        replace_function(
            state,
            service,
            "replace_allocations_in_transaction",
            ".with_for_update(read=True, of=Category)",
            "",
        )
    elif case in {"inactive", "scope", "fallback"}:
        old, new = {
            "inactive": ('if not category["is_active"] and (', "if False and ("),
            "scope": (
                'if category["direction_scope"] not in (direction, "both"):',
                "if False:",
            ),
            "fallback": (
                'category["is_system"]\n'
                '        or category["name"].lower() == name.lower()\n'
                "        or item.source == AllocationSource.DEFAULT_UNCLASSIFIED",
                "False",
            ),
        }[case]
        replace_function(state, service, "_check_category", old, new)
    elif case == "remainder":
        replacement = """if total < parent["amount"]:
        fallback = connection.execute(select(Category).where(
            Category.ledger_id == access.ledger_id, Category.is_system.is_(True),
            Category.name == "Unclassified"
        ).with_for_update(read=True, of=Category)).mappings().one()
        with localcontext(Context(prec=24)):
            extra = AllocationInput(category_id=fallback["id"],
                amount=parent["amount"]-total,
                source=AllocationSource.DEFAULT_UNCLASSIFIED,
                confidence=None, user_confirmed=False)
        desired = (*desired, extra)
        ordered = _ordered_inputs(desired)
        total = parent["amount"]
    _require_total(total, parent["amount"])"""
        replace_function(
            state,
            service,
            "replace_allocations_in_transaction",
            '_require_total(total, parent["amount"])',
            replacement,
        )
    elif case in {"parent_scope", "category_scope"}:
        if case == "parent_scope":
            replace_function(
                state,
                service,
                "_lock_parent",
                "Transaction.ledger_id == access.ledger_id, Transaction.id == key",
                "Transaction.id == key",
            )
        else:
            replace_function(
                state,
                service,
                "replace_allocations_in_transaction",
                "Category.ledger_id == access.ledger_id,\n"
                "                    Category.id == item.category_id,",
                "Category.id == item.category_id,",
            )
        primitive = service.replace_allocations_in_transaction

        def observe_foreign(**kwargs: Any) -> Any:
            try:
                return primitive(**kwargs)
            except DBAPIError as error:
                if getattr(error.orig, "sqlstate", None) == "23503":
                    state.detected = True
                    state.save()
                raise

        state.patch.setattr(
            service, "replace_allocations_in_transaction", observe_foreign
        )
        # Isolation tests deliberately import this entry directly.
        state.patch.setattr(
            module, "replace_allocations_in_transaction", observe_foreign
        )
    elif case == "commit":
        replace_function(
            state,
            service,
            "replace_allocations_in_transaction",
            "return AllocationSetResult(allocations=records, changed=changed)",
            "connection.commit()\n"
            "    return AllocationSetResult(allocations=records, changed=changed)",
        )

        def remove_mutant_rows() -> None:
            # Only this control's exclusive disposable DB: never an example of
            # adopting provisional ownership in ordinary fixture cleanup.
            if engine is None:
                raise RuntimeError("Native control requires owned database")
            with engine.begin() as connection:
                connection.execute(
                    delete(TransactionAllocation).where(
                        TransactionAllocation.id.in_(state.generated)
                    )
                )

        state.undo.append(remove_mutant_rows)
    elif case == "owner_catches":
        from transaction_support import private_transaction_failures

        original = getattr(item, "obj")
        raw = original.__wrapped__
        source = textwrap.dedent(inspect.getsource(raw))
        source = source[source.index("def ") :]
        start = source.index("            service.replace_allocations_in_transaction(")
        end = source.index("\n    except AllocationTotalMismatch:", start)
        work = source[start:end]
        replacement = (
            "            try:\n"
            + textwrap.indent(work, "    ")
            + "\n            except AllocationTotalMismatch:\n"
            "                failed = True"
        )
        namespace = dict(raw.__globals__)
        exec(
            compile(
                source[:start] + replacement + source[end:],
                "<disposable unsupported owner>",
                "exec",
            ),
            namespace,
        )
        setattr(item, "obj", private_transaction_failures(namespace[raw.__name__]))
        state.undo.append(lambda: setattr(item, "obj", original))
        state.armed = True
    if hasattr(module, "replace_allocations_in_transaction"):
        # Exercise the changed production entry even in callers that imported
        # it directly before the plugin installed a disposable mutation.
        state.patch.setattr(
            module,
            "replace_allocations_in_transaction",
            service.replace_allocations_in_transaction,
        )
    state.save()


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_teardown(item: pytest.Item) -> None:
    state = item.stash.get(_key, None)
    if state is None:
        return
    try:
        for undo in reversed(state.undo):
            undo()
    finally:
        state.patch.undo()
        state.restored = True
        state.completed.append(state.detected)
        state.save()


def _capture(
    parent: Engine,
    *,
    case: str,
    trace: str,
    target: str,
    fail: bool,
    selector: list[str],
) -> str:
    with (
        owned_database(parent) as engine,
        tempfile.TemporaryDirectory(prefix="pei023-private-") as name,
    ):
        directory = Path(name)
        directory.chmod(0o700)
        record, report = directory / "sentinels.json", directory / "junit.xml"
        for path in (record, report):
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            os.close(descriptor)
        environment = dict(os.environ)
        environment.update(
            PEI_TEST_DATABASE_URL=engine.url.render_as_string(hide_password=False),
            PYTHONDONTWRITEBYTECODE="1",
            PYTHONPATH=str(ROOT / "backend/tests") + os.pathsep + str(ROOT / "backend"),
        )
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                target,
                *selector,
                "-p",
                "allocation_privacy_control",
                "-p",
                "transaction_support",
                "-p",
                "allocation_support",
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
                "--pei-allocation-case=" + case,
                "--pei-allocation-record=" + str(record),
                *(["--full-trace"] if trace == "full" else []),
            ],
            cwd=ROOT,
            env=environment,
            capture_output=True,
            text=True,
            timeout=90,
        )
        if not report.is_file() or not record.stat().st_size:
            return "missing_report"
        if any(path.stat().st_mode & 0o077 for path in (record, report)):
            return "unsafe_permissions"
        xml = report.read_text(encoding="utf-8")
        cases = ET.fromstring(xml).findall(".//testcase")
        name_expected = target.split("::")[-1].split("[")[0]
        count = (
            36
            if "pair_fks" in target
            else (
                13
                if target.endswith("test_confidence_exactness")
                else (
                    2
                    if target.endswith(
                        (
                            "test_category_locks_follow_uuid_order_for_opposite_inputs",
                            "test_exact_balance_rejects_caller_set",
                        )
                    )
                    else 1
                )
            )
        )
        if len(cases) != count or any(
            node.attrib.get("name", "").split("[")[0] != name_expected for node in cases
        ):
            return "wrong_regression_identity"
        if any(
            node.find("error") is not None or node.find("skipped") is not None
            for node in cases
        ) or result.returncode != int(fail):
            return "runner_error"
        failures = [node for node in cases if node.find("failure") is not None]
        if len(failures) != (count if fail else 0) or any(
            "Private transaction assertion failed"
            not in ET.tostring(node, encoding="unicode")
            for node in failures
        ):
            return "wrong_failure"
        sentinels = json.loads(record.read_text(encoding="utf-8"))
        if (
            not sentinels["restored"]
            or len(sentinels["completed"]) != count
            or (fail and (not sentinels["armed"] or not all(sentinels["completed"])))
        ):
            return "unarmed_or_wrong_detector"
        blobs = (result.stdout, result.stderr, xml)
        disclosed = any(
            secret in blob for secret in sentinels["strings"] for blob in blobs
        ) or any(
            re.search(r"(?<![\w.])" + re.escape(secret) + r"(?![\w.])", blob)
            for secret in sentinels["scalars"]
            for blob in blobs
        )
        if disclosed:
            if case == "boundary" and not any(
                re.fullmatch(r"[0-9a-f-]{32,36}", secret) and secret in blob
                for secret in sentinels["strings"]
                for blob in blobs
            ):
                return "wrong_disclosure"
            return "disclosed"
        return "private"


def run_control(setup: AllocationSetup, case: str, trace: str) -> str:
    # Capture/report/SQL exception frames unwind before any parent assertion.
    try:
        files = sorted((ROOT / "backend").rglob("*.py"))
        before = [hashlib.sha256(path.read_bytes()).digest() for path in files]
        selector = (
            ["-k=-" + case.removesuffix("_fk")]
            if case.endswith("_fk")
            else (["-k", "under or over"] if case == "sum" else [])
        )
        target = TARGETS[case]
        if case not in PRIVACY:
            original = _capture(
                setup.scenario.engine,
                case="passing",
                trace=trace,
                target=target,
                fail=False,
                selector=selector,
            )
            if original != "private":
                return "original_" + original
        outcome = _capture(
            setup.scenario.engine,
            case=case,
            trace=trace,
            target=target,
            fail=case != "passing",
            selector=selector,
        )
        expected = "disclosed" if case == "boundary" else "private"
        if outcome != expected:
            return outcome
        if case not in PRIVACY:
            restored = _capture(
                setup.scenario.engine,
                case="passing",
                trace=trace,
                target=target,
                fail=False,
                selector=selector,
            )
            if restored != "private" or before != [
                hashlib.sha256(path.read_bytes()).digest() for path in files
            ]:
                return "restoration_failed"
            return "detected_and_restored"
        return (
            outcome
            if before == [hashlib.sha256(path.read_bytes()).digest() for path in files]
            else "source_changed"
        )
    except Exception as error:
        print("Native allocation runner exception class:", type(error).__name__)
        return "runner_error"
