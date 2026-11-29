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

# Every stored copy is a plain baseline JPEG in sRGB with no metadata or profile.
ImageVariant = Literal["image", "preview"]
IMAGE_DERIVATIVES: dict[ImageVariant, tuple[int, int]] = {
    "image": (2200, 90),
    "preview": (320, 80),
}
_SRGB = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB"))


# Phone cameras save JPEGs as MPO: the photo plus auxiliary pictures such as an
# HDR gain map. Only the primary picture is ever decoded or kept.
FORMATS = {
    "image/jpeg": ("JPEG", "MPO"),
    "image/png": ("PNG",),
    "image/webp": ("WEBP",),
}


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


def _plain_rgb(image: Image.Image) -> Image.Image:
    """sRGB pixels only: colour converted from any profile, transparency on white."""
    if image.mode.startswith("I;16"):
        # RGB conversion clamps 16-bit samples; scale their full range first.
        image = image.convert("I").point(lambda value: (value + 128) / 257).convert("L")
    elif image.mode in {"I", "F"}:
        raise ValueError
    mode = "RGBA" if image.has_transparency_data else "RGB"
    profile_bytes = image.info.get("icc_profile")
    if profile_bytes:
        profile = ImageCms.ImageCmsProfile(BytesIO(profile_bytes))
        if profile.profile.xcolor_space.strip() == "RGB" and image.mode != "CMYK":
            image = image.convert(mode)
        converted = ImageCms.profileToProfile(image, profile, _SRGB, outputMode=mode)
        if converted is None:
            raise ValueError
        image = converted
    else:
        image = image.convert(mode)
    if mode == "RGBA":
        flat = Image.new("RGB", image.size, "white")
        flat.paste(image, mask=image.getchannel("A"))
        image = flat
    image.info.clear()
    return image


def _save_jpeg(
    image: Image.Image, path: Path, edge: int, quality: int
) -> dict[str, int | str]:
    output = image.copy()
    output.thumbnail((edge, edge), Image.Resampling.LANCZOS)
    output.save(path, "JPEG", quality=quality, optimize=True)
    with path.open("rb") as encoded:
        _image(encoded, "image/jpeg")
    with Image.open(path) as saved:
        if (
            saved.format != "JPEG"
            or saved.size != output.size
            or saved.getexif()
            or {"icc_profile", "exif", "xmp", "comment"} & saved.info.keys()
        ):
            raise ValueError
    data = path.read_bytes()
    return {
        "width": output.width,
        "height": output.height,
        "sha256": sha256(data).hexdigest(),
        "byte_size": len(data),
    }


def _write_derivatives(
    pages: list[Image.Image], directory: Path, source: tuple[int, int]
) -> None:
    """Page one becomes "image" and "preview"; later pages become "page-N"."""
    first = {
        variant: _save_jpeg(pages[0], directory / variant, edge, quality)
        for variant, (edge, quality) in IMAGE_DERIVATIVES.items()
    }
    manifest: dict[str, object] = {
        "source_width": source[0],
        "source_height": source[1],
        **{
            variant: {k: v for k, v in info.items() if k != "byte_size"}
            for variant, info in first.items()
        },
        "additional_pages": [
            _save_jpeg(page, directory / f"page-{number}", *IMAGE_DERIVATIVES["image"])
            for number, page in enumerate(pages[1:], start=2)
        ],
    }
    (directory / "manifest.json").write_text(json.dumps(manifest))


def _preprocess(stream: BinaryIO, directory: Path) -> None:
    stream.seek(0)
    with Image.open(stream) as source:
        # Flattening animation could silently remove a page or payment state.
        if _frames(source) != 1:
            raise ValueError
        canvas = _plain_rgb(ImageOps.exif_transpose(source))
    _write_derivatives([canvas], directory, canvas.size)


def _preprocess_pdf(stream: BinaryIO, directory: Path) -> None:
    # Import the native renderer only in the rlimited decoder, never in a parent.
    import pypdfium2 as pdfium  # type: ignore[import-untyped]

    stream.seek(0)
    pages: list[Image.Image] = []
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
                    pages.append(_plain_rgb(bitmap.to_pil()))
    _write_derivatives(pages, directory, pages[0].size)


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
