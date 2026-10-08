"""Ledger-scoped aggregate owner. No result escapes an unacknowledged commit."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from decimal import Context, Decimal, localcontext
from typing import Any, Literal, cast
from uuid import UUID, uuid4

import psycopg
from pydantic import ValidationError
from sqlalchemy import Connection, RowMapping, func, insert, select, update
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
from app.auth.ledger import LedgerAccess, require_minimum_role
from app.db.errors import database_unavailable
from app.models import (
    AllocationSource,
    AuditEvent,
    PaymentMethod,
    Transaction,
    TransactionAllocation,
)
from app.transaction_contracts import (
    CreatedTransaction,
    InvalidTransactionRequest,
    ManualAllocationInput,
    TransactionCreate,
    TransactionDetail,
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


@contextmanager
def _resource_transaction(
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


def _validated[T: TransactionCreate | TransactionPatch](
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
        "transaction.created", "transaction.updated", "transaction.voided"
    ],
    request_id: str,
) -> None:
    if event_type not in {
        "transaction.created",
        "transaction.updated",
        "transaction.voided",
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
    transaction_id, correlation = uuid4(), _request_correlation_id()
    values = data.model_dump(exclude={"allocations", "payment_method_id"})
    values["amount"] = Decimal(data.amount)
    with _resource_transaction(session=session, mode="write") as connection:
        connection.execute(
            insert(Transaction).values(
                id=transaction_id,
                ledger_id=access.ledger_id,
                created_by_user_id=access.user_id,
                status="confirmed",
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
        with _resource_transaction(session=session, mode="write") as connection:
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
    with _resource_transaction(session=session, mode="write") as connection:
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
