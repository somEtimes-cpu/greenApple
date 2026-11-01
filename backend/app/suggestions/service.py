"""Bounded, snapshot-consistent hints with a separate dismissal-only write path."""

from datetime import date
from decimal import Context, Decimal, localcontext
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from pydantic import ValidationError
from sqlalchemy import Connection, RowMapping, case, exists, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session
from sqlalchemy.sql.selectable import Exists

from app.audit import insert_resource_audit
from app.auth.ledger import LedgerAccess, LedgerNotFound, require_minimum_role
from app.models import (
    Category,
    Ledger,
    LedgerMembership,
    ReimbursementExpense,
    ReimbursementGroup,
    ReimbursementPayment,
    SuggestionDismissal,
    Transaction,
    TransactionAllocation,
    TransactionItem,
    TransactionRelation,
)
from app.suggestions.contracts import (
    DismissSuggestion,
    GroupCounterpart,
    GroupSuggestion,
    Reason,
    Suggestions,
    TransactionSuggestion,
)
from app.suggestions.scoring import forgotten_set, group_reasons, refund_reasons, score
from app.transactions.contracts import InvalidTransactionRequest, TransactionNotFound
from app.transactions.relation_contracts import RelationCounterpart
from app.transactions.service import transaction_resource


def _source(
    connection: Connection, access: LedgerAccess, key: UUID, *, lock: bool = False
) -> RowMapping:
    query = select(Transaction).where(
        Transaction.ledger_id == access.ledger_id, Transaction.id == key
    )
    if lock:
        query = query.with_for_update(of=Transaction)
    row = connection.execute(query).mappings().one_or_none()
    if row is None:
        raise TransactionNotFound
    return row


def _dismissed(access: LedgerAccess, source: UUID, kind: str, target: object) -> Exists:
    return exists(
        select(SuggestionDismissal.id).where(
            SuggestionDismissal.ledger_id == access.ledger_id,
            SuggestionDismissal.transaction_id == source,
            SuggestionDismissal.kind == kind,
            SuggestionDismissal.candidate_id == target,
        )
    )


def _transaction_hint(row: RowMapping, reasons: list[Reason]) -> TransactionSuggestion:
    return TransactionSuggestion(
        candidate_id=row["id"],
        score=score(reasons),
        reasons=reasons,
        counterpart=RelationCounterpart.model_validate(
            {
                **{name: row[name] for name in RelationCounterpart.model_fields},
                "amount": format(row["amount"], ".4f"),
            }
        ),
    )


def _outflows(
    connection: Connection, access: LedgerAccess, source: RowMapping
) -> list[RowMapping]:
    return list(
        connection.execute(
            select(Transaction)
            .where(
                Transaction.ledger_id == access.ledger_id,
                Transaction.status == "confirmed",
                Transaction.direction == "outflow",
                Transaction.transaction_kind != "transfer",
                Transaction.currency == source["currency"],
                Transaction.amount > Decimal(0),
                Transaction.occurred_on < source["occurred_on"],
                Transaction.occurred_on
                >= date.fromordinal(max(1, source["occurred_on"].toordinal() - 120)),
            )
            .order_by(Transaction.occurred_on.desc(), Transaction.id)
            .limit(200)
        ).mappings()
    )


