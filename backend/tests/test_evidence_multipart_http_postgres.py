import asyncio
import json
from tempfile import SpooledTemporaryFile
from typing import Any

import pytest
from starlette import formparsers
from starlette.types import Message
from test_evidence_upload_http_postgres import PNG, UploadSetup, upload_setup

from app.evidence import multipart as evidence_multipart
from app.evidence.contracts import EvidenceUploadLimits

__all__ = ["upload_setup"]

HEADER = (
    b'--test-boundary\r\nContent-Disposition: form-data; name="files"; '
    b'filename="synthetic.jpg"\r\n\r\n'
)
TAIL = b"\r\n--test-boundary--\r\n"


def raw_upload(
    setup: UploadSetup,
    chunks: list[bytes],
    extra_headers: list[tuple[bytes, bytes]],
) -> tuple[int, dict[str, Any], int]:
    index = 0
    messages: list[Message] = []

    async def receive() -> Any:
        nonlocal index
        chunk = chunks[index]
        index += 1
        return {"type": "http.request", "body": chunk, "more_body": index < len(chunks)}

    async def send(message: Message) -> None:
        messages.append(message)

    asyncio.run(
        setup.app(
            {
                "type": "http",
                "asgi": {"version": "3.0"},
                "http_version": "1.1",
                "method": "POST",
                "scheme": "http",
                "server": ("testserver", 80),
                "client": ("127.0.0.1", 5000),
                "root_path": "",
                "query_string": b"",
                "path": f"/api/v1/ledgers/{setup.access.ledger_id}/evidence/bundles",
                "headers": [
                    (
                        b"authorization",
                        (
                            "Bearer "
                            + setup.token_for(subject=str(setup.access.user_id))
                        ).encode(),
                    ),
                    (b"content-type", b"multipart/form-data; boundary=test-boundary"),
                    *extra_headers,
                ],
            },
            receive,
            send,
        )
    )
    body = b"".join(message.get("body", b"") for message in messages[1:])
    return messages[0]["status"], json.loads(body), index


@pytest.mark.parametrize("length", [None, b"1"])
def test_observed_file_limit_stops_receiving_before_tail_and_decode(
    upload_setup: UploadSetup,
    monkeypatch: pytest.MonkeyPatch,
    length: bytes | None,
) -> None:
    setup = upload_setup
    setup.app.state.evidence_upload_limits = EvidenceUploadLimits(
        max_file_bytes=len(PNG)
    )

    async def no_decode(*args: Any) -> str:
        raise AssertionError("Oversized file must not reach decoder")

    monkeypatch.setattr(evidence_multipart, "validate_evidence_media", no_decode)
    status, body, received = raw_upload(
        setup,
        [HEADER, PNG, b"x", TAIL],
        [] if length is None else [(b"content-length", length)],
    )
    assert status == 413 and body["error"]["code"] == "evidence_file_too_large"
    assert received == 3 and setup.rows() == (0, 0, 0)


@pytest.mark.parametrize(
    "suffix", [b"", b"\r\n--test-boundary\r\nX-Header: " + b"x" * 2049]
)
def test_truncated_or_oversized_headers_close_every_spool(
    upload_setup: UploadSetup,
    monkeypatch: pytest.MonkeyPatch,
    suffix: bytes,
) -> None:
    spools: list[SpooledTemporaryFile[bytes]] = []
    original = SpooledTemporaryFile

    def track(*args: Any, **kwargs: Any) -> SpooledTemporaryFile[bytes]:
        spool = original(*args, **kwargs)
        spools.append(spool)
        return spool

    monkeypatch.setattr(formparsers, "SpooledTemporaryFile", track)
    status, body, _ = raw_upload(upload_setup, [HEADER + PNG + suffix], [])
    assert status == 422 and body["error"]["code"] == "validation_error"
    assert spools and all(spool.closed for spool in spools)
    assert upload_setup.rows() == (0, 0, 0) and upload_setup.storage._objects == {}


def test_large_asgi_chunk_is_split_and_streamed_hash_is_exact(
    upload_setup: UploadSetup,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[int] = []
    original = evidence_multipart.EvidenceMultipartParser.on_part_data

    def observe(self: Any, data: bytes, start: int, end: int) -> None:
        seen.append(end - start)
        original(self, data, start, end)

    monkeypatch.setattr(
        evidence_multipart.EvidenceMultipartParser, "on_part_data", observe
    )
    data = PNG + b"x" * 200_000
    status, body, _ = raw_upload(upload_setup, [HEADER + data + TAIL], [])
    assert status == 201 and max(seen) <= 65536
    from hashlib import sha256

    assert body["files"][0]["sha256"] == sha256(data).hexdigest()


@pytest.mark.parametrize(
    "data",
    [
        [("source_type", "other"), ("source_type", "pdf")],
        {"title": "x" * 256},
        {"source_type": "fabricated"},
        {"user_id": "untrusted"},
    ],
)
def test_malformed_metadata_has_no_side_effects(
    upload_setup: UploadSetup, data: Any
) -> None:
    # A raw form makes duplicate fields observable rather than merging a dict.
    entries = data.items() if isinstance(data, dict) else data
    fields = b"".join(
        b'--test-boundary\r\nContent-Disposition: form-data; name="'
        + key.encode()
        + b'"\r\n\r\n'
        + value.encode()
        + b"\r\n"
        for key, value in entries
    )
    status, body, _ = raw_upload(upload_setup, [fields + HEADER + PNG + TAIL], [])
    assert status == 422 and body["error"]["code"] == "validation_error"
    assert upload_setup.rows() == (0, 0, 0) and upload_setup.storage._objects == {}
