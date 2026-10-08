"""Native PEI-024 reports: payloads stay inside disposable capture/work frames."""

import hashlib
import inspect
import json
import logging
import math
import os
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from threading import RLock
from typing import Any, cast
from uuid import uuid4

import pytest
from test_payment_method_schema_postgres import owned_database
from transaction_api_support import AggregateSetup
from transaction_privacy_control import Control

ROOT = Path(__file__).resolve().parents[2]
HTTP = "backend/tests/test_transaction_api_http.py::"
ISOLATION = "backend/tests/test_transaction_api_isolation_postgres.py::"
WRITES = "backend/tests/test_transaction_api_writes_postgres.py::"
READS = "backend/tests/test_transaction_api_reads_postgres.py::"
RACES = "backend/tests/test_transaction_api_concurrency_postgres.py::"
TARGETS = {
    "input": HTTP + "test_transaction_json_rejects_original_invalid_values[bad_amount]",
    "auth": HTTP + "test_transaction_auth_before_validation[create]",
    "parent": ISOLATION
    + "test_foreign_parent_matches_missing_in_own_ledger[patch-confirmed-a]",
    "child": ISOLATION + "test_transaction_foreign_child_is_private[create-cash-a]",
    "total": HTTP + "test_http_fixed_error_mapping_and_complete_rollback[total]",
    "state": HTTP + "test_http_fixed_error_mapping_and_complete_rollback[state]",
    "list": ISOLATION + "test_transaction_http_tenant_matrix[list-a]",
    "detail": HTTP + "test_five_operations_success_shape_location_and_no_store",
    "primitive": WRITES
    + "test_financial_change_requires_explicit_full_set_and_exact_total",
    "audit": WRITES
    + "test_audit_or_materialization_failure_rolls_back_aggregate[patch-runtime]",
    "commit": HTTP
    + "test_http_unconfirmed_commit_has_no_success_or_cleanup_authority[lost_ack]",
    "witness": RACES
    + "test_completed_mutation_batch_has_exact_observer_reconciliation",
    "cursor": HTTP + "test_raw_query_is_bounded_strict_and_scoped[bad_cursor]",
    "setup": HTTP + "test_five_operations_success_shape_location_and_no_store",
    "teardown": HTTP + "test_five_operations_success_shape_location_and_no_store",
    "passing": HTTP + "test_transaction_json_rejects_original_invalid_values",
    "work_boundary": ISOLATION
    + "test_transaction_foreign_child_is_private[create-cash-a]",
    "fixture_boundary": HTTP
    + "test_five_operations_success_shape_location_and_no_store",
    "scanner_boundary": ISOLATION
    + "test_transaction_foreign_child_is_private[create-cash-a]",
}
PRIVACY = set(TARGETS) - {"work_boundary", "fixture_boundary", "scanner_boundary"}
_key = pytest.StashKey["AggregateControl"]()


@dataclass(repr=False)
class AggregateControl(Control):
    mode: str = "baseline"
    detected: bool = False
    completed: list[bool] = field(default_factory=list)
    lock: Any = field(default_factory=RLock)
    assertions: int = 0
    reason: list[str] = field(default_factory=list)
    trace_path: Path | None = None

    def remember(self, value: object) -> None:
        with self.lock:
            if isinstance(value, float) and not math.isfinite(value):
                return  # Public invalid-JSON token, not a private numeric value.
            # Public protocol/schema vocabulary is not private row content and
            # also appears in filenames and static traceback source.
            if isinstance(value, str) and value in {
                "transaction",
                "transaction.created",
                "transaction.updated",
                "transaction.voided",
                "Unclassified",
            }:
                return
            super().remember(value)

    def save(self) -> None:
        with self.lock, self.path.open("w", encoding="utf-8") as stream:
            json.dump(
                {
                    "strings": sorted(self.strings),
                    "scalars": sorted(self.scalars),
                    "armed": self.armed,
                    "restored": self.restored,
                    "detected": self.detected,
                    "completed": self.completed,
                    "reason": self.reason,
                },
                stream,
            )


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--pei-aggregate-case", default="passing")
    parser.addoption("--pei-aggregate-mode", default="baseline")
    parser.addoption("--pei-aggregate-record", default=None)
    parser.addoption("--pei-aggregate-trace", default=None)


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_setup(item: pytest.Item) -> None:
    record = item.config.getoption("--pei-aggregate-record")
    if record is None:
        return
    state = AggregateControl(
        Path(record),
        str(item.config.getoption("--pei-aggregate-case")),
        mode=str(item.config.getoption("--pei-aggregate-mode")),
        trace_path=Path(item.config.getoption("--pei-aggregate-trace")),
    )
    if state.path.stat().st_size:
        previous = json.loads(state.path.read_text())
        state.strings.update(previous["strings"])
        state.scalars.update(previous["scalars"])
        state.completed.extend(previous["completed"])
    item.stash[_key] = state
    if state.mode == "exercise" and state.case in {
        "setup",
        "teardown",
        "fixture_boundary",
    }:
        from transaction_api_fixture_privacy_control import install

        install(item, state)
    state.save()