def _refunds(
    connection: Connection,
    access: LedgerAccess,
    source: RowMapping,
    outflows: list[RowMapping],
) -> list[TransactionSuggestion]:
    ids = [row["id"] for row in outflows]
    totals = dict(
        connection.execute(
            select(
                TransactionRelation.to_transaction_id,
                func.sum(TransactionRelation.amount),
            )
            .join(
                Transaction,
                (Transaction.id == TransactionRelation.from_transaction_id)
                & (Transaction.ledger_id == TransactionRelation.ledger_id),
            )
            .where(
                TransactionRelation.ledger_id == access.ledger_id,
                Transaction.ledger_id == access.ledger_id,
                TransactionRelation.to_transaction_id.in_(ids),
                TransactionRelation.relation_type == "refund_of",
                Transaction.status == "confirmed",
            )
            .group_by(TransactionRelation.to_transaction_id)
        )
        .tuples()
        .all()
    )
    counterpart = case(
        (
            TransactionRelation.from_transaction_id == source["id"],
            TransactionRelation.to_transaction_id,
        ),
        else_=TransactionRelation.from_transaction_id,
    )
    excluded = set(
        connection.scalars(
            select(counterpart).where(
                TransactionRelation.ledger_id == access.ledger_id,
                or_(
                    TransactionRelation.from_transaction_id == source["id"],
                    TransactionRelation.to_transaction_id == source["id"],
                ),
                counterpart.in_(ids),
            )
        )
    )
    dismissed = set(
        connection.scalars(
            select(SuggestionDismissal.candidate_id).where(
                SuggestionDismissal.ledger_id == access.ledger_id,
                SuggestionDismissal.transaction_id == source["id"],
                SuggestionDismissal.kind == "refund",
                SuggestionDismissal.candidate_id.in_(ids),
            )
        )
    )
    item_matches = set(
        connection.scalars(
            select(TransactionItem.transaction_id)
            .where(
                TransactionItem.ledger_id == access.ledger_id,
                TransactionItem.transaction_id.in_(ids),
                TransactionItem.total_amount == source["amount"],
            )
            .distinct()
        )
    )
    hints = []
    for row in outflows:
        if (
            row["id"] in excluded | dismissed
            or row["amount"] - totals.get(row["id"], Decimal(0)) < source["amount"]
        ):
            continue
        reasons = refund_reasons(source, row, exact_item=row["id"] in item_matches)
        if reasons:
            hints.append(_transaction_hint(row, reasons))
    return sorted(
        hints,
        key=lambda hint: (
            -hint.score,
            -hint.counterpart.occurred_on.toordinal(),
            str(hint.candidate_id),
        ),
    )[:3]


def _groups(
    connection: Connection, access: LedgerAccess, source: RowMapping
) -> list[GroupSuggestion]:
    # Cap IDs before computing expense balances, including open groups without targets.
    group_ids = list(
        connection.scalars(
            select(ReimbursementGroup.id)
            .where(
                ReimbursementGroup.ledger_id == access.ledger_id,
                ReimbursementGroup.currency == source["currency"],
                ReimbursementGroup.status.in_(
                    ("open", "submitted", "partially_reimbursed")
                ),
            )
            .order_by(ReimbursementGroup.created_at.desc(), ReimbursementGroup.id)
            .limit(100)
        )
    )
    eligible_total = (
        select(
            func.coalesce(
                func.sum(ReimbursementExpense.reimbursable_amount), Decimal(0)
            )
        )
        .join(
            Transaction,
            (Transaction.id == ReimbursementExpense.transaction_id)
            & (Transaction.ledger_id == ReimbursementExpense.ledger_id),
        )
        .where(
            ReimbursementExpense.ledger_id == access.ledger_id,
            ReimbursementExpense.reimbursement_group_id == ReimbursementGroup.id,
            ReimbursementExpense.claim_status.not_in(("personal", "rejected")),
            Transaction.ledger_id == access.ledger_id,
            Transaction.status == "confirmed",
        )
        .scalar_subquery()
    )
    remaining = (
        func.coalesce(
            ReimbursementGroup.approved_amount,
            ReimbursementGroup.submitted_amount,
            eligible_total,
        )
        - ReimbursementGroup.reimbursed_amount
    )
    rows = connection.execute(
        select(ReimbursementGroup, remaining.label("remaining"))
        .where(
            ReimbursementGroup.id.in_(group_ids),
            ReimbursementGroup.ledger_id == access.ledger_id,
            ReimbursementGroup.currency == source["currency"],
            ReimbursementGroup.status.in_(
                ("open", "submitted", "partially_reimbursed")
            ),
            remaining > Decimal(0),
            ~exists(
                select(ReimbursementPayment.transaction_id).where(
                    ReimbursementPayment.ledger_id == access.ledger_id,
                    ReimbursementPayment.reimbursement_group_id
                    == ReimbursementGroup.id,
                    ReimbursementPayment.transaction_id == source["id"],
                )
            ),
            ~_dismissed(
                access, source["id"], "reimbursement_group", ReimbursementGroup.id
            ),
        )
        .order_by(ReimbursementGroup.created_at.desc(), ReimbursementGroup.id)
    ).mappings()
    timezone = connection.scalar(
        select(Ledger.timezone).where(Ledger.id == access.ledger_id)
    )
    assert timezone is not None
    hints = []
    for row in rows:
        reasons = group_reasons(
            amount=source["amount"],
            remaining=row["remaining"],
            source=source["source_name"] or source["merchant_display_name"],
            name=row["name"],
            description=row["description"],
            occurred_on=source["occurred_on"],
            submitted_on=row["submitted_at"].astimezone(ZoneInfo(timezone)).date()
            if row["submitted_at"]
            else None,
            status=row["status"],
        )
        if reasons:
            hints.append(
                GroupSuggestion(
                    candidate_id=row["id"],
                    score=score(reasons),
                    reasons=reasons,
                    counterpart=GroupCounterpart(
                        id=row["id"],
                        name=row["name"],
                        currency=row["currency"],
                        remaining=format(row["remaining"], ".4f"),
                    ),
                )
            )
    return sorted(hints, key=lambda hint: (-hint.score, str(hint.candidate_id)))[:3]


