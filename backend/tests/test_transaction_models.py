from datetime import date
from decimal import Decimal
from importlib import import_module
from uuid import uuid4

import pytest
from sqlalchemy import CHAR, Date, DateTime, Enum, create_engine, event, insert
from sqlalchemy.exc import IntegrityError
from transaction_support import private_transaction_failures

from app.db.base import Base
from app.main import create_app


def test_exact_metadata_and_route_inventory() -> None:
    assert "transactions" in Base.metadata.tables, "Transaction must be registered"
    models = import_module("app.models")
    table = models.Transaction.__table__
    assert set(table.c.keys()) == {
        "id",
        "ledger_id",
        "direction",
        "transaction_kind",
        "amount",
        "currency",
        "occurred_on",
        "occurred_at",
        "merchant_display_name",
        "merchant_id",
        "source_name",
        "payment_method_id",
        "notes",
        "created_from_proposal_id",
        "status",
        "created_by_user_id",
        "created_at",
        "updated_at",
    }
    assert [v.value for v in models.TransactionDirection] == ["inflow", "outflow"]
    assert [v.value for v in models.TransactionKind] == [
        "purchase",
        "income",
        "refund",
        "reimbursement",
        "transfer",
        "adjustment",
    ]
    assert [v.value for v in models.TransactionStatus] == ["confirmed", "voided"]
    for name, length in (("direction", 16), ("transaction_kind", 24), ("status", 16)):
        enum = table.c[name].type
        assert isinstance(enum, Enum)
        assert not enum.native_enum and enum.validate_strings and enum.create_constraint
        assert enum.length == length
        assert all(value == value.lower() for value in enum.enums)
    assert isinstance(table.c.currency.type, CHAR) and table.c.currency.type.length == 3
    assert isinstance(table.c.occurred_on.type, Date)
    for name in ("occurred_at", "created_at", "updated_at"):
        assert isinstance(table.c[name].type, DateTime) and table.c[name].type.timezone
    optional = {
        "created_by_user_id",
        "occurred_at",
        "merchant_display_name",
        "merchant_id",
        "source_name",
        "notes",
        "created_from_proposal_id",
        "payment_method_id",
    }
    assert {c.name for c in table.c if c.nullable} == optional
    assert {c.name for c in table.c if c.server_default is not None} == {
        "status",
        "created_at",
        "updated_at",
    }
    assert str(table.c.status.server_default.arg) == "'confirmed'"
    assert (
        table.c.amount.type.impl.precision == 19 and table.c.amount.type.impl.scale == 4
    )
    assert {i.name for i in table.indexes} == {
        "ix_transactions_ledger_occurred_on_id",
        "ix_transactions_ledger_payment_method",
        "ix_transactions_ledger_merchant",
        "ux_transactions_ledger_id_id",
        "uq_transactions_created_from_proposal",
    }
    assert set(Base.metadata.tables) == {
        "deletion_tombstones",
        "evidence_deletions",
        "users",
        "ledgers",
        "ledger_memberships",
        "categories",
        "payment_methods",
        "transactions",
        "transaction_allocations",
        "audit_events",
        "monthly_targets",
        "evidence_bundles",
        "evidence_files",
        "document_extractions",
        "transaction_proposals",
        "transaction_evidence",
        "decision_shadow_results",
        "correction_events",
        "merchants",
        "merchant_item_mappings",
        "user_category_preferences",
        "transaction_items",
        "transaction_item_sources",
        "transaction_relations",
        "reimbursement_groups",
        "reimbursement_expenses",
        "reimbursement_payments",
        "suggestion_dismissals",
    }
    paths = create_app().openapi()["paths"]
    assert {path: set(methods) for path, methods in paths.items()} == {
        "/api/v1/ledgers/{ledger_id}/merchant-item-mappings": {"get"},
        "/api/v1/ledgers/{ledger_id}/merchant-item-mappings/{mapping_id}": {"delete"},
        "/api/v1/ledgers/{ledger_id}/merchants": {"get"},
        "/api/v1/ledgers/{ledger_id}/merchants/{merchant_id}/category-profile": {"get"},
        "/health/live": {"get"},
        "/healthz": {"get"},
        "/api/v1/me": {"get", "delete"},
        "/api/v1/me/mfa": {"post"},
        "/api/v1/ledgers/{ledger_id}": {"delete"},
        "/api/v1/ledgers/{ledger_id}/members/{user_id}": {"delete"},
        "/api/v1/ledgers/{ledger_id}/category-preferences": {"get", "post"},
        "/api/v1/ledgers/{ledger_id}/category-preferences/{preference_id}": {
            "patch",
            "delete",
        },
        "/api/v1/ledgers/{ledger_id}/categories": {"get", "post"},
        "/api/v1/ledgers/{ledger_id}/categories/{category_id}": {"patch", "delete"},
        "/api/v1/ledgers/{ledger_id}/payment-methods": {"get", "post"},
        "/api/v1/ledgers/{ledger_id}/payment-methods/{payment_method_id}": {
            "patch",
            "delete",
        },
        "/api/v1/ledgers/{ledger_id}/reimbursements": {"get", "post"},
        "/api/v1/ledgers/{ledger_id}/reimbursements/{group_id}": {
            "get",
            "patch",
            "delete",
        },
        "/api/v1/ledgers/{ledger_id}/reimbursements/{group_id}/status": {"post"},
        (
            "/api/v1/ledgers/{ledger_id}/reimbursements/"
            "{group_id}/expenses/{transaction_id}"
        ): {
            "put",
            "delete",
        },
        (
            "/api/v1/ledgers/{ledger_id}/reimbursements/"
            "{group_id}/payments/{transaction_id}"
        ): {
            "put",
            "delete",
        },
        "/api/v1/ledgers/{ledger_id}/transactions": {"get", "post"},
        "/api/v1/ledgers/{ledger_id}/transactions/{transaction_id}": {"get", "patch"},
        "/api/v1/ledgers/{ledger_id}/transactions/{transaction_id}/void": {"post"},
        "/api/v1/ledgers/{ledger_id}/transactions/{transaction_id}/items/{item_id}": {
            "patch",
            "delete",
        },
        "/api/v1/ledgers/{ledger_id}/transactions/{transaction_id}/relations": {
            "get",
            "post",
        },
        "/api/v1/ledgers/{ledger_id}/transactions/{transaction_id}/suggestions": {
            "get"
        },
        (
            "/api/v1/ledgers/{ledger_id}/transactions/"
            "{transaction_id}/suggestions/dismiss"
        ): {"post"},
        (
            "/api/v1/ledgers/{ledger_id}/transactions/"
            "{transaction_id}/relations/{relation_id}"
        ): {"delete"},
        "/api/v1/ledgers/{ledger_id}/transactions/{transaction_id}/evidence": {"get"},
        (
            "/api/v1/ledgers/{ledger_id}/transactions/"
            "{transaction_id}/evidence/{bundle_id}"
        ): {
            "put",
            "delete",
        },
        "/api/v1/ledgers/{ledger_id}/proposals": {"post"},
        "/api/v1/ledgers/{ledger_id}/proposals/{proposal_id}": {"get"},
        "/api/v1/ledgers/{ledger_id}/proposals/{proposal_id}/accept": {"post"},
        "/api/v1/ledgers/{ledger_id}/proposals/{proposal_id}/reject": {"post"},
        "/api/v1/ledgers/{ledger_id}/reports/monthly": {"get"},
        "/api/v1/ledgers/{ledger_id}/reports/cash-flow": {"get"},
        "/api/v1/ledgers/{ledger_id}/reports/glance": {"get"},
        "/api/v1/ledgers/{ledger_id}/reports/personal-spending": {"get"},
        "/api/v1/ledgers/{ledger_id}/reports/merchants": {"get"},
        "/api/v1/ledgers/{ledger_id}/monthly-targets": {"get", "post"},
        "/api/v1/ledgers/{ledger_id}/monthly-targets/{target_id}": {"patch", "delete"},
        "/api/v1/ledgers/{ledger_id}/evidence/review-count": {"get"},
        "/api/v1/ledgers/{ledger_id}/evidence/bundles/counts": {"get"},
        "/api/v1/ledgers/{ledger_id}/exports/transactions": {"get"},
        "/api/v1/ledgers/{ledger_id}/evidence/bundles": {"get", "post"},
        "/api/v1/ledgers/{ledger_id}/evidence/bundles/{bundle_id}": {"get", "delete"},
        "/api/v1/ledgers/{ledger_id}/evidence/bundles/{bundle_id}/items": {"get"},
        "/api/v1/ledgers/{ledger_id}/evidence/bundles/{bundle_id}/order": {"put"},
        "/api/v1/ledgers/{ledger_id}/evidence/bundles/{bundle_id}/process": {"post"},
        "/api/v1/ledgers/{ledger_id}/evidence/files/{file_id}/download": {"get"},
    }


@private_transaction_failures
def test_sqlite_foreign_key_and_timezone_metadata_smoke() -> None:
    assert "transactions" in Base.metadata.tables, "Transaction must be registered"
    models = import_module("app.models")
    engine = create_engine("sqlite:///:memory:")

    @event.listens_for(engine, "connect")
    def foreign_keys(dbapi_connection: object, record: object) -> None:
        dbapi_connection.execute("PRAGMA foreign_keys=ON")  # type: ignore[attr-defined]

    try:
        Base.metadata.create_all(engine)
        with engine.begin() as connection, pytest.raises(IntegrityError):
            connection.execute(
                insert(models.Transaction).values(
                    ledger_id=uuid4(),
                    created_by_user_id=uuid4(),
                    direction="outflow",
                    transaction_kind="purchase",
                    amount=Decimal("0"),
                    currency="USD",
                    occurred_on=date(2026, 1, 1),
                )
            )
    finally:
        engine.dispose()
