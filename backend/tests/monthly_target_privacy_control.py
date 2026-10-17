"""Target-only native failures; raw captures stay in a private disposable run."""

import hashlib
import inspect
import json
import logging
import os
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from threading import RLock
from typing import Any

import pytest
from monthly_target_support import TargetSetup
from test_payment_method_schema_postgres import owned_database
from transaction_privacy_control import Control

ROOT = Path(__file__).resolve().parents[2]
HTTP = "backend/tests/test_monthly_target_security_http_postgres.py::"
TARGETS = {
    "setup": "test_target_http_zero_notes_and_noop",
    "input": "test_target_strict_http_limits_and_errors[bad_amount]",
    "auth": "test_target_auth_precedes_parsing",
    "row": "test_target_http_zero_notes_and_noop",
    "audit": "test_target_commit_and_audit_failure_has_no_success[audit-POST]",
    "commit": "test_target_commit_and_audit_failure_has_no_success[commit-POST]",
    "witness": "test_target_http_zero_notes_and_noop",
    "teardown": "test_target_http_zero_notes_and_noop",
    "passing": "test_target_http_zero_notes_and_noop",
}
_key = pytest.StashKey["TargetControl"]()


@dataclass(repr=False)
class TargetControl(Control):
    mode: str = "baseline"
    detected: bool = False
    requests: int = 0
    reconciled: int = 0
    lock: Any = field(default_factory=RLock)
    trace: Path | None = None

    def remember(self, value: object) -> None:
        with self.lock:
            if isinstance(value, str) and value in {
                "monthly_target",
                "monthly_target.created",
                "monthly_target.updated",
                "monthly_target.cleared",
                "validation_error",
                "invalid_token",
                "authentication_required",
                "insufficient_ledger_role",
                "internal_error",
                "monthly_target_unavailable",
                "Authentication required or invalid.",
                "Invalid monthly reference request.",
                "Internal error.",
            }:
                return
            if isinstance(value, str) and re.fullmatch(
                r"[0-9]{4}-[0-9]{2}|[0-9]+\.[0-9]{4}", value
            ):
                self.strings.add(value)
            super().remember(value)

    def save(self) -> None:
        with self.lock, self.path.open("w", encoding="utf-8") as stream:
            json.dump(
                {
                    "strings": sorted(self.strings),
                    "scalars": sorted(self.scalars),
                    "armed": self.armed,
                    "detected": self.detected,
                    "restored": self.restored,
                    "requests": self.requests,
                    "reconciled": self.reconciled,
                },
                stream,
            )


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--pei-target-case", default="passing")
    parser.addoption("--pei-target-mode", default="baseline")
    parser.addoption("--pei-target-record", default=None)
    parser.addoption("--pei-target-trace", default=None)


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_setup(item: pytest.Item) -> None:
    record = item.config.getoption("--pei-target-record")
    if record is None:
        return
    state = TargetControl(
        Path(record),
        str(item.config.getoption("--pei-target-case")),
        mode=str(item.config.getoption("--pei-target-mode")),
        trace=Path(item.config.getoption("--pei-target-trace")),
    )
    item.stash[_key] = state
    if state.mode == "exercise" and state.case == "setup":
        from tenant_support import TenantScenario

        original = TenantScenario.insert_category
        calls = [0]

        def insert_category(self: Any, connection: Any, **values: Any) -> Any:
            result = original(self, connection, **values)
            state.remember((result, values["ledger_id"], tuple(self._users)))
            state.remember(connection.engine.url.render_as_string(hide_password=False))
            calls[0] += 1
            if calls[0] == 2:
                state.armed = state.detected = True
                state.save()
                raise RuntimeError("Fictional private target setup " + str(result))
            return result

        state.patch.setattr(TenantScenario, "insert_category", insert_category)
    if state.mode == "exercise" and state.case == "teardown":
        original_cleanup = TargetSetup.cleanup

        def cleanup(self: TargetSetup) -> None:
            state.remember(tuple(self.targets))
            original_cleanup(self)
            state.armed = state.detected = True
            state.save()
            logging.getLogger().error("%s", sorted(state.strings))
            raise RuntimeError("Fictional private target teardown")

        state.patch.setattr(TargetSetup, "cleanup", cleanup)
    state.save()


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_call(item: pytest.Function) -> None:
    state = item.stash.get(_key, None)
    if state is None:
        return
    module = getattr(item, "module")
    setup = getattr(item, "funcargs")["monthly_target_setup"]
    state.remember(setup.base.engine.url.render_as_string(hide_password=False))
    original_snapshot = module.snapshot

    def snapshot(*args: Any, **kwargs: Any) -> Any:
        result = original_snapshot(*args, **kwargs)
        state.remember((result[0].rows, result[1].rows))
        state.save()
        return result

    snapshot(setup)
    state.patch.setattr(module, "snapshot", snapshot)
    original_token = setup.base.token_for

    def token(**kwargs: Any) -> str:
        result = str(original_token(**kwargs))
        state.remember(result)
        state.save()
        return result

    state.patch.setattr(setup.base, "token_for", token)
    original_request = setup.base.client.request

    def request(*args: Any, **kwargs: Any) -> Any:
        state.remember(kwargs.get("json"))
        content = kwargs.get("content")
        if isinstance(content, bytes):
            try:
                state.remember(json.loads(content.decode("utf-8")))
            except (ValueError, UnicodeError, RecursionError):
                pass
        response = original_request(*args, **kwargs)
        state.requests += 1
        state.remember(response.json())
        state.remember(str(response.request.url))
        if state.case == "auth":
            state.armed = (
                response.json().get("error", {}).get("code") == "invalid_token"
            )
        elif state.case != "witness":
            state.armed = True
        state.save()
        return response

    state.patch.setattr(setup.base.client, "request", request)
    original_reconcile = TargetSetup.reconcile

    def reconcile(self: TargetSetup, witness: Any) -> None:
        original_reconcile(self, witness)
        state.reconciled += 1
        snapshot(self)
        if state.case == "witness":
            state.armed = True
        state.save()

    state.patch.setattr(TargetSetup, "reconcile", reconcile)
    original_ensure = module.ensure

    def checked(condition: bool) -> None:
        caller = inspect.currentframe()
        native = (
            caller is not None
            and caller.f_back is not None
            and caller.f_back.f_code.co_name == item.originalname
        )
        forced = (
            state.mode == "exercise"
            and state.armed
            and native
            and state.case not in {"setup", "teardown", "passing"}
        )
        if forced:
            state.detected = True
            state.save()
            logging.getLogger().error("%s", sorted(state.strings))
        original_ensure(False if forced else condition)

    state.patch.setattr(module, "ensure", checked)
    state.save()


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_runtest_teardown(item: pytest.Item) -> Any:
    try:
        yield
    finally:
        state = item.stash.get(_key, None)
        if state is not None:
            state.patch.undo()
            state.restored = True
            state.save()


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item: pytest.Item, call: Any) -> Any:
    outcome = yield
    state = item.stash.get(_key, None)
    if state is not None and state.trace is not None:
        with state.trace.open("a", encoding="utf-8") as stream:
            stream.write(str(outcome.get_result().longrepr) + "\n")


