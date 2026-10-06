import json
import os
import re
import subprocess
import sys
from pathlib import Path
from xml.etree import ElementTree

import pytest
from sqlalchemy import Engine
from test_payment_method_schema_postgres import owned_database


def disclosed(secret: str, text: str) -> bool:
    # A four-digit last_four is a scalar, not an arbitrary substring of pytest's
    # hexadecimal memory addresses or long dates. Match every standalone scalar
    # rendering (quoted/unquoted/JSON); longer private strings remain exact scans.
    if len(secret) == 4 and secret.isascii() and secret.isdecimal():
        return (
            re.search(r"(?<![0-9a-fA-F])" + secret + r"(?![0-9a-fA-F])", text)
            is not None
        )
    return secret in text


def report_failure(
    engine: Engine,
    directory: Path,
    *,
    full_trace: bool,
    channel: str,
    method: str = "PATCH",
    kind: str = "active_card",
    vulnerable: bool = False,
) -> str | None:
    # Return a fixed result BEFORE the parent asserts, even on scanner failure.
    source, plugin = (
        directory / "test_payment_failure.py",
        directory / "payment_report_plugin.py",
    )
    receipt, trace, junit = (
        directory / "secrets.json",
        directory / "trace.txt",
        directory / "report.xml",
    )
    artifacts = (source, plugin, receipt, trace, junit)
    try:
        for artifact in artifacts:
            descriptor = os.open(artifact, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            os.close(descriptor)
        code = (
            "import payment_privacy_control as control\n"
            "import test_payment_method_isolation_postgres as isolation\n"
            "from test_category_http import category_http_setup\n"
            "from test_payment_method_support import ambiguity_setup\n"
            "def test_actual_payment_failure(category_http_setup, ambiguity_setup,\n"
            "        monkeypatch, caplog):\n"
        )
        if channel == "http":
            code += (
                "    control.install(category_http_setup, monkeypatch)\n"
                "    operation = isolation."
                "test_foreign_child_matches_missing_and_preserves_complete_state\n"
                + ("    operation = operation.__wrapped__\n" if vulnerable else "")
                + "    operation(category_http_setup, "
                + f"method={method!r}, kind={kind!r})\n"
            )
        elif channel == "direct":
            code += "    control.direct(category_http_setup)\n"
        else:
            code += (
                "    control.ancillary(ambiguity_setup, monkeypatch, "
                + f"{channel!r}, caplog)\n"
            )
        source.write_text(code)
        plugin.write_text(
            "import os\nfrom pathlib import Path\nimport pytest\n"
            "@pytest.hookimpl(hookwrapper=True)\n"
            "def pytest_runtest_makereport(item, call):\n"
            "    outcome = yield\n    report = outcome.get_result()\n"
            "    if report.when == 'call':\n"
            "        Path(os.environ['PEI_PAYMENT_TRACE']).write_text(\n"
            "            str(report.longrepr))\n"
        )
        with owned_database(engine) as child:
            environment = {
                **os.environ,
                "PYTHONPATH": os.pathsep.join(
                    (str(directory), str(Path(__file__).parent.resolve()))
                ),
                "PEI_TEST_DATABASE_URL": child.url.render_as_string(
                    hide_password=False
                ),
                "PEI_PAYMENT_SECRETS": str(receipt),
                "PEI_PAYMENT_TRACE": str(trace),
            }
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "pytest",
                    "-p",
                    "conftest",
                    "-p",
                    "payment_report_plugin",
                    str(source),
                    "--tb=long",
                    "--showlocals",
                    "--verbosity=3",
                    *(["--full-trace"] if full_trace else []),
                    "--junitxml=" + str(junit),
                ],
                cwd=directory,
                env=environment,
                capture_output=True,
                text=True,
                timeout=30,
            )
            trace_text, junit_text = trace.read_text(), junit.read_text()
            xml = ElementTree.fromstring(junit_text)
            if (
                result.returncode != 1
                or len(xml.findall(".//testcase/failure")) != 1
                or xml.findall(".//testcase/error")
                or "Private payment assertion failed" not in trace_text
            ):
                return "Payment privacy control did not reach its intended assertion"
            secrets = json.loads(receipt.read_text())
            if len(secrets) < 3:
                return "Payment privacy control did not establish sentinels"
            texts = (result.stdout, result.stderr, trace_text, junit_text)
            variants = [
                value
                for secret in secrets
                for value in (
                    secret,
                    secret.replace("-", "") if len(secret) == 36 else secret,
                )
            ]
            if any(disclosed(secret, text) for secret in variants for text in texts):
                if vulnerable:
                    return "Private payment disclosure detected"
                short = any(
                    len(secret) == 4 and disclosed(secret, text)
                    for secret in variants
                    for text in texts
                )
                return (
                    "Private payment disclosure detected: short numeric sentinel"
                    if short
                    else "Private payment disclosure detected: identifier or descriptor"
                )
            if channel == "http" and "foreign_response = client.request(" in trace_text:
                return "Payload-bearing HTTP work frame remained visible"
            if (
                channel == "direct"
                and "<private payment snapshot>" not in result.stdout
            ):
                return "Snapshot representation was not exercised"
    except (OSError, ValueError, ElementTree.ParseError, subprocess.TimeoutExpired):
        return "Payment privacy control runner failed"
    finally:
        for artifact in artifacts:
            artifact.unlink(missing_ok=True)
    return None


@pytest.mark.parametrize(
    "text,expected",
    [
        ('"last_four": "8649"', True),
        ("last_four='8649'", True),
        ("8649\n", True),
        ("address=0x8649abc0", False),
        ("date=20268649", False),
    ],
)
def test_last_four_scanner_detects_scalars_not_incidental_hex(
    text: str, expected: bool
) -> None:
    assert disclosed("8649", text) is expected


@pytest.mark.parametrize("full_trace", [False, True])
@pytest.mark.parametrize("method", ["PATCH", "DELETE"])
@pytest.mark.parametrize("kind", ["active_card", "inactive_card", "cash"])
def test_actual_http_caller_private_reports(
    postgres_engine: Engine, tmp_path: Path, full_trace: bool, method: str, kind: str
) -> None:
    failure = report_failure(
        postgres_engine,
        tmp_path,
        full_trace=full_trace,
        channel="http",
        method=method,
        kind=kind,
    )
    if failure is not None:
        raise AssertionError(failure) from None


@pytest.mark.parametrize("full_trace", [False, True])
@pytest.mark.parametrize(
    "channel", ["direct", "witness", "malformed", "commit", "log", "scanner"]
)
def test_private_helper_witness_and_failure_channels(
    postgres_engine: Engine, tmp_path: Path, full_trace: bool, channel: str
) -> None:
    failure = report_failure(
        postgres_engine, tmp_path, full_trace=full_trace, channel=channel
    )
    if failure is not None:
        raise AssertionError(failure) from None


@pytest.mark.parametrize("full_trace", [False, True])
def test_actual_caller_boundary_sensitivity(
    postgres_engine: Engine, tmp_path: Path, full_trace: bool
) -> None:
    failure = report_failure(
        postgres_engine,
        tmp_path,
        full_trace=full_trace,
        channel="http",
        vulnerable=True,
    )
    if failure != "Private payment disclosure detected":
        raise AssertionError(
            "Vulnerable payment caller did not expose its intended privacy defect"
        ) from None
