"""Bounded raster processing; all decoding stays in the PEI-032 subprocess."""

import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory, TemporaryFile

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.evidence.contracts import EvidenceUploadError
from app.evidence.media import sniff_media_type
from app.evidence.media_worker import IMAGE_DERIVATIVES, MAX_IMAGE_PIXELS, ImageVariant
from app.storage import MAX_OBJECT_BYTES, verify_hash

# Audit events whose metadata is a file's manifest: the first processing run, and
# the conversion of a file stored in the older three-copy layout.
PREPROCESSED = "evidence.preprocessed"
CONVERTED = "evidence.converted"
MANIFEST_EVENTS = (PREPROCESSED, CONVERTED)


class EvidencePreprocessingError(Exception):
    """Preprocessing failed safely; original evidence must be retained."""


class DerivativeInfo(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    width: int = Field(gt=0, le=2200)
    height: int = Field(gt=0, le=2200)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class ProcessingPageInfo(DerivativeInfo):
    byte_size: int = Field(gt=0, le=MAX_OBJECT_BYTES)


class ImageManifest(BaseModel):
    """Stored copies: one JPEG per page plus a JPEG preview of page one."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    source_width: int = Field(gt=0, le=MAX_IMAGE_PIXELS)
    source_height: int = Field(gt=0, le=MAX_IMAGE_PIXELS)
    image: DerivativeInfo
    preview: DerivativeInfo
    additional_pages: list[ProcessingPageInfo] = Field(
        default_factory=list, max_length=19
    )

    def derivative(self, variant: ImageVariant) -> DerivativeInfo:
        return self.image if variant == "image" else self.preview


class LegacyManifest(BaseModel):
    """The older three-copy layout, kept only until a file is converted."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    source_width: int = Field(gt=0, le=MAX_IMAGE_PIXELS)
    source_height: int = Field(gt=0, le=MAX_IMAGE_PIXELS)
    archival: DerivativeInfo
    processing: DerivativeInfo
    thumb: DerivativeInfo
    additional_pages: list[ProcessingPageInfo] = Field(
        default_factory=list, max_length=19
    )


@dataclass(frozen=True)
class ProcessedImage:
    manifest: ImageManifest
    derivatives: dict[ImageVariant, bytes]
    additional_pages: list[bytes] = field(default_factory=list, repr=False)


def generate_image_derivatives(*, data: bytes, media_type: str) -> ProcessedImage:
    try:
        if (
            len(data) > MAX_OBJECT_BYTES
            or media_type
            not in {"image/jpeg", "image/png", "image/webp", "application/pdf"}
            or sniff_media_type(data[:16]) != media_type
        ):
            raise EvidencePreprocessingError
        with (
            TemporaryDirectory(prefix="greenapple-image-") as directory,
            TemporaryFile() as src,
        ):
            src.write(data)
            src.seek(0)
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "app.evidence.media_worker",
                    media_type,
                    directory,
                ],
                stdin=src,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=10,
                check=False,
            )
            if result.returncode:
                raise EvidencePreprocessingError
            root = Path(directory)
            with (root / "manifest.json").open("rb") as file:
                manifest = ImageManifest.model_validate_json(file.read(8193))
            if manifest.source_width * manifest.source_height + sum(
                page.width * page.height for page in manifest.additional_pages
            ) > MAX_IMAGE_PIXELS or (
                media_type != "application/pdf" and manifest.additional_pages
            ):
                raise EvidencePreprocessingError
            derivatives: dict[ImageVariant, bytes] = {}
            for variant, (edge, _) in IMAGE_DERIVATIVES.items():
                with (root / variant).open("rb") as file:
                    output = file.read(MAX_OBJECT_BYTES + 1)
                info = manifest.derivative(variant)
                if (
                    not output
                    or len(output) > MAX_OBJECT_BYTES
                    or max(info.width, info.height) > edge
                ):
                    raise EvidencePreprocessingError
                verify_hash(output, info.sha256)
                derivatives[variant] = output
            pages = []
            for number, page in enumerate(manifest.additional_pages, start=2):
                with (root / f"page-{number}").open("rb") as file:
                    output = file.read(MAX_OBJECT_BYTES + 1)
                if len(output) != page.byte_size:
                    raise EvidencePreprocessingError
                verify_hash(output, page.sha256)
                pages.append(output)
            if sum(map(len, [*derivatives.values(), *pages])) > 100 * 1024 * 1024:
                raise EvidencePreprocessingError
            return ProcessedImage(
                manifest=manifest, derivatives=derivatives, additional_pages=pages
            )
    except (OSError, subprocess.SubprocessError, ValidationError, EvidenceUploadError):
        raise EvidencePreprocessingError from None
