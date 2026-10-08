"""Owner-only native failure controls; raw reports never leave capture frames.

PYTEST_DONT_REWRITE
"""

import hashlib
import json
import logging
import os
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
from acceptance_process import assert_browser_artifacts_private, run_acceptance_command
from frontend_transaction_support import (
    FinancialBrowserSetup,
    financial_setup,
    private_financial_failures,
)
from sqlalchemy import inspect, select, text
from test_payment_method_schema_postgres import owned_database
from transaction_api_privacy_control import AggregateControl
from transaction_api_support import AggregateSetup
from transaction_support import ensure

from app.models import Transaction

ROOT = Path(__file__).resolve().parents[2]
TARGET = (
    "backend/tests/frontend_transaction_privacy_control.py::test_native_financial_child"
)
BROWSER_PRIVATE = (
    "financial-private-note-sentinel",
    "financial-private-profile-sentinel",
    "financial-private-card-sentinel",
    "financial-private-token-sentinel",
    "financial-private-cursor-sentinel",
    "https://financial-private.example.invalid/path",
    "postgresql://financial-private-database.invalid/pei_test",
    "8374625190.1234",
)


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--pei-financial-case", default="passing")
    parser.addoption("--pei-financial-record", default=None)
    parser.addoption("--pei-financial-mode", default="baseline")


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_call(item: pytest.Function) -> None:
    if item.config.getoption("--pei-financial-mode") == "disclose":
        item.obj = item.obj.__wrapped__
        setattr(item.obj, "_private_transaction_test", True)


@private_financial_failures
def test_native_financial_child(request: pytest.FixtureRequest) -> None:
    case = request.config.getoption("--pei-financial-case")
    state = AggregateControl(
        Path(request.config.getoption("--pei-financial-record")), case
    )
    state.remember(BROWSER_PRIVATE)
    original_start = FinancialBrowserSetup.start

    def spill() -> None:
        state.armed = True
        state.save()
        value = json.dumps(sorted(state.strings))
        print(value)
        print(value, file=sys.stderr)
        logging.error("%s", value)

    def fail() -> None:
        spill()
        raise RuntimeError(json.dumps(sorted(state.strings)))

    def start(setup: FinancialBrowserSetup, fixture: pytest.FixtureRequest) -> None:
        original_start(setup, fixture)
        state.remember(setup.tokens)
        state.remember(setup.wrapper.secret)
        state.remember(setup.aggregate.engine.url.render_as_string(hide_password=False))
        state.remember(setup.snapshot().rows)
        state.save()
        if case == "setup":
            fail()

    try:
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(FinancialBrowserSetup, "start", start)
            with financial_setup(request) as setup:
                payload = setup.purchase()
                payload["notes"] = BROWSER_PRIVATE[0]
                if case == "validation":
                    payload["amount"] = BROWSER_PRIVATE[-1] + "1"
                    ensure(
                        setup.call("POST", setup.path(), json=payload).status_code
                        == 422
                    )
                    fail()
                response = setup.call("POST", setup.path(), json=payload)
                ensure(response.status_code == 201)
                witness = setup.wrapper.witnesses[-1]
                state.remember(
                    (
                        witness.target,
                        tuple(witness.parents),
                        tuple(witness.allocations),
                        tuple(witness.audits),
                    )
                )
                state.remember(setup.snapshot().rows)
                state.save()
                if case == "operation":
                    fail()
                setup.reconcile()
                if case == "commit":
                    with setup.aggregate.engine.connect() as observer:
                        ensure(
                            observer.scalar(
                                select(Transaction.amount).where(
                                    Transaction.id == witness.target
                                )
                            )
                            is not None
                        )
                    ensure(witness.outcome == "committed" and witness.commits == 1)
                    fail()
                if case == "observer":
                    original = setup.reconcile
                    fired = False

                    def reconcile() -> None:
                        nonlocal fired
                        original()
                        if not fired:
                            fired = True
                            fail()

                    patch.setattr(setup, "reconcile", reconcile)
                    setup.reconcile()
                if case == "cleanup":
                    original_close = setup.close

                    def close() -> None:
                        original_close()
                        fail()

                    patch.setattr(setup, "close", close)
                if case == "scanner":
                    with tempfile.TemporaryDirectory(
                        prefix="financial-scanner-"
                    ) as storage:
                        output = Path(storage)
                        (output / "private.html").write_text(BROWSER_PRIVATE[0])
                        spill()
                        assert_browser_artifacts_private(output, state.strings)
                if case == "interrupt":
                    spill()
                    raise KeyboardInterrupt(BROWSER_PRIVATE[0])
                if case == "exit":
                    spill()
                    raise SystemExit(BROWSER_PRIVATE[0])
                if case == "skip":
                    spill()
                    pytest.skip(BROWSER_PRIVATE[0])
                ensure(case in {"passing", "cleanup"})
    finally:
        state.restored = True
        state.save()


