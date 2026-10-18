import pytest

from app.evidence_contracts import EvidenceUploadError
from app.evidence_media import sniff_media_type


@pytest.mark.parametrize(
    "prefix,expected",
    [
        (b"\xff\xd8\xff\xe0", "image/jpeg"),
        (b"\x89PNG\r\n\x1a\n", "image/png"),
        (b"RIFF\x00\x00\x00\x00WEBP", "image/webp"),
        (b"%PDF-1.7", "application/pdf"),
        (b"%PDF-2.0", "application/pdf"),
    ],
)
def test_supported_signatures(prefix: bytes, expected: str) -> None:
    assert sniff_media_type(prefix) == expected


@pytest.mark.parametrize(
    "prefix",
    [
        b"",
        b"<html>image/jpeg</html>",
        b"MZ",
        b"PK\x03\x04",
        b"\xff\xd8",
        b"GIF89a",
        b"RIFF\x00\x00\x00\x00WAVE",
        b"%PDF-X.Y",
        b"%PDF-1.",
        b"\x00\x00\x00\x18ftypheic",
    ],
)
def test_unsupported_signatures(prefix: bytes) -> None:
    with pytest.raises(EvidenceUploadError) as caught:
        sniff_media_type(prefix)
    assert caught.value.code == "unsupported_evidence_type"
