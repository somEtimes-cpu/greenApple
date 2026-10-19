"""Bounded raster processing; all decoding stays in the PEI-032 subprocess."""

import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory, TemporaryFile

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.evidence.contracts import EvidenceUploadError
from app.evidence.media import sniff_media_type
from app.evidence.media_worker import IMAGE_DERIVATIVES, MAX_IMAGE_PIXELS, ImageVariant
from app.storage import MAX_OBJECT_BYTES, verify_hash


class EvidencePreprocessingError(Exception):
    """Preprocessing failed safely; original evidence must be retained."""


class DerivativeInfo(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    width: int = Field(gt=0, le=2200)
    height: int = Field(gt=0, le=2200)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class ImageManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    source_width: int = Field(gt=0, le=MAX_IMAGE_PIXELS)
    source_height: int = Field(gt=0, le=MAX_IMAGE_PIXELS)
    archival: DerivativeInfo
    processing: DerivativeInfo
    thumb: DerivativeInfo

    def derivative(self, variant: ImageVariant) -> DerivativeInfo:
        return {
            "archival": self.archival,
            "processing": self.processing,
            "thumb": self.thumb,
        }[variant]


@dataclass(frozen=True)
class ProcessedImage:
    manifest: ImageManifest
    derivatives: dict[ImageVariant, bytes]


def generate_image_derivatives(*, data: bytes, media_type: str) -> ProcessedImage:
    try:
        if (
            len(data) > MAX_OBJECT_BYTES
            or media_type not in {"image/jpeg", "image/png", "image/webp"}
            or sniff_media_type(data[:16]) != media_type
        ):
            raise EvidencePreprocessingError
        with (
            TemporaryDirectory(prefix="pei-image-") as directory,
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
                manifest = ImageManifest.model_validate_json(file.read(4097))
            if manifest.source_width * manifest.source_height > MAX_IMAGE_PIXELS:
                raise EvidencePreprocessingError
            derivatives: dict[ImageVariant, bytes] = {}
            for variant, (_, edge, _) in IMAGE_DERIVATIVES.items():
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
            return ProcessedImage(manifest=manifest, derivatives=derivatives)
    except (OSError, subprocess.SubprocessError, ValidationError, EvidenceUploadError):
        raise EvidencePreprocessingError from None
