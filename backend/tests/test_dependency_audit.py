"""Offline proof that audit findings/outages fail CI without suppressing either scan."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/audit-dependencies.sh"


@pytest.mark.parametrize("failure", ["none", "uv", "uvx", "pnpm"])
@pytest.mark.parametrize("exceptions", [False, True])
def test_audit_commands_and_failure_exit(
    tmp_path: Path, failure: str, exceptions: bool
) -> None:
    (tmp_path / ".github").mkdir()
    advisory = "GHSA-2345-6789-cfgh"
    (tmp_path / ".github/audit-ignores.txt").write_text(
        "# Synthetic test only\n\n"
        + (f"{advisory} # reason; owner; review date\n" if exceptions else "")
    )
    fake = tmp_path / "fake"
    fake.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        "from pathlib import Path\n"
        "name = Path(sys.argv[0]).name\n"
        "with open('calls.jsonl', 'a') as log:\n"
        "    log.write(json.dumps([name, *sys.argv[1:]]) + '\\n')\n"
        "sys.exit(1 if name == os.environ['AUDIT_TEST_FAILURE'] else 0)\n"
    )
    fake.chmod(0o700)
    for name in ("uv", "uvx", "pnpm"):
        (tmp_path / name).symlink_to(fake)
    result = subprocess.run(
        ["bash", str(SCRIPT)],
        cwd=tmp_path,
        env={
            **os.environ,
            "PATH": f"{tmp_path}:{os.environ['PATH']}",
            "AUDIT_TEST_FAILURE": failure,
        },
        capture_output=True,
        check=False,
    )
    assert result.returncode == (0 if failure == "none" else 1), result.stderr
    calls = [
        json.loads(line) for line in (tmp_path / "calls.jsonl").read_text().splitlines()
    ]
    assert calls[0][:-1] == [
        "uv",
        "export",
        "--frozen",
        "--package",
        "personal-expense-intelligence-backend",
        "--no-dev",
        "--no-hashes",
        "--no-emit-workspace",
        "--output-file",
    ]
    assert not Path(calls[0][-1]).exists()  # temporary export is removed on failure too
    if failure == "uv":
        assert len(calls) == 1
        return
    assert calls[1] == [
        "uvx",
        "pip-audit==2.9.0",
        "--no-deps",
        "--disable-pip",
        *(["--ignore-vuln", advisory] if exceptions else []),
        "-r",
        calls[0][-1],
    ]
    assert calls[2] == [
        "pnpm",
        "audit",
        "--prod",
        "--audit-level",
        "high",
        *(["--ignore", advisory] if exceptions else []),
    ]


@pytest.mark.parametrize(
    "entry", ["--ignore-unfixable # unsafe", "GHSA-2345-6789-cfgh"]
)
def test_invalid_exception_fails_before_audit(tmp_path: Path, entry: str) -> None:
    (tmp_path / ".github").mkdir()
    (tmp_path / ".github/audit-ignores.txt").write_text(entry + "\n")
    result = subprocess.run(
        ["bash", str(SCRIPT)], cwd=tmp_path, capture_output=True, check=False
    )
    assert result.returncode == 1
    assert b"Invalid audit exception" in result.stderr
