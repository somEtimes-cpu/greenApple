"""Ledger-scoped aggregate owner with caller-owned provisional write primitives."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from decimal import Context, Decimal, localcontext
from typing import Any, Literal, cast
from uuid import UUID, uuid4

from pydantic import ValidationError
from sqlalchemy import (
    Connection,
    RowMapping,
    case,
    delete,
    func,
    insert,
    or_,
    select,
    tuple_,
    update,
)
from sqlalchemy.orm import Session

from app.audit import insert_resource_audit
from app.auth.ledger import LedgerAccess, LedgerNotFound, require_minimum_role
from app.category_preferences.service import lock_preference_ledger
from app.corrections.service import (
    canonical_transaction,
    diff_corrections,
    record_corrections,
    unclassified_category_id,
)
from app.db.transaction import db_transaction
from app.evidence.reads import EvidenceBundlePage, summarize_evidence_bundles_for_ledger
from app.merchants.service import get_or_create_merchant_for_ledger
from app.models import (
    AllocationSource,
    EvidenceBundle,
    LedgerMembership,
    PaymentMethod,
    Transaction,
    TransactionAllocation,
    TransactionEvidence,
    TransactionRelation,
)
from app.reimbursements.state import check_transaction_edit, recompute_for_void
from app.transactions.allocations import replace_allocations_in_transaction
from app.transactions.allocations_contracts import (
    AllocationCategoryIneligible,
    AllocationCategoryNotFound,
    AllocationInput,
    AllocationStateConflict,
    AllocationTotalMismatch,
    InvalidAllocationInput,
)
from app.transactions.contracts import (
    InvalidTransactionRequest,
    ManualAllocationInput,
    TransactionCreate,
    TransactionDetail,
    TransactionEvidenceLink,
    TransactionItemPatch,
    TransactionListQuery,
    TransactionListResponse,
    TransactionNotFound,
    TransactionPatch,
    TransactionPaymentMethodIneligible,
    TransactionPaymentMethodNotFound,
    TransactionRelationsConflict,
    TransactionStateConflict,
    TransactionSummary,
    TransactionUnavailable,
    TransactionVoided,
    validate_direction_kind,
)
from app.transactions.cursor import encode_cursor
from app.transactions.items import confirm_items_in_transaction, list_transaction_items


@contextmanager
def transaction_resource(
    *, session: Session, mode: Literal["write", "list", "detail"]
) -> Iterator[Connection]:
    """Keep each aggregate mode on its required snapshot and commit boundary."""
    if mode not in {"write", "list", "detail"}:
        raise ValueError("Invalid transaction resource mode")
    with db_transaction(
        session=session,
        isolation="REPEATABLE READ" if mode == "detail" else "READ COMMITTED",
        read_only=mode != "write",
        unavailable=TransactionUnavailable,
    ) as connection:
        yield connection


def _validated[
    T: TransactionCreate
    | TransactionPatch
    | TransactionListQuery
    | TransactionItemPatch
](data: T, expected: type[T]) -> T:
    result = None
    if type(data) is expected:
        try:
            # Revalidate only supplied fields: PATCH defaults are omissions,
            # not client-supplied null financial values.
            result = expected.model_validate(
                data.model_dump(exclude_unset=True, warnings="none")
            )
        except ValidationError:
            pass
    if result is None:
        raise InvalidTransactionRequest from None
    return cast(T, result)


def _target(
    *, connection: Connection, access: LedgerAccess, transaction_id: UUID, lock: bool
) -> RowMapping:
    statement = select(Transaction).where(
        Transaction.ledger_id == access.ledger_id, Transaction.id == transaction_id
    )
    if lock:
        statement = statement.with_for_update(of=Transaction)
    row = connection.execute(statement).mappings().one_or_none()
    if row is None:
        raise TransactionNotFound
    return row


def _children(
    *, connection: Connection, access: LedgerAccess, transaction_id: UUID
) -> list[RowMapping]:
    return list(
        connection.execute(
            select(TransactionAllocation)
            .where(
                TransactionAllocation.ledger_id == access.ledger_id,
                TransactionAllocation.transaction_id == transaction_id,
            )
            .order_by(TransactionAllocation.category_id)
        ).mappings()
    )


def _format_money(value: Decimal, *, positive: bool = False) -> str:
    if not isinstance(value, Decimal):
        raise TypeError("Unexpected stored transaction amount type")
    if (
        not value.is_finite()
        or value < 0
        or value > Decimal("999999999999999.9999")
        or (positive and value.is_zero())
    ):
        raise TransactionStateConflict
    with localcontext(Context(prec=19)):
        return format(value.quantize(Decimal("0.0001")), "f")


def _public_parent(row: RowMapping) -> dict[str, Any]:
    values = {name: row[name] for name in TransactionSummary.model_fields}
    values["amount"] = _format_money(row["amount"])
    for name in ("occurred_at", "created_at", "updated_at"):
        value = row[name]
        if value is not None:
            if not isinstance(value, datetime):
                raise TypeError("Unexpected stored transaction timestamp type")
            if value.utcoffset() is None:
                raise TransactionStateConflict
    return values


def _detail(
    *, connection: Connection, access: LedgerAccess, transaction_id: UUID
) -> TransactionDetail:
    row = _target(
        connection=connection, access=access, transaction_id=transaction_id, lock=False
    )
    allocations = _children(
        connection=connection, access=access, transaction_id=transaction_id
    )
    result = _detail_from_rows(row, allocations)
    return result.model_copy(
        update={
            "items": list_transaction_items(
                connection=connection, access=access, transaction_id=transaction_id
            )
        }
    )


def _detail_from_rows(
    row: RowMapping, allocations: list[RowMapping]
) -> TransactionDetail:
    values = {
        **_public_parent(row),
        "notes": row["notes"],
        "allocations": [
            {
                "category_id": child["category_id"],
                "amount": _format_money(child["amount"], positive=True),
            }
            for child in allocations
        ],
    }
    return TransactionDetail.model_validate(values)


def _payment(
    *,
    connection: Connection,
    access: LedgerAccess,
    candidate: UUID | None,
    previous: UUID | None,
) -> None:
    if candidate is None:
        return
    row = connection.execute(
        select(PaymentMethod.id, PaymentMethod.active)
        .where(
            PaymentMethod.ledger_id == access.ledger_id,
            PaymentMethod.id == candidate,
        )
        .with_for_update(read=True, of=PaymentMethod)
    ).one_or_none()
    if row is None:
        raise TransactionPaymentMethodNotFound
    if not row.active and candidate != previous:
        raise TransactionPaymentMethodIneligible


class _StoredAllocationInputInvalid(Exception):
    pass


def _stored_input(row: RowMapping) -> AllocationInput:
    result = None
    try:
        result = AllocationInput.model_validate(
            {name: row[name] for name in AllocationInput.model_fields}
        )
    except ValidationError:
        pass
    if result is None:
        raise _StoredAllocationInputInvalid from None
    return result


def _manual_inputs(
    desired: list[ManualAllocationInput], previous: list[RowMapping]
) -> tuple[AllocationInput, ...]:
    old = {row["category_id"]: row for row in previous}
    result = []
    for item in desired:
        amount = Decimal(item.amount)
        retained = old.get(item.category_id)
        if retained is not None and retained["amount"] == amount:
            result.append(_stored_input(retained))
        else:
            result.append(
                AllocationInput(
                    category_id=item.category_id,
                    amount=amount,
                    source=AllocationSource.USER,
                    confidence=None,
                    user_confirmed=True,
                )
            )
    return tuple(result)


def _request_correlation_id() -> str:
    return str(uuid4())


def insert_transaction_audit(
    *,
    connection: Connection,
    access: LedgerAccess,
    transaction_id: UUID,
    event_type: Literal[
        "transaction.created",
        "transaction.updated",
        "transaction.voided",
        "transaction.evidence_attached",
        "transaction.evidence_detached",
        "transaction.relation_created",
        "transaction.relation_deleted",
    ],
    request_id: str,
) -> None:
    if event_type not in {
        "transaction.created",
        "transaction.updated",
        "transaction.voided",
        "transaction.evidence_attached",
        "transaction.evidence_detached",
        "transaction.relation_created",
        "transaction.relation_deleted",
    }:
        raise ValueError("Invalid transaction audit event")
    insert_resource_audit(
        connection=connection,
        access=access,
        resource_id=transaction_id,
        event_type=event_type,
        request_id=request_id,
    )


def create_transaction(
    *, access: LedgerAccess, session: Session, data: TransactionCreate
) -> TransactionDetail:
    require_minimum_role(access=access, minimum_role="editor")
    data = _validated(data, TransactionCreate)
    with transaction_resource(session=session, mode="write") as connection:
        result = create_transaction_in_transaction(
            access=access, connection=connection, data=data
        )
    return result


def create_transaction_in_transaction(
    *,
    access: LedgerAccess,
    connection: Connection,
    data: TransactionCreate,
    created_from_proposal_id: UUID | None = None,
) -> TransactionDetail:
    """Provisional aggregate; caller owns the resource transaction and rollback."""
    require_minimum_role(access=access, minimum_role="editor")
    data = _validated(data, TransactionCreate)
    transaction_id, correlation = uuid4(), _request_correlation_id()
    values = data.model_dump(exclude={"allocations", "payment_method_id"})
    values["amount"] = Decimal(data.amount)
    values["merchant_id"], _ = get_or_create_merchant_for_ledger(
        connection=connection,
        ledger_id=access.ledger_id,
        display_name=data.merchant_display_name,
    )
    connection.execute(
        insert(Transaction).values(
            id=transaction_id,
            ledger_id=access.ledger_id,
            created_by_user_id=access.user_id,
            status="confirmed",
            created_from_proposal_id=created_from_proposal_id,
            payment_method_id=None,
            **values,
        )
    )
    _target(
        connection=connection,
        access=access,
        transaction_id=transaction_id,
        lock=True,
    )
    _payment(
        connection=connection,
        access=access,
        candidate=data.payment_method_id,
        previous=None,
    )
    if data.payment_method_id is not None:
        connection.execute(
            update(Transaction)
            .where(
                Transaction.ledger_id == access.ledger_id,
                Transaction.id == transaction_id,
            )
            .values(payment_method_id=data.payment_method_id)
        )
    replace_allocations_in_transaction(
        access=access,
        connection=connection,
        transaction_id=transaction_id,
        allocations=_manual_inputs(data.allocations, []),
    )
    insert_transaction_audit(
        connection=connection,
        access=access,
        transaction_id=transaction_id,
        event_type="transaction.created",
        request_id=correlation,
    )
    result = _detail(
        connection=connection, access=access, transaction_id=transaction_id
    )
    return result


def update_transaction(
    *,
    access: LedgerAccess,
    session: Session,
    transaction_id: UUID,
    data: TransactionPatch,
) -> TransactionDetail:
    require_minimum_role(access=access, minimum_role="editor")
    data = _validated(data, TransactionPatch)
    correlation = _request_correlation_id()
    try:
        with transaction_resource(session=session, mode="write") as connection:
            row = _target(
                connection=connection,
                access=access,
                transaction_id=transaction_id,
                lock=True,
            )
            if row["status"] == "voided":
                raise TransactionVoided
            previous = _children(
                connection=connection, access=access, transaction_id=transaction_id
            )
            before = _detail_from_rows(row, previous)
            changes = data.model_dump(exclude_unset=True, exclude={"allocations"})
            if "amount" in changes:
                changes["amount"] = Decimal(changes["amount"])
            changes = {
                name: value for name, value in changes.items() if value != row[name]
            }
            candidate = {**row, **changes}
            _check_relation_edit(connection, access, transaction_id, set(changes))
            check_transaction_edit(connection, access, transaction_id, set(changes))
            try:
                validate_direction_kind(
                    direction=candidate["direction"], kind=candidate["transaction_kind"]
                )
            except ValueError:
                raise InvalidTransactionRequest from None
            if data.allocations is None and any(
                name in changes for name in ("amount", "direction", "currency")
            ):
                raise InvalidTransactionRequest
            _payment(
                connection=connection,
                access=access,
                candidate=candidate["payment_method_id"],
                previous=row["payment_method_id"],
            )
            if changes:
                if "merchant_display_name" in changes:
                    changes["merchant_id"], _ = get_or_create_merchant_for_ledger(
                        connection=connection,
                        ledger_id=access.ledger_id,
                        display_name=changes["merchant_display_name"],
                    )
                connection.execute(
                    update(Transaction)
                    .where(
                        Transaction.ledger_id == access.ledger_id,
                        Transaction.id == transaction_id,
                    )
                    .values(**changes)
                )
            desired = (
                tuple(_stored_input(item) for item in previous)
                if data.allocations is None
                else _manual_inputs(data.allocations, previous)
            )
            allocation_result = replace_allocations_in_transaction(
                access=access,
                connection=connection,
                transaction_id=transaction_id,
                allocations=desired,
            )
            parent_changed = bool(changes)
            if parent_changed or allocation_result.changed:
                connection.execute(
                    update(Transaction)
                    .where(
                        Transaction.ledger_id == access.ledger_id,
                        Transaction.id == transaction_id,
                    )
                    .values(updated_at=func.statement_timestamp())
                )
                insert_transaction_audit(
                    connection=connection,
                    access=access,
                    transaction_id=transaction_id,
                    event_type="transaction.updated",
                    request_id=correlation,
                )
            result = _detail(
                connection=connection, access=access, transaction_id=transaction_id
            )
            unclassified_id = unclassified_category_id(
                connection=connection, access=access
            )
            record_corrections(
                connection=connection,
                access=access,
                entity_id=transaction_id,
                changes=diff_corrections(
                    canonical_transaction(
                        before,
                        allocations=before.allocations,
                        unclassified_id=unclassified_id,
                    ),
                    canonical_transaction(
                        result,
                        allocations=result.allocations,
                        unclassified_id=unclassified_id,
                    ),
                ),
                context={"source": "edit"},
            )
    except _StoredAllocationInputInvalid:
        raise TransactionStateConflict from None
    except (
        InvalidAllocationInput,
        AllocationCategoryNotFound,
        AllocationCategoryIneligible,
        AllocationTotalMismatch,
        AllocationStateConflict,
    ):
        # The owner has already rolled back, including pure domain failures that
        # left PostgreSQL usable. Explicit client sets keep their named errors.
        if data.allocations is None:
            raise TransactionStateConflict from None
        raise
    return result


def update_transaction_item(
    *,
    access: LedgerAccess,
    session: Session,
    transaction_id: UUID,
    item_id: UUID,
    data: TransactionItemPatch,
) -> TransactionDetail:
    require_minimum_role(access=access, minimum_role="editor")
    data = _validated(data, TransactionItemPatch)
    with transaction_resource(session=session, mode="write") as connection:
        lock_preference_ledger(connection, access)
        row = _target(
            connection=connection,
            access=access,
            transaction_id=transaction_id,
            lock=True,
        )
        if row["status"] == "voided":
            raise TransactionVoided
        changed = confirm_items_in_transaction(
            connection=connection,
            access=access,
            transaction_id=transaction_id,
            merchant_id=row["merchant_id"],
            confirmations={item_id: data.category_id},
        )
        if changed:
            connection.execute(
                update(Transaction)
                .where(
                    Transaction.ledger_id == access.ledger_id,
                    Transaction.id == transaction_id,
                )
                .values(updated_at=func.statement_timestamp())
            )
            insert_transaction_audit(
                connection=connection,
                access=access,
                transaction_id=transaction_id,
                event_type="transaction.updated",
                request_id=_request_correlation_id(),
            )
        result = _detail(
            connection=connection, access=access, transaction_id=transaction_id
        )
    return result


def _check_relation_edit(
    connection: Connection,
    access: LedgerAccess,
    transaction_id: UUID,
    changes: set[str],
) -> None:
    constrained_types: list[str] = []
    if changes & {"amount", "direction", "currency"}:
        constrained_types.extend(("refund_of", "reversal_of"))
    if "direction" in changes:
        constrained_types.append("duplicate_of")
    if not constrained_types:
        return
    counterpart_id = case(
        (
            TransactionRelation.from_transaction_id == transaction_id,
            TransactionRelation.to_transaction_id,
        ),
        else_=TransactionRelation.from_transaction_id,
    )
    linked = connection.scalar(
        select(TransactionRelation.id)
        .join(
            Transaction,
            (Transaction.id == counterpart_id)
            & (Transaction.ledger_id == TransactionRelation.ledger_id),
        )
        .where(
            TransactionRelation.ledger_id == access.ledger_id,
            Transaction.ledger_id == access.ledger_id,
            Transaction.status == "confirmed",
            TransactionRelation.relation_type.in_(constrained_types),
            or_(
                TransactionRelation.from_transaction_id == transaction_id,
                TransactionRelation.to_transaction_id == transaction_id,
            ),
        )
        .limit(1)
    )
    if linked is not None:
        raise TransactionRelationsConflict


def void_transaction(
    *, access: LedgerAccess, session: Session, transaction_id: UUID
) -> TransactionDetail:
    require_minimum_role(access=access, minimum_role="editor")
    correlation = _request_correlation_id()
    with transaction_resource(session=session, mode="write") as connection:
        row = _target(
            connection=connection,
            access=access,
            transaction_id=transaction_id,
            lock=True,
        )
        if row["status"] != "voided":
            connection.execute(
                update(Transaction)
                .where(
                    Transaction.ledger_id == access.ledger_id,
                    Transaction.id == transaction_id,
                )
                .values(status="voided", updated_at=func.statement_timestamp())
            )
            recompute_for_void(connection, access, transaction_id)
            insert_transaction_audit(
                connection=connection,
                access=access,
                transaction_id=transaction_id,
                event_type="transaction.voided",
                request_id=correlation,
            )
        result = _detail(
            connection=connection, access=access, transaction_id=transaction_id
        )
    return result


def get_transaction(
    *, access: LedgerAccess, session: Session, transaction_id: UUID
) -> TransactionDetail:
    require_minimum_role(access=access, minimum_role="viewer")
    if type(transaction_id) is not UUID:
        raise InvalidTransactionRequest
    with transaction_resource(session=session, mode="detail") as connection:
        result = _detail(
            connection=connection, access=access, transaction_id=transaction_id
        )
    return result


def list_transactions(
    *, access: LedgerAccess, session: Session, query: TransactionListQuery
) -> TransactionListResponse:
    require_minimum_role(access=access, minimum_role="viewer")
    query = _validated(query, TransactionListQuery)
    statement = select(
        *(getattr(Transaction, name) for name in TransactionSummary.model_fields)
    ).where(Transaction.ledger_id == access.ledger_id)
    if query.date_from is not None:
        statement = statement.where(Transaction.occurred_on >= query.date_from)
    if query.date_to is not None:
        statement = statement.where(Transaction.occurred_on <= query.date_to)
    if query.direction is not None:
        statement = statement.where(Transaction.direction == query.direction)
    if query.kind is not None:
        statement = statement.where(Transaction.transaction_kind == query.kind)
    if query.status != "all":
        statement = statement.where(Transaction.status == query.status)
    if query.payment_method_id is not None:
        statement = statement.where(
            Transaction.payment_method_id == query.payment_method_id
        )
    if query.category_id is not None:
        statement = statement.where(
            select(TransactionAllocation.id)
            .where(
                TransactionAllocation.ledger_id == access.ledger_id,
                TransactionAllocation.transaction_id == Transaction.id,
                TransactionAllocation.category_id == query.category_id,
            )
            .exists()
        )
    if query.cursor is not None:
        statement = statement.where(
            tuple_(Transaction.occurred_on, Transaction.id)
            < (query.cursor.occurred_on, query.cursor.id)
        )
    statement = statement.order_by(
        Transaction.occurred_on.desc(), Transaction.id.desc()
    ).limit(query.limit + 1)
    with transaction_resource(session=session, mode="list") as connection:
        rows = connection.execute(statement).mappings().all()
        returned = rows[: query.limit]
        cursor = None
        if len(rows) > query.limit:
            anchor = returned[-1]
            cursor = encode_cursor(
                access=access,
                query=query,
                occurred_on=anchor["occurred_on"],
                transaction_id=anchor["id"],
            )
        result = TransactionListResponse(
            transactions=[
                TransactionSummary.model_validate(_public_parent(row))
                for row in returned
            ],
            next_cursor=cursor,
        )
    return result


def list_transaction_evidence(
    *,
    access: LedgerAccess,
    session: Session,
    transaction_id: UUID,
    limit: int = 20,
    cursor: UUID | None = None,
    bundle_ids: tuple[UUID, ...] = (),
) -> EvidenceBundlePage:
    require_minimum_role(access=access, minimum_role="viewer")
    if (
        type(limit) is not int
        or not 1 <= limit <= 50
        or len(bundle_ids) > 20
        or len(set(bundle_ids)) != len(bundle_ids)
        or (bundle_ids and cursor)
    ):
        raise InvalidTransactionRequest
    with transaction_resource(session=session, mode="detail") as connection:
        _target(
            connection=connection,
            access=access,
            transaction_id=transaction_id,
            lock=False,
        )
        query = select(TransactionEvidence).where(
            TransactionEvidence.ledger_id == access.ledger_id,
            TransactionEvidence.transaction_id == transaction_id,
        )
        if cursor is not None:
            boundary = session.scalar(
                query.where(TransactionEvidence.evidence_bundle_id == cursor)
            )
            if boundary is None:
                raise TransactionNotFound
            query = query.where(
                tuple_(
                    TransactionEvidence.created_at,
                    TransactionEvidence.evidence_bundle_id,
                )
                > (boundary.created_at, boundary.evidence_bundle_id)
            )
        if bundle_ids:
            query = query.where(TransactionEvidence.evidence_bundle_id.in_(bundle_ids))
        links = list(
            session.scalars(
                query.order_by(
                    TransactionEvidence.created_at,
                    TransactionEvidence.evidence_bundle_id,
                ).limit(limit + 1)
            )
        )
        ids = [row.evidence_bundle_id for row in links[:limit]]
        parents = {
            row.id: row
            for row in session.scalars(
                select(EvidenceBundle).where(
                    EvidenceBundle.ledger_id == access.ledger_id,
                    EvidenceBundle.id.in_(ids),
                )
            )
        }
        page = EvidenceBundlePage(
            items=summarize_evidence_bundles_for_ledger(
                session=session, access=access, bundles=[parents[key] for key in ids]
            ),
            next_cursor=ids[-1] if len(links) > limit else None,
        )
    return page


def change_transaction_evidence(
    *,
    access: LedgerAccess,
    session: Session,
    transaction_id: UUID,
    bundle_id: UUID,
    attach: bool,
) -> TransactionEvidenceLink:
    require_minimum_role(access=access, minimum_role="editor")
    with transaction_resource(session=session, mode="write"):
        result = change_transaction_evidence_in_transaction(
            access=access,
            session=session,
            transaction_id=transaction_id,
            bundle_id=bundle_id,
            attach=attach,
        )
    return result


def change_transaction_evidence_in_transaction(
    *,
    access: LedgerAccess,
    session: Session,
    transaction_id: UUID,
    bundle_id: UUID,
    attach: bool,
) -> TransactionEvidenceLink:
    """Caller owns the resource transaction, including link/audit rollback."""
    require_minimum_role(access=access, minimum_role="editor")
    connection = session.connection()
    role = session.scalar(
        select(LedgerMembership.role)
        .where(
            LedgerMembership.ledger_id == access.ledger_id,
            LedgerMembership.user_id == access.user_id,
        )
        .with_for_update(read=True)
    )
    if role is None:
        raise LedgerNotFound
    require_minimum_role(
        access=access.model_copy(update={"role": role}), minimum_role="editor"
    )
    transaction = _target(
        connection=connection,
        access=access,
        transaction_id=transaction_id,
        lock=True,
    )
    bundle = session.scalar(
        select(EvidenceBundle.id)
        .where(
            EvidenceBundle.ledger_id == access.ledger_id,
            EvidenceBundle.id == bundle_id,
        )
        .with_for_update(read=True)
    )
    if bundle is None:
        raise TransactionNotFound
    if transaction["status"] == "voided":
        raise TransactionVoided
    link = session.scalar(
        select(TransactionEvidence).where(
            TransactionEvidence.ledger_id == access.ledger_id,
            TransactionEvidence.transaction_id == transaction_id,
            TransactionEvidence.evidence_bundle_id == bundle_id,
        )
    )
    changed = False
    if attach:
        if link is None:
            link = TransactionEvidence(
                ledger_id=access.ledger_id,
                transaction_id=transaction_id,
                evidence_bundle_id=bundle_id,
            )
            session.add(link)
            session.flush()
            changed = True
        result = TransactionEvidenceLink.model_validate(link)
    else:
        if link is None:
            raise TransactionNotFound
        session.execute(
            delete(TransactionEvidence).where(
                TransactionEvidence.ledger_id == access.ledger_id,
                TransactionEvidence.transaction_id == transaction_id,
                TransactionEvidence.evidence_bundle_id == bundle_id,
            )
        )
        result = TransactionEvidenceLink.model_validate(link)
        changed = True
    if changed:
        insert_transaction_audit(
            connection=connection,
            access=access,
            transaction_id=transaction_id,
            event_type="transaction.evidence_attached"
            if attach
            else "transaction.evidence_detached",
            request_id=str(uuid4()),
        )
    return result
