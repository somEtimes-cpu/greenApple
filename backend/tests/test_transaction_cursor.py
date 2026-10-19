import base64
import json
from datetime import date
from importlib import import_module, util
from uuid import uuid4

import pytest
from transaction_support import ensure, private_transaction_failures

from app.auth.ledger import LedgerAccess

pytest_plugins = ["transaction_support"]


@private_transaction_failures
def test_cursor_context_and_limits() -> None:
    ensure(util.find_spec("app.transactions.cursor") is not None)
    contracts = import_module("app.transactions.contracts")
    cursor = import_module("app.transactions.cursor")
    access = LedgerAccess(user_id=uuid4(), ledger_id=uuid4(), role="viewer")
    query = contracts.TransactionListQuery()
    key = uuid4()
    token = cursor.encode_cursor(
        access=access, query=query, occurred_on=date(2026, 1, 2), transaction_id=key
    )
    ensure("=" not in token and token.isascii() and len(token) <= 1024)
    decoded = cursor.decode_cursor(token=token, access=access, query=query)
    ensure(
        decoded.occurred_on == date(2026, 1, 2)
        and decoded.id == key
        and str(key) not in repr(decoded)
    )
    ensure(
        cursor.encode_cursor(
            access=access,
            query=contracts.TransactionListQuery(limit=100),
            occurred_on=date(2026, 1, 2),
            transaction_id=key,
        )
        == token
    )
    ensure(
        cursor.decode_cursor(
            token=token,
            access=access,
            query=contracts.TransactionListQuery(status="all", limit=1),
        )
        == decoded
    )
    for other_access, other_query in (
        (LedgerAccess(user_id=access.user_id, ledger_id=uuid4(), role="viewer"), query),
        (access, contracts.TransactionListQuery(direction="inflow")),
        (access, contracts.TransactionListQuery(category_id=uuid4())),
        (access, contracts.TransactionListQuery(payment_method_id=uuid4())),
        (access, contracts.TransactionListQuery(date_from="2026-01-01")),
        (access, contracts.TransactionListQuery(date_to="2026-12-31")),
        (access, contracts.TransactionListQuery(kind="transfer")),
        (access, contracts.TransactionListQuery(status="confirmed")),
    ):
        with pytest.raises(contracts.InvalidTransactionRequest):
            cursor.decode_cursor(token=token, access=other_access, query=other_query)
    data = json.loads(base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)))
    ensure(
        set(data) == {"v", "occurred_on", "id", "scope"} and len(data["scope"]) == 64
    )
    forged = uuid4()
    data["id"] = str(forged)
    forged_token = (
        base64.urlsafe_b64encode(json.dumps(data).encode()).decode().rstrip("=")
    )
    ensure(
        cursor.decode_cursor(token=forged_token, access=access, query=query).id
        == forged
    )
    for raw in (
        "",
        "x" * 1025,
        "a=",
        "é",
        "!",
        base64.urlsafe_b64encode(b"x" * 769).decode().rstrip("="),
        base64.urlsafe_b64encode(b"\xff").decode().rstrip("="),
    ):
        with pytest.raises(contracts.InvalidTransactionRequest):
            cursor.decode_cursor(token=raw, access=access, query=query)
    for changes in (
        {"v": True},
        {"v": 1.0},
        {"v": "1"},
        {"v": 2},
        {"extra": None},
        {"id": "not-uuid"},
        {"occurred_on": "2026-2-1"},
        {"scope": "A" * 64},
    ):
        raw = (
            base64.urlsafe_b64encode(json.dumps({**data, **changes}).encode())
            .decode()
            .rstrip("=")
        )
        with pytest.raises(contracts.InvalidTransactionRequest):
            cursor.decode_cursor(token=raw, access=access, query=query)
    duplicate = ('{"v":1,' + json.dumps(data)[1:]).encode()
    with pytest.raises(contracts.InvalidTransactionRequest):
        cursor.decode_cursor(
            token=base64.urlsafe_b64encode(duplicate).decode().rstrip("="),
            access=access,
            query=query,
        )
