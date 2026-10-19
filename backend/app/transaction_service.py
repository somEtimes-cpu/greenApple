"""Ledger-scoped aggregate owner with caller-owned provisional write primitives."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from decimal import Context, Decimal, localcontext
from typing import Any, Literal, cast
from uuid import UUID, uuid4

import psycopg
from pydantic import ValidationError
from sqlalchemy import (
    Connection,
    RowMapping,
    delete,
    func,
    insert,
    select,
    tuple_,
    update,
)
from sqlalchemy.exc import DBAPIError, TimeoutError
from sqlalchemy.orm import Session

from app.allocation_contracts import (
    AllocationCategoryIneligible,
    AllocationCategoryNotFound,
    AllocationInput,
    AllocationStateConflict,
    AllocationTotalMismatch,
    InvalidAllocationInput,
)
from app.allocation_service import replace_allocations_in_transaction
from app.auth.ledger import LedgerAccess, LedgerNotFound, require_minimum_role
from app.db.errors import database_unavailable
from app.evidence_reads import EvidenceBundlePage, summarize_evidence_bundles_for_ledger
from app.models import (
    AllocationSource,
    AuditEvent,
    EvidenceBundle,
    LedgerMembership,
    PaymentMethod,
    Transaction,
    TransactionAllocation,
    TransactionEvidence,
)
from app.transaction_contracts import (
    CreatedTransaction,
    InvalidTransactionRequest,
    ManualAllocationInput,
    TransactionCreate,
    TransactionDetail,
    TransactionEvidenceLink,
    TransactionListQuery,
    TransactionListResponse,
    TransactionNotFound,
    TransactionPatch,
    TransactionPaymentMethodIneligible,
    TransactionPaymentMethodNotFound,
    TransactionStateConflict,
    TransactionSummary,
    TransactionUnavailable,
    TransactionVoided,
    validate_direction_kind,
)
from app.transaction_cursor import encode_cursor


@contextmanager
def transaction_resource(
    *, session: Session, mode: Literal["write", "list", "detail"]
) -> Iterator[Connection]:
    if mode not in {"write", "list", "detail"}:
        raise ValueError("Invalid transaction resource mode")
    if (
        not session.is_active
        or session.in_transaction()
        or session.new
        or session.dirty
        or session.deleted
    ):
        raise ValueError("Transaction operations require an inactive, clean session")
    bind = session.get_bind()
    if isinstance(bind, Connection) and bind.in_transaction():
        raise ValueError("Transaction operations require an inactive bound connection")
    acquiring = False
    try:
        with session.begin():
            acquiring = True
            connection = session.connection()
            acquiring = False
            driver = connection.connection.driver_connection
            # Reject before any resource SQL: logical BEGIN cannot make an
            # autocommit driver safe, and the primitive must not repair it later.
            if (
                connection.dialect.name != "postgresql"
                or connection.dialect.driver != "psycopg"
                or not isinstance(driver, psycopg.Connection)
                or driver.autocommit
            ):
                raise ValueError(
                    "Transaction operations require PostgreSQL transactions"
                )
            isolation = "REPEATABLE READ" if mode == "detail" else "READ COMMITTED"
            read_mode = "READ WRITE" if mode == "write" else "READ ONLY"
            connection.exec_driver_sql(
                f"SET TRANSACTION ISOLATION LEVEL {isolation}, {read_mode}"
            )
            connection.exec_driver_sql("SET LOCAL TIME ZONE 'UTC'")
            connection.exec_driver_sql("SET LOCAL lock_timeout = '5s'")
            connection.exec_driver_sql("SET LOCAL statement_timeout = '10s'")
            yield connection
    except TimeoutError:
        if acquiring:
            raise TransactionUnavailable from None
        raise
    except DBAPIError as error:
        if database_unavailable(error, during_acquisition=acquiring):
            raise TransactionUnavailable from None
        raise


def _validated[T: TransactionCreate | TransactionPatch | TransactionListQuery](
    data: T, expected: type[T]
) -> T:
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
) -> bytes:
    row = _target(
        connection=connection, access=access, transaction_id=transaction_id, lock=False
    )
    allocations = _children(
        connection=connection, access=access, transaction_id=transaction_id
    )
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
    return TransactionDetail.model_validate(values).model_dump_json().encode("utf-8")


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


def _insert_transaction_audit(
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
    ],
    request_id: str,
) -> None:
    if event_type not in {
        "transaction.created",
        "transaction.updated",
        "transaction.voided",
        "transaction.evidence_attached",
        "transaction.evidence_detached",
    }:
        raise ValueError("Invalid transaction audit event")
    connection.execute(
        insert(AuditEvent).values(
            id=uuid4(),
            ledger_id=access.ledger_id,
            user_id=access.user_id,
            event_type=event_type,
            resource_type="transaction",
            resource_id=transaction_id,
            request_id=request_id,
            metadata_json=None,
        )
    )


def create_transaction(
    *, access: LedgerAccess, session: Session, data: TransactionCreate
) -> CreatedTransaction:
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
) -> CreatedTransaction:
    """Provisional aggregate; caller owns the resource transaction and rollback."""
    require_minimum_role(access=access, minimum_role="editor")
    data = _validated(data, TransactionCreate)
    transaction_id, correlation = uuid4(), _request_correlation_id()
    values = data.model_dump(exclude={"allocations", "payment_method_id"})
    values["amount"] = Decimal(data.amount)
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
    _insert_transaction_audit(
        connection=connection,
        access=access,
        transaction_id=transaction_id,
        event_type="transaction.created",
        request_id=correlation,
    )
    body = _detail(
        connection=connection, access=access, transaction_id=transaction_id
    )
    return CreatedTransaction(body=body, transaction_id=transaction_id)


def update_transaction(
    *,
    access: LedgerAccess,
    session: Session,
    transaction_id: UUID,
    data: TransactionPatch,
) -> bytes:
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
            changes = data.model_dump(exclude_unset=True, exclude={"allocations"})
            if "amount" in changes:
                changes["amount"] = Decimal(changes["amount"])
            changes = {
                name: value for name, value in changes.items() if value != row[name]
            }
            candidate = {**row, **changes}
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
                _insert_transaction_audit(
                    connection=connection,
                    access=access,
                    transaction_id=transaction_id,
                    event_type="transaction.updated",
                    request_id=correlation,
                )
            body = _detail(
                connection=connection, access=access, transaction_id=transaction_id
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
    return body


def void_transaction(
    *, access: LedgerAccess, session: Session, transaction_id: UUID
) -> bytes:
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
            _insert_transaction_audit(
                connection=connection,
                access=access,
                transaction_id=transaction_id,
                event_type="transaction.voided",
                request_id=correlation,
            )
        body = _detail(
            connection=connection, access=access, transaction_id=transaction_id
        )
    return body


def get_transaction(
    *, access: LedgerAccess, session: Session, transaction_id: UUID
) -> bytes:
    require_minimum_role(access=access, minimum_role="viewer")
    if type(transaction_id) is not UUID:
        raise InvalidTransactionRequest
    with transaction_resource(session=session, mode="detail") as connection:
        body = _detail(
            connection=connection, access=access, transaction_id=transaction_id
        )
    return body


def list_transactions(
    *, access: LedgerAccess, session: Session, query: TransactionListQuery
) -> bytes:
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
        body = (
            TransactionListResponse(
                transactions=[
                    TransactionSummary.model_validate(_public_parent(row))
                    for row in returned
                ],
                next_cursor=cursor,
            )
            .model_dump_json()
            .encode("utf-8")
        )
    return body


def list_transaction_evidence(
    *,
    access: LedgerAccess,
    session: Session,
    transaction_id: UUID,
    limit: int = 20,
    cursor: UUID | None = None,
    bundle_ids: tuple[UUID, ...] = (),
) -> bytes:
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
        body = page.model_dump_json().encode()
    return body


def change_transaction_evidence(
    *,
    access: LedgerAccess,
    session: Session,
    transaction_id: UUID,
    bundle_id: UUID,
    attach: bool,
) -> bytes:
    require_minimum_role(access=access, minimum_role="editor")
    with transaction_resource(session=session, mode="write"):
        body = change_transaction_evidence_in_transaction(
            access=access,
            session=session,
            transaction_id=transaction_id,
            bundle_id=bundle_id,
            attach=attach,
        )
    return body


def change_transaction_evidence_in_transaction(
    *,
    access: LedgerAccess,
    session: Session,
    transaction_id: UUID,
    bundle_id: UUID,
    attach: bool,
) -> bytes:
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
        body = TransactionEvidenceLink.model_validate(link).model_dump_json().encode()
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
        body = TransactionEvidenceLink.model_validate(link).model_dump_json().encode()
        changed = True
    if changed:
        _insert_transaction_audit(
            connection=connection,
            access=access,
            transaction_id=transaction_id,
            event_type="transaction.evidence_attached"
            if attach
            else "transaction.evidence_detached",
            request_id=str(uuid4()),
        )
    return body
