from sqlalchemy import DateTime, create_engine

from app.db.base import Base


def test_registered_payment_metadata_is_portable() -> None:
    assert "payment_methods" in Base.metadata.tables, "Payment model must be registered"
    table = Base.metadata.tables["payment_methods"]
    assert set(table.c.keys()) == {
        "id",
        "ledger_id",
        "type",
        "network",
        "nickname",
        "last_four",
        "institution",
        "active",
        "created_at",
        "updated_at",
    }
    for name in ("created_at", "updated_at"):
        column_type = table.c[name].type
        assert isinstance(column_type, DateTime) and column_type.timezone
    engine = create_engine("sqlite:///:memory:")
    try:
        Base.metadata.create_all(engine)
    finally:
        engine.dispose()
