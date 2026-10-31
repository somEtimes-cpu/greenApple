"""Ledger-scoped links; both parent locks serialize financial validation."""

from decimal import Context, Decimal, localcontext
from uuid import UUID, uuid4

from pydantic import ValidationError
from sqlalchemy import Connection, RowMapping, case, delete, func, insert, or_, select
from sqlalchemy.orm import Session

from app.auth.ledger import LedgerAccess, LedgerNotFound, require_minimum_role
from app.models import LedgerMembership, Transaction, TransactionRelation
from app.transactions.contracts import (
    InvalidTransactionRequest,
    TransactionNotFound,
    TransactionVoided,
)
from app.transactions.relation_contracts import (
    InvalidRelation,
    RefundLimitExceeded,
    RelationConflict,
    RelationCounterpart,
    RelationCreate,
    RelationListItem,
    RelationPage,
    RelationResponse,
)
from app.transactions.service import insert_transaction_audit, transaction_resource


def _write_membership(connection: Connection, access: LedgerAccess) -> None:
    role = connection.scalar(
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


def _parents(
    connection: Connection, access: LedgerAccess, ids: set[UUID], *, lock: bool
) -> dict[UUID, RowMapping]:
    query = (
        select(Transaction)
        .where(Transaction.ledger_id == access.ledger_id, Transaction.id.in_(ids))
        .order_by(Transaction.id)
    )
    if lock:
        query = query.with_for_update(of=Transaction)
    rows = {row["id"]: row for row in connection.execute(query).mappings()}
    if rows.keys() != ids:
        raise TransactionNotFound
    return rows


def _public(row: RowMapping) -> RelationResponse:
    return RelationResponse.model_validate(
        {
            **{name: row[name] for name in RelationResponse.model_fields},
            "amount": None if row["amount"] is None else format(row["amount"], ".4f"),
        }
    )


def _refunded_total(
    connection: Connection, access: LedgerAccess, original: RowMapping
) -> Decimal:
    if original["status"] == "voided":
        return Decimal("0.0000")
    total = connection.execute(
        select(func.coalesce(func.sum(TransactionRelation.amount), Decimal("0")))
        .join(
            Transaction,
            (Transaction.id == TransactionRelation.from_transaction_id)
            & (Transaction.ledger_id == TransactionRelation.ledger_id),
        )
        .where(
            TransactionRelation.ledger_id == access.ledger_id,
            TransactionRelation.to_transaction_id == original["id"],
            TransactionRelation.relation_type == "refund_of",
            Transaction.ledger_id == access.ledger_id,
            Transaction.status == "confirmed",
        )
    ).scalar_one()
    assert total is not None
    return total


def _validate(
    data: RelationCreate, source: RowMapping, target: RowMapping
) -> Decimal | None:
    if source["id"] == target["id"]:
        raise InvalidRelation
    amount = None if data.amount is None else Decimal(data.amount)
    if data.relation_type in {"refund_of", "reversal_of"}:
        if amount is None or source["currency"] != target["currency"]:
            raise InvalidRelation
        if data.relation_type == "refund_of":
            if (
                source["direction"] != "inflow"
                or target["direction"] != "outflow"
                or amount > source["amount"]
            ):
                raise InvalidRelation
        elif (
            source["direction"] == target["direction"]
            or amount != source["amount"]
            or amount != target["amount"]
        ):
            raise InvalidRelation
    elif data.relation_type == "duplicate_of":
        if source["direction"] != target["direction"] or amount is not None:
            raise InvalidRelation
    return amount


def create_relation(
    *,
    access: LedgerAccess,
    session: Session,
    transaction_id: UUID,
    data: RelationCreate,
) -> tuple[RelationResponse, bool]:
    require_minimum_role(access=access, minimum_role="editor")
    if type(data) is not RelationCreate or type(transaction_id) is not UUID:
        raise InvalidTransactionRequest
    try:
        data = RelationCreate.model_validate(data.model_dump())
    except ValidationError:
        raise InvalidTransactionRequest from None
    with transaction_resource(session=session, mode="write") as connection:
        _write_membership(connection, access)
        parents = _parents(
            connection, access, {transaction_id, data.to_transaction_id}, lock=True
        )
        source, target = parents[transaction_id], parents[data.to_transaction_id]
        # Resolve both scoped parents before reporting state or key conflicts.
        if source["status"] == "voided" or target["status"] == "voided":
            raise TransactionVoided
        existing = (
            connection.execute(
                select(TransactionRelation).where(
                    TransactionRelation.ledger_id == access.ledger_id,
                    TransactionRelation.from_transaction_id == transaction_id,
                    TransactionRelation.to_transaction_id == data.to_transaction_id,
                    TransactionRelation.relation_type == data.relation_type,
                )
            )
            .mappings()
            .one_or_none()
        )
        amount = None if data.amount is None else Decimal(data.amount)
        if existing is not None:
            if existing["amount"] != amount:
                raise RelationConflict
            result, created = _public(existing), False
        else:
            amount = _validate(data, source, target)
            if data.relation_type == "refund_of":
                assert amount is not None
                with localcontext(Context(prec=38)):
                    if (
                        _refunded_total(connection, access, target) + amount
                        > target["amount"]
                    ):
                        raise RefundLimitExceeded
            row = (
                connection.execute(
                    insert(TransactionRelation)
                    .values(
                        id=uuid4(),
                        ledger_id=access.ledger_id,
                        from_transaction_id=transaction_id,
                        to_transaction_id=data.to_transaction_id,
                        relation_type=data.relation_type,
                        amount=amount,
                        confidence=None,
                        user_confirmed=True,
                        created_by_user_id=access.user_id,
                    )
                    .returning(*TransactionRelation.__table__.c)
                )
                .mappings()
                .one()
            )
            insert_transaction_audit(
                connection=connection,
                access=access,
                transaction_id=transaction_id,
                event_type="transaction.relation_created",
                request_id=str(uuid4()),
            )
            result, created = _public(row), True
    return result, created


def list_relations(
    *,
    access: LedgerAccess,
    session: Session,
    transaction_id: UUID,
    active: bool = True,
    limit: int = 50,
    cursor: UUID | None = None,
) -> RelationPage:
    require_minimum_role(access=access, minimum_role="viewer")
    if (
        type(transaction_id) is not UUID
        or (cursor is not None and type(cursor) is not UUID)
        or type(active) is not bool
        or type(limit) is not int
        or not 1 <= limit <= 100
    ):
        raise InvalidTransactionRequest
    with transaction_resource(session=session, mode="detail") as connection:
        parent = _parents(connection, access, {transaction_id}, lock=False)[
            transaction_id
        ]
        counterpart_id = case(
            (
                TransactionRelation.from_transaction_id == transaction_id,
                TransactionRelation.to_transaction_id,
            ),
            else_=TransactionRelation.from_transaction_id,
        )
        query = (
            select(
                TransactionRelation,
                *(
                    getattr(Transaction, name).label("counterpart_" + name)
                    for name in RelationCounterpart.model_fields
                ),
                Transaction.status.label("counterpart_status"),
            )
            .join(
                Transaction,
                (Transaction.id == counterpart_id)
                & (Transaction.ledger_id == TransactionRelation.ledger_id),
            )
            .where(
                TransactionRelation.ledger_id == access.ledger_id,
                Transaction.ledger_id == access.ledger_id,
                or_(
                    TransactionRelation.from_transaction_id == transaction_id,
                    TransactionRelation.to_transaction_id == transaction_id,
                ),
            )
        )
        if active:
            query = query.where(
                Transaction.status == "confirmed", parent["status"] == "confirmed"
            )
        if cursor is not None:
            query = query.where(TransactionRelation.id > cursor)
        rows = (
            connection.execute(query.order_by(TransactionRelation.id).limit(limit + 1))
            .mappings()
            .all()
        )
        items = [
            RelationListItem(
                **_public(row).model_dump(),
                active=parent["status"] == row["counterpart_status"] == "confirmed",
                counterpart=RelationCounterpart.model_validate(
                    {
                        **{
                            name: row["counterpart_" + name]
                            for name in RelationCounterpart.model_fields
                        },
                        "amount": format(row["counterpart_amount"], ".4f"),
                    }
                ),
            )
            for row in rows[:limit]
        ]
        total = remaining = None
        if parent["direction"] == "outflow":
            refunded = _refunded_total(connection, access, parent)
            with localcontext(Context(prec=38)):
                balance = (
                    parent["amount"] - refunded
                    if parent["status"] == "confirmed"
                    else Decimal("0")
                )
            total, remaining = format(refunded, ".4f"), format(balance, ".4f")
        result = RelationPage(
            items=items,
            next_cursor=items[-1].id if len(rows) > limit else None,
            refunded_total=total,
            refundable_remaining=remaining,
        )
    return result


def delete_relation(
    *, access: LedgerAccess, session: Session, transaction_id: UUID, relation_id: UUID
) -> None:
    require_minimum_role(access=access, minimum_role="editor")
    if type(transaction_id) is not UUID or type(relation_id) is not UUID:
        raise InvalidTransactionRequest
    with transaction_resource(session=session, mode="write") as connection:
        _write_membership(connection, access)
        predicate = (
            (TransactionRelation.ledger_id == access.ledger_id)
            & (TransactionRelation.id == relation_id)
            & or_(
                TransactionRelation.from_transaction_id == transaction_id,
                TransactionRelation.to_transaction_id == transaction_id,
            )
        )
        row = (
            connection.execute(select(TransactionRelation).where(predicate))
            .mappings()
            .one_or_none()
        )
        if row is None:
            raise TransactionNotFound
        _parents(
            connection,
            access,
            {row["from_transaction_id"], row["to_transaction_id"]},
            lock=True,
        )
        removed = connection.execute(
            delete(TransactionRelation)
            .where(predicate)
            .returning(TransactionRelation.id)
        ).scalar_one_or_none()
        if removed is None:
            raise TransactionNotFound
        insert_transaction_audit(
            connection=connection,
            access=access,
            transaction_id=transaction_id,
            event_type="transaction.relation_deleted",
            request_id=str(uuid4()),
        )
