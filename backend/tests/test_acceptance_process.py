"""Real process ownership regressions; no database/provider prerequisites."""

import json
import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest
from acceptance_process import run_acceptance_command

CHILD = """
import os, signal, socket, sys, time
if 'uncooperative' in sys.argv:
    signal.signal(signal.SIGINT, signal.SIG_IGN)
s = socket.socket()
s.bind(('127.0.0.1', 0))
s.listen()
print(str(os.getpid()) + ':' + str(s.getsockname()[1]), flush=True)
time.sleep(60)
"""


def _listening(value: str) -> bool:
    with socket.socket() as probe:
        return probe.connect_ex(("127.0.0.1", int(value.split(":")[1]))) == 0


@pytest.mark.parametrize(
    "outcome", ["timeout", "success", "failure", "interruption", "uncooperative"]
)
def test_command_owns_ordinary_and_detached_descendants(
    tmp_path: Path, outcome: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    records = tmp_path / "owned-processes.json"
    parent = """
import json, subprocess, sys, time
children = [subprocess.Popen([sys.executable, '-c', sys.argv[1], sys.argv[3]],
    start_new_session=detached, stdout=subprocess.PIPE,
    stderr=subprocess.DEVNULL, text=True)
    for detached in (False, True)]
values = [child.stdout.readline().strip() for child in children]
with open(sys.argv[2], 'w') as stream:
    json.dump(values, stream)
print('private-process-output-sentinel', flush=True)
if sys.argv[3] in ('timeout', 'interruption', 'uncooperative'):
    time.sleep(60)
sys.exit(7 if sys.argv[3] == 'failure' else 0)
"""
    command = [sys.executable, "-c", parent, CHILD, str(records), outcome]
    # A different, test-owned child lacks this command's ownership marker.
    unrelated = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(60)"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    if outcome == "interruption":
        communicate = subprocess.Popen.communicate
        interrupted = False

        def interrupt(
            process: subprocess.Popen[str],
            input: str | None = None,
            timeout: float | None = None,
        ) -> tuple[str, str]:
            nonlocal interrupted
            if process.args == command and not interrupted:
                deadline = time.monotonic() + 2
                while not records.exists() and time.monotonic() < deadline:
                    time.sleep(0.01)
                assert records.exists(), "Descendants must exist before interruption"
                interrupted = True
                raise KeyboardInterrupt
            return communicate(process, input=input, timeout=timeout)

        monkeypatch.setattr(subprocess.Popen, "communicate", interrupt)
    try:
        if outcome in ("timeout", "uncooperative"):
            with pytest.raises(AssertionError) as failure:
                run_acceptance_command(
                    command,
                    cwd=tmp_path,
                    env=dict(os.environ),
                    timeout=2,
                )
            assert str(failure.value) == "Frontend acceptance command timed out"
            assert failure.value.__cause__ is None
            assert failure.value.__context__ is None
        elif outcome == "interruption":
            with pytest.raises(KeyboardInterrupt):
                run_acceptance_command(command, cwd=tmp_path, env=dict(os.environ))
        else:
            result = run_acceptance_command(
                command,
                cwd=tmp_path,
                env=dict(os.environ),
                timeout=2,
            )
            assert result.returncode == (7 if outcome == "failure" else 0)
        assert records.exists(), "Both descendants must launch before the deadline"
        for value in json.loads(records.read_text()):
            assert not _listening(value), "Owned descendant retained its listening port"
        assert unrelated.poll() is None, "Cleanup must preserve unrelated processes"
    finally:
        unrelated.terminate()
        unrelated.wait(timeout=2)
        # The RED run must not leak the deliberately orphaned test processes.
        if records.exists():
            for value in json.loads(records.read_text()):
                pid, _ = value.split(":")
                if not _listening(value):
                    continue
                try:
                    os.kill(int(pid), signal.SIGKILL)
                except ProcessLookupError:
                    pass
            deadline = time.monotonic() + 2
            while time.monotonic() < deadline:
                if all(
                    not _listening(value) for value in json.loads(records.read_text())
                ):
                    break
                time.sleep(0.01)


def test_launch_failure_is_sanitized_without_exception_context(tmp_path: Path) -> None:
    with pytest.raises(AssertionError) as failure:
        run_acceptance_command(
            [str(tmp_path / "private-launch-path-sentinel")],
            cwd=tmp_path,
            env=dict(os.environ),
        )
    assert str(failure.value) == "Frontend acceptance command could not start"
    assert failure.value.__cause__ is None
    assert failure.value.__context__ is None
