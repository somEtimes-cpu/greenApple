import pytest
from pydantic import ValidationError

from app.evidence.contracts import EvidenceUploadLimits, EvidenceUploadMetadata
from app.storage import MAX_OBJECT_BYTES


def test_upload_limits_follow_v1_and_storage_bounds() -> None:
    limits = EvidenceUploadLimits()
    assert limits.max_files == 20
    assert limits.max_file_bytes == MAX_OBJECT_BYTES == 20 * 1024 * 1024
    assert limits.max_bundle_bytes == 100 * 1024 * 1024
    for values in (
        {"max_files": 21},
        {"max_files": 0},
        {"max_files": True},
        {"max_file_bytes": MAX_OBJECT_BYTES + 1},
        {"max_file_bytes": 0},
        {"max_bundle_bytes": 0},
    ):
        with pytest.raises(ValidationError):
            EvidenceUploadLimits.model_validate(values)


def test_upload_environment_is_configurable_and_invalid_values_are_private(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("EVIDENCE_UPLOAD_MAX_FILES", "3")
    monkeypatch.setenv("EVIDENCE_UPLOAD_MAX_FILE_BYTES", "1000")
    monkeypatch.setenv("EVIDENCE_UPLOAD_MAX_BUNDLE_BYTES", "2000")
    assert EvidenceUploadLimits.from_environment() == EvidenceUploadLimits(
        max_files=3, max_file_bytes=1000, max_bundle_bytes=2000
    )
    for raw in ("private-sentinel", "-1", "1.5", "0", "9" * 500):
        monkeypatch.setenv("EVIDENCE_UPLOAD_MAX_FILES", raw)
        with pytest.raises(ValueError) as caught:
            EvidenceUploadLimits.from_environment()
        assert str(caught.value) == "Invalid evidence upload configuration"


def test_metadata_is_bounded_and_excludes_client_authority() -> None:
    assert EvidenceUploadMetadata().source_type == "other"
    assert len(EvidenceUploadMetadata(title="x" * 255).title or "") == 255
    for data in (
        {"title": "x" * 256},
        {"source_type": "unknown"},
        {"ledger_id": "untrusted"},
        {"created_by_user_id": "untrusted"},
    ):
        with pytest.raises(ValidationError):
            EvidenceUploadMetadata.model_validate(data)
