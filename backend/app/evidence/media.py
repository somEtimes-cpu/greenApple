"""Server-derived signatures and bounded validation of completed upload spools."""

import logging
import subprocess
import sys
from shutil import copyfileobj
from tempfile import TemporaryFile

from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile

from app.evidence.contracts import EvidenceUploadError

logger = logging.getLogger(__name__)


def sniff_media_type(prefix: bytes) -> str:
    if prefix.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if prefix.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if prefix.startswith(b"RIFF") and prefix[8:12] == b"WEBP":
        return "image/webp"
    if (
        prefix.startswith(b"%PDF-")
        and prefix[5:6] in (b"1", b"2")
        and prefix[6:7] == b"."
        and prefix[7:8].isdigit()
    ):
        return "application/pdf"
    raise EvidenceUploadError("unsupported_evidence_type")


async def validate_evidence_media(upload: UploadFile) -> str:
    prefix = await upload.read(16)
    await upload.seek(0)
    media_type = sniff_media_type(prefix)

    def validate() -> None:
        try:
            # The worker gets a private copy. Sharing the spool's descriptor lets the
            # child move its offset under the parent's read buffer, which corrupts
            # later reads once a file over 1 MiB has rolled over to disk.
            with TemporaryFile() as private:
                upload.file.seek(0)
                copyfileobj(upload.file, private)
                private.seek(0)
                result = subprocess.run(
                    [sys.executable, "-m", "app.evidence.media_worker", media_type],
                    stdin=private,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=10,
                    check=False,
                )
        except subprocess.TimeoutExpired:
            raise EvidenceUploadError("invalid_evidence_file") from None
        except OSError as error:
            logger.warning(
                '{"event":"evidence_media_check_unavailable","error":"%s","errno":"%s"}',
                type(error).__qualname__,
                error.errno,
            )
            raise EvidenceUploadError("evidence_upload_unavailable") from None
        if result.returncode:
            raise EvidenceUploadError("invalid_evidence_file")

    await run_in_threadpool(validate)
    await upload.seek(0)
    return media_type
