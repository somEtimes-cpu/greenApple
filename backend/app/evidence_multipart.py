"""Starlette multipart spool with observed-byte limits and incremental SHA-256."""

import re
from collections.abc import AsyncGenerator
from hashlib import sha256

from python_multipart.multipart import parse_options_header
from starlette.datastructures import FormData, UploadFile
from starlette.formparsers import MultiPartParser
from starlette.requests import Request

from app.evidence_contracts import (
    EvidenceUploadError,
    EvidenceUploadLimits,
    EvidenceUploadMetadata,
    PreparedEvidenceFile,
)
from app.evidence_media import validate_evidence_media

MAX_MULTIPART_OVERHEAD = 64 * 1024
MAX_PART_HEADERS = 2048


class EvidenceMultipartParser(MultiPartParser):
    """Use the pinned Starlette spool lifecycle, including cleanup on parse errors."""

    def __init__(self, request: Request, limits: EvidenceUploadLimits) -> None:
        self.limits = limits
        self.total_bytes = 0
        self.part_bytes = 0
        self.header_bytes = 0
        self.digest = sha256()
        self.completed: list[tuple[UploadFile, str, int]] = []
        self.finished = False

        async def bounded_stream() -> AsyncGenerator[bytes, None]:
            observed = 0
            async for chunk in request.stream():
                observed += len(chunk)
                if observed > limits.max_bundle_bytes + MAX_MULTIPART_OVERHEAD:
                    raise EvidenceUploadError("request_body_too_large")
                for offset in range(0, len(chunk), 65536):
                    yield chunk[offset : offset + 65536]

        super().__init__(
            request.headers,
            bounded_stream(),
            max_files=limits.max_files,
            max_fields=2,
            max_part_size=1024,
        )

    def on_part_begin(self) -> None:
        super().on_part_begin()
        self.part_bytes = 0
        self.header_bytes = 0
        self.digest = sha256()

    def _count_header(self, size: int) -> None:
        self.header_bytes += size
        if self.header_bytes > MAX_PART_HEADERS:
            raise EvidenceUploadError("validation_error")

    def on_header_field(self, data: bytes, start: int, end: int) -> None:
        self._count_header(end - start)
        super().on_header_field(data, start, end)

    def on_header_value(self, data: bytes, start: int, end: int) -> None:
        self._count_header(end - start)
        super().on_header_value(data, start, end)

    def on_header_end(self) -> None:
        self._count_header(4)
        super().on_header_end()

    def on_headers_finished(self) -> None:
        _, options = parse_options_header(self._current_part.content_disposition)
        if b"filename" in options and self._current_files >= self.limits.max_files:
            raise EvidenceUploadError("evidence_file_count_exceeded")
        super().on_headers_finished()
        part = self._current_part
        if (part.file is not None and part.field_name != "files") or (
            part.file is None and part.field_name not in {"source_type", "title"}
        ):
            raise EvidenceUploadError("validation_error")
        if part.file is not None:
            name = (part.file.filename or "").replace("\\", "/").rsplit("/", 1)[-1]
            if len(name) > 255 or any(
                ord(char) < 32 or ord(char) == 127 for char in name
            ):
                raise EvidenceUploadError("validation_error")
            part.file.filename = name or None

    def on_part_data(self, data: bytes, start: int, end: int) -> None:
        if self._current_part.file is not None:
            self.part_bytes += end - start
            self.total_bytes += end - start
            if self.part_bytes > self.limits.max_file_bytes:
                raise EvidenceUploadError("evidence_file_too_large")
            if self.total_bytes > self.limits.max_bundle_bytes:
                raise EvidenceUploadError("evidence_bundle_too_large")
            self.digest.update(memoryview(data)[start:end])
        super().on_part_data(data, start, end)

    def on_part_end(self) -> None:
        if self._current_part.file is not None:
            if self.part_bytes == 0:
                raise EvidenceUploadError("invalid_evidence_file")
            self.completed.append(
                (self._current_part.file, self.digest.hexdigest(), self.part_bytes)
            )
        super().on_part_end()

    def on_end(self) -> None:
        self.finished = True

    def close_spools(self) -> None:
        # Includes an unfinished final part absent from FormData after truncation.
        for spool in self._files_to_close_on_error:
            spool.close()


def check_multipart_headers(request: Request, limits: EvidenceUploadLimits) -> None:
    media = request.headers.getlist("content-type")
    encoding = request.headers.getlist("content-encoding")
    if (
        len(media) != 1
        or len(media[0]) > 256
        or len(encoding) > 1
        or (encoding and encoding[0].strip().lower() != "identity")
    ):
        raise EvidenceUploadError("unsupported_media_type")
    kind, params = parse_options_header(media[0])
    if kind != b"multipart/form-data":
        raise EvidenceUploadError("unsupported_media_type")
    boundary = params.get(b"boundary", b"")
    if re.fullmatch(rb"[0-9A-Za-z'()+_,./:=?-]{1,70}", boundary) is None:
        raise EvidenceUploadError("validation_error")
    lengths = request.headers.getlist("content-length")
    if len(lengths) > 1:
        raise EvidenceUploadError("validation_error")
    if lengths:
        raw = lengths[0]
        if not 1 <= len(raw) <= 20 or re.fullmatch(r"[0-9]+", raw) is None:
            raise EvidenceUploadError("validation_error")
        if int(raw) > limits.max_bundle_bytes + MAX_MULTIPART_OVERHEAD:
            raise EvidenceUploadError("request_body_too_large")


async def prepare_evidence_form(
    parser: EvidenceMultipartParser,
) -> tuple[FormData, EvidenceUploadMetadata, list[PreparedEvidenceFile]]:
    form = await parser.parse()
    try:
        if not parser.finished or not parser.completed:
            raise EvidenceUploadError("validation_error")
        fields = [
            (key, value)
            for key, value in form.multi_items()
            if not isinstance(value, UploadFile)
        ]
        if len({key for key, _ in fields}) != len(fields):
            raise EvidenceUploadError("validation_error")
        metadata = EvidenceUploadMetadata.model_validate(dict(fields))
        digests: set[str] = set()
        files: list[PreparedEvidenceFile] = []
        for upload, digest, size in parser.completed:
            if digest in digests:
                raise EvidenceUploadError("duplicate_evidence_file")
            digests.add(digest)
            media_type = await validate_evidence_media(upload)
            files.append(PreparedEvidenceFile(upload, digest, media_type, size))
        return form, metadata, files
    except BaseException:
        await form.close()
        raise