def _forgotten(
    connection: Connection,
    access: LedgerAccess,
    source: RowMapping,
    outflows: list[RowMapping],
) -> list[TransactionSuggestion]:
    history = list(
        connection.execute(
            select(Transaction.id, Transaction.merchant_id)
            .join(
                ReimbursementExpense,
                (ReimbursementExpense.transaction_id == Transaction.id)
                & (ReimbursementExpense.ledger_id == Transaction.ledger_id),
            )
            .join(
                ReimbursementGroup,
                (ReimbursementGroup.id == ReimbursementExpense.reimbursement_group_id)
                & (ReimbursementGroup.ledger_id == ReimbursementExpense.ledger_id),
            )
            .where(
                Transaction.ledger_id == access.ledger_id,
                ReimbursementExpense.ledger_id == access.ledger_id,
                ReimbursementGroup.ledger_id == access.ledger_id,
                Transaction.status == "confirmed",
                Transaction.direction == "outflow",
                ReimbursementExpense.claim_status.not_in(("personal", "rejected")),
                ReimbursementExpense.reimbursable_amount > Decimal(0),
                ReimbursementGroup.status != "cancelled",
            )
            .order_by(Transaction.occurred_on.desc(), Transaction.id)
            .limit(200)
        ).mappings()
    )
    merchants = {
        row["merchant_id"] for row in history if row["merchant_id"] is not None
    }
    history_ids = [row["id"] for row in history]
    ids = [row["id"] for row in outflows]
    allocations = list(
        connection.execute(
            select(
                TransactionAllocation.transaction_id, TransactionAllocation.category_id
            )
            .join(
                Category,
                (Category.id == TransactionAllocation.category_id)
                & (Category.ledger_id == TransactionAllocation.ledger_id),
            )
            .where(
                TransactionAllocation.ledger_id == access.ledger_id,
                Category.ledger_id == access.ledger_id,
                Category.is_system.is_(False),
                TransactionAllocation.transaction_id.in_(ids + history_ids),
            )
        ).tuples()
    )
    categories = {category for key, category in allocations if key in history_ids}
    typical = {
        key for key, category in allocations if key in ids and category in categories
    }
    grouped = set(
        connection.scalars(
            select(ReimbursementExpense.transaction_id).where(
                ReimbursementExpense.ledger_id == access.ledger_id,
                ReimbursementExpense.transaction_id.in_(ids),
            )
        )
    )
    dismissed = set(
        connection.scalars(
            select(SuggestionDismissal.candidate_id).where(
                SuggestionDismissal.ledger_id == access.ledger_id,
                SuggestionDismissal.transaction_id == source["id"],
                SuggestionDismissal.kind == "forgotten_expense",
                SuggestionDismissal.candidate_id.in_(ids),
            )
        )
    )
    hints = []
    for row in outflows:
        if row["id"] in grouped | dismissed or row["amount"] > source["amount"]:
            continue
        reasons: list[Reason] = []
        if row["merchant_id"] in merchants:
            reasons.append("usual_reimbursable_merchant")
        if row["id"] in typical:
            reasons.append("usual_reimbursable_category")
        if reasons:
            hints.append(_transaction_hint(row, reasons + ["expenses_total"]))
        if len(hints) == 20:
            break
    return forgotten_set(hints, source["amount"])


