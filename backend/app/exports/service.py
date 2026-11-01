"""Prepare a consistent, bounded private export before publishing any bytes."""

import csv
import io
import json
from collections.abc import Generator
from contextlib import closing
from datetime import date
from decimal import Decimal
from tempfile import SpooledTemporaryFile
from typing import Any, BinaryIO, Literal, cast
from uuid import UUID, uuid4

from sqlalchemy import Connection, and_, func, or_, select
from sqlalchemy.engine import RowMapping
from sqlalchemy.orm import Session
from sqlalchemy.sql import Select

from app.audit import insert_resource_audit
from app.auth.ledger import LedgerAccess, require_minimum_role
from app.db.transaction import db_transaction
from app.models import (
    Category,
    Merchant,
    PaymentMethod,
    ReimbursementExpense,
    ReimbursementPayment,
    Transaction,
    TransactionAllocation,
    TransactionEvidence,
    TransactionItem,
    TransactionRelation,
)
from app.reports.queries import validate_parents

MAX_EXPORT_ROWS = 10_000
MAX_NESTED_ROWS = 50_000
MAX_EXPORT_BYTES = 32 * 1024 * 1024
CSV_HEADER = (
    "transaction_id",
    "date",
    "direction",
    "kind",
    "amount",
    "currency",
    "merchant",
    "payment_method_nickname",
    "status",
    "notes",
    "evidence_count",
    "category",
    "allocation_amount",
)


class InvalidExportRange(Exception):
    pass


class ExportTooLarge(Exception):
    pass


class ExportUnavailable(Exception):
    pass


def export_range(first: date, last: date) -> tuple[date, date]:
    # Exclusive anniversary avoids accepting five years plus one inclusive day.
    if first > last:
        raise InvalidExportRange
    if first.year + 5 > 9999:
        return first, last
    end_year = first.year + 5
    anniversary = date(end_year, first.month, min(first.day, 28))
    if first.month != 2 or first.day != 29:
        anniversary = date(end_year, first.month, first.day)
    if last >= anniversary:
        raise InvalidExportRange
    return first, last


def csv_cell(value: object) -> str:
    result = "" if value is None else str(value)
    return (
        "'" + result if result.startswith(("=", "+", "-", "@", "\t", "\r")) else result
    )


def _json_value(value: Any) -> Any:
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, date):
        return value.isoformat()
    return value


def _record(row: RowMapping) -> dict[str, Any]:
    return {key: _json_value(value) for key, value in row.items()}


def _children(
    connection: Connection, query: Select[Any], remaining: list[int]
) -> list[dict[str, Any]]:
    rows = connection.execute(query.limit(remaining[0] + 1)).mappings().all()
    remaining[0] -= len(rows)
    if remaining[0] < 0:
        raise ExportTooLarge
    return [_record(row) for row in rows]


