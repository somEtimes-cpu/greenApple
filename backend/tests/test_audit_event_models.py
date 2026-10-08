from collections.abc import Callable
from importlib import import_module
from typing import cast

from sqlalchemy import JSON, DateTime, String, Uuid
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.engine import Dialect

from app.db.base import Base


def test_audit_event_metadata() -> None:
    # SQLAlchemy's dialect constructors are untyped third-party factories.
    pg = cast(Callable[[], Dialect], postgresql.dialect)()
    portable = cast(Callable[[], Dialect], sqlite.dialect)()
    assert "audit_events" in Base.metadata.tables, "Audit model must be registered"
    table = import_module("app.models").AuditEvent.__table__
    assert set(table.c.keys()) == {
        "id",
        "ledger_id",
        "user_id",
        "event_type",
        "resource_type",
        "resource_id",
        "request_id",
        "metadata_json",
        "created_at",
    }
    assert [c.name for c in table.primary_key] == ["id"]
    assert {c.name for c in table.c if not c.nullable} == {
        "id",
        "event_type",
        "created_at",
    }
    assert {c.name for c in table.c if c.server_default is not None} == {"created_at"}
    assert table.c.id.default is not None
    for name in ("id", "ledger_id", "user_id", "resource_id"):
        assert isinstance(table.c[name].type, Uuid)
    for name, length in (
        ("event_type", 128),
        ("resource_type", 64),
        ("request_id", 128),
    ):
        assert (
            isinstance(table.c[name].type, String)
            and table.c[name].type.length == length
        )
    assert (
        isinstance(table.c.created_at.type, DateTime)
        and table.c.created_at.type.timezone
    )
    assert (
        str(table.c.created_at.server_default.arg.compile(dialect=pg))
        == "statement_timestamp()"
    )
    assert (
        str(table.c.created_at.server_default.arg.compile(dialect=portable))
        == "CURRENT_TIMESTAMP"
    )
    assert isinstance(table.c.metadata_json.type, JSON)
    assert table.c.metadata_json.type.none_as_null
    assert isinstance(table.c.metadata_json.type.dialect_impl(pg), postgresql.JSONB)
    assert {fk.name for fk in table.foreign_key_constraints} == {
        "fk_audit_events_ledger",
        "fk_audit_events_user",
    }
    for fk in table.foreign_key_constraints:
        assert fk.ondelete == fk.onupdate == "NO ACTION" and fk.deferrable is False
    assert {i.name for i in table.indexes} == {
        "ix_audit_events_ledger_id",
        "ix_audit_events_user_id",
    }
    assert not any(i.unique for i in table.indexes)