def list_suggestions(
    *, access: LedgerAccess, session: Session, transaction_id: UUID
) -> Suggestions:
    require_minimum_role(access=access, minimum_role="viewer")
    if type(transaction_id) is not UUID:
        raise InvalidTransactionRequest
    with (
        transaction_resource(session=session, mode="detail") as connection,
        localcontext(Context(prec=38)),
    ):
        source = _source(connection, access, transaction_id)
        if (
            source["direction"] != "inflow"
            or source["status"] != "confirmed"
            or source["transaction_kind"] == "transfer"
            or source["amount"] <= 0
        ):
            return Suggestions()
        outflows = _outflows(connection, access, source)
        return Suggestions(
            refund=_refunds(connection, access, source, outflows),
            reimbursement_groups=_groups(connection, access, source),
            forgotten_expenses=_forgotten(connection, access, source, outflows),
        )


def dismiss_suggestion(
    *,
    access: LedgerAccess,
    session: Session,
    transaction_id: UUID,
    data: DismissSuggestion,
) -> None:
    require_minimum_role(access=access, minimum_role="editor")
    if type(transaction_id) is not UUID or type(data) is not DismissSuggestion:
        raise InvalidTransactionRequest
    try:
        data = DismissSuggestion.model_validate(data.model_dump())
    except ValidationError:
        raise InvalidTransactionRequest from None
    with transaction_resource(session=session, mode="write") as connection:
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
        _source(connection, access, transaction_id, lock=True)
        model = (
            ReimbursementGroup if data.kind == "reimbursement_group" else Transaction
        )
        if (
            connection.scalar(
                select(model.id).where(
                    model.ledger_id == access.ledger_id, model.id == data.candidate_id
                )
            )
            is None
        ):
            raise TransactionNotFound
        if data.kind != "reimbursement_group" and data.candidate_id == transaction_id:
            raise InvalidTransactionRequest
        inserted = connection.scalar(
            insert(SuggestionDismissal)
            .values(
                id=uuid4(),
                ledger_id=access.ledger_id,
                transaction_id=transaction_id,
                kind=data.kind,
                candidate_id=data.candidate_id,
                candidate_group_id=data.candidate_id
                if data.kind == "reimbursement_group"
                else None,
                candidate_transaction_id=data.candidate_id
                if data.kind != "reimbursement_group"
                else None,
            )
            .on_conflict_do_nothing(constraint="uq_suggestion_dismissals_candidate")
            .returning(SuggestionDismissal.id)
        )
        if inserted is not None:
            insert_resource_audit(
                connection=connection,
                access=access,
                resource_id=transaction_id,
                event_type="transaction.suggestion_dismissed",
                request_id=str(uuid4()),
            )
