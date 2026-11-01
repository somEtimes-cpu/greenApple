"""Ledger-scoped reimbursement ownership, exact caps and atomic audit writes."""

from decimal import Context, Decimal, localcontext
from uuid import UUID, uuid4

from pydantic import ValidationError
from sqlalchemy import Connection, RowMapping, delete, func, insert, select, update
from sqlalchemy.orm import Session

from app.audit import AuditEventType, insert_resource_audit
from app.auth.ledger import LedgerAccess, LedgerNotFound, require_minimum_role
from app.models import (
    LedgerMembership,
    ReimbursementExpense,
    ReimbursementGroup,
    ReimbursementPayment,
    Transaction,
)
from app.reimbursements.contracts import (
    Counterpart,
    ExpenseMember,
    ExpensePut,
    GroupCreate,
    GroupDetail,
    GroupListQuery,
    GroupPage,
    GroupPatch,
    GroupStatusChange,
    GroupSummary,
    InvalidReimbursement,
    MemberQuery,
    PaymentMember,
    PaymentPut,
    PaymentPutResult,
    ReimbursementConflict,
    ReimbursementLimitExceeded,
    ReimbursementModel,
)
from app.reimbursements.state import (
    IN_FLIGHT,
    checked_total,
    derived_status,
    expense_total,
    recompute_group,
)
from app.transactions.contracts import (
    InvalidTransactionRequest,
    TransactionNotFound,
    TransactionVoided,
)
from app.transactions.service import transaction_resource


def _validated[T: ReimbursementModel](data: T, expected: type[T]) -> T:
    if type(data) is not expected:
        raise InvalidTransactionRequest
    try:
        return expected.model_validate(data.model_dump(exclude_unset=True))
    except ValidationError:
        raise InvalidTransactionRequest from None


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


def _group(
    connection: Connection, access: LedgerAccess, group_id: UUID, *, lock: bool = False
) -> RowMapping:
    if type(group_id) is not UUID:
        raise InvalidTransactionRequest
    query = select(ReimbursementGroup).where(
        ReimbursementGroup.ledger_id == access.ledger_id,
        ReimbursementGroup.id == group_id,
    )
    if lock:
        query = query.with_for_update(of=ReimbursementGroup)
    row = connection.execute(query).mappings().one_or_none()
    if row is None:
        raise TransactionNotFound
    return row


