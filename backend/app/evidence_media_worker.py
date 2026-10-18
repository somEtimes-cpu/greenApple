"""Private bounded decoder subprocess; stdin is a completed, size-checked spool."""

import resource
import sys
import warnings
from typing import BinaryIO

from PIL import Image
from pypdf import PdfReader
from pypdf.generic import ArrayObject, DictionaryObject, IndirectObject, NameObject

# A 25 MP canvas covers large phone photos; all animation frames share this budget.
MAX_IMAGE_PIXELS = 25_000_000
MAX_IMAGE_FRAMES = 20
MAX_PDF_PAGES = 100
MAX_PDF_OBJECTS = 50_000
Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS


def _image(stream: BinaryIO, media_type: str) -> None:
    formats = {"image/jpeg": "JPEG", "image/png": "PNG", "image/webp": "WEBP"}
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        with Image.open(stream) as image:
            if image.format != formats[media_type]:
                raise ValueError
            image.verify()
        stream.seek(0)
        with Image.open(stream) as image:
            frames = getattr(image, "n_frames", 1)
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


def main() -> int:
    # Separate process bounds parser CPU and memory without changing API limits.
    resource.setrlimit(resource.RLIMIT_CPU, (5, 5))
    if sys.platform.startswith("linux"):
        resource.setrlimit(resource.RLIMIT_AS, (1024**3, 1024**3))
    try:
        stream = sys.stdin.buffer
        if sys.argv[1] == "application/pdf":
            _pdf(stream)
        else:
            _image(stream, sys.argv[1])
    except Exception:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
