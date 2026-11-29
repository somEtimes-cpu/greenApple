"""Private bounded decoder subprocess; stdin is a completed, size-checked spool."""

import json
import math
import resource
import sys
import warnings
from contextlib import closing
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from typing import BinaryIO, Literal

from PIL import Image, ImageCms, ImageOps
from pypdf import PdfReader
from pypdf.generic import ArrayObject, DictionaryObject, IndirectObject, NameObject

# A 25 MP canvas covers large phone photos; all animation frames share this budget.
MAX_IMAGE_PIXELS = 25_000_000
MAX_IMAGE_FRAMES = 20
MAX_PDF_PAGES = 100
MAX_PDF_RENDER_PAGES = 20
MAX_PDF_OBJECTS = 50_000
Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS

ImageVariant = Literal["archival", "processing", "thumb"]
IMAGE_DERIVATIVES: dict[ImageVariant, tuple[str, int, int]] = {
    "archival": ("image/webp", 2200, 95),
    "processing": ("image/png", 2200, 0),
    "thumb": ("image/webp", 320, 85),
}


# Phone cameras save JPEGs as MPO: the photo plus auxiliary pictures such as an
# HDR gain map. Only the primary picture is ever decoded or kept.
FORMATS = {"image/jpeg": ("JPEG", "MPO"), "image/png": ("PNG",), "image/webp": ("WEBP",)}


def _frames(image: Image.Image) -> int:
    return 1 if image.format == "MPO" else getattr(image, "n_frames", 1)


def _image(stream: BinaryIO, media_type: str) -> None:
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        with Image.open(stream) as image:
            if image.format not in FORMATS[media_type]:
                raise ValueError
            image.verify()
        stream.seek(0)
        with Image.open(stream) as image:
            frames = _frames(image)
            if not 1 <= frames <= MAX_IMAGE_FRAMES:
                raise ValueError
            pixels = 0
            for frame in range(frames):
                image.seek(frame)
                pixels += image.width * image.height
                if pixels > MAX_IMAGE_PIXELS:
                    raise ValueError
                image.load()


def _pdf(stream: BinaryIO) -> None:
    reader = PdfReader(stream, strict=True)
    if reader.is_encrypted or not 1 <= len(reader.pages) <= MAX_PDF_PAGES:
        raise ValueError
    pending: list[object] = [reader.trailer]
    seen: set[tuple[int, int]] = set()
    visited = 0
    while pending:
        visited += 1
        if visited > MAX_PDF_OBJECTS:
            raise ValueError
        value = pending.pop()
        if isinstance(value, IndirectObject):
            key = (value.idnum, value.generation)
            if key in seen:
                continue
            seen.add(key)
            value = value.get_object()
        if isinstance(value, DictionaryObject):
            action = value["/S"] if "/S" in value else None
            kind = value["/Type"] if "/Type" in value else None
            if (
                any(
                    key in value
                    for key in ("/JS", "/JavaScript", "/EmbeddedFiles", "/EF", "/XFA")
                )
                or (
                    isinstance(action, NameObject)
                    and action in ("/JavaScript", "/Launch")
                )
                or (isinstance(kind, NameObject) and kind == "/EmbeddedFile")
            ):
                raise ValueError
            pending.extend(value.values())
        elif isinstance(value, ArrayObject):
            pending.extend(value)


def _preprocess(stream: BinaryIO, directory: Path) -> None:
    stream.seek(0)
    with Image.open(stream) as source:
        # Flattening animation could silently remove a page or payment state.
        if _frames(source) != 1:
            raise ValueError
        oriented = ImageOps.exif_transpose(source)
        profile_bytes = oriented.info.get("icc_profile")
        if oriented.mode.startswith("I;16"):
            # RGB conversion clamps 16-bit samples; scale their full range first.
            oriented = (
                oriented.convert("I")
                .point(lambda value: (value + 128) / 257)
                .convert("L")
            )
        elif oriented.mode in {"I", "F"}:
            raise ValueError
        mode = "RGBA" if oriented.has_transparency_data else "RGB"
        if profile_bytes:
            profile = ImageCms.ImageCmsProfile(BytesIO(profile_bytes))
            if (
                profile.profile.xcolor_space.strip() == "RGB"
                and oriented.mode != "CMYK"
            ):
                canvas = oriented.convert(mode)
            else:
                target = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB"))
                converted = ImageCms.profileToProfile(
                    oriented, profile, target, outputMode=mode
                )
                if converted is None:
                    raise ValueError
                canvas = converted
                profile_bytes = target.tobytes()
        else:
            canvas = oriented.convert(mode)
        # Only the explicit ICC profile survives; never copy source metadata.
        canvas.info.clear()
        manifest: dict[str, object] = {
            "source_width": canvas.width,
            "source_height": canvas.height,
        }
        for variant, (media_type, edge, quality) in IMAGE_DERIVATIVES.items():
            output = canvas.copy()
            output.thumbnail((edge, edge), Image.Resampling.LANCZOS)
            path = directory / variant
            if media_type == "image/png":
                output.save(path, "PNG", icc_profile=profile_bytes)
            else:
                output.save(
                    path,
                    "WEBP",
                    quality=quality,
                    method=4,
                    icc_profile=profile_bytes or b"",
                )
            with path.open("rb") as encoded:
                _image(encoded, media_type)
            with Image.open(path) as verified:
                if verified.size != output.size or verified.getexif():
                    raise ValueError
            manifest[variant] = {
                "width": output.width,
                "height": output.height,
                "sha256": sha256(path.read_bytes()).hexdigest(),
            }
        (directory / "manifest.json").write_text(json.dumps(manifest))