def _capture_native(setup: AggregateSetup, case: str, trace: str, mode: str) -> str:
    with (
        owned_database(setup.engine) as child,
        tempfile.TemporaryDirectory(prefix="financial-native-") as storage,
    ):
        directory = Path(storage)
        directory.chmod(0o700)
        record, report = directory / "sentinels.json", directory / "junit.xml"
        for file in (record, report):
            descriptor = os.open(file, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.close(descriptor)
        result = run_acceptance_command(
            [
                sys.executable,
                "-m",
                "pytest",
                TARGET,
                "-p",
                "frontend_transaction_privacy_control",
                "-p",
                "transaction_support",
                "-p",
                "transaction_api_support",
                "-p",
                "no:cacheprovider",
                "--showlocals",
                "--tb=long",
                "-vv",
                "--junitxml=" + str(report),
                "--pei-financial-case=" + case,
                "--pei-financial-record=" + str(record),
                "--pei-financial-mode=" + mode,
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
            timeout=90,
        )
        if not all(
            file.stat().st_size and file.stat().st_mode & 0o077 == 0
            for file in (record, report)
        ):
            return "missing_or_unsafe_report"
        state = json.loads(record.read_text())
        xml = report.read_text()
        cases = ET.fromstring(xml).findall(".//testcase")
        fail = case not in {"passing", "interrupt", "skip"}
        if result.returncode != (2 if case == "interrupt" else int(fail)):
            return "wrong_exit"
        if case != "interrupt" and (
            len(cases) != 1
            or cases[0].attrib.get("name") != "test_native_financial_child"
            or (cases[0].find("failure") is not None) != fail
            or (cases[0].find("skipped") is not None) != (case == "skip")
            or cases[0].find("error") is not None
        ):
            return "wrong_native_status"
        if not state["restored"] or (case != "passing" and not state["armed"]):
            return "unarmed_or_unrestored"
        if (
            mode == "baseline"
            and fail
            and case != "exit"
            and "Private financial assertion failed" not in xml
        ):
            return "wrong_failure_boundary"
        if inspect(child).get_table_names() != ["alembic_version"]:
            return "cleanup_not_restored"
        with child.connect() as observer:
            if observer.scalar(text("SELECT count(*) FROM alembic_version")) != 0:
                return "cleanup_not_restored"
        blobs = (result.stdout, result.stderr, xml)
        if any(value in blob for value in state["strings"] for blob in blobs):
            return "disclosed"
        return "private"


def run_native_control(
    setup: AggregateSetup, case: str, trace: str, mode: str = "baseline"
) -> str:
    try:
        return _capture_native(setup, case, trace, mode)
    except Exception:
        return "runner_error"


def run_native_sensitivity(setup: AggregateSetup) -> str:
    files = [ROOT / "backend/tests/frontend_transaction_support.py", Path(__file__)]
    before = [hashlib.sha256(file.read_bytes()).digest() for file in files]
    if run_native_control(setup, "passing", "long") != "private":
        return "baseline_failed"
    if run_native_control(setup, "operation", "full", "disclose") != "disclosed":
        return "disclosure_missed"
    if run_native_control(setup, "passing", "long") != "private" or before != [
        hashlib.sha256(file.read_bytes()).digest() for file in files
    ]:
        return "restoration_failed"
    return "detected_and_restored"


def run_browser_control(mode: str) -> str:
    try:
        with tempfile.TemporaryDirectory(
            prefix="financial-browser-private-"
        ) as storage:
            output = Path(storage)
            output.chmod(0o700)
            result = run_acceptance_command(
                [
                    "pnpm",
                    "--filter",
                    "frontend",
                    "exec",
                    "playwright",
                    "test",
                    "--config",
                    "playwright.transactions-privacy.config.ts",
                    "--output",
                    str(output),
                ],
                cwd=ROOT,
                env={**os.environ, "PEI_FINANCIAL_PRIVACY_MODE": mode},
            )
            captured = result.stdout + result.stderr
            if any(value in captured for value in BROWSER_PRIVATE):
                return "disclosed"
            if mode == "suppressed":
                return (
                    "suppression_detected"
                    if result.returncode == 0 and '"passed":8' in captured
                    else "wrong_suppression"
                )
            if result.returncode == 0 or '"failed":8' not in captured:
                return "wrong_failure_count"
            if mode == "artifact":
                (output / "private.html").write_text(BROWSER_PRIVATE[0])
                try:
                    assert_browser_artifacts_private(output, BROWSER_PRIVATE)
                except AssertionError:
                    return "artifact_detected"
                return "artifact_missed"
            assert_browser_artifacts_private(output, BROWSER_PRIVATE)
            return "private"
    except Exception:
        return "runner_error"