def _record_response(state: AggregateControl, response: Any) -> None:
    try:
        state.remember(response.json())
    except ValueError:
        pass
    state.remember(str(response.request.url))
    state.remember(response.headers.get("Location", ""))
    if response.status_code >= 400:
        state.armed = True
    state.save()


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_call(item: pytest.Function) -> None:
    state = item.stash.get(_key, None)
    if state is None:
        return
    import transaction_api_support as support

    from app import transaction_service as service

    module = getattr(item, "module")
    setup = getattr(item, "funcargs").get("transaction_api_setup")
    if setup is None:
        return
    from sqlalchemy import insert

    from app.models import AuditEvent

    # Sensitive fields not necessarily present in a particular native test.
    # Exact keys are registered only after this control-owned commit returns.
    setup.payments.commit_method(
        ledger_id=setup.pair.b.ledger_id,
        type="card",
        last_four="8462",
        network="Private control network",
        nickname="Private control nickname",
        institution="Private control institution",
    )
    private_event = uuid4()
    with setup.engine.begin() as connection:
        connection.execute(
            insert(AuditEvent).values(
                id=private_event,
                ledger_id=setup.pair.b.ledger_id,
                user_id=setup.pair.b.user_id,
                event_type="private control event",
                resource_type="private control resource",
                request_id=str(uuid4()),
                metadata_json={"sentinel": "Private audit metadata sentinel"},
            )
        )
    setup.ownership.audits.add(private_event)
    state.remember(support.snapshot_aggregate_database(setup.engine).rows)
    state.remember(setup.engine.url.render_as_string(hide_password=False))
    state.remember((setup.pair.a.subject, setup.pair.b.subject))
    original_snapshot = support.snapshot_aggregate_database

    def snapshot(engine: Any) -> Any:
        result = original_snapshot(engine)
        state.remember(result.rows)
        state.remember(engine.url.render_as_string(hide_password=False))
        state.save()
        return result

    state.patch.setattr(support, "snapshot_aggregate_database", snapshot)
    if hasattr(module, "snapshot_aggregate_database"):
        state.patch.setattr(module, "snapshot_aggregate_database", snapshot)
    original_token = setup.token_for

    def token(**kwargs: Any) -> str:
        result = original_token(**kwargs)
        state.remember(result)
        state.save()
        return cast(str, result)

    state.patch.setattr(setup, "token_for", token)
    original_request = setup.client.request

    def request(*args: Any, **kwargs: Any) -> Any:
        state.remember(kwargs.get("json"))
        content = kwargs.get("content")
        if isinstance(content, bytes):
            try:
                state.remember(json.loads(content.decode("utf-8")))
            except (ValueError, UnicodeError, RecursionError):
                pass
        response = original_request(*args, **kwargs)
        _record_response(state, response)
        return response

    state.patch.setattr(setup.client, "request", request)
    original_audit = service._insert_transaction_audit

    def audit(**kwargs: Any) -> None:
        state.remember(
            {
                key: value
                for key, value in kwargs.items()
                if key not in {"connection", "access"}
            }
        )
        state.remember((kwargs["access"].ledger_id, kwargs["access"].user_id))
        original_audit(**kwargs)
        state.armed = True
        state.save()

    state.patch.setattr(service, "_insert_transaction_audit", audit)
    original_reconcile = support.AggregateOwnership.reconcile_batch

    def reconcile(self: Any, witnesses: Any) -> None:
        original_reconcile(self, witnesses)
        state.remember(original_snapshot(self.scenario.engine).rows)
        if state.case == "witness":
            state.armed = True
        state.save()

    state.patch.setattr(support.AggregateOwnership, "reconcile_batch", reconcile)
    original_ensure = module.ensure

    def checked(condition: bool) -> None:
        caller = inspect.currentframe()
        native = (
            caller is not None
            and caller.f_back is not None
            and caller.f_back.f_code.co_name == item.originalname
        )
        if native:
            state.assertions += 1
        forced = (
            state.mode == "exercise"
            and state.case in PRIVACY | {"work_boundary", "scanner_boundary"}
            and state.case not in {"passing", "setup", "teardown"}
            and native
            and state.armed
            and (state.case != "state" or state.assertions == 5)
            and (state.case != "detail" or state.assertions >= 3)
            and (state.case != "primitive" or state.assertions >= 4)
        )
        if forced or not condition:
            state.detected = True
            state.save()
        if forced:
            # Deliberate native assertion, after real parsing/DB/HTTP work. Both
            # pytest capture buffers must be cleared by the actual work boundary.
            logging.getLogger().error("%s", sorted(state.strings))
        original_ensure(False if forced else condition)

    state.patch.setattr(module, "ensure", checked)
    if state.mode == "exercise" and state.case in {"work_boundary", "scanner_boundary"}:
        item.obj = item.obj.__wrapped__
        setattr(item.obj, "_private_transaction_test", True)
    if state.mode == "exercise" and state.case not in PRIVACY | {
        "work_boundary",
        "fixture_boundary",
        "scanner_boundary",
    }:
        from transaction_api_sensitivity_control import install

        install(item, state)
    if state.mode == "exercise" and state.case not in {
        "work_boundary",
        "scanner_boundary",
    }:
        original_work = item.obj.__wrapped__

        def observe_work(*args: Any, **kwargs: Any) -> None:
            try:
                original_work(*args, **kwargs)
            except BaseException as error:
                frames = []
                trace = error.__traceback__
                while trace is not None:
                    frames.append(trace.tb_frame.f_code.co_name)
                    trace = trace.tb_next
                state.reason = [type(error).__name__, *frames]
                if (
                    state.case == "list_scope"
                    and type(error) is AssertionError
                    and "assert_no_foreign_ids" in frames
                ):
                    state.detected = True
                state.save()
                raise

        cell = next(
            cell for cell in item.obj.__closure__ if cell.cell_contents is original_work
        )
        cell.cell_contents = observe_work
        state.undo.append(lambda: setattr(cell, "cell_contents", original_work))
    state.save()


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_runtest_teardown(item: pytest.Item) -> Any:
    try:
        yield
    finally:
        state = item.stash.get(_key, None)
        if state is not None:
            state.patch.undo()
            for undo in reversed(state.undo):
                undo()
            state.restored = True
            state.completed.append(state.detected)
            state.save()


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item: pytest.Item, call: Any) -> Any:
    outcome = yield
    state = item.stash.get(_key, None)
    if state is not None and state.trace_path is not None:
        report = outcome.get_result()
        if call.excinfo is not None and not state.reason:
            state.reason = [call.excinfo.type.__name__] + [
                frame.name for frame in call.excinfo.traceback
            ]
            state.save()
        with state.trace_path.open("a", encoding="utf-8") as stream:
            stream.write(str(report.longrepr) + "\n")


