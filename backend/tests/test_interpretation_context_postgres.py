"""Synthetic PostgreSQL authorization, minimization and bounded retrieval proof."""

import traceback
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
import test_category_service_postgres as category_tests
from pydantic import ValidationError
from sqlalchemy import Connection, delete, event, insert, literal, update
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session
from tenant_support import Tenant, TenantPair, TenantScenario

from app.auth.ledger import LedgerAccess, LedgerNotFound
from app.interpretation_context_service import (
    InterpretationContextUnavailable,
    build_interpretation_context,
)
from app.models import (
    AllocationSource,
    Category,
    Ledger,
    LedgerMembership,
    PaymentMethod,
    Transaction,
    TransactionAllocation,
    TransactionDirection,
    TransactionKind,
    TransactionStatus,
    User,
)
from app.semantic_contracts import InterpretationContext, MerchantHistoryEntry

NOW = datetime(2026, 10, 19, 2, tzinfo=UTC)
Setup = tuple[TenantScenario, TenantPair, Callable[..., LedgerAccess]]
service_setup = category_tests.service_setup


@dataclass
class ContextSetup:
    scenario: TenantScenario
    pair: TenantPair
    resolve: Callable[..., LedgerAccess]
    categories: dict[UUID, list[UUID]]
    methods: dict[UUID, UUID]

    def build(
        self, actor: Tenant, hint: str | None = "Acme", **kwargs: Any
    ) -> InterpretationContext:
        access = self.resolve(actor.subject, actor.ledger_id)
        with Session(self.scenario.engine) as session:
            return build_interpretation_context(
                session,
                access=access,
                now=kwargs.pop("now", NOW),
                merchant_hint=hint,
                **kwargs,
            )

    def transaction(self, actor: Tenant, **changes: Any) -> UUID:
        key: UUID = changes.pop("id", uuid4())
        categories = changes.pop("categories", self.categories[actor.ledger_id])
        with self.scenario.engine.begin() as connection:
            connection.execute(
                insert(Transaction).values(
                    id=key,
                    ledger_id=actor.ledger_id,
                    created_by_user_id=actor.user_id,
                    **{
                        "direction": TransactionDirection.OUTFLOW,
                        "transaction_kind": TransactionKind.PURCHASE,
                        "amount": Decimal("12.3400"),
                        "currency": "USD",
                        "occurred_on": date(2026, 10, 18),
                        "created_at": NOW,
                        "merchant_display_name": "Acme",
                        "source_name": "private source",
                        "notes": "private notes",
                        "payment_method_id": self.methods[actor.ledger_id],
                        **changes,
                    },
                )
            )
            for category in categories:
                connection.execute(
                    insert(TransactionAllocation).values(
                        id=uuid4(),
                        ledger_id=actor.ledger_id,
                        transaction_id=key,
                        category_id=category,
                        amount=Decimal("6.1700"),
                        source=AllocationSource.USER,
                    )
                )
        return key


@pytest.fixture
def setup(service_setup: Setup) -> Iterator[ContextSetup]:
    scenario, pair, resolve = service_setup
    categories: dict[UUID, list[UUID]] = {}
    methods: dict[UUID, UUID] = {}
    try:
        with scenario.engine.begin() as connection:
            for actor in (pair.a, pair.b):
                connection.execute(
                    update(Ledger)
                    .where(Ledger.id == actor.ledger_id)
                    .values(timezone="America/Chicago")
                )
                categories[actor.ledger_id] = [
                    scenario.insert_category(
                        connection,
                        ledger_id=actor.ledger_id,
                        name=name,
                        direction_scope="both",
                        is_system=system,
                    )
                    for name, system in (("Food", False), ("Unclassified", True))
                ]
                methods[actor.ledger_id] = uuid4()
                connection.execute(
                    insert(PaymentMethod).values(
                        id=methods[actor.ledger_id],
                        ledger_id=actor.ledger_id,
                        type="card",
                        last_four="1234",
                        nickname="Everyday",
                        institution="private institution",
                    )
                )
        yield ContextSetup(scenario, pair, resolve, categories, methods)
    finally:
        with scenario.engine.begin() as connection:
            for model in (TransactionAllocation, Transaction, PaymentMethod):
                connection.execute(
                    delete(model).where(
                        model.ledger_id.in_([pair.a.ledger_id, pair.b.ledger_id])
                    )
                )


