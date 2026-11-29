"""Converting receipts stored in the older three-copy layout; synthetic images only."""

import asyncio
from hashlib import sha256
from io import BytesIO
from uuid import UUID, uuid5

from PIL import Image, ImageCms
from sqlalchemy import select, update
from sqlalchemy.orm import Session
from test_evidence_media_validation import pdf
from test_evidence_preprocessing_postgres import audits, file_row, uploaded
from test_evidence_upload_http_postgres import UploadSetup, upload_setup
from test_evidence_viewer_http_postgres import get

from app.evidence.cleanup import queue_evidence_objects
from app.evidence.convert import convert_stored_images
from app.evidence.preprocessing_service import load_image_manifest
from app.models import AuditEvent, EvidenceDeletion, EvidenceFile
from app.storage import EvidenceVariant, evidence_key

__all__ = ["upload_setup"]


def legacy_png(colour: str) -> bytes:
    """What the older layout stored for the AI: a lossless PNG with a profile."""
    image = Image.new("RGB", (60, 30), colour)
    stream = BytesIO()
    profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    image.save(stream, "PNG", icc_profile=profile)
    return stream.getvalue()


def key(
    setup: UploadSetup, row: EvidenceFile, variant: EvidenceVariant, page: int = 1
) -> str:
    return evidence_key(
        access=setup.access,
        bundle_id=row.evidence_bundle_id,
        file_id=row.id,
        variant=variant,
        page_number=page,
    )


def store(setup: UploadSetup, object_key: str, data: bytes, media_type: str) -> None:
    asyncio.run(
        setup.storage.put_private(
            access=setup.access,
            key=object_key,
            data=data,
            sha256=sha256(data).hexdigest(),
            media_type=media_type,
        )
    )


def legacy_file(setup: UploadSetup, *, pdf_pages: int = 0) -> EvidenceFile:
    """A processed file as the older layout left it: no original, three copies."""
    row = uploaded(setup, pdf() if pdf_pages else None)
    pages = [
        legacy_png(colour) for colour in ("red", "blue", "green")[: pdf_pages or 1]
    ]
    asyncio.run(
        setup.storage.delete(access=setup.access, key=key(setup, row, "original"))
    )
    store(setup, key(setup, row, "archival"), b"synthetic old archive", "image/webp")
    store(setup, key(setup, row, "thumb"), b"synthetic old thumb", "image/webp")
    for number, page in enumerate(pages, start=1):
        store(setup, key(setup, row, "processing", number), page, "image/png")
    info = [
        {"width": 60, "height": 30, "sha256": sha256(page).hexdigest()}
        for page in pages
    ]
    with Session(setup.engine) as session, session.begin():
        session.execute(
            update(EvidenceFile)
            .where(EvidenceFile.id == row.id)
            .values(
                original_storage_key=None,
                archival_storage_key=key(setup, row, "archival"),
                processing_storage_key=key(setup, row, "processing"),
                thumbnail_storage_key=key(setup, row, "thumb"),
                byte_size_archival=21,
                byte_size_processing=len(pages[0]),
                source_width=600,
                source_height=300,
            )
        )
        session.add(
            AuditEvent(
                id=uuid5(row.id, "evidence.preprocessed"),
                ledger_id=setup.access.ledger_id,
                user_id=setup.access.user_id,
                resource_type="evidence_file",
                resource_id=row.id,
                event_type="evidence.preprocessed",
                metadata_json={
                    "source_width": 600,
                    "source_height": 300,
                    "archival": info[0],
                    "processing": info[0],
                    "thumb": info[0],
                    "additional_pages": [
                        {**page, "byte_size": len(data)}
                        for page, data in zip(info[1:], pages[1:], strict=True)
                    ],
                },
            )
        )
    return file_row(setup, row.id)


def convert(setup: UploadSetup) -> tuple[int, int]:
    return asyncio.run(convert_stored_images(setup.engine, setup.storage))