def _transaction(
    connection: Connection, access: LedgerAccess, transaction_id: UUID
) -> RowMapping:
    if type(transaction_id) is not UUID:
        raise InvalidTransactionRequest
    row = (
        connection.execute(
            select(Transaction)
            .where(
                Transaction.ledger_id == access.ledger_id,
                Transaction.id == transaction_id,
            )
            .with_for_update(of=Transaction)
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise TransactionNotFound
    return row


def _audit(
    connection: Connection, access: LedgerAccess, group_id: UUID, event: AuditEventType
) -> None:
    insert_resource_audit(
        connection=connection,
        access=access,
        resource_id=group_id,
        event_type=event,
        request_id=str(uuid4()),
    )


def _summary(row: RowMapping) -> GroupSummary:
    values = {
        name: row[name] for name in GroupSummary.model_fields if name != "difference"
    }
    target = (
        row["approved_amount"]
        if row["approved_amount"] is not None
        else row["submitted_amount"]
    )
    with localcontext(Context(prec=38)):
        values["difference"] = (
            None if target is None else format(target - row["reimbursed_amount"], ".4f")
        )
    for name in ("submitted_amount", "approved_amount", "reimbursed_amount"):
        values[name] = None if values[name] is None else format(values[name], ".4f")
    return GroupSummary.model_validate(values)


def _members(
    connection: Connection,
    access: LedgerAccess,
    group_id: UUID,
    model: type[ReimbursementExpense] | type[ReimbursementPayment],
    cursor: UUID | None,
    limit: int,
) -> tuple[list[RowMapping], UUID | None]:
    query = (
        select(
            model,
            *(
                getattr(Transaction, name).label("tx_" + name)
                for name in Counterpart.model_fields
            ),
        )
        .join(
            Transaction,
            (Transaction.id == model.transaction_id)
            & (Transaction.ledger_id == model.ledger_id),
        )
        .where(
            model.ledger_id == access.ledger_id,
            model.reimbursement_group_id == group_id,
            Transaction.ledger_id == access.ledger_id,
        )
    )
    if cursor is not None:
        query = query.where(model.transaction_id > cursor)
    rows = list(
        connection.execute(
            query.order_by(model.transaction_id).limit(limit + 1)
        ).mappings()
    )
    return rows[:limit], rows[limit - 1]["transaction_id"] if len(
        rows
    ) > limit else None


def _counterpart(row: RowMapping) -> Counterpart:
    return Counterpart.model_validate(
        {
            **{name: row["tx_" + name] for name in Counterpart.model_fields},
            "amount": format(row["tx_amount"], ".4f"),
        }
    )


def _detail(
    connection: Connection,
    access: LedgerAccess,
    group_id: UUID,
    query: MemberQuery = MemberQuery(),
) -> GroupDetail:
    row = _group(connection, access, group_id)
    expenses, expense_cursor = _members(
        connection,
        access,
        group_id,
        ReimbursementExpense,
        query.expense_cursor,
        query.member_limit,
    )
    payments, payment_cursor = _members(
        connection,
        access,
        group_id,
        ReimbursementPayment,
        query.payment_cursor,
        query.member_limit,
    )
    return GroupDetail(
        **_summary(row).model_dump(),
        expense_total=format(expense_total(connection, access, group_id), ".4f"),
        expenses=[
            ExpenseMember(
                transaction_id=item["transaction_id"],
                reimbursable_amount=format(item["reimbursable_amount"], ".4f"),
                claim_status=item["claim_status"],
                created_at=item["created_at"],
                active=item["tx_status"] == "confirmed",
                counterpart=_counterpart(item),
            )
            for item in expenses
        ],
        payments=[
            PaymentMember(
                transaction_id=item["transaction_id"],
                applied_amount=format(item["applied_amount"], ".4f"),
                created_at=item["created_at"],
                active=item["tx_status"] == "confirmed",
                kind_warning=item["tx_transaction_kind"] != "reimbursement",
                counterpart=_counterpart(item),
            )
            for item in payments
        ],
        next_expense_cursor=expense_cursor,
        next_payment_cursor=payment_cursor,
    )


def create_group(
    *, access: LedgerAccess, session: Session, data: GroupCreate
) -> GroupDetail:
    require_minimum_role(access=access, minimum_role="editor")
    data = _validated(data, GroupCreate)
    with transaction_resource(session=session, mode="write") as connection:
        _write_membership(connection, access)
        group_id = uuid4()
        connection.execute(
            insert(ReimbursementGroup).values(
                **data.model_dump(),
                id=group_id,
                ledger_id=access.ledger_id,
                created_by_user_id=access.user_id,
            )
        )
        _audit(connection, access, group_id, "reimbursement.created")
        result = _detail(connection, access, group_id)
    return result


def get_group(
    *,
    access: LedgerAccess,
    session: Session,
    group_id: UUID,
    query: MemberQuery = MemberQuery(),
) -> GroupDetail:
    require_minimum_role(access=access, minimum_role="viewer")
    query = _validated(query, MemberQuery)
    with transaction_resource(session=session, mode="detail") as connection:
        result = _detail(connection, access, group_id, query)
    return result


def list_groups(
    *, access: LedgerAccess, session: Session, query: GroupListQuery
) -> GroupPage:
    require_minimum_role(access=access, minimum_role="viewer")
    query = _validated(query, GroupListQuery)
    statement = select(ReimbursementGroup).where(
        ReimbursementGroup.ledger_id == access.ledger_id
    )
    if query.status is not None:
        statement = statement.where(ReimbursementGroup.status == query.status)
    if query.cursor is not None:
        statement = statement.where(ReimbursementGroup.id > query.cursor)
    with transaction_resource(session=session, mode="list") as connection:
        rows = (
            connection.execute(
                statement.order_by(ReimbursementGroup.id).limit(query.limit + 1)
            )
            .mappings()
            .all()
        )
        result = GroupPage(
            items=[_summary(row) for row in rows[: query.limit]],
            next_cursor=rows[query.limit - 1]["id"]
            if len(rows) > query.limit
            else None,
        )
    return result


def _has_members(connection: Connection, access: LedgerAccess, group_id: UUID) -> bool:
    return any(
        connection.scalar(
            select(model.transaction_id)
            .where(
                model.ledger_id == access.ledger_id,
                model.reimbursement_group_id == group_id,
            )
            .limit(1)
        )
        is not None
        for model in (ReimbursementExpense, ReimbursementPayment)
    )


def update_group(
    *, access: LedgerAccess, session: Session, group_id: UUID, data: GroupPatch
) -> GroupDetail:
    require_minimum_role(access=access, minimum_role="editor")
    data = _validated(data, GroupPatch)
    with transaction_resource(session=session, mode="write") as connection:
        _write_membership(connection, access)
        row = _group(connection, access, group_id, lock=True)
        changes = {
            name: value
            for name, value in data.model_dump(exclude_unset=True).items()
            if row[name] != value
        }
        candidate = {**row, **changes}
        if (
            candidate["start_date"]
            and candidate["end_date"]
            and candidate["start_date"] > candidate["end_date"]
        ):
            raise InvalidReimbursement
        if "currency" in changes and (
            row["status"] != "open" or _has_members(connection, access, group_id)
        ):
            raise ReimbursementConflict
        if changes:
            connection.execute(
                update(ReimbursementGroup)
                .where(
                    ReimbursementGroup.ledger_id == access.ledger_id,
                    ReimbursementGroup.id == group_id,
                )
                .values(**changes, updated_at=func.statement_timestamp())
            )
            _audit(connection, access, group_id, "reimbursement.updated")
        result = _detail(connection, access, group_id)
    return result


def delete_group(*, access: LedgerAccess, session: Session, group_id: UUID) -> None:
    require_minimum_role(access=access, minimum_role="editor")
    with transaction_resource(session=session, mode="write") as connection:
        _write_membership(connection, access)
        _group(connection, access, group_id, lock=True)
        if _has_members(connection, access, group_id):
            raise ReimbursementConflict
        connection.execute(
            delete(ReimbursementGroup).where(
                ReimbursementGroup.ledger_id == access.ledger_id,
                ReimbursementGroup.id == group_id,
            )
        )
        _audit(connection, access, group_id, "reimbursement.deleted")


def change_status(
    *, access: LedgerAccess, session: Session, group_id: UUID, data: GroupStatusChange
) -> GroupDetail:
    require_minimum_role(access=access, minimum_role="editor")
    data = _validated(data, GroupStatusChange)
    with transaction_resource(session=session, mode="write") as connection:
        _write_membership(connection, access)
        row = _group(connection, access, group_id, lock=True)
        current = row["status"]
        target_fields = data.model_fields_set & {"submitted_amount", "approved_amount"}
        if data.status == "submitted" and current in {"open", *IN_FLIGHT}:
            submitted = row["submitted_amount"]
            if data.submitted_amount is not None:
                submitted = Decimal(data.submitted_amount)
            elif current == "open":
                submitted = checked_total(
                    expense_total(connection, access, group_id, eligible=True)
                )
            approved = row["approved_amount"]
            if "approved_amount" in target_fields:
                approved = (
                    None
                    if data.approved_amount is None
                    else Decimal(data.approved_amount)
                )
            target = approved if approved is not None else submitted
            values = dict(
                status=derived_status("submitted", row["reimbursed_amount"], target),
                submitted_amount=submitted,
                approved_amount=approved,
            )
            if all(row[name] == value for name, value in values.items()):
                return _detail(connection, access, group_id)
            if current == "open":
                values["submitted_at"] = func.statement_timestamp()
        elif (
            data.status in {"closed", "cancelled"}
            and current in {"open", *IN_FLIGHT}
            and not target_fields
        ):
            values = dict(status=data.status)
            if data.status == "closed":
                values["closed_at"] = func.statement_timestamp()
        elif (
            data.status == current
            and current in {"open", "closed", "cancelled"}
            and not target_fields
        ):
            return _detail(connection, access, group_id)
        else:
            raise ReimbursementConflict
        connection.execute(
            update(ReimbursementGroup)
            .where(
                ReimbursementGroup.ledger_id == access.ledger_id,
                ReimbursementGroup.id == group_id,
            )
            .values(**values)
        )
        recompute_group(connection, access, _group(connection, access, group_id))
        _audit(connection, access, group_id, "reimbursement.status_changed")
        result = _detail(connection, access, group_id)
    return result


def _claimed_total(
    connection: Connection,
    access: LedgerAccess,
    transaction_id: UUID,
    group_id: UUID,
    model: type[ReimbursementExpense] | type[ReimbursementPayment],
) -> Decimal:
    amount_column = (
        ReimbursementExpense.reimbursable_amount
        if model is ReimbursementExpense
        else ReimbursementPayment.applied_amount
    )
    result = connection.scalar(
        select(func.coalesce(func.sum(amount_column), Decimal(0)))
        .join(
            ReimbursementGroup,
            (ReimbursementGroup.id == model.reimbursement_group_id)
            & (ReimbursementGroup.ledger_id == model.ledger_id),
        )
        .where(
            model.ledger_id == access.ledger_id,
            model.transaction_id == transaction_id,
            model.reimbursement_group_id != group_id,
            ReimbursementGroup.ledger_id == access.ledger_id,
            ReimbursementGroup.status != "cancelled",
        )
    )
    assert result is not None
    return result


def put_member(
    *,
    access: LedgerAccess,
    session: Session,
    group_id: UUID,
    transaction_id: UUID,
    data: ExpensePut | PaymentPut,
) -> GroupDetail:
    require_minimum_role(access=access, minimum_role="editor")
    if type(data) is ExpensePut:
        data = _validated(data, ExpensePut)
    elif type(data) is PaymentPut:
        data = _validated(data, PaymentPut)
    else:
        raise InvalidTransactionRequest
    expense = isinstance(data, ExpensePut)
    model = ReimbursementExpense if expense else ReimbursementPayment
    amount_name = "reimbursable_amount" if expense else "applied_amount"
    with transaction_resource(session=session, mode="write") as connection:
        _write_membership(connection, access)
        transaction = _transaction(connection, access, transaction_id)
        group = _group(connection, access, group_id, lock=True)
        if transaction["status"] != "confirmed":
            raise TransactionVoided
        if group["status"] == "cancelled":
            raise ReimbursementConflict
        if (
            transaction["direction"] != ("outflow" if expense else "inflow")
            or transaction["currency"] != group["currency"]
        ):
            raise InvalidReimbursement
        if isinstance(data, ExpensePut):
            amount = (
                transaction["amount"]
                if data.reimbursable_amount is None
                else Decimal(data.reimbursable_amount)
            )
            values = {amount_name: amount, "claim_status": data.claim_status}
        else:
            amount = Decimal(data.applied_amount)
            values = {amount_name: amount}
        if amount > transaction["amount"]:
            raise InvalidReimbursement
        with localcontext(Context(prec=38)):
            if (
                _claimed_total(connection, access, transaction_id, group_id, model)
                + amount
                > transaction["amount"]
            ):
                raise ReimbursementLimitExceeded
        predicate = (
            (model.ledger_id == access.ledger_id)
            & (model.reimbursement_group_id == group_id)
            & (model.transaction_id == transaction_id)
        )
        old = (
            connection.execute(select(model).where(predicate)).mappings().one_or_none()
        )
        if old is None:
            connection.execute(
                insert(model).values(
                    **values,
                    ledger_id=access.ledger_id,
                    reimbursement_group_id=group_id,
                    transaction_id=transaction_id,
                )
            )
        elif any(old[name] != value for name, value in values.items()):
            connection.execute(update(model).where(predicate).values(**values))
        if old is None or any(old[name] != value for name, value in values.items()):
            recompute_group(connection, access, group)
            _audit(
                connection,
                access,
                group_id,
                "reimbursement.expense_attached"
                if expense
                else "reimbursement.payment_attached",
            )
        result = _detail(connection, access, group_id)
        if not expense:
            result = PaymentPutResult(
                **result.model_dump(),
                kind_warning=transaction["transaction_kind"] != "reimbursement",
            )
    return result


def delete_member(
    *,
    access: LedgerAccess,
    session: Session,
    group_id: UUID,
    transaction_id: UUID,
    expense: bool,
) -> GroupDetail:
    require_minimum_role(access=access, minimum_role="editor")
    if type(expense) is not bool:
        raise InvalidTransactionRequest
    model = ReimbursementExpense if expense else ReimbursementPayment
    with transaction_resource(session=session, mode="write") as connection:
        _write_membership(connection, access)
        _transaction(connection, access, transaction_id)
        group = _group(connection, access, group_id, lock=True)
        removed = connection.execute(
            delete(model)
            .where(
                model.ledger_id == access.ledger_id,
                model.reimbursement_group_id == group_id,
                model.transaction_id == transaction_id,
            )
            .returning(model.transaction_id)
        ).scalar_one_or_none()
        if removed is None:
            raise TransactionNotFound
        recompute_group(connection, access, group)
        _audit(
            connection,
            access,
            group_id,
            "reimbursement.expense_detached"
            if expense
            else "reimbursement.payment_detached",
        )
        result = _detail(connection, access, group_id)
    return result