def _disclosed(sentinels: dict[str, Any], blobs: tuple[str, ...]) -> bool:
    return any(
        value in blob for value in sentinels["strings"] for blob in blobs
    ) or any(
        re.search(r"(?<![\w.])" + re.escape(value) + r"(?![\w.])", blob)
        for value in sentinels["scalars"]
        for blob in blobs
    )


def _capture(setup: AggregateSetup, case: str, trace: str, mode: str) -> str:
    target = TARGETS[case]
    with (
        owned_database(setup.engine) as child,
        tempfile.TemporaryDirectory(prefix="pei024-private-") as name,
    ):
        directory = Path(name)
        directory.chmod(0o700)
        record, report, complete_trace = (
            directory / "sentinels.json",
            directory / "junit.xml",
            directory / "trace.txt",
        )
        for path in (record, report, complete_trace):
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            os.close(descriptor)
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                target,
                "-p",
                "transaction_api_privacy_control",
                "-p",
                "transaction_support",
                "-p",
                "transaction_api_support",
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
                "--pei-aggregate-case=" + case,
                "--pei-aggregate-mode=" + mode,
                "--pei-aggregate-record=" + str(record),
                "--pei-aggregate-trace=" + str(complete_trace),
                *(["--full-trace"] if trace == "full" else []),
            ],
            cwd=ROOT,
            env={
                **os.environ,
                "PEI_TEST_DATABASE_URL": child.url.render_as_string(
                    hide_password=False
                ),
                "PYTHONDONTWRITEBYTECODE": "1",
                "PYTHONPATH": str(ROOT / "backend/tests")
                + os.pathsep
                + str(ROOT / "backend"),
            },
            capture_output=True,
            text=True,
            timeout=90,
        )
        if not all(path.stat().st_size for path in (record, report, complete_trace)):
            return "missing_report"
        if any(
            path.stat().st_mode & 0o077 for path in (record, report, complete_trace)
        ):
            return "unsafe_permissions"
        sentinels = json.loads(record.read_text())
        xml = report.read_text()
        cases = ET.fromstring(xml).findall(".//testcase")
        expected_count = 17 if case == "passing" else 1
        if len(cases) != expected_count or any(
            node.attrib.get("name", "").split("[")[0]
            != target.split("::")[-1].split("[")[0]
            for node in cases
        ):
            return "wrong_regression_identity"
        errors = [node for node in cases if node.find("error") is not None]
        failures = [node for node in cases if node.find("failure") is not None]
        fail = mode == "exercise" and case != "passing"
        fixture = case in {"setup", "teardown", "fixture_boundary"} and fail
        if (
            result.returncode != int(fail)
            or any(node.find("skipped") is not None for node in cases)
            or len(errors) != int(fixture)
            or len(failures) != int(fail and not fixture)
        ):
            return "runner_error"
        if not sentinels["restored"] or len(sentinels["completed"]) != expected_count:
            return "restoration_failed"
        if fail and (not sentinels["armed"] or not all(sentinels["completed"])):
            return "unarmed_or_wrong_detector"
        if fail and case not in {
            "work_boundary",
            "fixture_boundary",
            "scanner_boundary",
        }:
            message = (
                "Private aggregate fixture setup failed"
                if case == "setup"
                else "Private aggregate fixture cleanup failed"
                if case == "teardown"
                else "Private transaction assertion failed"
            )
            node = (errors or failures)[0]
            if message not in "".join(node.itertext()):
                return "wrong_failure_boundary"
        if (
            len(
                [
                    value
                    for value in sentinels["strings"]
                    if re.fullmatch(r"[0-9a-f-]{32,36}", value)
                ]
            )
            < 3
        ):
            return "missing_sentinels"
        blobs = (result.stdout, result.stderr, complete_trace.read_text(), xml)
        disclosed = _disclosed(sentinels, blobs)
        uuid_disclosed = any(
            re.fullmatch(r"[0-9a-f-]{32,36}", value) and value in blob
            for value in sentinels["strings"]
            for blob in blobs
        )
        if (
            case == "scanner_boundary"
            and mode == "exercise"
            and uuid_disclosed
            and not disclosed
        ):
            return "scanner_missed"
        if (
            disclosed
            and case in {"work_boundary", "fixture_boundary", "scanner_boundary"}
            and not any(
                re.fullmatch(r"[0-9a-f-]{32,36}", value) and value in blob
                for value in sentinels["strings"]
                for blob in blobs
            )
        ):
            return "wrong_disclosure"
        return "disclosed" if disclosed else "private"