def _batch(
    connection: Connection,
    ledger: UUID,
    parents: list[RowMapping],
    remaining: list[int],
    *,
    nested: bool,
) -> list[dict[str, Any]]:
    records = {str(row["transaction_id"]): _record(row) for row in parents}
    ids = [row["transaction_id"] for row in parents]
    for record in records.values():
        record.update(allocations=[], evidence_count=0)
        if nested:
            record.update(items=[], relations=[], reimbursement_memberships=[])
    allocations = _children(
        connection,
        select(
            TransactionAllocation.transaction_id,
            TransactionAllocation.id,
            TransactionAllocation.category_id,
            Category.name.label("category"),
            TransactionAllocation.amount,
        )
        .join(
            Category,
            and_(
                Category.ledger_id == ledger,
                Category.id == TransactionAllocation.category_id,
            ),
        )
        .where(
            TransactionAllocation.ledger_id == ledger,
            TransactionAllocation.transaction_id.in_(ids),
        )
        .order_by(TransactionAllocation.transaction_id, TransactionAllocation.id),
        remaining,
    )
    for allocation in allocations:
        records[allocation.pop("transaction_id")]["allocations"].append(allocation)
    evidence = connection.execute(
        select(TransactionEvidence.transaction_id, func.count())
        .where(
            TransactionEvidence.ledger_id == ledger,
            TransactionEvidence.transaction_id.in_(ids),
        )
        .group_by(TransactionEvidence.transaction_id)
    )
    for tx, count in evidence:
        records[str(tx)]["evidence_count"] = count
    if not nested:
        return list(records.values())
    items = _children(
        connection,
        select(
            TransactionItem.transaction_id,
            TransactionItem.id,
            TransactionItem.item_order,
            TransactionItem.raw_description,
            TransactionItem.quantity,
            TransactionItem.unit_price,
            TransactionItem.total_amount,
            TransactionItem.category_id,
        )
        .where(
            TransactionItem.ledger_id == ledger, TransactionItem.transaction_id.in_(ids)
        )
        .order_by(TransactionItem.transaction_id, TransactionItem.item_order),
        remaining,
    )
    for item in items:
        records[item.pop("transaction_id")]["items"].append(item)
    relations = _children(
        connection,
        select(
            TransactionRelation.id,
            TransactionRelation.from_transaction_id,
            TransactionRelation.to_transaction_id,
            TransactionRelation.relation_type,
            TransactionRelation.amount,
        )
        .where(
            TransactionRelation.ledger_id == ledger,
            or_(
                TransactionRelation.from_transaction_id.in_(ids),
                TransactionRelation.to_transaction_id.in_(ids),
            ),
        )
        .order_by(TransactionRelation.id),
        remaining,
    )
    for relation in relations:
        copies = 0
        for key in ("from_transaction_id", "to_transaction_id"):
            if relation[key] in records:
                records[relation[key]]["relations"].append(relation)
                copies += 1
        remaining[0] -= max(0, copies - 1)
        if remaining[0] < 0:
            raise ExportTooLarge
    for model, amount, role in (
        (ReimbursementExpense, ReimbursementExpense.reimbursable_amount, "expense"),
        (ReimbursementPayment, ReimbursementPayment.applied_amount, "payment"),
    ):
        columns = [model.transaction_id, model.reimbursement_group_id, amount]
        if model is ReimbursementExpense:
            columns.append(ReimbursementExpense.claim_status)
        memberships = _children(
            connection,
            select(*columns)
            .where(model.ledger_id == ledger, model.transaction_id.in_(ids))
            .order_by(model.transaction_id, model.reimbursement_group_id),
            remaining,
        )
        for membership in memberships:
            membership["role"] = role
            records[membership.pop("transaction_id")][
                "reimbursement_memberships"
            ].append(membership)
    return list(records.values())