def _preprocess_pdf(stream: BinaryIO, directory: Path) -> None:
    # Import the native renderer only in the rlimited decoder, never in a parent.
    import pypdfium2 as pdfium  # type: ignore[import-untyped]

    stream.seek(0)
    pages: list[Image.Image] = []
    infos: list[dict[str, object]] = []
    pixels = 0
    with pdfium.PdfDocument(stream) as document:
        # Preserve visible form values without a JS platform or action callbacks.
        document.init_forms(
            config=pdfium.raw.FPDF_FORMFILLINFO(version=2, xfa_disabled=True)
        )
        if not 1 <= len(document) <= MAX_PDF_RENDER_PAGES:
            raise ValueError
        for index in range(len(document)):
            with closing(document[index]) as page:
                width, height = page.get_size()
                if not all(math.isfinite(n) and n > 0 for n in (width, height)):
                    raise ValueError
                scale = min(150 / 72, 2200 / max(width, height))
                pixels += math.ceil(width * scale) * math.ceil(height * scale)
                if pixels > MAX_IMAGE_PIXELS:
                    raise ValueError
                with closing(page.render(scale=scale)) as bitmap:
                    canvas = bitmap.to_pil().convert("RGB")
            canvas.info.clear()
            pages.append(canvas)
            path = directory / ("processing" if index == 0 else f"page-{index + 1}")
            canvas.save(path, "PNG")
            with path.open("rb") as encoded:
                _image(encoded, "image/png")
            data = path.read_bytes()
            infos.append(
                {
                    "width": canvas.width,
                    "height": canvas.height,
                    "sha256": sha256(data).hexdigest(),
                    "byte_size": len(data),
                }
            )
    archival = directory / "archival"
    pages[0].save(
        archival,
        "PDF",
        save_all=True,
        append_images=pages[1:],
        resolution=150,
        quality=95,
        subsampling=0,
    )
    with archival.open("rb") as encoded:
        _pdf(encoded)
    thumb = pages[0].copy()
    thumb.thumbnail((320, 320), Image.Resampling.LANCZOS)
    thumb.save(directory / "thumb", "WEBP", quality=85)
    with (directory / "thumb").open("rb") as encoded:
        _image(encoded, "image/webp")
    first = {k: v for k, v in infos[0].items() if k != "byte_size"}
    manifest = {
        "source_width": pages[0].width,
        "source_height": pages[0].height,
        "processing": first,
        "archival": {**first, "sha256": sha256(archival.read_bytes()).hexdigest()},
        "thumb": {
            "width": thumb.width,
            "height": thumb.height,
            "sha256": sha256((directory / "thumb").read_bytes()).hexdigest(),
        },
        "additional_pages": infos[1:],
    }
    (directory / "manifest.json").write_text(json.dumps(manifest))


def main() -> int:
    # Separate process bounds parser CPU and memory without changing API limits.
    resource.setrlimit(resource.RLIMIT_CPU, (5, 5))
    if sys.platform.startswith("linux"):
        resource.setrlimit(resource.RLIMIT_AS, (1024**3, 1024**3))
    resource.setrlimit(resource.RLIMIT_FSIZE, (20 * 1024 * 1024, 20 * 1024 * 1024))
    try:
        stream = sys.stdin.buffer
        if sys.argv[1] == "application/pdf":
            _pdf(stream)
            if len(sys.argv) == 3:
                _preprocess_pdf(stream, Path(sys.argv[2]))
        else:
            _image(stream, sys.argv[1])
            if len(sys.argv) == 3:
                _preprocess(stream, Path(sys.argv[2]))
    except Exception:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