def test_member_context_is_isolated_in_both_directions_and_minimal(
    setup: ContextSetup,
) -> None:
    for actor in (setup.pair.a, setup.pair.b):
        setup.transaction(actor)
    for actor, other in ((setup.pair.a, setup.pair.b), (setup.pair.b, setup.pair.a)):
        actual = setup.build(actor)
        assert {row.id for row in actual.categories} == set(
            setup.categories[actor.ledger_id]
        )
        assert [row.id for row in actual.payment_methods] == [
            setup.methods[actor.ledger_id]
        ]
        assert actual.payment_methods[0].model_dump() == {
            "id": setup.methods[actor.ledger_id],
            "label": "Everyday",
        }
        expected_ids = [
            None if key == setup.categories[actor.ledger_id][1] else key
            for key in sorted(setup.categories[actor.ledger_id])
        ]
        assert [row.model_dump() for row in actual.merchant_history] == [
            {
                "occurred_on": date(2026, 10, 18),
                "direction": "outflow",
                "transaction_kind": "purchase",
                "payment_method_id": setup.methods[actor.ledger_id],
                "allocation_category_ids": expected_ids,
            }
        ]
        encoded = actual.model_dump_json()
        for private in (
            "12.3400",
            "private",
            "Acme",
            str(other.user_id),
            str(other.ledger_id),
        ):
            assert private not in encoded
        assert actual.today == date(2026, 10, 18)
        assert actual.ledger_timezone == "America/Chicago"
        assert actual.ledger_default_currency == "USD"
        assert not actual.categories_truncated and not actual.payment_methods_truncated
        assert (
            InterpretationContext.model_validate(actual.model_dump(), strict=True)
            == actual
        )
        assert InterpretationContext.model_validate_json(encoded, strict=True) == actual
        assert setup.build(actor).model_dump() == actual.model_dump()


def test_nonmember_and_revoked_membership_raise_not_found(setup: ContextSetup) -> None:
    a, b = setup.pair.a, setup.pair.b
    with pytest.raises(LedgerNotFound):
        setup.resolve(a.subject, b.ledger_id)
    forged = LedgerAccess(user_id=a.user_id, ledger_id=b.ledger_id, role="owner")
    with Session(setup.scenario.engine) as session, pytest.raises(LedgerNotFound):
        build_interpretation_context(
            session, access=forged, now=NOW, merchant_hint="Acme"
        )
    access = setup.resolve(a.subject, a.ledger_id)
    with setup.scenario.engine.begin() as connection:
        connection.execute(
            delete(LedgerMembership).where(
                LedgerMembership.ledger_id == a.ledger_id,
                LedgerMembership.user_id == a.user_id,
            )
        )
    with Session(setup.scenario.engine) as session, pytest.raises(LedgerNotFound):
        build_interpretation_context(
            session, access=access, now=NOW, merchant_hint=None
        )


@pytest.mark.parametrize("role", ["owner", "editor", "viewer"])
def test_all_members_can_read(setup: ContextSetup, role: str) -> None:
    a = setup.pair.a
    with setup.scenario.engine.begin() as connection:
        connection.execute(
            update(LedgerMembership)
            .where(
                LedgerMembership.ledger_id == a.ledger_id,
            )
            .values(role=role)
        )
    assert setup.build(a).categories


def test_active_only_lower_order_and_truncation(setup: ContextSetup) -> None:
    a = setup.pair.a
    with setup.scenario.engine.begin() as connection:
        for index, name in enumerate(
            ["Zulu", "alpha"] + [f"item {i:03}" for i in range(500)]
        ):
            setup.scenario.insert_category(
                connection, ledger_id=a.ledger_id, name=name, direction_scope="both"
            )
            connection.execute(
                insert(PaymentMethod).values(
                    id=UUID(int=index + 1),
                    ledger_id=a.ledger_id,
                    type="card",
                    last_four="1234",
                    nickname=name,
                )
            )
        connection.execute(
            insert(PaymentMethod).values(
                id=UUID(int=0),
                ledger_id=a.ledger_id,
                type="card",
                last_four="1234",
                nickname="ALPHA",
            )
        )
        inactive = setup.scenario.insert_category(
            connection,
            ledger_id=a.ledger_id,
            name="aaa archived",
            direction_scope="both",
            is_active=False,
        )
        connection.execute(
            insert(PaymentMethod).values(
                id=uuid4(),
                ledger_id=a.ledger_id,
                type="card",
                last_four="1234",
                nickname="aaa archived",
                active=False,
            )
        )
        all_categories = list(
            connection.execute(
                Category.__table__.select().where(
                    Category.ledger_id == a.ledger_id,
                    Category.is_active,
                )
            ).mappings()
        )
        all_methods = list(
            connection.execute(
                PaymentMethod.__table__.select().where(
                    PaymentMethod.ledger_id == a.ledger_id,
                    PaymentMethod.active,
                )
            ).mappings()
        )
    actual = setup.build(a)
    assert actual.categories_truncated and actual.payment_methods_truncated
    assert [r.id for r in actual.categories] == [
        r["id"]
        for r in sorted(all_categories, key=lambda r: (r["name"].lower(), r["id"]))[
            :500
        ]
    ]
    assert [r.id for r in actual.payment_methods] == [
        r["id"]
        for r in sorted(all_methods, key=lambda r: (r["nickname"].lower(), r["id"]))[
            :100
        ]
    ]
    assert inactive not in {r.id for r in actual.categories}


