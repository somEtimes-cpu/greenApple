"""Bounded viewer projections and exact private-object selection for a ledger."""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select, tuple_
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import ColumnElement

from app.auth.ledger import LedgerAccess, require_minimum_role
from app.evidence.service import EvidenceNotFound, get_evidence_bundle_for_ledger
from app.extraction.contracts import DocumentExtraction
from app.models import (
    Category,
    DocumentExtractionRecord,
    EvidenceBundle,
    EvidenceBundleStatus,
    EvidenceFile,
    Transaction,
    TransactionItem,
    TransactionProposal,
    TransactionStatus,
)
from app.storage import EvidenceVariant, evidence_key


class EvidenceFileView(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: UUID
    file_order: int
    media_type: str
    state: Literal["processed", "not_processed", "document", "failed"]


class EvidenceBundleSummary(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: UUID
    status: EvidenceBundleStatus
    pending_proposal_id: UUID | None
    title: str | None
    created_at: datetime
    file_count: int
    first_file: EvidenceFileView | None


class EvidenceBundlePage(BaseModel):
    model_config = ConfigDict(frozen=True)

    items: list[EvidenceBundleSummary]
    next_cursor: UUID | None


class EvidenceReviewCount(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    count: int


class EvidenceInboxState(StrEnum):
    PROCESSING = "processing"
    REVIEW = "review"
    FAILED = "failed"
    SAVED = "saved"


class EvidenceInboxCounts(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    all: int
    processing: int
    review: int
    failed: int
    saved: int


def _inbox_filters(ledger_id: UUID) -> dict[EvidenceInboxState, ColumnElement[bool]]:
    pending = (
        select(TransactionProposal.id)
        .where(
            TransactionProposal.ledger_id == ledger_id,
            TransactionProposal.evidence_bundle_id == EvidenceBundle.id,
            TransactionProposal.status == "pending",
        )
        .exists()
    )
    return {
        EvidenceInboxState.PROCESSING: EvidenceBundle.status.in_(
            ("queued", "preprocessing", "extracting", "interpreting")
        ),
        EvidenceInboxState.REVIEW: (EvidenceBundle.status == "review_required")
        & pending,
        EvidenceInboxState.FAILED: EvidenceBundle.status == "failed",
        EvidenceInboxState.SAVED: EvidenceBundle.status == "saved",
    }


def get_evidence_inbox_counts_for_ledger(
    *, session: Session, access: LedgerAccess
) -> EvidenceInboxCounts:
    require_minimum_role(access=access, minimum_role="viewer")
    counts = (
        session.execute(
            select(
                func.count().label("all"),
                *(
                    func.count().filter(condition).label(state.value)
                    for state, condition in _inbox_filters(access.ledger_id).items()
                ),
            )
            .select_from(EvidenceBundle)
            .where(EvidenceBundle.ledger_id == access.ledger_id)
        )
        .mappings()
        .one()
    )
    return EvidenceInboxCounts.model_validate(dict(counts))


def get_evidence_review_count_for_ledger(
    *, session: Session, access: LedgerAccess
) -> EvidenceReviewCount:
    require_minimum_role(access=access, minimum_role="viewer")
    # The partial unique pending-bundle index makes this a bundle count.
    count = session.execute(
        select(func.count())
        .select_from(TransactionProposal)
        .where(
            TransactionProposal.ledger_id == access.ledger_id,
            TransactionProposal.status == "pending",
            TransactionProposal.evidence_bundle_id.is_not(None),
        )
    ).scalar_one()
    return EvidenceReviewCount(count=count)


class EvidenceBundleView(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: UUID
    status: EvidenceBundleStatus
    title: str | None
    created_at: datetime
    files: list[EvidenceFileView]
    next_file_order: int | None
    pending_proposal_id: UUID | None


def file_view(row: EvidenceFile) -> EvidenceFileView:
    if row.media_type == "application/pdf":
        state: Literal["processed", "not_processed", "document", "failed"] = "document"
    elif row.preprocessing_failure_code is not None:
        state = "failed"
    elif row.original_storage_key is None and (
        row.image_storage_key is not None
        or all(
            (
                row.archival_storage_key,
                row.processing_storage_key,
                row.thumbnail_storage_key,
            )
        )
    ):
        state = "processed"
    else:
        state = "not_processed"
    return EvidenceFileView(
        id=row.id, file_order=row.file_order, media_type=row.media_type, state=state
    )


def list_evidence_bundles_for_ledger(
    *,
    session: Session,
    access: LedgerAccess,
    limit: int = 20,
    cursor: UUID | None = None,
    state: EvidenceInboxState | None = None,
) -> EvidenceBundlePage:
    require_minimum_role(access=access, minimum_role="viewer")
    if type(limit) is not int or not 1 <= limit <= 50:
        raise ValueError("Invalid evidence page size")
    query = select(EvidenceBundle).where(EvidenceBundle.ledger_id == access.ledger_id)
    if state is not None:
        query = query.where(_inbox_filters(access.ledger_id)[state])
    if cursor is not None:
        boundary = get_evidence_bundle_for_ledger(
            session=session, access=access, bundle_id=cursor
        )
        query = query.where(
            tuple_(EvidenceBundle.created_at, EvidenceBundle.id)
            < (boundary.created_at, boundary.id)
        )
    rows = list(
        session.scalars(
            query.order_by(
                EvidenceBundle.created_at.desc(), EvidenceBundle.id.desc()
            ).limit(limit + 1)
        )
    )
    bundles = rows[:limit]
    return EvidenceBundlePage(
        items=summarize_evidence_bundles_for_ledger(
            session=session, access=access, bundles=bundles
        ),
        next_cursor=bundles[-1].id if len(rows) > limit else None,
    )


def summarize_evidence_bundles_for_ledger(
    *, session: Session, access: LedgerAccess, bundles: list[EvidenceBundle]
) -> list[EvidenceBundleSummary]:
    require_minimum_role(access=access, minimum_role="viewer")
    if len(bundles) > 50 or any(row.ledger_id != access.ledger_id for row in bundles):
        raise ValueError("Invalid evidence summary scope")
    first_files: dict[UUID, EvidenceFileView] = {}
    counts: dict[UUID, int] = {}
    pending_proposals: dict[UUID | None, UUID] = {}
    if bundles:
        pending_proposals = dict(
            session.execute(
                select(
                    TransactionProposal.evidence_bundle_id, TransactionProposal.id
                ).where(
                    TransactionProposal.ledger_id == access.ledger_id,
                    TransactionProposal.evidence_bundle_id.in_(
                        [row.id for row in bundles]
                    ),
                    TransactionProposal.status == "pending",
                )
            )
            .tuples()
            .all()
        )
        totals = (
            select(
                EvidenceFile.evidence_bundle_id.label("bundle_id"),
                func.count().label("file_count"),
                func.min(EvidenceFile.file_order).label("first_order"),
            )
            .where(
                EvidenceFile.ledger_id == access.ledger_id,
                EvidenceFile.evidence_bundle_id.in_([row.id for row in bundles]),
            )
            .group_by(EvidenceFile.evidence_bundle_id)
            .subquery()
        )
        first = session.execute(
            select(EvidenceFile, totals.c.file_count)
            .join(
                totals,
                (EvidenceFile.evidence_bundle_id == totals.c.bundle_id)
                & (EvidenceFile.file_order == totals.c.first_order),
            )
            .where(EvidenceFile.ledger_id == access.ledger_id)
        )
        for file, count in first:
            first_files[file.evidence_bundle_id] = file_view(file)
            counts[file.evidence_bundle_id] = count
    return [
        EvidenceBundleSummary(
            id=row.id,
            status=row.status,
            pending_proposal_id=pending_proposals.get(row.id),
            title=row.title,
            created_at=row.created_at,
            file_count=counts.get(row.id, 0),
            first_file=first_files.get(row.id),
        )
        for row in bundles
    ]


def get_evidence_bundle_view_for_ledger(
    *,
    session: Session,
    access: LedgerAccess,
    bundle_id: UUID,
    after_file_order: int = -1,
) -> EvidenceBundleView:
    if type(after_file_order) is not int or not -1 <= after_file_order <= 2147483647:
        raise ValueError("Invalid evidence file position")
    bundle = get_evidence_bundle_for_ledger(
        session=session, access=access, bundle_id=bundle_id
    )
    rows = list(
        session.scalars(
            select(EvidenceFile)
            .where(
                EvidenceFile.ledger_id == access.ledger_id,
                EvidenceFile.evidence_bundle_id == bundle_id,
                EvidenceFile.file_order > after_file_order,
            )
            .order_by(EvidenceFile.file_order)
            .limit(101)
        )
    )
    return EvidenceBundleView(
        id=bundle.id,
        pending_proposal_id=session.scalar(
            select(TransactionProposal.id)
            .where(
                TransactionProposal.ledger_id == access.ledger_id,
                TransactionProposal.evidence_bundle_id == bundle_id,
                TransactionProposal.status == "pending",
            )
            .limit(1)
        ),
        status=bundle.status,
        title=bundle.title,
        created_at=bundle.created_at,
        files=[file_view(row) for row in rows[:100]],
        next_file_order=rows[99].file_order if len(rows) > 100 else None,
    )


class EvidenceItemView(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    description: str
    display_name: str | None
    quantity: str | None
    unit_price: str | None
    total_amount: str | None
    category_name: str | None


class EvidenceItemsView(BaseModel):
    """Items on a receipt: the saved transaction's once saved, else as read."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    source: Literal["saved", "read", "none"]
    transaction_id: UUID | None
    currency: str | None
    items: list[EvidenceItemView]


def _decimal_text(value: Decimal | None) -> str | None:
    return None if value is None else format(value, "f")


def get_evidence_items_for_ledger(
    *, session: Session, access: LedgerAccess, bundle_id: UUID
) -> EvidenceItemsView:
    bundle = get_evidence_bundle_for_ledger(
        session=session, access=access, bundle_id=bundle_id
    )
    saved = session.execute(
        select(Transaction.id, Transaction.currency)
        .join(
            TransactionProposal,
            (TransactionProposal.ledger_id == Transaction.ledger_id)
            & (TransactionProposal.id == Transaction.created_from_proposal_id),
        )
        .where(
            Transaction.ledger_id == access.ledger_id,
            Transaction.status == TransactionStatus.CONFIRMED,
            TransactionProposal.evidence_bundle_id == bundle_id,
        )
        .order_by(Transaction.created_at.desc(), Transaction.id.desc())
        .limit(1)
    ).first()
    if saved is not None:
        rows = session.execute(
            select(TransactionItem, Category.name)
            .outerjoin(
                Category,
                (Category.ledger_id == TransactionItem.ledger_id)
                & (Category.id == TransactionItem.category_id),
            )
            .where(
                TransactionItem.ledger_id == access.ledger_id,
                TransactionItem.transaction_id == saved.id,
            )
            .order_by(TransactionItem.item_order)
        ).tuples()
        return EvidenceItemsView(
            source="saved",
            transaction_id=saved.id,
            currency=saved.currency,
            items=[
                EvidenceItemView(
                    description=item.raw_description,
                    display_name=item.display_name,
                    quantity=_decimal_text(item.quantity),
                    unit_price=_decimal_text(item.unit_price),
                    total_amount=_decimal_text(item.total_amount),
                    category_name=category_name,
                )
                for item, category_name in rows
            ],
        )
    payload = (
        session.scalar(
            select(DocumentExtractionRecord.normalized_output).where(
                DocumentExtractionRecord.ledger_id == access.ledger_id,
                DocumentExtractionRecord.evidence_bundle_id == bundle_id,
                DocumentExtractionRecord.processing_run_id == bundle.processing_run_id,
            )
        )
        if bundle.processing_run_id is not None
        else None
    )
    if payload is None:
        return EvidenceItemsView(
            source="none", transaction_id=None, currency=None, items=[]
        )
    extraction = DocumentExtraction.model_validate(payload)
    return EvidenceItemsView(
        source="read",
        transaction_id=None,
        currency=extraction.total.value.currency if extraction.total else None,
        items=[
            EvidenceItemView(
                description=item.raw_description,
                display_name=None,
                quantity=_decimal_text(item.quantity),
                unit_price=_decimal_text(item.unit_price),
                total_amount=_decimal_text(item.total_amount),
                category_name=None,
            )
            for item in extraction.items
        ],
    )


# "archival" is the API name for the full-size view. Files not yet converted from
# the older three-copy layout keep serving their WEBP copies.
_COPIES: dict[str, tuple[str, EvidenceVariant]] = {
    "thumbnail": ("preview_storage_key", "preview"),
    "archival": ("image_storage_key", "image"),
}
_LEGACY_COPIES: dict[str, tuple[str, EvidenceVariant]] = {
    "thumbnail": ("thumbnail_storage_key", "thumb"),
    "archival": ("archival_storage_key", "archival"),
}


@dataclass(frozen=True)
class EvidenceContent:
    key: str
    media_type: Literal["image/jpeg", "image/webp"]


def get_evidence_content_for_ledger(
    *,
    session: Session,
    access: LedgerAccess,
    file_id: UUID,
    variant: Literal["thumbnail", "archival"],
) -> EvidenceContent:
    require_minimum_role(access=access, minimum_role="viewer")
    row = session.scalar(
        select(EvidenceFile).where(
            EvidenceFile.ledger_id == access.ledger_id, EvidenceFile.id == file_id
        )
    )
    if row is None or file_view(row).state != "processed":
        raise EvidenceNotFound
    converted = row.image_storage_key is not None
    field, stored_variant = (_COPIES if converted else _LEGACY_COPIES)[variant]
    media_type: Literal["image/jpeg", "image/webp"] = (
        "image/jpeg" if converted else "image/webp"
    )
    expected = evidence_key(
        access=access,
        bundle_id=row.evidence_bundle_id,
        file_id=file_id,
        variant=stored_variant,
    )
    if getattr(row, field) != expected:
        raise EvidenceNotFound
    return EvidenceContent(key=expected, media_type=media_type)