def test_unconverted_receipt_stays_viewable_then_becomes_one_plain_jpeg(
    upload_setup: UploadSetup,
) -> None:
    setup = upload_setup
    row = legacy_file(setup)
    old: tuple[EvidenceVariant, ...] = ("archival", "processing", "thumb")
    old_keys = {key(setup, row, variant) for variant in old}
    before = get(setup, f"files/{row.id}/download?variant=archival")
    assert before.status_code == 200
    assert before.headers["content-type"] == "image/webp"
    assert before.content == b"synthetic old archive"

    assert convert(setup) == (1, 0)
    result = file_row(setup, row.id)
    assert result.image_storage_key == key(setup, row, "image")
    assert result.preview_storage_key == key(setup, row, "preview")
    assert result.archival_storage_key is result.processing_storage_key is None
    assert result.thumbnail_storage_key is None
    assert result.byte_size_archival is result.byte_size_processing is None
    assert (result.source_width, result.source_height) == (600, 300)
    assert not old_keys & setup.storage._objects.keys()
    for variant in ("archival", "thumbnail"):
        response = get(setup, f"files/{row.id}/download?variant={variant}")
        assert response.status_code == 200
        assert response.headers["content-type"] == "image/jpeg"
        with Image.open(BytesIO(response.content)) as image:
            assert (image.format, image.mode) == ("JPEG", "RGB")
            assert "icc_profile" not in image.info and not image.getexif()
    assert result.byte_size_image == len(
        setup.storage._objects[key(setup, row, "image")][0]
    )
    converted = [
        a for a in audits(setup, row.id) if a.event_type == "evidence.converted"
    ]
    assert len(converted) == 1 and converted[0].user_id == setup.access.user_id

    stored = dict(setup.storage._objects)
    assert convert(setup) == (0, 0)
    assert setup.storage._objects == stored


def test_older_pdf_pages_convert_and_cleanup_finds_every_page(
    upload_setup: UploadSetup,
) -> None:
    setup = upload_setup
    row = legacy_file(setup, pdf_pages=3)
    old_pages = {key(setup, row, "processing", number) for number in (2, 3)}
    assert old_pages <= setup.storage._objects.keys()

    assert convert(setup) == (1, 0)
    assert not old_pages & setup.storage._objects.keys()
    for number in (2, 3):
        data = setup.storage._objects[key(setup, row, "image", number)][0]
        assert data.startswith(b"\xff\xd8\xff")
    with Session(setup.engine) as session, session.begin():
        manifest = load_image_manifest(session, setup.access, row.id)
        assert len(manifest.additional_pages) == 2
        queue_evidence_objects(
            session,
            setup.access,
            unavailable=RuntimeError,
            bundle_id=row.evidence_bundle_id,
        )
        queued = set(session.scalars(select(EvidenceDeletion.key)))
        session.rollback()
    assert queued == set(setup.storage._objects)


def test_failed_conversion_keeps_older_copies_for_the_next_run(
    upload_setup: UploadSetup,
) -> None:
    setup = upload_setup
    row, healthy = legacy_file(setup), legacy_file(setup)
    page = key(setup, row, "processing")
    good = setup.storage._objects[page]
    setup.storage._objects[page] = (b"x" * len(good[0]), good[1])
    before = {k for k in setup.storage._objects if f"/{row.id}" in k}

    assert convert(setup) == (1, 1)
    assert file_row(setup, healthy.id).image_storage_key
    failed = file_row(setup, row.id)
    assert failed.image_storage_key is None and failed.processing_storage_key == page
    assert failed.preprocessing_failure_code is None
    assert before <= setup.storage._objects.keys()

    setup.storage._objects[page] = good
    assert convert(setup) == (1, 0)
    assert file_row(setup, row.id).processing_storage_key is None


def test_each_ledger_converts_under_its_own_membership(
    upload_setup: UploadSetup,
) -> None:
    setup = upload_setup
    mine = legacy_file(setup)
    setup.access, setup.other = setup.other, setup.access
    theirs = legacy_file(setup)
    assert convert(setup) == (2, 0)
    for row in (mine, theirs):
        events = [
            a for a in audits_any(setup, row.id) if a.event_type == "evidence.converted"
        ]
        assert [(a.ledger_id, a.user_id) for a in events] == [
            (row.ledger_id, owner_of(setup, row.ledger_id))
        ]


def audits_any(setup: UploadSetup, file_id: UUID) -> list[AuditEvent]:
    with Session(setup.engine) as session:
        return list(
            session.scalars(select(AuditEvent).where(AuditEvent.resource_id == file_id))
        )


def owner_of(setup: UploadSetup, ledger_id: UUID) -> UUID:
    return next(
        access.user_id
        for access in (setup.access, setup.other)
        if access.ledger_id == ledger_id
    )
