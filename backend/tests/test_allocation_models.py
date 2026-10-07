from importlib import import_module

from sqlalchemy import DateTime, Numeric

from app.db.base import Base


def test_allocation_metadata() -> None:
    assert "transaction_allocations" in Base.metadata.tables, (
        "Allocation must be registered"
    )
    models = import_module("app.models")
    table = models.TransactionAllocation.__table__
    assert set(table.c.keys()) == {
        "id",
        "ledger_id",
        "transaction_id",
        "category_id",
        "amount",
        "source",
        "confidence",
        "user_confirmed",
        "created_at",
        "updated_at",
    }
    assert [source.value for source in models.AllocationSource] == [
        "user",
        "model",
        "learned_rule",
        "item_rollup",
        "default_unclassified",
    ]
    assert {column.name for column in table.c if column.nullable} == {"confidence"}
    assert {column.name for column in table.c if column.server_default is not None} == {
        "user_confirmed",
        "created_at",
        "updated_at",
    }
    assert table.c.source.type.length == 32 and not table.c.source.type.native_enum
    assert (
        table.c.amount.type.impl.precision == 19 and table.c.amount.type.impl.scale == 4
    )
    assert isinstance(table.c.confidence.type, Numeric)
    assert (table.c.confidence.type.precision, table.c.confidence.type.scale) == (5, 4)
    for name in ("created_at", "updated_at"):
        assert isinstance(table.c[name].type, DateTime) and table.c[name].type.timezone
    assert {fk.name for fk in table.foreign_key_constraints} == {
        "fk_transaction_allocations_ledger",
        "fk_transaction_allocations_ledger_transaction",
        "fk_transaction_allocations_ledger_category",
    }
    for fk in table.foreign_key_constraints:
        assert fk.ondelete == fk.onupdate == "NO ACTION" and fk.deferrable is False
    assert {index.name for index in table.indexes} == {
        "ux_transaction_allocations_ledger_transaction_category",
        "ix_transaction_allocations_ledger_category",
    }
    assert "ux_transactions_ledger_id_id" in {
        i.name for i in models.Transaction.__table__.indexes
    }
    assert "ux_categories_ledger_id_id" in {
        i.name for i in models.Category.__table__.indexes
    }
