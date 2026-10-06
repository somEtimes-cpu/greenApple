"""Ledger-scoped metadata. Detached results escape only after confirmed commit."""

from collections.abc import Iterator
from contextlib import contextmanager
from uuid import UUID, uuid4

from sqlalchemy import Connection, RowMapping, case, func, insert, select, update
from sqlalchemy.exc import DBAPIError, TimeoutError
from sqlalchemy.orm import Session

from app.auth.ledger import LedgerAccess, require_minimum_role
from app.db.errors import database_unavailable
from app.models import PaymentMethod
from app.payment_method_contracts import (
    CardCreate,
    CashCreate,
    DescriptorLimitExceeded,
    PaymentMethodListResponse,
    PaymentMethodPatch,
    PaymentMethodResponse,
    PaymentMethodStatus,
    validate_descriptors,
)


class PaymentMethodNotFound(Exception):
    """No payment method in the authorized ledger."""


class PaymentMethodCashConflict(Exception):
    """The optional Cash singleton is already occupied."""


class InvalidPaymentMethodRequest(Exception):
    """The locked candidate violates supported metadata rules."""


class PaymentMethodUnavailable(Exception):
    """A recognized transient database failure prevented confirmation."""


_PUBLIC_COLUMNS = tuple(c for c in PaymentMethod.__table__.c if c.name != "ledger_id")


def _cash_conflict(error: DBAPIError) -> bool:
    return (
        getattr(error.orig, "sqlstate", None) == "23505"
        and getattr(getattr(error.orig, "diag", None), "constraint_name", None)
        == "ux_payment_methods_ledger_cash"
    )


@contextmanager
def _transaction(*, session: Session, read_only: bool) -> Iterator[Connection]:
    if session.in_transaction() or session.new or session.dirty or session.deleted:
        raise ValueError("Payment operations require an inactive, clean session")
    bind = session.get_bind()
    if isinstance(bind, Connection) and bind.in_transaction():
        raise ValueError("Payment operations require an inactive bound connection")
    try:
        with session.begin():
            try:
                connection = session.connection()
            except TimeoutError:
                raise PaymentMethodUnavailable from None
            except DBAPIError as error:
                if database_unavailable(error, during_acquisition=True):
                    raise PaymentMethodUnavailable from None
                raise
            mode = "READ ONLY" if read_only else "READ WRITE"
            connection.exec_driver_sql(
                f"SET TRANSACTION ISOLATION LEVEL READ COMMITTED, {mode}"
            )
            connection.exec_driver_sql("SET LOCAL TIME ZONE 'UTC'")
            connection.exec_driver_sql("SET LOCAL lock_timeout = '5s'")
            connection.exec_driver_sql("SET LOCAL statement_timeout = '10s'")
            yield connection
    except DBAPIError as error:
        if _cash_conflict(error):
            raise PaymentMethodCashConflict from None
        if database_unavailable(error):
            raise PaymentMethodUnavailable from None
        raise


def _target(connection: Connection, access: LedgerAccess, key: UUID) -> RowMapping:
    row = (
        connection.execute(
            select(*_PUBLIC_COLUMNS)
            .where(PaymentMethod.id == key, PaymentMethod.ledger_id == access.ledger_id)
            .with_for_update(of=PaymentMethod)
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise PaymentMethodNotFound
    return row


def _body(row: RowMapping) -> bytes:
    return (
        PaymentMethodResponse.model_validate(dict(row))
        .model_dump_json()
        .encode("utf-8")
    )


def list_payment_methods(
    *, access: LedgerAccess, session: Session, status: PaymentMethodStatus
) -> bytes:
    require_minimum_role(access=access, minimum_role="viewer")
    if status not in {"active", "inactive", "all"}:
        raise ValueError("Invalid payment status")
    with _transaction(session=session, read_only=True) as connection:
        statement = select(*_PUBLIC_COLUMNS).where(
            PaymentMethod.ledger_id == access.ledger_id
        )
        if status != "all":
            statement = statement.where(PaymentMethod.active == (status == "active"))
        rows = connection.execute(
            statement.order_by(
                PaymentMethod.active.desc(),
                case((PaymentMethod.type == "cash", 0), else_=1),
                func.lower(
                    func.coalesce(
                        PaymentMethod.nickname,
                        PaymentMethod.network,
                        PaymentMethod.type,
                    )
                ),
                PaymentMethod.last_four.asc().nulls_last(),
                PaymentMethod.id,
            )
        ).mappings()
        body = (
            PaymentMethodListResponse(
                payment_methods=[
                    PaymentMethodResponse.model_validate(dict(row)) for row in rows
                ]
            )
            .model_dump_json()
            .encode("utf-8")
        )
    return body


def create_payment_method(
    *, access: LedgerAccess, session: Session, data: CashCreate | CardCreate
) -> bytes:
    require_minimum_role(access=access, minimum_role="editor")
    with _transaction(session=session, read_only=False) as connection:
        row = (
            connection.execute(
                insert(PaymentMethod)
                .values(
                    id=uuid4(),
                    ledger_id=access.ledger_id,
                    active=True,
                    **data.model_dump(),
                )
                .returning(*_PUBLIC_COLUMNS)
            )
            .mappings()
            .one()
        )
        body = _body(row)
    return body


def update_payment_method(
    *,
    access: LedgerAccess,
    session: Session,
    payment_method_id: UUID,
    data: PaymentMethodPatch,
) -> bytes:
    require_minimum_role(access=access, minimum_role="editor")
    with _transaction(session=session, read_only=False) as connection:
        row = _target(connection, access, payment_method_id)
        if row["type"] == "cash" and data.model_fields_set & {"network", "institution"}:
            raise InvalidPaymentMethodRequest
        candidate = {
            name: getattr(data, name) if name in data.model_fields_set else row[name]
            for name in ("nickname", "network", "institution")
        }
        try:
            validate_descriptors(**candidate)
        except DescriptorLimitExceeded:
            raise InvalidPaymentMethodRequest from None
        changes = {
            name: getattr(data, name)
            for name in data.model_fields_set
            if getattr(data, name) != row[name]
        }
        if changes:
            row = (
                connection.execute(
                    update(PaymentMethod)
                    .where(
                        PaymentMethod.id == payment_method_id,
                        PaymentMethod.ledger_id == access.ledger_id,
                    )
                    .values(**changes, updated_at=func.statement_timestamp())
                    .returning(*_PUBLIC_COLUMNS)
                )
                .mappings()
                .one()
            )
        body = _body(row)
    return body


def deactivate_payment_method(
    *, access: LedgerAccess, session: Session, payment_method_id: UUID
) -> None:
    require_minimum_role(access=access, minimum_role="editor")
    with _transaction(session=session, read_only=False) as connection:
        row = _target(connection, access, payment_method_id)
        if row["active"]:
            connection.execute(
                update(PaymentMethod)
                .where(
                    PaymentMethod.id == payment_method_id,
                    PaymentMethod.ledger_id == access.ledger_id,
                )
                .values(active=False, updated_at=func.statement_timestamp())
            )
