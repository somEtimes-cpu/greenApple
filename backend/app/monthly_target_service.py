"""Scoped reference owner; detached bytes escape only an acknowledged commit."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from decimal import Decimal
from typing import Literal, cast
from uuid import UUID, uuid4

import psycopg
from pydantic import ValidationError
from sqlalchemy import Connection, RowMapping, delete, func, insert, select, update
from sqlalchemy.exc import DBAPIError, TimeoutError
from sqlalchemy.orm import Session

from app.auth.ledger import LedgerAccess, require_minimum_role
from app.db.errors import database_unavailable
from app.models import AuditEvent, MonthlyTarget
from app.monthly_target_contracts import (
    InvalidMonthlyTargetRequest,
    MonthlyTargetConflict,
    MonthlyTargetCreate,
    MonthlyTargetNotFound,
    MonthlyTargetPatch,
    MonthlyTargetResponse,
    MonthlyTargetStateConflict,
    MonthlyTargetUnavailable,
    TargetCleared,
    TargetSelectionQuery,
    TargetSelectionResponse,
    format_target_money,
)

_PUBLIC_COLUMNS = tuple(c for c in MonthlyTarget.__table__.c if c.name != "ledger_id")


@contextmanager
def _resource_transaction(*, session: Session, read_only: bool) -> Iterator[Connection]:
    if (
        not session.is_active
        or session.in_transaction()
        or session.new
        or session.dirty
        or session.deleted
    ):
        raise ValueError("Monthly target operations require an inactive, clean session")
    bind = session.get_bind()
    if isinstance(bind, Connection) and bind.in_transaction():
        raise ValueError("Monthly target operations require an inactive connection")
    acquiring = False
    try:
        with session.begin():
            acquiring = True
            connection = session.connection()
            acquiring = False
            driver = connection.connection.driver_connection
            if (
                connection.dialect.name != "postgresql"
                or connection.dialect.driver != "psycopg"
                or not isinstance(driver, psycopg.Connection)
                or driver.autocommit
            ):
                raise ValueError(
                    "Monthly target operations require PostgreSQL transactions"
                )
            mode = "READ ONLY" if read_only else "READ WRITE"
            connection.exec_driver_sql(
                f"SET TRANSACTION ISOLATION LEVEL READ COMMITTED, {mode}"
            )
            connection.exec_driver_sql("SET LOCAL TIME ZONE 'UTC'")
            connection.exec_driver_sql("SET LOCAL lock_timeout = '5s'")
            connection.exec_driver_sql("SET LOCAL statement_timeout = '10s'")
            yield connection
    except TimeoutError:
        if acquiring:
            raise MonthlyTargetUnavailable from None
        raise
    except DBAPIError as error:
        if database_unavailable(error, during_acquisition=acquiring):
            raise MonthlyTargetUnavailable from None
        raise


def _validated[T: TargetSelectionQuery | MonthlyTargetCreate | MonthlyTargetPatch](
    data: T, expected: type[T]
) -> T:
    result = None
    if type(data) is expected:
        try:
            result = expected.model_validate(
                data.model_dump(exclude_unset=True, warnings="none")
            )
        except ValidationError:
            pass
    if result is None:
        raise InvalidMonthlyTargetRequest from None
    return cast(T, result)


def _target(
    *, connection: Connection, access: LedgerAccess, target_id: UUID
) -> RowMapping:
    row = (
        connection.execute(
            select(*_PUBLIC_COLUMNS)
            .where(
                MonthlyTarget.ledger_id == access.ledger_id,
                MonthlyTarget.id == target_id,
            )
            .with_for_update(of=MonthlyTarget)
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise MonthlyTargetNotFound
    return row


def _response(row: RowMapping) -> MonthlyTargetResponse:
    result = None
    try:
        month = row["month"]
        if type(month) is not date or month.day != 1:
            raise MonthlyTargetStateConflict
        values = {name: row[name] for name in MonthlyTargetResponse.model_fields}
        values["month"] = f"{month.year:04}-{month.month:02}"
        values["target_amount"] = format_target_money(row["target_amount"])
        result = MonthlyTargetResponse.model_validate(values)
        if result.notes != row["notes"]:
            raise MonthlyTargetStateConflict
    except (ValidationError, ValueError, TypeError, OverflowError):
        pass
    if result is None:
        raise MonthlyTargetStateConflict from None
    return result


def _body(row: RowMapping) -> bytes:
    return _response(row).model_dump_json().encode("utf-8")


def _audit(
    *,
    connection: Connection,
    access: LedgerAccess,
    target_id: UUID,
    event_type: Literal[
        "monthly_target.created", "monthly_target.updated", "monthly_target.cleared"
    ],
) -> None:
    connection.execute(
        insert(AuditEvent).values(
            id=uuid4(),
            ledger_id=access.ledger_id,
            user_id=access.user_id,
            event_type=event_type,
            resource_type="monthly_target",
            resource_id=target_id,
            request_id=str(uuid4()),
            metadata_json=None,
        )
    )


def get_monthly_target(
    *, access: LedgerAccess, session: Session, selection: TargetSelectionQuery
) -> bytes:
    require_minimum_role(access=access, minimum_role="viewer")
    selection = _validated(selection, TargetSelectionQuery)
    with _resource_transaction(session=session, read_only=True) as connection:
        row = (
            connection.execute(
                select(*_PUBLIC_COLUMNS).where(
                    MonthlyTarget.ledger_id == access.ledger_id,
                    MonthlyTarget.month == date.fromisoformat(selection.month + "-01"),
                    MonthlyTarget.currency == selection.currency,
                )
            )
            .mappings()
            .one_or_none()
        )
        body = (
            TargetSelectionResponse(
                month=selection.month,
                currency=selection.currency,
                target=None if row is None else _response(row),
            )
            .model_dump_json()
            .encode("utf-8")
        )
    return body


def create_monthly_target(
    *, access: LedgerAccess, session: Session, data: MonthlyTargetCreate
) -> bytes:
    require_minimum_role(access=access, minimum_role="editor")
    data = _validated(data, MonthlyTargetCreate)
    target_id = uuid4()
    try:
        with _resource_transaction(session=session, read_only=False) as connection:
            row = (
                connection.execute(
                    insert(MonthlyTarget)
                    .values(
                        id=target_id,
                        ledger_id=access.ledger_id,
                        month=date.fromisoformat(data.month + "-01"),
                        currency=data.currency,
                        target_amount=Decimal(data.target_amount),
                        notes=data.notes,
                    )
                    .returning(*_PUBLIC_COLUMNS)
                )
                .mappings()
                .one()
            )
            _audit(
                connection=connection,
                access=access,
                target_id=target_id,
                event_type="monthly_target.created",
            )
            body = _body(row)
    except DBAPIError as error:
        if (
            getattr(error.orig, "sqlstate", None) == "23505"
            and getattr(getattr(error.orig, "diag", None), "constraint_name", None)
            == "uq_monthly_targets_ledger_month_currency"
        ):
            raise MonthlyTargetConflict from None
        raise
    return body


def update_monthly_target(
    *,
    access: LedgerAccess,
    session: Session,
    target_id: UUID,
    data: MonthlyTargetPatch,
) -> bytes:
    require_minimum_role(access=access, minimum_role="editor")
    data = _validated(data, MonthlyTargetPatch)
    if not isinstance(target_id, UUID):
        raise MonthlyTargetNotFound
    with _resource_transaction(session=session, read_only=False) as connection:
        row = _target(connection=connection, access=access, target_id=target_id)
        current = _response(row)
        changes = {
            name: getattr(data, name)
            for name in data.model_fields_set
            if getattr(data, name) != getattr(current, name)
        }
        if changes:
            if "target_amount" in changes:
                changes["target_amount"] = Decimal(changes["target_amount"])
            row = (
                connection.execute(
                    update(MonthlyTarget)
                    .where(
                        MonthlyTarget.ledger_id == access.ledger_id,
                        MonthlyTarget.id == target_id,
                    )
                    .values(**changes, updated_at=func.statement_timestamp())
                    .returning(*_PUBLIC_COLUMNS)
                )
                .mappings()
                .one()
            )
            _audit(
                connection=connection,
                access=access,
                target_id=target_id,
                event_type="monthly_target.updated",
            )
        body = _body(row)
    return body


def clear_monthly_target(
    *, access: LedgerAccess, session: Session, target_id: UUID
) -> bytes:
    require_minimum_role(access=access, minimum_role="editor")
    if not isinstance(target_id, UUID):
        raise MonthlyTargetNotFound
    with _resource_transaction(session=session, read_only=False) as connection:
        row = _target(connection=connection, access=access, target_id=target_id)
        _response(row)
        connection.execute(
            delete(MonthlyTarget).where(
                MonthlyTarget.ledger_id == access.ledger_id,
                MonthlyTarget.id == target_id,
            )
        )
        _audit(
            connection=connection,
            access=access,
            target_id=target_id,
            event_type="monthly_target.cleared",
        )
        body = TargetCleared(cleared=True).model_dump_json().encode("utf-8")
    return body
