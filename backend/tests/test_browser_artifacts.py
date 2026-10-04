"""The acceptance runner must inspect files, not only console output."""

import json
from collections.abc import Iterator
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from acceptance_process import assert_browser_artifacts_private

PRIVATE_VALUE = "synthetic-password-private-sentinel"
TEST_ID = "0123456789abcdef0123-abcdef0123456789abcd"


@pytest.fixture
def artifact_dir(tmp_path: Path) -> Iterator[Path]:
    with TemporaryDirectory(prefix="artifact-fixture-", dir=tmp_path) as storage:
        yield Path(storage)


@pytest.mark.parametrize("name", ["error-context.md", "trace.zip", "nested/page.html"])
def test_rejects_raw_artifacts_even_when_console_is_safe(
    artifact_dir: Path, name: str
) -> None:
    target = artifact_dir / name
    target.parent.mkdir(exist_ok=True)
    target.write_text(PRIVATE_VALUE)
    with pytest.raises(AssertionError) as failure:
        assert_browser_artifacts_private(artifact_dir, [PRIVATE_VALUE])
    assert str(failure.value) == "Browser artifacts violated the privacy policy"


@pytest.mark.parametrize(
    "case",
    ["malformed", "credential", "extra-field", "invalid-status"],
)
def test_rejects_payload_bearing_or_malformed_metadata(
    artifact_dir: Path, case: str
) -> None:
    bodies = {
        "malformed": "not json",
        "credential": json.dumps({"status": "failed", "failedTests": [PRIVATE_VALUE]}),
        "extra-field": json.dumps(
            {"status": "failed", "failedTests": [], "private": PRIVATE_VALUE}
        ),
        "invalid-status": json.dumps({"status": PRIVATE_VALUE, "failedTests": []}),
    }
    (artifact_dir / ".last-run.json").write_text(bodies[case])
    with pytest.raises(AssertionError) as failure:
        assert_browser_artifacts_private(artifact_dir, [PRIVATE_VALUE])
    assert str(failure.value) == "Browser artifacts violated the privacy policy"
    assert failure.value.__cause__ is None
    assert failure.value.__context__ is None


def test_accepts_only_fixed_status_and_native_test_hashes(artifact_dir: Path) -> None:
    (artifact_dir / ".last-run.json").write_text(
        json.dumps({"status": "failed", "failedTests": [TEST_ID]})
    )
    assert_browser_artifacts_private(artifact_dir, [PRIVATE_VALUE])


def test_rejects_symlink_artifacts(artifact_dir: Path) -> None:
    target = artifact_dir / "payload"
    target.write_text(PRIVATE_VALUE)
    (artifact_dir / ".last-run.json").symlink_to(target)
    with pytest.raises(AssertionError):
        assert_browser_artifacts_private(artifact_dir, [PRIVATE_VALUE])
