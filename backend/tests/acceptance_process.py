"""Test-owned frontend subprocess execution (not application code)."""

import json
import os
import re
import signal
import subprocess
import time
import uuid
from collections.abc import Iterable
from pathlib import Path


def assert_browser_artifacts_private(
    output_dir: Path, private_values: Iterable[str]
) -> None:
    safe = False
    try:
        files = [
            item
            for item in output_dir.rglob("*")
            if item.is_symlink() or not item.is_dir()
        ]
        metadata_file = output_dir / ".last-run.json"
        if (
            not output_dir.is_symlink()
            and files == [metadata_file]
            and not metadata_file.is_symlink()
        ):
            contents = metadata_file.read_text()
            metadata = json.loads(contents)
            safe = (
                not any(value in contents for value in private_values)
                and isinstance(metadata, dict)
                and set(metadata) == {"status", "failedTests"}
                and metadata["status"]
                in ("passed", "failed", "timedout", "interrupted")
                and isinstance(metadata["failedTests"], list)
                and all(
                    isinstance(value, str)
                    and re.fullmatch(r"[0-9a-f]{20}-[0-9a-f]{20}", value)
                    for value in metadata["failedTests"]
                )
            )
    except (OSError, ValueError, UnicodeError):
        pass
    if not safe:
        # Outside exception handlers: never attach raw file/JSON contents.
        raise AssertionError("Browser artifacts violated the privacy policy")


def _owned_pids(marker: str) -> list[int]:
    # The approved POSIX runners and pinned Node/Playwright processes inherit
    # this test-only marker, including independently detached process groups.
    # Never print the process table: it contains other processes' environments.
    result = subprocess.run(
        ["ps", "ewwaxo", "pid=,command="],
        capture_output=True,
        text=True,
        errors="replace",
        check=False,
    )
    if result.returncode:
        raise AssertionError("Acceptance process ownership scan failed")
    pattern = re.compile(
        rf"(?:^|\s)GREENAPPLE_ACCEPTANCE_PROCESS_OWNER={marker}(?:\s|$)"
    )
    return [
        int(line.split(maxsplit=1)[0])
        for line in result.stdout.splitlines()
        if pattern.search(line)
    ]


def _cleanup(process: subprocess.Popen[str], marker: str) -> None:
    graceful_deadline = time.monotonic() + 5
    hard_deadline = graceful_deadline + 2
    signaled: set[int] = set()
    while True:
        process.poll()  # Reap the direct child, even when descendants detached.
        pids = _owned_pids(marker)
        if not pids:
            break
        now = time.monotonic()
        if now >= hard_deadline:
            raise AssertionError("Acceptance process cleanup failed")
        for pid in pids:
            if now < graceful_deadline and pid in signaled:
                continue
            try:
                os.kill(
                    pid, signal.SIGINT if now < graceful_deadline else signal.SIGKILL
                )
            except ProcessLookupError:
                pass
            signaled.add(pid)
        time.sleep(0.02)
    drained = False
    try:
        process.communicate(timeout=1)
        drained = True
    except subprocess.TimeoutExpired:
        pass
    if not drained:
        raise AssertionError("Acceptance process cleanup failed")


def run_acceptance_command(
    command: list[str], *, cwd: Path, env: dict[str, str], timeout: float = 180
) -> subprocess.CompletedProcess[str]:
    if os.name != "posix":
        raise AssertionError("Frontend acceptance requires a POSIX process runner")
    marker = uuid.uuid4().hex
    _owned_pids(marker)  # Fail before launch if ownership cannot be inspected.
    process: subprocess.Popen[str] | None = None
    failure: str | None = None
    output = ("", "")
    try:
        process = subprocess.Popen(
            command,
            cwd=cwd,
            env={**env, "GREENAPPLE_ACCEPTANCE_PROCESS_OWNER": marker},
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=True,
        )
        output = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        failure = "Frontend acceptance command timed out"
    except OSError:
        failure = "Frontend acceptance command could not start"
    finally:
        if process is not None:
            _cleanup(process, marker)
    # Outside the handlers: no payload-bearing TimeoutExpired/OSError context.
    # KeyboardInterrupt/SystemExit propagate, after the same owned cleanup.
    if failure:
        raise AssertionError(failure)
    assert process is not None and process.returncode is not None
    return subprocess.CompletedProcess(command, process.returncode, *output)
