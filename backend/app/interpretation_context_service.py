"""Read bounded, authorized patterns for semantic interpretation (ADR-0021)."""

from datetime import datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import (
    Connection,
    SQLColumnExpression,
    String,
    case,
    func,
    literal,
    literal_column,
    select,
)
from sqlalchemy.exc import DBAPIError, TimeoutError
from sqlalchemy.orm import Session
from sqlalchemy.sql import ColumnElement

from app.auth.ledger import LedgerAccess, LedgerNotFound, require_minimum_role
from app.categories import SYSTEM_FALLBACK
from app.models import (
    Category,
    Ledger,
    LedgerMembership,
    PaymentMethod,
    Transaction,
    TransactionAllocation,
    TransactionStatus,
)
from app.semantic_contracts import (
    LABEL_MAX_LENGTH,
    ContextCategory,
    ContextPaymentMethod,
    InterpretationContext,
    MerchantHistoryEntry,
)


class InterpretationContextUnavailable(Exception):
    """Context could not be read; contains no query parameters or private text."""


def _merchant_key(value: SQLColumnExpression[str | None]) -> ColumnElement[str]:
    # shortcut: ledger scans; add a normalized index if measured latency requires it.
    lowered = func.lower(func.normalize(value, literal_column("NFKC")))
    return func.btrim(func.regexp_replace(lowered, r"\s+", " ", "g"))


def _history(
    connection: Connection, access: LedgerAccess, hint: str
) -> list[MerchantHistoryEntry]:
    recent = (
        select(
            Transaction.id,
            Transaction.occurred_on,
            Transaction.created_at,
            Transaction.direction,
            Transaction.transaction_kind,
            Transaction.payment_method_id,
        )
        .where(
            Transaction.ledger_id == access.ledger_id,
            Transaction.status == TransactionStatus.CONFIRMED,
            _merchant_key(Transaction.merchant_display_name)
            == _merchant_key(literal(hint, type_=String)),
        )
        .order_by(
            Transaction.occurred_on.desc(),
            Transaction.created_at.desc(),
            Transaction.id,
        )
        .limit(10)
        .subquery()
    )
    allocations = (
        select(
            TransactionAllocation.category_id.label("stored_category_id"),
            case(
                (Category.is_system & (Category.name == SYSTEM_FALLBACK[0]), None),
                else_=TransactionAllocation.category_id,
            ).label("category_id"),
        )
        .join(
            Category,
            (Category.ledger_id == access.ledger_id)
            & (Category.id == TransactionAllocation.category_id),
        )
        .where(
            TransactionAllocation.ledger_id == access.ledger_id,
            TransactionAllocation.transaction_id == recent.c.id,
        )
        .order_by(TransactionAllocation.category_id)
        .limit(101)
        .lateral()
    )
    rows = connection.execute(
        select(recent, allocations)
        .outerjoin(allocations, literal(True))
        .order_by(
            recent.c.occurred_on.desc(),
            recent.c.created_at.desc(),
            recent.c.id,
            allocations.c.stored_category_id,
        )
    ).mappings()
    entries: dict[UUID, MerchantHistoryEntry] = {}
    for row in rows:
        if row["id"] not in entries:
            entries[row["id"]] = MerchantHistoryEntry(
                occurred_on=row["occurred_on"],
                direction=row["direction"],
                transaction_kind=row["transaction_kind"],
                payment_method_id=row["payment_method_id"],
                allocation_category_ids=[],
            )
        if row["stored_category_id"] is not None:
            entries[row["id"]].allocation_category_ids.append(row["category_id"])
    return list(entries.values())


def build_interpretation_context(
    session: Session,
    *,
    access: LedgerAccess,
    now: datetime,
    merchant_hint: str | None,
) -> InterpretationContext:
    require_minimum_role(access=access, minimum_role="viewer")
    if now.utcoffset() != timedelta(0):
        raise ValueError("Interpretation context requires an aware UTC instant")
    if (
        not session.is_active
        or session.in_transaction()
        or session.new
        or session.dirty
        or session.deleted
    ):
        raise ValueError("Interpretation context requires an inactive, clean session")
    bind = session.get_bind()
    if isinstance(bind, Connection) and bind.in_transaction():
        raise ValueError("Interpretation context requires an inactive bound connection")
    try:
        with session.begin():
            connection = session.connection()
            if getattr(connection.connection.driver_connection, "autocommit", False):
                raise ValueError(
                    "Interpretation context requires a database transaction"
                )
            connection.exec_driver_sql(
                "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"
            )
            connection.exec_driver_sql("SET LOCAL TIME ZONE 'UTC'")
            connection.exec_driver_sql("SET LOCAL lock_timeout = '5s'")
            connection.exec_driver_sql("SET LOCAL statement_timeout = '10s'")
            ledger = connection.execute(
                select(Ledger.timezone, Ledger.base_currency)
                .join(LedgerMembership, LedgerMembership.ledger_id == Ledger.id)
                .where(
                    Ledger.id == access.ledger_id,
                    LedgerMembership.user_id == access.user_id,
                )
            ).one_or_none()
            if ledger is None:
                raise LedgerNotFound
            categories = connection.execute(
                select(Category.id, Category.name)
                .where(Category.ledger_id == access.ledger_id, Category.is_active)
                .order_by(func.lower(Category.name), Category.id)
                .limit(501)
            ).all()
            label = func.coalesce(
                PaymentMethod.nickname, PaymentMethod.network, PaymentMethod.type
            )
            methods = connection.execute(
                select(PaymentMethod.id, label.label("label"))
                .where(
                    PaymentMethod.ledger_id == access.ledger_id, PaymentMethod.active
                )
                .order_by(func.lower(label), PaymentMethod.id)
                .limit(101)
            ).all()
            history = (
                _history(connection, access, merchant_hint)
                if merchant_hint is not None
                and 0 < len(merchant_hint) <= LABEL_MAX_LENGTH
                and merchant_hint.strip()
                else []
            )
            context = InterpretationContext(
                today=now.astimezone(ZoneInfo(ledger.timezone)).date(),
                ledger_timezone=ledger.timezone,
                ledger_default_currency=ledger.base_currency,
                categories=[
                    ContextCategory(id=r.id, name=r.name) for r in categories[:500]
                ],
                payment_methods=[
                    ContextPaymentMethod(id=r.id, label=r.label) for r in methods[:100]
                ],
                categories_truncated=len(categories) > 500,
                payment_methods_truncated=len(methods) > 100,
                merchant_history=history,
            )
        return context
    except (DBAPIError, TimeoutError):
        raise InterpretationContextUnavailable from None