@pytest.mark.parametrize(
    "stored,hint,matches",
    [
        ("  ACME\t Shop\n", "acme shop", 1),
        ("ＡＣＭＥ\u3000Ｓｈｏｐ", " Acme  Shop ", 1),
        ("Straße", "STRASSE", 0),
        ("ΟΣ", "ος", 0),
        ("ﬃ Shop", "FFI SHOP", 1),
        ("Acme\rShop", "Acme Shop", 1),
        ("CAFÉ ΣΑΣ", "café σασ", 1),
        ("a" * 255, "A" * 255, 1),
        ("Acme ' % _ \\ Shop", "acme ' % _ \\ shop", 1),
    ],
)
def test_exact_normalization_excludes_near_misses(
    setup: ContextSetup, stored: str, hint: str, matches: int
) -> None:
    a = setup.pair.a
    setup.transaction(a, merchant_display_name=stored)
    for near in ("Acme Other", "Acme Shop Annex", "Acmé Shop", "private merchant"):
        setup.transaction(a, merchant_display_name=near)
    setup.transaction(a, merchant_display_name=None)
    actual = setup.build(a, hint)
    assert len(actual.merchant_history) == matches


def test_history_limit_status_and_full_order(setup: ContextSetup) -> None:
    a = setup.pair.a
    records: list[tuple[date, datetime, UUID, UUID]] = []
    for index in reversed(range(15)):
        occurred = date(2026, 10, 10 + index // 6)
        created = NOW + timedelta(seconds=index // 3)
        with setup.scenario.engine.begin() as connection:
            category = setup.scenario.insert_category(
                connection,
                ledger_id=a.ledger_id,
                name=f"history {index}",
                direction_scope="both",
            )
        key = setup.transaction(
            a,
            id=UUID(int=index + 1),
            occurred_on=occurred,
            created_at=created,
            categories=[category],
        )
        records.append((occurred, created, key, category))
    setup.transaction(
        a, status=TransactionStatus.VOIDED, occurred_on=date(2026, 12, 31)
    )
    expected = sorted(
        records, key=lambda r: (-r[0].toordinal(), -r[1].timestamp(), r[2])
    )[:10]
    actual = setup.build(a).merchant_history
    assert [(r.occurred_on, r.allocation_category_ids) for r in actual] == [
        (r[0], [r[3]]) for r in expected
    ]
    assert set(TransactionStatus) == {
        TransactionStatus.CONFIRMED,
        TransactionStatus.VOIDED,
    }
    with pytest.raises(IntegrityError):
        setup.transaction(a, status=literal("draft"))


@pytest.mark.parametrize(
    "hint,selects",
    [(None, 3), ("", 3), (" \t", 3), ("x" * 256, 3), ("Acme", 4), ("absent", 4)],
)
def test_fixed_query_count_and_no_history_query_without_hint(
    setup: ContextSetup,
    hint: str | None,
    selects: int,
    caplog: pytest.LogCaptureFixture,
) -> None:
    a = setup.pair.a
    for _ in range(12):
        setup.transaction(a)
    access = setup.resolve(a.subject, a.ledger_id)
    statements: list[str] = []

    def count(
        connection: Connection,
        cursor: object,
        statement: str,
        parameters: object,
        context: object,
        executemany: bool,
    ) -> None:
        statements.append(statement)

    event.listen(setup.scenario.engine, "before_cursor_execute", count)
    try:
        with Session(setup.scenario.engine) as session:
            actual = build_interpretation_context(
                session, access=access, now=NOW, merchant_hint=hint
            )
    finally:
        event.remove(setup.scenario.engine, "before_cursor_execute", count)
    assert len(statements) == selects + 4
    assert statements[:4] == [
        "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY",
        "SET LOCAL TIME ZONE 'UTC'",
        "SET LOCAL lock_timeout = '5s'",
        "SET LOCAL statement_timeout = '10s'",
    ]
    assert sum(statement.startswith("SELECT") for statement in statements) == selects
    assert sum("FROM transactions" in statement for statement in statements) == (
        selects == 4
    )
    if selects == 3 or hint == "absent":
        assert actual.merchant_history == []
    assert "Acme" not in caplog.text


@pytest.mark.parametrize(
    "now", [NOW.replace(tzinfo=None), NOW.astimezone(timezone(timedelta(hours=1)))]
)
def test_reject_non_utc_instants(setup: ContextSetup, now: datetime) -> None:
    with pytest.raises(ValueError, match="aware UTC"):
        setup.build(setup.pair.a, now=now)


def test_label_fallbacks_and_ledger_defaults(setup: ContextSetup) -> None:
    a = setup.pair.a
    with setup.scenario.engine.begin() as connection:
        connection.execute(
            update(Ledger)
            .where(Ledger.id == a.ledger_id)
            .values(timezone="Asia/Tokyo", base_currency="JPY")
        )
        connection.execute(
            update(PaymentMethod)
            .where(PaymentMethod.ledger_id == a.ledger_id)
            .values(nickname=None, network="Network")
        )
        connection.execute(
            insert(PaymentMethod).values(id=uuid4(), ledger_id=a.ledger_id, type="cash")
        )
    actual = setup.build(a)
    assert actual.today == NOW.date() and actual.ledger_default_currency == "JPY"
    assert [r.label for r in actual.payment_methods] == ["cash", "Network"]


def test_legacy_allocations_fail_closed_and_empty_set_is_preserved(
    setup: ContextSetup,
) -> None:
    a = setup.pair.a
    setup.transaction(a, categories=[], payment_method_id=None)
    assert setup.build(a).merchant_history[0].allocation_category_ids == []
    assert setup.build(a).merchant_history[0].payment_method_id is None
    with setup.scenario.engine.begin() as connection:
        categories = [
            setup.scenario.insert_category(
                connection,
                ledger_id=a.ledger_id,
                name=f"extra {i}",
                direction_scope="both",
            )
            for i in range(101)
        ]
    setup.transaction(a, categories=categories)
    with pytest.raises(ValidationError):
        setup.build(a)


def test_context_extensions_are_strict_and_bounded(setup: ContextSetup) -> None:
    setup.transaction(setup.pair.a)
    payload = setup.build(setup.pair.a).model_dump()
    for changes in (
        {"merchant_history": payload["merchant_history"] * 11},
        {"categories_truncated": 1},
        {"payment_methods_truncated": "false"},
    ):
        with pytest.raises(ValidationError):
            InterpretationContext.model_validate({**payload, **changes}, strict=True)
    entry = payload["merchant_history"][0]
    for changes in (
        {"amount": "1.00"},
        {"allocation_category_ids": [None] * 101},
        {"direction": "sideways"},
        {"occurred_on": "2026-10-18"},
        {"payment_method_id": 1},
    ):
        with pytest.raises(ValidationError):
            MerchantHistoryEntry.model_validate({**entry, **changes}, strict=True)


def test_pending_session_work_is_untouched(setup: ContextSetup) -> None:
    access = setup.resolve(setup.pair.a.subject, setup.pair.a.ledger_id)
    with Session(setup.scenario.engine) as session:
        pending = User(auth_subject="pending synthetic")
        session.add(pending)
        with pytest.raises(ValueError, match="inactive, clean"):
            build_interpretation_context(
                session, access=access, now=NOW, merchant_hint=None
            )
        assert pending in session.new


def test_autocommit_is_rejected(setup: ContextSetup) -> None:
    access = setup.resolve(setup.pair.a.subject, setup.pair.a.ledger_id)
    engine = setup.scenario.engine.execution_options(isolation_level="AUTOCOMMIT")
    with (
        Session(engine) as session,
        pytest.raises(ValueError, match="database transaction"),
    ):
        build_interpretation_context(
            session, access=access, now=NOW, merchant_hint=None
        )


def test_database_failure_does_not_expose_hint(
    setup: ContextSetup,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    access = setup.resolve(setup.pair.a.subject, setup.pair.a.ledger_id)
    hint = "synthetic private merchant hint"
    execute = Connection.execute

    def fail(connection: Connection, statement: Any, *args: Any, **kwargs: Any) -> Any:
        if "FROM transactions" in str(statement):
            raise DBAPIError("private SQL", {"hint": hint}, RuntimeError(hint))
        return execute(connection, statement, *args, **kwargs)

    with monkeypatch.context() as patch, Session(setup.scenario.engine) as session:
        patch.setattr(Connection, "execute", fail)
        with pytest.raises(InterpretationContextUnavailable) as error:
            build_interpretation_context(
                session, access=access, now=NOW, merchant_hint=hint
            )
        assert not session.in_transaction()
    assert hint not in "".join(traceback.format_exception(error.value))
    assert hint not in caplog.text
