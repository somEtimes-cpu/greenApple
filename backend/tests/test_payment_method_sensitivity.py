import json
import os
import subprocess
import sys
from pathlib import Path
from xml.etree import ElementTree

import pytest
from sqlalchemy import Engine
from test_payment_method_schema_postgres import owned_database


def sensitivity_failure(engine: Engine, directory: Path, kind: str) -> str | None:
    source, report, restored = (
        directory / "test_mutant.py",
        directory / "mutant.xml",
        directory / "restored",
    )
    private_ids = directory / "mutant-private-ids.json"
    artifacts = (source, report, restored, private_ids)
    try:
        for artifact in artifacts:
            descriptor = os.open(artifact, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            os.close(descriptor)
        source.write_text(
            "from test_payment_method_support import ambiguity_setup\n"
            "from payment_sensitivity_control import weaken, exercise\n"
            "def test_real_mutant(ambiguity_setup, monkeypatch):\n"
            f"    with weaken(ambiguity_setup, monkeypatch, {kind!r}):\n"
            f"        exercise(ambiguity_setup, monkeypatch, {kind!r})\n"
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
                "PEI_PAYMENT_RESTORED": str(restored),
                "PEI_PAYMENT_MUTANT_IDS": str(private_ids),
            }
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "pytest",
                    "-p",
                    "conftest",
                    str(source),
                    "--tb=long",
                    "--showlocals",
                    "--full-trace",
                    "--verbosity=3",
                    "--junitxml=" + str(report),
                ],
                cwd=directory,
                env=environment,
                capture_output=True,
                text=True,
                timeout=30,
            )
            xml = ElementTree.fromstring(report.read_text())
            failures = xml.findall(".//testcase/failure")
            expected = (
                "DID NOT RAISE"
                if kind == "database_digits"
                else "Private payment assertion failed"
            )
            if (
                result.returncode != 1
                or len(failures) != 1
                or xml.findall(".//testcase/error")
                or expected not in (failures[0].text or "")
            ):
                return "Payment mutation did not reach its intended assertion"
            if restored.read_text() != "restored":
                return "Payment mutation restoration was not confirmed"
            if kind == "list":
                ids = json.loads(private_ids.read_text())
                if len(set(ids)) < 3:
                    return "List mutation privacy sentinels were not established"
                texts = (result.stdout, result.stderr, report.read_text())
                if any(
                    value in text.lower()
                    for key in ids
                    for value in (key, key.replace("-", ""))
                    for text in texts
                ):
                    return "List mutation disclosed foreign private identifiers"
    except (OSError, ValueError, ElementTree.ParseError, subprocess.TimeoutExpired):
        return "Payment mutation runner failed"
    finally:
        for artifact in artifacts:
            artifact.unlink(missing_ok=True)
    return None


@pytest.mark.parametrize(
    "kind",
    [
        "list",
        "target",
        "extra",
        "digits",
        "merged",
        "database_digits",
        "cash",
        "premature",
    ],
)
def test_real_payment_mutations_are_detected_and_restored(
    postgres_engine: Engine, tmp_path: Path, kind: str
) -> None:
    failure = sensitivity_failure(postgres_engine, tmp_path, kind)
    if failure is not None:
        raise AssertionError(failure) from None
