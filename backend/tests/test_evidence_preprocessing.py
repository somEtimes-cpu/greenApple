"""Synthetic rasters exercise the real bounded decoder/encoder subprocess."""

import struct
import subprocess
from io import BytesIO
from pathlib import Path
from typing import NoReturn

import pytest
from PIL import Image, ImageCms
from test_evidence_upload_http_postgres import PNG, png_chunk

from app.evidence.media_worker import ImageVariant


def synthetic_image(
    *, size: tuple[int, int] = (80, 40), orientation: int = 1
) -> tuple[bytes, bytes]:
    image = Image.new("RGB", size, "red")
    image.paste("blue", (size[0] // 2, 0, size[0], size[1]))
    exif = Image.Exif()
    exif[274] = orientation
    exif[34853] = {1: "N", 2: (1, 2, 3), 3: "E", 4: (4, 5, 6)}
    exif[270] = "private synthetic description"
    profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    stream = BytesIO()
    image.save(stream, "JPEG", quality=100, exif=exif, icc_profile=profile)
    return stream.getvalue(), profile


@pytest.mark.parametrize("orientation,top", [(6, (255, 0, 0)), (8, (0, 0, 255))])
def test_orientation_pixels_metadata_color_and_no_crop(
    orientation: int, top: tuple[int, int, int]
) -> None:
    from app.evidence.preprocessing import generate_image_derivatives

    data, _ = synthetic_image(orientation=orientation)
    result = generate_image_derivatives(data=data, media_type="image/jpeg")
    assert (result.manifest.source_width, result.manifest.source_height) == (40, 80)
    assert result.derivatives.keys() == {"image", "preview"}
    for output in result.derivatives.values():
        with Image.open(BytesIO(output)) as image:
            image.load()
            assert image.size == (40, 80)
            assert (image.format, image.mode) == ("JPEG", "RGB")
            assert not image.getexif()
            # Plain baseline sRGB JPEG: no profile, location, camera or other data.
            assert not (
                {
                    "icc_profile",
                    "exif",
                    "xmp",
                    "comment",
                    "progressive",
                    "XML:com.adobe.xmp",
                }
                & image.info.keys()
            )
            pixel = image.convert("RGB").getpixel((20, 10))
            assert isinstance(pixel, tuple)
            assert all(abs(got - want) < 12 for got, want in zip(pixel, top))


def test_dimensions_and_thumbnail_are_bounded_without_upscaling() -> None:
    from app.evidence.preprocessing import generate_image_derivatives

    data, _ = synthetic_image(size=(3000, 1500))
    result = generate_image_derivatives(data=data, media_type="image/jpeg")
    assert (result.manifest.source_width, result.manifest.source_height) == (3000, 1500)
    expected_sizes: dict[ImageVariant, tuple[int, int]] = {
        "image": (2200, 1100),
        "preview": (320, 160),
    }
    for variant, expected in expected_sizes.items():
        with Image.open(BytesIO(result.derivatives[variant])) as image:
            assert image.size == expected


def test_transparency_is_flattened_on_white_and_png_text_dropped() -> None:
    from PIL.PngImagePlugin import PngInfo

    from app.evidence.preprocessing import generate_image_derivatives

    stream = BytesIO()
    metadata = PngInfo()
    metadata.add_text("private", "must disappear")
    Image.new("RGBA", (8, 4), (255, 0, 0, 127)).save(stream, "PNG", pnginfo=metadata)
    result = generate_image_derivatives(data=stream.getvalue(), media_type="image/png")
    for data in result.derivatives.values():
        with Image.open(BytesIO(data)) as image:
            pixel = image.getpixel((0, 0))
            assert image.mode == "RGB" and isinstance(pixel, tuple)
            assert pixel[0] > 245 and all(120 <= value <= 136 for value in pixel[1:])
            assert "private" not in image.info


def test_cmyk_becomes_plain_rgb_without_a_profile() -> None:
    from app.evidence.preprocessing import generate_image_derivatives

    stream = BytesIO()
    Image.new("CMYK", (16, 8), (0, 255, 255, 0)).save(stream, "JPEG", quality=100)
    result = generate_image_derivatives(data=stream.getvalue(), media_type="image/jpeg")
    for data in result.derivatives.values():
        with Image.open(BytesIO(data)) as image:
            pixel = image.getpixel((4, 4))
            assert image.mode == "RGB" and "icc_profile" not in image.info
            assert isinstance(pixel, tuple) and pixel[0] > 200 and pixel[1] < 60


def test_16_bit_grayscale_preserves_tones_instead_of_clipping_to_white() -> None:
    from app.evidence.preprocessing import generate_image_derivatives

    source = Image.frombytes(
        "I;16", (80, 40), struct.pack("<80H", *([1000] * 40 + [50000] * 40)) * 40
    )
    stream = BytesIO()
    source.save(stream, "PNG")
    result = generate_image_derivatives(data=stream.getvalue(), media_type="image/png")
    for data in result.derivatives.values():
        with Image.open(BytesIO(data)) as image:
            for x, expected in ((10, 4), (60, 195)):
                pixel = image.convert("RGB").getpixel((x, 20))
                assert isinstance(pixel, tuple)
                assert all(abs(value - expected) <= 2 for value in pixel)


@pytest.mark.parametrize("pixels", [25_000_001, 50_000_001])
def test_decompression_bomb_rejected(pixels: int) -> None:
    from app.evidence.preprocessing import (
        EvidencePreprocessingError,
        generate_image_derivatives,
    )

    data = (
        PNG[:8]
        + png_chunk(b"IHDR", struct.pack(">IIBBBBB", pixels, 1, 8, 2, 0, 0, 0))
        + PNG[33:]
    )
    with pytest.raises(EvidencePreprocessingError):
        generate_image_derivatives(data=data, media_type="image/png")


def test_phone_jpeg_keeps_only_the_primary_picture() -> None:
    from app.evidence.preprocessing import generate_image_derivatives

    primary = Image.new("RGB", (80, 40), "red")
    gain_map = Image.new("RGB", (40, 20), "blue")
    stream = BytesIO()
    primary.save(stream, "MPO", save_all=True, append_images=[gain_map])
    result = generate_image_derivatives(data=stream.getvalue(), media_type="image/jpeg")
    assert (result.manifest.source_width, result.manifest.source_height) == (80, 40)
    for output in result.derivatives.values():
        with Image.open(BytesIO(output)) as image:
            assert getattr(image, "n_frames", 1) == 1
            pixel = image.convert("RGB").getpixel((10, 5))
            assert isinstance(pixel, tuple)
            assert pixel[0] > 200 and pixel[2] < 60


@pytest.mark.parametrize(
    "kind", ["corrupt", "wrong_mime", "oversize", "animated", "icc"]
)
def test_unprocessable_rasters_fail_closed(kind: str) -> None:
    from app.evidence.preprocessing import (
        EvidencePreprocessingError,
        generate_image_derivatives,
    )

    data, media = PNG, "image/png"
    if kind == "corrupt":
        data = PNG[:33]
    elif kind == "wrong_mime":
        media = "image/jpeg"
    elif kind == "oversize":
        data += b"x" * (20 * 1024 * 1024)
    elif kind == "animated":
        stream = BytesIO()
        Image.new("RGB", (10, 10), "red").save(
            stream,
            "WEBP",
            save_all=True,
            append_images=[Image.new("RGB", (10, 10), "blue")],
            duration=100,
        )
        data, media = stream.getvalue(), "image/webp"
    else:
        stream = BytesIO()
        Image.new("RGB", (10, 10), "red").save(stream, "PNG", icc_profile=b"invalid")
        data = stream.getvalue()
    with pytest.raises(EvidencePreprocessingError):
        generate_image_derivatives(data=data, media_type=media)


@pytest.mark.parametrize("failure", ["timeout", "launch"])
def test_worker_failure_cleans_private_spools(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, failure: str
) -> None:
    from app.evidence.preprocessing import (
        EvidencePreprocessingError,
        generate_image_derivatives,
    )

    def fail(*args: object, **kwargs: object) -> NoReturn:
        if failure == "timeout":
            raise subprocess.TimeoutExpired("synthetic worker", 10)
        raise OSError("synthetic failure")

    monkeypatch.setattr("app.evidence.preprocessing.subprocess.run", fail)
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    with pytest.raises(EvidencePreprocessingError):
        generate_image_derivatives(data=PNG, media_type="image/png")
    assert list(tmp_path.iterdir()) == []
