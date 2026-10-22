"""Synthetic PDFs exercise the real sandbox and its page/pixel/time bounds."""

import resource
import subprocess
import sys
from io import BytesIO
from pathlib import Path
from typing import Any

import pytest
from gemini_fixtures import synthetic_case
from PIL import Image, ImageChops
from pypdf import PdfReader, PdfWriter
from pypdf.generic import (
    ArrayObject,
    DecodedStreamObject,
    DictionaryObject,
    NameObject,
    NumberObject,
    TextStringObject,
)

from app.evidence.preprocessing import (
    EvidencePreprocessingError,
    generate_image_derivatives,
)


def blank_pdf(count: int, width: int = 100, height: int = 100) -> bytes:
    writer = PdfWriter()
    for _ in range(count):
        writer.add_blank_page(width=width, height=height)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


def test_two_page_utility_pdf_has_ordered_rasters_and_all_page_archive() -> None:
    data, media_type, _ = synthetic_case("utility_pdf")
    result = generate_image_derivatives(data=data, media_type=media_type)
    assert len(result.additional_pages) == len(result.manifest.additional_pages) == 1
    pages = [result.derivatives["processing"], *result.additional_pages]
    assert pages[0] != pages[1]
    for page in pages:
        with Image.open(BytesIO(page)) as raster:
            assert raster.format == "PNG" and max(raster.size) <= 2200
            assert raster.mode == "RGB" and not raster.getexif()
    archive = result.derivatives["archival"]
    assert archive != data
    assert len(PdfReader(BytesIO(archive)).pages) == 2
    assert result.manifest.additional_pages[0].byte_size == len(pages[1])


@pytest.mark.parametrize("count,width,height", [(21, 100, 100), (6, 1100, 1100)])
def test_pdf_page_and_aggregate_pixel_limits_fail_without_truncating(
    count: int, width: int, height: int
) -> None:
    with pytest.raises(EvidencePreprocessingError):
        generate_image_derivatives(
            data=blank_pdf(count, width, height), media_type="application/pdf"
        )


def test_twenty_small_pages_are_supported() -> None:
    result = generate_image_derivatives(
        data=blank_pdf(20, 20, 20), media_type="application/pdf"
    )
    assert len(result.additional_pages) == 19
    assert len(PdfReader(BytesIO(result.derivatives["archival"])).pages) == 20


def test_visible_pdf_form_appearance_survives_processing_and_archive() -> None:
    writer = PdfWriter()
    page = writer.add_blank_page(width=200, height=100)
    appearance = DecodedStreamObject()
    appearance.set_data(b"1 0 0 rg 0 0 100 30 re f")
    appearance.update(
        {
            NameObject("/Type"): NameObject("/XObject"),
            NameObject("/Subtype"): NameObject("/Form"),
            NameObject("/BBox"): ArrayObject(
                [NumberObject(n) for n in (0, 0, 100, 30)]
            ),
        }
    )
    widget = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Annot"),
            NameObject("/Subtype"): NameObject("/Widget"),
            NameObject("/FT"): NameObject("/Tx"),
            NameObject("/T"): TextStringObject("synthetic total"),
            NameObject("/V"): TextStringObject("35.50"),
            NameObject("/Rect"): ArrayObject(
                [NumberObject(n) for n in (20, 20, 120, 50)]
            ),
            NameObject("/AP"): DictionaryObject(
                {NameObject("/N"): writer._add_object(appearance)}
            ),
        }
    )
    widget_ref = writer._add_object(widget)
    page[NameObject("/Annots")] = ArrayObject([widget_ref])
    writer.root_object[NameObject("/AcroForm")] = DictionaryObject(
        {NameObject("/Fields"): ArrayObject([widget_ref])}
    )
    stream = BytesIO()
    writer.write(stream)
    result = generate_image_derivatives(
        data=stream.getvalue(), media_type="application/pdf"
    )
    raster = Image.open(BytesIO(result.derivatives["processing"])).convert("RGB")
    assert (
        ImageChops.difference(raster, Image.new("RGB", raster.size, "white")).getbbox()
        is not None
    )
    archive = PdfReader(BytesIO(result.derivatives["archival"]))
    archived = archive.pages[0].images[0].image
    assert archived is not None
    for image in (raster, archived.convert("RGB")):
        pixel = image.getpixel((int(image.width * 0.35), int(image.height * 0.65)))
        assert isinstance(pixel, tuple) and pixel[0] > 240 and pixel[1] < 15


def test_pdf_timeout_is_bounded_and_cleans_spools(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def timeout(*args: Any, **kwargs: Any) -> Any:
        assert args[0][1:4] == ["-m", "app.evidence.media_worker", "application/pdf"]
        assert kwargs["timeout"] == 10
        assert kwargs["stdout"] == kwargs["stderr"] == subprocess.DEVNULL
        raise subprocess.TimeoutExpired("synthetic decoder", 10)

    monkeypatch.setattr("app.evidence.preprocessing.subprocess.run", timeout)
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    with pytest.raises(EvidencePreprocessingError):
        generate_image_derivatives(data=blank_pdf(2), media_type="application/pdf")
    assert list(tmp_path.iterdir()) == []


def test_pdf_decoder_establishes_rlimits_before_render(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.evidence import media_worker

    calls: list[tuple[int, tuple[int, int]]] = []
    monkeypatch.setattr(
        resource,
        "setrlimit",
        lambda resource, limits: calls.append((resource, limits)),
    )
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(sys, "argv", ["worker", "application/pdf", "synthetic-dir"])
    monkeypatch.setattr(media_worker, "_pdf", lambda stream: None)

    def render(stream: object, directory: Path) -> None:
        assert (resource.RLIMIT_CPU, (5, 5)) in calls
        assert (resource.RLIMIT_AS, (1024**3, 1024**3)) in calls
        assert (
            resource.RLIMIT_FSIZE,
            (20 * 1024**2, 20 * 1024**2),
        ) in calls

    monkeypatch.setattr(media_worker, "_preprocess_pdf", render)
    assert media_worker.main() == 0
