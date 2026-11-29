import asyncio
import struct
import subprocess
import sys
from io import BytesIO
from tempfile import SpooledTemporaryFile
from typing import Any, BinaryIO, cast

import pytest
from PIL import Image
from pypdf import PdfWriter
from pypdf.actions import JavaScript
from pypdf.generic import (
    DecodedStreamObject,
    DictionaryObject,
    NameObject,
    TextStringObject,
)
from starlette.datastructures import UploadFile
from test_evidence_upload_http_postgres import PNG, png_chunk

from app.evidence.contracts import EvidenceUploadError
from app.evidence.media import validate_evidence_media
from app.evidence.media_worker import MAX_IMAGE_PIXELS


def test_pdf_parser_runs_only_in_bounded_subprocess(
    monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    run = subprocess.run
    calls = 0

    def forbidden(*args: Any, **kwargs: Any) -> None:
        pytest.fail("PDF parsing must never happen in the parent process")

    def checked_run(args: list[str], **kwargs: Any) -> Any:
        nonlocal calls
        calls += 1
        assert args == [
            sys.executable,
            "-m",
            "app.evidence.media_worker",
            "application/pdf",
        ]
        assert kwargs["timeout"] == 10
        assert kwargs["stdout"] == kwargs["stderr"] == subprocess.DEVNULL
        return run(args, **kwargs)

    monkeypatch.setattr("app.evidence.media_worker.PdfReader", forbidden)
    monkeypatch.setattr("app.evidence.media.subprocess.run", checked_run)
    assert validate(pdf()) == "application/pdf"
    with pytest.raises(EvidenceUploadError):
        validate(b"%PDF-1.7\nprivate-filename.pdf OCR 54.7525 ledgers/private-key")
    assert calls == 2
    captured = capfd.readouterr()
    assert captured.out == captured.err == ""


def pdf(*, pages: int = 1, active: str | None = None) -> bytes:
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=100, height=100)
    if active == "encrypted":
        writer.encrypt("synthetic-test-password")
    elif active == "javascript":
        writer.add_open_action(JavaScript("app.alert('synthetic');"))
    elif active == "embedded":
        writer.add_attachment("synthetic.txt", b"synthetic")
    elif active == "launch":
        writer.root_object[NameObject("/OpenAction")] = DictionaryObject(
            {
                NameObject("/S"): NameObject("/Launch"),
                NameObject("/F"): TextStringObject("synthetic"),
            }
        )
    elif active == "indirect_launch":
        writer.root_object[NameObject("/OpenAction")] = DictionaryObject(
            {
                NameObject("/S"): writer._add_object(NameObject("/Launch")),
                NameObject("/F"): TextStringObject("synthetic"),
            }
        )
    elif active == "xfa":
        script = DecodedStreamObject()
        script.set_data(
            b"<xdp><script contentType='application/x-javascript'>"
            b"synthetic</script></xdp>"
        )
        writer.root_object[NameObject("/AcroForm")] = DictionaryObject(
            {
                NameObject("/XFA"): writer._add_object(script),
            }
        )
    stream = BytesIO()
    writer.write(stream)
    return stream.getvalue()


def validate(data: bytes) -> str:
    async def scenario() -> str:
        spool = SpooledTemporaryFile[bytes]()
        spool.write(data)
        spool.seek(0)
        upload = UploadFile(file=cast(BinaryIO, spool), filename="untrusted.html")
        try:
            return await validate_evidence_media(upload)
        finally:
            await upload.close()

    return asyncio.run(scenario())


@pytest.mark.parametrize(
    "format,media",
    [("JPEG", "image/jpeg"), ("PNG", "image/png"), ("WEBP", "image/webp")],
)
def test_real_supported_image_decodes_without_transforming(
    format: str, media: str
) -> None:
    stream = BytesIO()
    Image.new("RGB", (2, 2), "white").save(stream, format=format)
    original = stream.getvalue()
    assert validate(original) == media
    assert stream.getvalue() == original


def phone_jpeg() -> bytes:
    """A camera JPEG with an auxiliary gain-map picture, which Pillow reads as MPO."""
    stream = BytesIO()
    Image.new("RGB", (40, 30), "white").save(
        stream, "MPO", save_all=True, append_images=[Image.new("L", (20, 15), 128)]
    )
    return stream.getvalue()


def test_phone_jpeg_with_gain_map_is_accepted_as_jpeg() -> None:
    assert validate(phone_jpeg()) == "image/jpeg"


def test_pdf_structural_parse_and_page_boundary() -> None:
    assert validate(pdf(pages=100)) == "application/pdf"
    with pytest.raises(EvidenceUploadError) as caught:
        validate(pdf(pages=101))
    assert caught.value.code == "invalid_evidence_file"


@pytest.mark.parametrize(
    "active",
    ["encrypted", "javascript", "embedded", "launch", "indirect_launch", "xfa"],
)
def test_unsafe_pdf_features_rejected(active: str) -> None:
    with pytest.raises(EvidenceUploadError) as caught:
        validate(pdf(active=active))
    assert caught.value.code == "invalid_evidence_file"


@pytest.mark.parametrize("pixels", [MAX_IMAGE_PIXELS + 1, 2 * MAX_IMAGE_PIXELS + 1])
def test_image_bomb_warning_and_error_rejected(pixels: int) -> None:
    # A valid CRC ensures Pillow reaches its dimension check before decode fails.
    payload = (
        PNG[:8]
        + png_chunk(b"IHDR", struct.pack(">IIBBBBB", pixels, 1, 8, 2, 0, 0, 0))
        + PNG[33:]
    )
    with pytest.raises(EvidenceUploadError) as caught:
        validate(payload)
    assert caught.value.code == "invalid_evidence_file"


def test_valid_png_header_with_corrupt_image_data_rejected() -> None:
    with pytest.raises(EvidenceUploadError) as caught:
        validate(PNG[:33])
    assert caught.value.code == "invalid_evidence_file"