def run_control(setup: AggregateSetup, case: str, trace: str) -> str:
    try:
        from transaction_api_sensitivity_control import TARGETS as MUTANT_TARGETS

        TARGETS.update(MUTANT_TARGETS)
        files = sorted((ROOT / "backend").rglob("*.py")) + [
            ROOT / "backend/app/data/iso4217_codes.json"
        ]
        before = [hashlib.sha256(path.read_bytes()).digest() for path in files]
        mutant = case not in PRIVACY
        if mutant and _capture(setup, case, trace, "baseline") != "private":
            return "original_failed"
        if case == "scanner_boundary":
            with pytest.MonkeyPatch.context() as patch:
                patch.setattr(sys.modules[__name__], "_disclosed", lambda *args: False)
                outcome = _capture(setup, case, trace, "exercise")
        else:
            outcome = _capture(setup, case, trace, "exercise")
        expected = (
            "scanner_missed"
            if case == "scanner_boundary"
            else "disclosed"
            if case in {"work_boundary", "fixture_boundary"}
            else "private"
        )
        if outcome != expected:
            return outcome
        if mutant and _capture(setup, case, trace, "baseline") != "private":
            return "restored_failed"
        if before != [hashlib.sha256(path.read_bytes()).digest() for path in files]:
            return "source_changed"
        return "detected_and_restored" if mutant else "private"
    except Exception:
        return "runner_error"