def prepare_export(
    *,
    session: Session,
    access: LedgerAccess,
    format: Literal["csv", "json"],
    date_from: date,
    date_to: date,
    include_voided: bool = False,
) -> BinaryIO:
    require_minimum_role(access=access, minimum_role="viewer")
    export_range(date_from, date_to)
    spool = cast(BinaryIO, SpooledTemporaryFile(max_size=1024 * 1024, mode="w+b"))

    def write(value: str) -> None:
        encoded = value.encode("utf-8")
        if spool.tell() + len(encoded) > MAX_EXPORT_BYTES:
            raise ExportTooLarge
        spool.write(encoded)

    def csv_row(values: list[object] | tuple[str, ...]) -> None:
        line = io.StringIO(newline="")
        csv.writer(line).writerow(csv_cell(value) for value in values)
        write(line.getvalue())

    ledger = access.ledger_id
    parents = select(Transaction).where(
        Transaction.ledger_id == ledger,
        Transaction.occurred_on >= date_from,
        Transaction.occurred_on <= date_to,
    )
    if not include_voided:
        parents = parents.where(Transaction.status == "confirmed")
    bounded = (
        parents.order_by(Transaction.occurred_on, Transaction.id)
        .limit(MAX_EXPORT_ROWS + 1)
        .cte("export_parents")
    )
    try:
        with db_transaction(
            session=session,
            isolation="REPEATABLE READ",
            read_only=False,
            unavailable=ExportUnavailable,
        ) as connection:
            count = connection.scalar(select(func.count()).select_from(bounded))
            if count is None or count > MAX_EXPORT_ROWS:
                raise ExportTooLarge
            text_bytes = (
                connection.scalar(
                    select(
                        func.coalesce(func.sum(func.octet_length(bounded.c.notes)), 0)
                    )
                )
                or 0
            )
            if format == "json":
                # TEXT has no DB size constraint; reject before loading stored text.
                items = (
                    select(TransactionItem.raw_description)
                    .join(bounded, bounded.c.id == TransactionItem.transaction_id)
                    .where(TransactionItem.ledger_id == ledger)
                    .limit(MAX_NESTED_ROWS + 1)
                    .subquery()
                )
                item_count, item_bytes = connection.execute(
                    select(
                        func.count(),
                        func.coalesce(
                            func.sum(func.octet_length(items.c.raw_description)), 0
                        ),
                    ).select_from(items)
                ).one()
                if item_count > MAX_NESTED_ROWS:
                    raise ExportTooLarge
                text_bytes += item_bytes
            if text_bytes > MAX_EXPORT_BYTES:
                raise ExportTooLarge
            validate_parents(connection=connection, parents=bounded, ledger_id=ledger)
            with closing(
                connection.execute(
                    select(
                        bounded.c.id.label("transaction_id"),
                        bounded.c.occurred_on.label("date"),
                        bounded.c.direction,
                        bounded.c.transaction_kind.label("kind"),
                        bounded.c.amount,
                        bounded.c.currency,
                        func.coalesce(
                            Merchant.canonical_name, bounded.c.merchant_display_name
                        ).label("merchant"),
                        PaymentMethod.nickname.label("payment_method_nickname"),
                        bounded.c.status,
                        bounded.c.notes,
                    )
                    .outerjoin(
                        Merchant,
                        and_(
                            Merchant.ledger_id == ledger,
                            Merchant.id == bounded.c.merchant_id,
                        ),
                    )
                    .outerjoin(
                        PaymentMethod,
                        and_(
                            PaymentMethod.ledger_id == ledger,
                            PaymentMethod.id == bounded.c.payment_method_id,
                        ),
                    )
                    .order_by(bounded.c.occurred_on, bounded.c.id)
                    .execution_options(yield_per=100)
                ).mappings()
            ) as rows:
                if format == "csv":
                    csv_row(CSV_HEADER)
                else:
                    write('{"transactions":[')
                emitted = 0
                remaining = [MAX_NESTED_ROWS]
                for batch in rows.partitions(100):
                    for record in _batch(
                        connection,
                        ledger,
                        list(batch),
                        remaining,
                        nested=format == "json",
                    ):
                        if format == "json":
                            write(
                                ("," if emitted else "")
                                + json.dumps(
                                    record, ensure_ascii=False, separators=(",", ":")
                                )
                            )
                            emitted += 1
                        else:
                            for allocation in record["allocations"] or [
                                {"category": None, "amount": "0.0000"}
                            ]:
                                emitted += 1
                                if emitted > MAX_EXPORT_ROWS:
                                    raise ExportTooLarge
                                csv_row(
                                    [record[key] for key in CSV_HEADER[:-2]]
                                    + [allocation["category"], allocation["amount"]]
                                )
                if format == "json":
                    write("]}")
            insert_resource_audit(
                connection=connection,
                access=access,
                resource_id=ledger,
                event_type="ledger.transactions_exported",
                request_id=str(uuid4()),
            )
        spool.seek(0)
        return spool
    except BaseException:
        spool.close()
        raise


def export_chunks(spool: BinaryIO) -> Generator[bytes, None, None]:
    try:
        while chunk := spool.read(64 * 1024):
            yield chunk
    finally:
        spool.close()