def disclosed(sentinels: dict[str, Any], blobs: tuple[str, ...]) -> bool:
    return any(
        value in blob for value in sentinels["strings"] for blob in blobs
    ) or any(
        re.search(r"(?<![\w.])" + re.escape(value) + r"(?![\w.])", blob)
        for value in sentinels["scalars"]
        for blob in blobs
    )


def capture(setup: TargetSetup, case: str, trace: str, mode: str) -> str:
    with (
        owned_database(setup.base.engine) as child,
        tempfile.TemporaryDirectory(prefix="pei028-private-") as name,
    ):
        directory = Path(name)
        directory.chmod(0o700)
        record = directory / "sentinels.json"
        report = directory / "junit.xml"
        complete = directory / "trace.txt"
        for path in (record, report, complete):
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            os.close(descriptor)
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                HTTP + TARGETS[case],
                "-p",
                "monthly_target_privacy_control",
                "-p",
                "transaction_support",
                "-p",
                "transaction_api_support",
                "-p",
                "monthly_target_support",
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
                "--pei-target-case=" + case,
                "--pei-target-mode=" + mode,
                "--pei-target-record=" + str(record),
                "--pei-target-trace=" + str(complete),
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
        if not all(path.stat().st_size for path in (record, report, complete)):
            return "missing_report"
        if any(path.stat().st_mode & 0o077 for path in (record, report, complete)):
            return "unsafe_permissions"
        sentinels = json.loads(record.read_text())
        xml = report.read_text()
        cases = ET.fromstring(xml).findall(".//testcase")
        if len(cases) != 1 or cases[0].attrib.get("name") != TARGETS[case]:
            return "wrong_regression_identity"
        fail = mode == "exercise" and case != "passing"
        fixture = fail and case in {"setup", "teardown"}
        errors = [node for node in cases if node.find("error") is not None]
        failures = [node for node in cases if node.find("failure") is not None]
        if (
            result.returncode != int(fail)
            or any(node.find("skipped") is not None for node in cases)
            or len(errors) != int(fixture)
            or len(failures) != int(fail and not fixture)
        ):
            return "runner_error"
        if not sentinels["restored"]:
            return "restoration_failed"
        if fail and not (sentinels["armed"] and sentinels["detected"]):
            return "unarmed_or_wrong_detector"
        if case != "setup" and sentinels["requests"] < 1:
            return "missing_http_work"
        if case == "witness" and sentinels["reconciled"] < 1:
            return "missing_witness_work"
        if fail:
            message = (
                "Private aggregate fixture setup failed"
                if case == "setup"
                else "Private monthly target fixture cleanup failed"
                if case == "teardown"
                else "Private transaction assertion failed"
            )
            if message not in "".join((errors or failures)[0].itertext()):
                return "wrong_failure_boundary"
        ids = [
            value
            for value in sentinels["strings"]
            if re.fullmatch(r"[0-9a-f-]{32,36}", value)
        ]
        if len(ids) < 3:
            return "missing_sentinels"
        blobs = (result.stdout, result.stderr, complete.read_text(), xml)
        if not disclosed(sentinels, (ids[0],)):
            return "scanner_failed"
        return "disclosed" if disclosed(sentinels, blobs) else "private"


def run_control(setup: TargetSetup, case: str, trace: str) -> str:
    try:
        files = sorted((ROOT / "backend").rglob("*.py"))
        before = [hashlib.sha256(path.read_bytes()).digest() for path in files]
        if capture(setup, case, trace, "baseline") != "private":
            return "baseline_failed"
        outcome = (
            "private" if case == "passing" else capture(setup, case, trace, "exercise")
        )
        if before != [hashlib.sha256(path.read_bytes()).digest() for path in files]:
            return "source_changed"
        return outcome
    except Exception:
        return "runner_error"
