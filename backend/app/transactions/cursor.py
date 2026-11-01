"""Bounded navigation tokens: scope checks, never authentication or authority."""

import base64
import hashlib
import json
import re
from datetime import date
from typing import Any
from uuid import UUID

from app.auth.ledger import LedgerAccess
from app.transactions.contracts import (
    InvalidTransactionRequest,
    TransactionCursor,
    TransactionListQuery,
    parse_date,
    parse_uuid,
    reference_ids,
)


def _scope(*, access: LedgerAccess, query: TransactionListQuery) -> str:
    # Fixed order and explicit effective defaults/nulls; limit and cursor excluded.
    values = {
        "ledger_id": str(access.ledger_id),
        "date_from": None if query.date_from is None else query.date_from.isoformat(),
        "date_to": None if query.date_to is None else query.date_to.isoformat(),
        "direction": query.direction,
        "kind": query.kind,
        "status": query.status,
        "category_id": _references(query.category_id),
        "payment_method_id": _references(query.payment_method_id),
    }
    # Omit new defaults so existing no-filter/scalar cursors keep their scope.
    for name in (
        "merchant_q",
        "amount_min",
        "amount_max",
        "has_evidence",
        "refund_linked",
        "reimbursement",
    ):
        value = getattr(query, name)
        if value is not None:
            values[name] = value
    if query.merchant_id is not None:
        values["merchant_id"] = _references(query.merchant_id)
    return hashlib.sha256(
        json.dumps(values, separators=(",", ":"), ensure_ascii=True).encode("ascii")
    ).hexdigest()


def _references(value: UUID | tuple[UUID, ...] | None) -> str | list[str] | None:
    ids = sorted(str(key) for key in reference_ids(value))
    return ids[0] if len(ids) == 1 else ids or None


def encode_cursor(
    *,
    access: LedgerAccess,
    query: TransactionListQuery,
    occurred_on: date,
    transaction_id: UUID,
) -> str:
    body = json.dumps(
        {
            "v": 1,
            "occurred_on": occurred_on.isoformat(),
            "id": str(transaction_id),
            "scope": _scope(access=access, query=query),
        },
        separators=(",", ":"),
    ).encode("utf-8")
    return base64.urlsafe_b64encode(body).decode("ascii").rstrip("=")


def _pairs(entries: list[tuple[str, Any]]) -> dict[str, Any]:
    values: dict[str, Any] = {}
    for key, value in entries:
        if key in values:
            raise ValueError("Invalid transaction cursor")
        values[key] = value
    return values


def decode_cursor(
    *, token: str, access: LedgerAccess, query: TransactionListQuery
) -> TransactionCursor:
    result = None
    try:
        if (
            not 1 <= len(token) <= 1024
            or re.fullmatch(r"[A-Za-z0-9_-]+", token) is None
        ):
            raise ValueError("Invalid transaction cursor")
        body = base64.b64decode(
            token + "=" * (-len(token) % 4), altchars=b"-_", validate=True
        )
        if (
            len(body) > 768
            or base64.urlsafe_b64encode(body).decode("ascii").rstrip("=") != token
        ):
            raise ValueError("Invalid transaction cursor")
        data = json.loads(body.decode("utf-8"), object_pairs_hook=_pairs)
        if (
            not isinstance(data, dict)
            or set(data) != {"v", "occurred_on", "id", "scope"}
            or type(data["v"]) is not int
            or data["v"] != 1
        ):
            raise ValueError("Invalid transaction cursor")
        scope = data["scope"]
        if (
            not isinstance(scope, str)
            or re.fullmatch(r"[0-9a-f]{64}", scope) is None
            or scope != _scope(access=access, query=query)
        ):
            raise ValueError("Invalid transaction cursor")
        result = TransactionCursor(
            occurred_on=parse_date(data["occurred_on"]), id=parse_uuid(data["id"])
        )
    except (ValueError, TypeError, RecursionError, OverflowError):
        pass
    if result is None:
        raise InvalidTransactionRequest from None
    return result
