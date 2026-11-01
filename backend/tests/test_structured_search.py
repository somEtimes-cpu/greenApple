"""Search trust boundaries and cursor compatibility without database IO."""

import base64
import hashlib
import json
from datetime import date
from decimal import Decimal
from typing import Any, get_args
from uuid import uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy.dialects.postgresql.psycopg import PGDialect_psycopg

from app.auth.ledger import LedgerAccess
from app.reimbursements.contracts import GroupStatus
from app.transactions.contracts import InvalidTransactionRequest, TransactionListQuery
from app.transactions.cursor import decode_cursor, encode_cursor
from app.transactions.search import history_statement


@pytest.mark.parametrize(
    "values",
    [
        {"merchant_q": ""},
        {"merchant_q": "a" * 256},
        {"merchant_q": "a\x00"},
        {"merchant_id": tuple(uuid4() for _ in range(21))},
        {"category_id": ()},
        {"payment_method_id": "' OR 1=1 --"},
        {"has_evidence": "true"},
        {"refund_linked": 1},
        {"reimbursement": "status:unknown"},
        {"reimbursement": "group:' OR 1=1"},
        {"amount_min": "-1"},
        {"amount_max": "1e2"},
        {"amount_min": "NaN"},
        {"amount_max": 1.2},
        {"amount_max": "1000000000000000"},
        {"amount_min": "0.00001"},
        {"amount_min": "0.1001", "amount_max": "0.1"},
    ],
)
def test_search_rejects_invalid_values(values: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        TransactionListQuery.model_validate(values)


def test_group_statuses_and_decimal_boundaries() -> None:
    for status in get_args(GroupStatus):
        assert TransactionListQuery(reimbursement=f"status:{status}").reimbursement
    query = TransactionListQuery(amount_min="0", amount_max="999999999999999.9999")
    assert query.amount_min == "0.0000"
    assert query.amount_max == "999999999999999.9999"


def test_search_sql_binds_untrusted_inputs_and_scopes_children() -> None:
    attack = "商店%_' OR 1=1; -- /"
    ledger = uuid4()
    query = TransactionListQuery(
        merchant_q=attack,
        amount_min="0.1001",
        category_id=uuid4(),
        has_evidence=True,
        reimbursement="status:open",
        refund_linked=True,
    )
    compiled = history_statement(ledger_id=ledger, query=query).compile(
        dialect=PGDialect_psycopg()  # type: ignore[no-untyped-call]
    )
    sql = str(compiled)
    assert attack not in sql and "0.1001" not in sql
    assert "商店/%/_' OR 1=1; -- //" in compiled.params.values()
    assert Decimal("0.1001") in compiled.params.values()
    for table in (
        "transactions",
        "transaction_allocations",
        "transaction_evidence",
        "reimbursement_expenses",
        "reimbursement_payments",
        "reimbursement_groups",
        "transaction_relations",
        "transactions_1",
        "transactions_2",
    ):
        assert f"{table}.ledger_id = %(" in sql
    assert "EXISTS" in sql and "ESCAPE '/'" in sql


def test_cursor_keeps_legacy_scope_and_canonicalizes_filter_sets() -> None:
    access = LedgerAccess(ledger_id=uuid4(), user_id=uuid4(), role="owner")
    category = uuid4()
    query = TransactionListQuery(category_id=category)
    token = encode_cursor(
        access=access, query=query, occurred_on=date(2026, 1, 2), transaction_id=uuid4()
    )
    body = json.loads(base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)))
    legacy = {
        "ledger_id": str(access.ledger_id),
        "date_from": None,
        "date_to": None,
        "direction": None,
        "kind": None,
        "status": "all",
        "category_id": str(category),
        "payment_method_id": None,
    }
    assert (
        body["scope"]
        == hashlib.sha256(
            json.dumps(legacy, separators=(",", ":"), ensure_ascii=True).encode("ascii")
        ).hexdigest()
    )
    ids = (uuid4(), uuid4())
    a = TransactionListQuery(merchant_id=ids, amount_min="0.1")
    token = encode_cursor(
        access=access, query=a, occurred_on=date(2026, 1, 2), transaction_id=uuid4()
    )
    b = TransactionListQuery(merchant_id=(*reversed(ids), ids[0]), amount_min="0.1000")
    assert decode_cursor(access=access, query=b, token=token)
    changes: list[dict[str, Any]] = [
        {"merchant_id": uuid4()},
        {"merchant_q": "x"},
        {"category_id": uuid4()},
        {"payment_method_id": uuid4()},
        {"amount_min": "0.1001"},
        {"amount_max": "2"},
        {"has_evidence": False},
        {"refund_linked": False},
        {"reimbursement": "none"},
    ]
    for change in changes:
        changed = TransactionListQuery.model_validate({**a.model_dump(), **change})
        with pytest.raises(InvalidTransactionRequest):
            decode_cursor(access=access, query=changed, token=token)
