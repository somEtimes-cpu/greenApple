"""Explicit privacy deletion with real JWT/SQL boundaries and synthetic data only."""

import asyncio
import json
from collections.abc import Callable, Iterator, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import date, datetime, tzinfo
from decimal import Decimal
from hashlib import sha256
from typing import Any, Self, cast
from uuid import UUID, uuid4

import httpx
import pytest
from conftest import SigningKey, migration_config
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import (
    Connection,
    Engine,
    Table,
    delete,
    event,
    insert,
    inspect,
    select,
    update,
)
from sqlalchemy.orm import Session
from test_categories_postgres import owner

from alembic import command
from app.auth.settings import AuthSettings
from app.db.base import Base
from app.models import (
    AuditEvent,
    Category,
    CorrectionEvent,
    DecisionShadowResult,
    DeletionTombstone,
    DocumentExtractionRecord,
    EvidenceBundle,
    EvidenceDeletion,
    EvidenceFile,
    Ledger,
    LedgerMembership,
    Merchant,
    MerchantItemMapping,
    MonthlyTarget,
    PaymentMethod,
    ReimbursementExpense,
    ReimbursementGroup,
    ReimbursementPayment,
    SuggestionDismissal,
    Transaction,
    TransactionAllocation,
    TransactionEvidence,
    TransactionItem,
    TransactionItemSource,
    TransactionProposal,
    TransactionRelation,
    User,
    UserCategoryPreference,
)
from app.storage import EvidenceStorageUnavailable
from app.storage.memory import MemoryEvidenceStorage


def ledger_tables() -> list[Table]:
    return [
        table
        for table in Base.metadata.sorted_tables
        if "ledger_id" in table.c and table.name != "evidence_deletions"
    ]


def subject_digest(issuer: str, user: UUID) -> str:
    return sha256(
        json.dumps([issuer, str(user)], separators=(",", ":")).encode()
    ).hexdigest()


def ledger_rows(engine: Engine, ledger_id: UUID) -> dict[str, list[dict[str, Any]]]:
    # Only columns that exist now, so a downgraded schema compares too.
    inspector = inspect(engine)
    with engine.connect() as connection:
        rows = {
            table.name: [
                dict(row)
                for row in connection.execute(
                    select(
                        *(
                            column
                            for column in table.c
                            if column.name
                            in {c["name"] for c in inspector.get_columns(table.name)}
                        )
                    )
                    .where(table.c.ledger_id == ledger_id)
                    .order_by(*table.primary_key)
                ).mappings()
            ]
            for table in ledger_tables()
        }
        rows["transaction_item_sources"] = [
            dict(row)
            for row in connection.execute(
                select(TransactionItemSource)
                .where(
                    TransactionItemSource.transaction_item_id.in_(
                        select(TransactionItem.id).where(
                            TransactionItem.ledger_id == ledger_id
                        )
                    )
                )
                .order_by(TransactionItemSource.id)
            ).mappings()
        ]
        rows["ledgers"] = [
            dict(row)
            for row in connection.execute(
                select(Ledger).where(Ledger.id == ledger_id)
            ).mappings()
        ]
        return rows


def seed_aggregate(connection: Connection, ledger: UUID, user: UUID) -> set[str]:
    def add(model_class: type[Base], **values: Any) -> UUID:
        key = uuid4()
        connection.execute(
            insert(model_class).values(id=key, ledger_id=ledger, **values)
        )
        return key

    category = add(Category, name="Unclassified", direction_scope="both")
    payment = add(PaymentMethod, type="cash")
    merchant = add(Merchant, canonical_name="Synthetic shop", normalized_name="shop")
    bundle = add(EvidenceBundle, created_by_user_id=user, source_type="receipt_photo")
    file = uuid4()
    keys = {
        variant: f"ledgers/{ledger}/evidence/{bundle}/{variant}/{file}"
        for variant in ("original", "archival", "processing", "thumb")
    }
    connection.execute(
        insert(EvidenceFile).values(
            id=file,
            ledger_id=ledger,
            evidence_bundle_id=bundle,
            file_order=0,
            media_type="image/png",
            sha256=sha256(b"synthetic evidence").hexdigest(),
            byte_size_original=18,
            original_storage_key=keys["original"],
            archival_storage_key=keys["archival"],
            processing_storage_key=keys["processing"],
            thumbnail_storage_key=keys["thumb"],
        )
    )
    extraction = add(
        DocumentExtractionRecord,
        evidence_bundle_id=bundle,
        processing_run_id=uuid4(),
        provider="synthetic",
        model_name="synthetic",
        extraction_version="v1",
        raw_output={"text": "synthetic receipt"},
        normalized_output={"total": "12.3400"},
    )
    proposal = add(
        TransactionProposal,
        evidence_bundle_id=bundle,
        document_extraction_id=extraction,
        origin="evidence",
        normalized_candidate={"amount": "12.3400"},
        status="accepted",
        accepted_at=datetime(2030, 1, 1),
    )
    add(
        DecisionShadowResult,
        proposal_id=proposal,
        model="synthetic",
        status="skipped",
        options_count=0,
        truncated=False,
        latency_ms=0,
    )
    transactions: list[UUID] = []
    for direction, kind, amount in (
        ("outflow", "purchase", Decimal("12.3400")),
        ("inflow", "reimbursement", Decimal("2.3400")),
    ):
        transaction = add(
            Transaction,
            created_by_user_id=user,
            direction=direction,
            transaction_kind=kind,
            amount=amount,
            currency="USD",
            occurred_on=date(2026, 11, 1),
            payment_method_id=payment,
            merchant_id=merchant,
            created_from_proposal_id=proposal if not transactions else None,
            notes="synthetic financial note",
        )
        add(
            TransactionAllocation,
            transaction_id=transaction,
            category_id=category,
            amount=amount,
            source="default_unclassified",
        )
        transactions.append(transaction)
    purchase, reimbursement = transactions
    item = add(
        TransactionItem,
        transaction_id=purchase,
        item_order=0,
        raw_description="synthetic item",
        category_id=category,
        total_amount=Decimal("12.3400"),
    )
    connection.execute(
        insert(TransactionItemSource).values(
            id=uuid4(), transaction_item_id=item, evidence_file_id=file, page_index=0
        )
    )
    connection.execute(
        insert(TransactionEvidence).values(
            ledger_id=ledger, transaction_id=purchase, evidence_bundle_id=bundle
        )
    )
    add(
        TransactionRelation,
        from_transaction_id=reimbursement,
        to_transaction_id=purchase,
        relation_type="related_to",
        created_by_user_id=user,
    )
    group = add(
        ReimbursementGroup,
        name="Synthetic claim",
        currency="USD",
        created_by_user_id=user,
    )
    connection.execute(
        insert(ReimbursementExpense).values(
            ledger_id=ledger,
            reimbursement_group_id=group,
            transaction_id=purchase,
            reimbursable_amount=Decimal("12.3400"),
        )
    )
    connection.execute(
        insert(ReimbursementPayment).values(
            ledger_id=ledger,
            reimbursement_group_id=group,
            transaction_id=reimbursement,
            applied_amount=Decimal("2.3400"),
        )
    )
    add(
        SuggestionDismissal,
        transaction_id=purchase,
        kind="reimbursement_group",
        candidate_id=group,
        candidate_group_id=group,
    )
    add(
        MerchantItemMapping,
        merchant_id=merchant,
        normalized_descriptor_key="synthetic item",
        descriptor_digest=sha256(b"synthetic item").hexdigest(),
        preferred_category_id=category,
        confidence=Decimal("1.0000"),
    )
    add(
        UserCategoryPreference,
        concept_key="synthetic",
        preferred_category_id=category,
        source="user",
        confidence=Decimal("1.0000"),
        created_by_user_id=user,
    )
    add(
        MonthlyTarget,
        month=date(2026, 11, 1),
        target_amount=Decimal("100.0000"),
        currency="USD",
    )
    add(
        CorrectionEvent,
        user_id=user,
        entity_type="transaction",
        entity_id=purchase,
        field_name="notes",
        previous_value="synthetic old note",
        corrected_value="synthetic financial note",
    )
    add(
        AuditEvent,
        user_id=user,
        event_type="transaction.created",
        resource_type="transaction",
        resource_id=purchase,
        metadata_json={"source": "synthetic"},
    )
    return set(keys.values())


class ObservedStorage(MemoryEvidenceStorage):
    def __init__(self, engine: Engine) -> None:
        super().__init__()
        self.engine = engine
        self.calls: list[tuple[UUID, tuple[str, ...]]] = []
        self.fail = False

    async def delete_objects(self, *, ledger_id: UUID, keys: Sequence[str]) -> None:
        self.calls.append((ledger_id, tuple(keys)))
        with self.engine.connect() as connection:
            assert (
                connection.scalar(select(Ledger.id).where(Ledger.id == ledger_id))
                is None
            )
            pending = set(
                connection.scalars(
                    select(EvidenceDeletion.key).where(
                        EvidenceDeletion.ledger_id == ledger_id
                    )
                )
            )
            assert set(keys) <= pending
        if self.fail:
            raise EvidenceStorageUnavailable
        await super().delete_objects(ledger_id=ledger_id, keys=keys)


@dataclass
class AccountSetup:
    client: TestClient
    engine: Engine
    storage: ObservedStorage
    user: UUID
    other_user: UUID
    member: UUID
    ledger: UUID
    other_ledger: UUID
    keys: dict[UUID, set[str]]
    signing_key: SigningKey
    claims: dict[str, object]

    def headers(
        self,
        user: UUID | None = None,
        *,
        age: int = 0,
        amr: list[dict[str, object]] | None = None,
    ) -> dict[str, str]:
        """Signed in `age` seconds ago, unless `amr` gives another sign-in history."""
        issued_at = self.claims["iat"]
        assert isinstance(issued_at, int)
        claims = {
            **self.claims,
            "sub": str(user or self.user),
            "iat": issued_at if amr is not None else issued_at - age,
            "amr": (
                amr
                if amr is not None
                else [{"method": "password", "timestamp": issued_at - age}]
            ),
        }
        return {"Authorization": "Bearer " + self.signing_key.token(claims)}

    def delete_ledger(
        self,
        *,
        ledger: UUID | None = None,
        headers: dict[str, str] | None = None,
        confirmation: str = "Private",
    ) -> httpx.Response:
        return cast(
            httpx.Response,
            self.client.request(
                "DELETE",
                f"/api/v1/ledgers/{ledger or self.ledger}",
                headers=headers if headers is not None else self.headers(),
                json={"confirmation": confirmation},
            ),
        )


@pytest.fixture
def account_setup(
    postgres_engine: Engine,
    tenant_client: Callable[..., AbstractContextManager[TestClient]],
    signing_keys: list[SigningKey],
    claims: dict[str, object],
    wall_clock: list[float],
    auth_settings: AuthSettings,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[AccountSetup]:
    from app.accounts import service

    class FrozenDatetime(datetime):
        @classmethod
        def now(cls, tz: tzinfo | None = None) -> Self:
            return cls.fromtimestamp(wall_clock[0], tz=tz)

    monkeypatch.setattr(service, "datetime", FrozenDatetime)
    with Session(postgres_engine) as session, session.begin():
        user, ledger = owner(session)
        other_user, other_ledger = owner(session)
        member = uuid4()
        session.add(User(id=member, auth_subject=str(member)))
    ledger_ids, user_ids = (ledger, other_ledger), (user, other_user, member)
    try:
        with postgres_engine.begin() as connection:
            keys = {
                ledger: seed_aggregate(connection, ledger, user),
                other_ledger: seed_aggregate(connection, other_ledger, other_user),
            }
        with tenant_client() as client:
            storage = ObservedStorage(postgres_engine)
            for key in set.union(*keys.values()):
                storage._objects[key] = (
                    b"synthetic evidence",
                    sha256(b"synthetic evidence").hexdigest(),
                )
            cast(FastAPI, client.app).state.evidence_storage = storage
            yield AccountSetup(
                client,
                postgres_engine,
                storage,
                user,
                other_user,
                member,
                ledger,
                other_ledger,
                keys,
                signing_keys[0],
                claims,
            )
    finally:
        with postgres_engine.begin() as connection:
            connection.execute(
                delete(TransactionItemSource).where(
                    TransactionItemSource.transaction_item_id.in_(
                        select(TransactionItem.id).where(
                            TransactionItem.ledger_id.in_(ledger_ids)
                        )
                    )
                )
            )
            for table in reversed(ledger_tables()):
                connection.execute(
                    delete(table).where(table.c.ledger_id.in_(ledger_ids))
                )
            connection.execute(delete(Ledger).where(Ledger.id.in_(ledger_ids)))
            connection.execute(delete(User).where(User.id.in_(user_ids)))
            connection.execute(
                delete(EvidenceDeletion).where(
                    EvidenceDeletion.ledger_id.in_(ledger_ids)
                )
            )
            connection.execute(
                delete(DeletionTombstone).where(
                    DeletionTombstone.ledger_hash.in_(
                        [sha256(str(key).encode()).hexdigest() for key in ledger_ids]
                    )
                    | DeletionTombstone.subject_hash.in_(
                        [subject_digest(auth_settings.issuer, key) for key in user_ids]
                    )
                )
            )


def assert_error(response: httpx.Response, status: int, code: str) -> None:
    assert response.status_code == status, response.text
    assert response.json()["error"]["code"] == code
    assert response.headers["cache-control"] == "no-store"


def test_delete_ledger_removes_complete_aggregate_only(
    account_setup: AccountSetup,
) -> None:
    setup = account_setup
    before = ledger_rows(setup.engine, setup.ledger)
    other_before = ledger_rows(setup.engine, setup.other_ledger)
    assert all(before.values()), "Every scoped table must be seeded"
    response = setup.delete_ledger()
    assert response.status_code == 204, response.text
    assert response.content == b""
    assert not any(ledger_rows(setup.engine, setup.ledger).values())
    assert ledger_rows(setup.engine, setup.other_ledger) == other_before
    assert {key for ledger, keys in setup.storage.calls for key in keys} == setup.keys[
        setup.ledger
    ]
    assert all(ledger == setup.ledger for ledger, _ in setup.storage.calls)
    assert set(setup.storage._objects) == setup.keys[setup.other_ledger]
    with Session(setup.engine) as session:
        tombstone = session.scalar(
            select(DeletionTombstone).where(
                DeletionTombstone.ledger_hash
                == sha256(str(setup.ledger).encode()).hexdigest()
            )
        )
        assert tombstone is not None and tombstone.subject_hash is None
        assert all(
            type(count) is int and count >= 0 for count in tombstone.counts.values()
        )
        for table, rows in before.items():
            assert tombstone.counts[table] == len(rows)
        serialized = json.dumps(tombstone.counts)
        assert not any(
            value in serialized
            for value in ("Private", "synthetic", "12.3400", str(setup.ledger))
        )
        assert session.get(User, setup.user) is not None
        assert (
            session.scalar(
                select(EvidenceDeletion.key).where(
                    EvidenceDeletion.ledger_id == setup.ledger
                )
            )
            is None
        )


@pytest.mark.parametrize("role", ["editor", "viewer"])
def test_ledger_deletion_requires_owner(account_setup: AccountSetup, role: str) -> None:
    setup = account_setup
    with setup.engine.begin() as connection:
        connection.execute(
            update(LedgerMembership)
            .where(LedgerMembership.ledger_id == setup.ledger)
            .values(role=role)
        )
    before = ledger_rows(setup.engine, setup.ledger)
    assert_error(setup.delete_ledger(), 403, "insufficient_ledger_role")
    assert ledger_rows(setup.engine, setup.ledger) == before
    assert setup.storage.calls == []


def test_unrelated_ledger_and_missing_ledger_are_indistinguishable(
    account_setup: AccountSetup,
) -> None:
    setup = account_setup
    before = ledger_rows(setup.engine, setup.other_ledger)
    foreign = setup.delete_ledger(ledger=setup.other_ledger)
    missing = setup.delete_ledger(ledger=uuid4())
    assert_error(foreign, 404, "not_found")
    assert_error(missing, 404, "not_found")
    assert foreign.json() == missing.json()
    assert ledger_rows(setup.engine, setup.other_ledger) == before
    assert setup.storage.calls == []


@pytest.mark.parametrize(
    "confirmation", ["private", "Private ", "Other", "DELETE MY DATA"]
)
def test_ledger_confirmation_is_exact(
    account_setup: AccountSetup, confirmation: str
) -> None:
    setup = account_setup
    before = ledger_rows(setup.engine, setup.ledger)
    assert_error(
        setup.delete_ledger(confirmation=confirmation), 422, "confirmation_mismatch"
    )
    assert ledger_rows(setup.engine, setup.ledger) == before
    assert setup.storage.calls == []


@pytest.mark.parametrize("operation", ["ledger", "account", "membership"])
@pytest.mark.parametrize("age", [300, 301, -1])
def test_destructive_routes_require_recent_nonfuture_token(
    account_setup: AccountSetup, operation: str, age: int
) -> None:
    setup = account_setup
    before = ledger_rows(setup.engine, setup.ledger)
    path, body = {
        "ledger": (f"/api/v1/ledgers/{setup.ledger}", {"confirmation": "Private"}),
        "account": ("/api/v1/me", {"confirmation": "DELETE MY DATA"}),
        "membership": (f"/api/v1/ledgers/{setup.ledger}/members/{setup.user}", None),
    }[operation]
    response = setup.client.request(
        "DELETE", path, headers=setup.headers(age=age), json=body
    )
    assert_error(response, 401, "recent_auth_required")
    assert ledger_rows(setup.engine, setup.ledger) == before
    assert setup.storage.calls == []


@pytest.mark.parametrize("operation", ["ledger", "account", "membership"])
@pytest.mark.parametrize(
    "methods",
    [
        [("password", 300), ("token_refresh", 0)],
        [("token_refresh", 0)],
        [],
    ],
)
def test_refreshed_token_is_not_recent_auth(
    account_setup: AccountSetup, operation: str, methods: list[tuple[str, int]]
) -> None:
    """A freshly issued token proves a refresh, not that the user signed in again."""
    setup = account_setup
    issued_at = setup.claims["iat"]
    assert isinstance(issued_at, int)
    before = ledger_rows(setup.engine, setup.ledger)
    path, body = {
        "ledger": (f"/api/v1/ledgers/{setup.ledger}", {"confirmation": "Private"}),
        "account": ("/api/v1/me", {"confirmation": "DELETE MY DATA"}),
        "membership": (f"/api/v1/ledgers/{setup.ledger}/members/{setup.user}", None),
    }[operation]
    amr: list[dict[str, object]] = [
        {"method": method, "timestamp": issued_at - age} for method, age in methods
    ]
    response = setup.client.request(
        "DELETE", path, headers=setup.headers(amr=amr), json=body
    )
    assert_error(response, 401, "recent_auth_required")
    assert ledger_rows(setup.engine, setup.ledger) == before
    assert setup.storage.calls == []


def test_recent_sign_in_survives_a_token_refresh(account_setup: AccountSetup) -> None:
    issued_at = account_setup.claims["iat"]
    assert isinstance(issued_at, int)
    amr: list[dict[str, object]] = [
        {"method": "password", "timestamp": issued_at - 299},
        {"method": "token_refresh", "timestamp": issued_at},
    ]
    response = account_setup.delete_ledger(headers=account_setup.headers(amr=amr))
    assert response.status_code == 204


def test_recent_auth_299_seconds_is_allowed(account_setup: AccountSetup) -> None:
    assert (
        account_setup.delete_ledger(headers=account_setup.headers(age=299)).status_code
        == 204
    )


@pytest.mark.parametrize("role", ["editor", "viewer", "owner"])
def test_member_can_leave_without_deleting_ledger(
    account_setup: AccountSetup, role: str
) -> None:
    setup = account_setup
    with setup.engine.begin() as connection:
        connection.execute(
            insert(LedgerMembership).values(
                ledger_id=setup.ledger, user_id=setup.member, role=role
            )
        )
    before = ledger_rows(setup.engine, setup.ledger)
    response = setup.client.delete(
        f"/api/v1/ledgers/{setup.ledger}/members/{setup.member}",
        headers=setup.headers(setup.member),
    )
    assert response.status_code == 204, response.text
    after = ledger_rows(setup.engine, setup.ledger)
    assert len(after.pop("ledger_memberships")) == 1
    before.pop("ledger_memberships")
    new_audits = after.pop("audit_events")
    old_audits = before.pop("audit_events")
    assert len(new_audits) == len(old_audits) + 1
    assert all(row in new_audits for row in old_audits)
    assert any(
        row["event_type"] == "ledger.member_removed"
        and row["metadata_json"] == {"members_removed": 1}
        for row in new_audits
    )
    assert after == before
    assert setup.storage.calls == []
    assert_error(
        setup.delete_ledger(headers=setup.headers(setup.member)), 404, "not_found"
    )


def test_final_owner_cannot_leave(account_setup: AccountSetup) -> None:
    setup = account_setup
    before = ledger_rows(setup.engine, setup.ledger)
    response = setup.client.delete(
        f"/api/v1/ledgers/{setup.ledger}/members/{setup.user}", headers=setup.headers()
    )
    assert_error(response, 409, "last_owner")
    assert ledger_rows(setup.engine, setup.ledger) == before
    assert setup.storage.calls == []


@pytest.mark.parametrize(
    "actor,status", [("owner", 204), ("editor", 403), ("unrelated", 404)]
)
def test_remove_another_member_requires_owner(
    account_setup: AccountSetup, actor: str, status: int
) -> None:
    setup = account_setup
    with setup.engine.begin() as connection:
        connection.execute(
            insert(LedgerMembership).values(
                ledger_id=setup.ledger, user_id=setup.member, role="editor"
            )
        )
    caller = {
        "owner": setup.user,
        "editor": setup.member,
        "unrelated": setup.other_user,
    }[actor]
    target = setup.member if actor != "editor" else setup.user
    before = ledger_rows(setup.engine, setup.ledger)
    response = setup.client.delete(
        f"/api/v1/ledgers/{setup.ledger}/members/{target}",
        headers=setup.headers(caller),
    )
    assert response.status_code == status, response.text
    if status != 204:
        assert ledger_rows(setup.engine, setup.ledger) == before
    else:
        after = ledger_rows(setup.engine, setup.ledger)
        assert len(after.pop("ledger_memberships")) == 1
        before.pop("ledger_memberships")
        new_audits = after.pop("audit_events")
        old_audits = before.pop("audit_events")
        assert len(new_audits) == len(old_audits) + 1
        assert all(row in new_audits for row in old_audits)
        assert after == before
    assert setup.storage.calls == []


@pytest.mark.parametrize("role", ["owner", "editor", "viewer"])
def test_delete_my_data_erases_personal_ledger_and_retains_shared_history(
    account_setup: AccountSetup, auth_settings: AuthSettings, role: str
) -> None:
    setup = account_setup
    actors = {
        "transactions": "created_by_user_id",
        "evidence_bundles": "created_by_user_id",
        "reimbursement_groups": "created_by_user_id",
        "transaction_relations": "created_by_user_id",
        "correction_events": "user_id",
        "user_category_preferences": "created_by_user_id",
        "audit_events": "user_id",
    }
    with setup.engine.begin() as connection:
        connection.execute(
            insert(LedgerMembership).values(
                ledger_id=setup.other_ledger, user_id=setup.user, role=role
            )
        )
        for name, column in actors.items():
            table = Base.metadata.tables[name]
            connection.execute(
                update(table)
                .where(table.c.ledger_id == setup.other_ledger)
                .values({column: setup.user})
            )
    before = ledger_rows(setup.engine, setup.other_ledger)
    response = setup.client.request(
        "DELETE",
        "/api/v1/me",
        headers=setup.headers(),
        json={"confirmation": "DELETE MY DATA"},
    )
    assert response.status_code == 204, response.text
    assert not any(ledger_rows(setup.engine, setup.ledger).values())
    retained = ledger_rows(setup.engine, setup.other_ledger)
    for name, rows in before.items():
        if name == "ledger_memberships":
            rows[:] = [row for row in rows if row["user_id"] != setup.user]
        elif name in actors:
            for row in rows:
                row[actors[name]] = None
    assert retained == before
    assert set(setup.storage._objects) == setup.keys[setup.other_ledger]
    with Session(setup.engine) as session:
        assert session.get(User, setup.user) is None
        assert session.get(User, setup.other_user) is not None
        assert (
            session.scalar(
                select(LedgerMembership.user_id).where(
                    LedgerMembership.user_id == setup.user
                )
            )
            is None
        )
        tombstone = session.scalar(
            select(DeletionTombstone).where(
                DeletionTombstone.subject_hash
                == subject_digest(auth_settings.issuer, setup.user)
            )
        )
        assert tombstone is not None and tombstone.ledger_hash is None
        assert tombstone.counts == {"users": 1, "ledgers": 1, "memberships": 2}
    for _ in range(2):
        assert_error(
            setup.client.get("/api/v1/me", headers=setup.headers()),
            403,
            "account_deleted",
        )
    with Session(setup.engine) as session:
        assert session.get(User, setup.user) is None
    assert ledger_rows(setup.engine, setup.other_ledger) == retained


@pytest.mark.parametrize(
    "confirmation", ["delete my data", "DELETE MY DATA ", "Private"]
)
def test_delete_my_data_requires_exact_confirmation(
    account_setup: AccountSetup, confirmation: str
) -> None:
    setup = account_setup
    before = ledger_rows(setup.engine, setup.ledger)
    response = setup.client.request(
        "DELETE",
        "/api/v1/me",
        headers=setup.headers(),
        json={"confirmation": confirmation},
    )
    assert_error(response, 422, "confirmation_mismatch")
    assert ledger_rows(setup.engine, setup.ledger) == before
    assert setup.storage.calls == []


def test_storage_failure_leaves_committed_durable_retry(
    account_setup: AccountSetup,
) -> None:
    from app.evidence.cleanup import purge_pending

    setup = account_setup
    setup.storage.fail = True
    response = setup.delete_ledger()
    assert response.status_code == 204, response.text
    assert not any(ledger_rows(setup.engine, setup.ledger).values())
    with Session(setup.engine) as session:
        pending = list(
            session.scalars(
                select(EvidenceDeletion).where(
                    EvidenceDeletion.ledger_id == setup.ledger
                )
            )
        )
        assert {row.key for row in pending} == setup.keys[setup.ledger]
        assert all(row.attempts == 1 for row in pending)
    setup.storage.fail = False
    assert asyncio.run(
        purge_pending(
            engine=setup.engine, storage=setup.storage, ledger_ids=[setup.ledger]
        )
    ) == len(setup.keys[setup.ledger])
    assert (
        asyncio.run(
            purge_pending(
                engine=setup.engine, storage=setup.storage, ledger_ids=[setup.ledger]
            )
        )
        == 0
    )
    assert set(setup.storage._objects) == setup.keys[setup.other_ledger]
    with Session(setup.engine) as session:
        assert (
            session.scalar(
                select(EvidenceDeletion.key).where(
                    EvidenceDeletion.ledger_id == setup.ledger
                )
            )
            is None
        )


def test_failed_database_commit_never_deletes_objects(
    account_setup: AccountSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = account_setup
    before = ledger_rows(setup.engine, setup.ledger)
    engine = cast(FastAPI, setup.client.app).state.provisioning_engine
    deletion_started = False
    original_commit = engine.dialect.do_commit

    def executed(connection: Any, cursor: Any, statement: str, *args: Any) -> None:
        nonlocal deletion_started
        if statement.startswith("DELETE FROM ledgers "):
            deletion_started = True

    def commit(connection: Any) -> None:
        if deletion_started:
            raise RuntimeError("synthetic commit failure")
        original_commit(connection)

    event.listen(engine, "after_cursor_execute", executed)
    try:
        with monkeypatch.context() as patch:
            patch.setattr(engine.dialect, "do_commit", commit)
            response = setup.delete_ledger()
    finally:
        event.remove(engine, "after_cursor_execute", executed)
    assert deletion_started
    assert response.status_code == 500
    assert "synthetic commit failure" not in response.text
    assert ledger_rows(setup.engine, setup.ledger) == before
    assert setup.storage.calls == []
    with Session(setup.engine) as session:
        assert (
            session.scalar(
                select(EvidenceDeletion.key).where(
                    EvidenceDeletion.ledger_id == setup.ledger
                )
            )
            is None
        )
        assert (
            session.scalar(
                select(DeletionTombstone.id).where(
                    DeletionTombstone.ledger_hash
                    == sha256(str(setup.ledger).encode()).hexdigest()
                )
            )
            is None
        )


@pytest.mark.parametrize("operation", ["ledger", "account", "membership"])
def test_deletion_requires_authentication(
    account_setup: AccountSetup, operation: str
) -> None:
    setup = account_setup
    path = {
        "ledger": f"/api/v1/ledgers/{setup.ledger}",
        "account": "/api/v1/me",
        "membership": f"/api/v1/ledgers/{setup.ledger}/members/{setup.user}",
    }[operation]
    before = ledger_rows(setup.engine, setup.ledger)
    assert_error(setup.client.delete(path), 401, "authentication_required")
    assert ledger_rows(setup.engine, setup.ledger) == before
    assert setup.storage.calls == []


def test_reconciliation_pages_and_dry_run_keep_live_ledger_objects(
    account_setup: AccountSetup,
) -> None:
    from app.accounts.reconciliation import reconcile_orphans

    setup = account_setup
    storage = MemoryEvidenceStorage()
    storage._objects.update(setup.storage._objects)
    orphan = uuid4()
    orphan_keys = {
        f"ledgers/{orphan}/evidence/{uuid4()}/processing/{uuid4()}" for _ in range(1001)
    }
    for key in orphan_keys | {"ledgers/not-a-ledger/invalid"}:
        storage._objects[key] = (b"synthetic", sha256(b"synthetic").hexdigest())
    expected = {
        "scanned": 1010,
        "orphaned": 1001,
        "deleted": 0,
        "failed": 0,
        "invalid": 1,
    }
    assert (
        asyncio.run(
            reconcile_orphans(engine=setup.engine, storage=storage, dry_run=True)
        )
        == expected
    )
    assert orphan_keys <= storage._objects.keys()
    assert asyncio.run(
        reconcile_orphans(engine=setup.engine, storage=storage, dry_run=False)
    ) == {**expected, "deleted": 1001}
    assert set(storage._objects) == set.union(*setup.keys.values()) | {
        "ledgers/not-a-ledger/invalid"
    }


def test_reconciliation_reports_storage_failure_without_removing_live_objects(
    account_setup: AccountSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.accounts.reconciliation import reconcile_orphans

    setup = account_setup
    storage = MemoryEvidenceStorage()
    storage._objects.update(setup.storage._objects)
    key = f"ledgers/{uuid4()}/evidence/{uuid4()}/original/{uuid4()}"
    storage._objects[key] = (b"synthetic", sha256(b"synthetic").hexdigest())

    async def fail(*, ledger_id: UUID, keys: Sequence[str]) -> None:
        raise EvidenceStorageUnavailable

    monkeypatch.setattr(storage, "delete_objects", fail)
    assert asyncio.run(
        reconcile_orphans(engine=setup.engine, storage=storage, dry_run=False)
    ) == {"scanned": 9, "orphaned": 1, "deleted": 0, "failed": 1, "invalid": 0}
    assert set(storage._objects) == set.union(*setup.keys.values()) | {key}


def test_migration_round_trip_preserves_existing_ledgers(
    account_setup: AccountSetup,
) -> None:
    setup = account_setup
    config = migration_config(setup.engine)
    before = ledger_rows(setup.engine, setup.ledger)
    user_columns = (
        User.id,
        User.auth_subject,
        User.email,
        User.display_name,
        User.created_at,
        User.updated_at,
    )
    with setup.engine.connect() as connection:
        users_before = connection.execute(select(*user_columns).order_by(User.id)).all()
        assert connection.scalars(select(User.mfa_required)).all() == [False] * len(
            users_before
        )
    try:
        command.downgrade(config, "20261101_0024")
        assert "deletion_tombstones" not in inspect(setup.engine).get_table_names()
        assert "evidence_deletions" not in inspect(setup.engine).get_table_names()
        assert "mfa_required" not in {
            column["name"] for column in inspect(setup.engine).get_columns("users")
        }
        downgraded = ledger_rows(setup.engine, setup.ledger)
        assert downgraded == {
            table: [
                {key: row[key] for key in row if not rows or key in rows[0]}
                for row in before[table]
            ]
            for table, rows in downgraded.items()
        }
    finally:
        command.upgrade(config, "head")
    assert ledger_rows(setup.engine, setup.ledger) == before
    columns = {
        column["name"]: column
        for column in inspect(setup.engine).get_columns("transactions")
    }
    assert columns["created_by_user_id"]["nullable"]
    with setup.engine.connect() as connection:
        assert (
            connection.execute(select(*user_columns).order_by(User.id)).all()
            == users_before
        )
        assert connection.scalars(select(User.mfa_required)).all() == [False] * len(
            users_before
        )


@pytest.mark.parametrize(
    "reason", ["pending_cleanup", "tombstone", "null_actor", "mfa_required"]
)
def test_migration_refuses_to_discard_completed_privacy_work(
    account_setup: AccountSetup, reason: str
) -> None:
    setup = account_setup
    with setup.engine.begin() as connection:
        if reason == "pending_cleanup":
            connection.execute(
                insert(EvidenceDeletion).values(
                    ledger_id=setup.ledger, key=next(iter(setup.keys[setup.ledger]))
                )
            )
        elif reason == "tombstone":
            connection.execute(
                insert(DeletionTombstone).values(
                    ledger_hash=sha256(str(setup.ledger).encode()).hexdigest(),
                    counts={"ledgers": 1},
                )
            )
        elif reason == "mfa_required":
            connection.execute(
                update(User).where(User.id == setup.user).values(mfa_required=True)
            )
        else:
            connection.execute(
                update(Transaction)
                .where(Transaction.ledger_id == setup.ledger)
                .values(created_by_user_id=None)
            )
    before = ledger_rows(setup.engine, setup.ledger)
    with pytest.raises(RuntimeError, match="downgrade"):
        command.downgrade(migration_config(setup.engine), "20261101_0024")
    assert ledger_rows(setup.engine, setup.ledger) == before
    assert "deletion_tombstones" in inspect(setup.engine).get_table_names()


@pytest.mark.parametrize(
    "aal,enforce,status",
    [("aal1", True, 401), ("aal2", True, 200), ("aal1", False, 200)],
)
def test_mfa_policy_guards_real_ledger_data(
    account_setup: AccountSetup, aal: str, enforce: bool, status: int
) -> None:
    setup = account_setup
    app = cast(FastAPI, setup.client.app)
    app.state.require_aal2_for_enrolled = enforce
    with setup.engine.begin() as connection:
        connection.execute(
            update(User).where(User.id == setup.user).values(mfa_required=True)
        )
    claims = {
        **setup.claims,
        "sub": str(setup.user),
        "aal": aal,
        "amr": [{"method": "password", "timestamp": setup.claims["iat"]}],
    }
    sql_calls: list[bool] = []

    def queried(connection: Any, cursor: Any, statement: str, *args: Any) -> None:
        if "FROM categories" in statement:
            sql_calls.append(True)

    event.listen(app.state.provisioning_engine, "before_cursor_execute", queried)
    try:
        response = setup.client.get(
            f"/api/v1/ledgers/{setup.ledger}/categories",
            headers={"Authorization": "Bearer " + setup.signing_key.token(claims)},
        )
    finally:
        event.remove(app.state.provisioning_engine, "before_cursor_execute", queried)
    assert response.status_code == status, response.text
    if status == 401:
        assert_error(response, 401, "mfa_required")
        assert sql_calls == []
        assert "Unclassified" not in response.text
    else:
        assert sql_calls
        assert "Unclassified" in response.text


def test_pdf_manifest_queues_and_deletes_exact_additional_page_keys(
    account_setup: AccountSetup,
) -> None:
    from uuid import uuid5

    from app.evidence.cleanup import purge_pending

    setup = account_setup
    page_digest = sha256(b"synthetic page").hexdigest()
    page = {"width": 2, "height": 2, "sha256": page_digest}
    with Session(setup.engine) as session, session.begin():
        file = session.scalars(
            select(EvidenceFile).where(EvidenceFile.ledger_id == setup.ledger)
        ).one()
        file.media_type = "application/pdf"
        extra_keys = {
            f"ledgers/{setup.ledger}/evidence/{file.evidence_bundle_id}/processing/"
            f"{uuid5(file.id, f'processing.page.{number}')}"
            for number in (2, 3)
        }
        session.add(
            AuditEvent(
                id=uuid5(file.id, "evidence.preprocessed"),
                ledger_id=setup.ledger,
                user_id=setup.user,
                resource_type="evidence_file",
                resource_id=file.id,
                event_type="evidence.preprocessed",
                metadata_json={
                    "source_width": 2,
                    "source_height": 2,
                    "archival": page,
                    "processing": page,
                    "thumb": page,
                    "additional_pages": [{**page, "byte_size": 14}] * 2,
                },
            )
        )
    for key in extra_keys:
        setup.storage._objects[key] = (b"synthetic page", page_digest)
    expected = setup.keys[setup.ledger] | extra_keys
    setup.storage.fail = True
    response = setup.delete_ledger()
    assert response.status_code == 204, response.text
    with Session(setup.engine) as session:
        assert (
            set(
                session.scalars(
                    select(EvidenceDeletion.key).where(
                        EvidenceDeletion.ledger_id == setup.ledger
                    )
                )
            )
            == expected
        )
    assert len(setup.storage.calls) == 1
    assert set(setup.storage.calls[0][1]) == expected
    setup.storage.fail = False
    assert asyncio.run(
        purge_pending(
            engine=setup.engine, storage=setup.storage, ledger_ids=[setup.ledger]
        )
    ) == len(expected)
    assert len(setup.storage.calls) == 2
    assert set(setup.storage.calls[1][1]) == expected
    assert set(setup.storage._objects) == setup.keys[setup.other_ledger]


def test_failed_cleanup_batch_does_not_starve_untouched_ledger(
    postgres_engine: Engine,
) -> None:
    from datetime import UTC

    from app.evidence.cleanup import purge_pending

    failed_ledger, ready_ledger = uuid4(), uuid4()
    failed_keys = {
        f"ledgers/{failed_ledger}/evidence/{uuid4()}/processing/{uuid4()}"
        for _ in range(100)
    }
    ready_key = f"ledgers/{ready_ledger}/evidence/{uuid4()}/processing/{uuid4()}"

    class OneLedgerUnavailable(MemoryEvidenceStorage):
        def __init__(self) -> None:
            super().__init__()
            self.calls: list[tuple[UUID, int]] = []

        async def delete_objects(self, *, ledger_id: UUID, keys: Sequence[str]) -> None:
            self.calls.append((ledger_id, len(keys)))
            if ledger_id == failed_ledger:
                raise EvidenceStorageUnavailable
            await super().delete_objects(ledger_id=ledger_id, keys=keys)

    storage = OneLedgerUnavailable()
    for key in failed_keys | {ready_key}:
        storage._objects[key] = (b"synthetic", sha256(b"synthetic").hexdigest())
    try:
        with postgres_engine.begin() as connection:
            connection.execute(
                insert(EvidenceDeletion),
                [
                    {
                        "key": key,
                        "ledger_id": failed_ledger,
                        "created_at": datetime(2020, 1, 1, tzinfo=UTC),
                    }
                    for key in failed_keys
                ]
                + [
                    {
                        "key": ready_key,
                        "ledger_id": ready_ledger,
                        "created_at": datetime(2021, 1, 1, tzinfo=UTC),
                    }
                ],
            )
        assert (
            asyncio.run(
                purge_pending(
                    engine=postgres_engine,
                    storage=storage,
                    ledger_ids=[failed_ledger, ready_ledger],
                )
            )
            == 0
        )
        assert storage.calls == [(failed_ledger, 100)]
        with Session(postgres_engine) as session:
            assert set(
                session.scalars(
                    select(EvidenceDeletion.attempts).where(
                        EvidenceDeletion.ledger_id == failed_ledger
                    )
                )
            ) == {1}
            untouched = session.get(EvidenceDeletion, ready_key)
            assert untouched is not None and untouched.attempts == 0
        assert (
            asyncio.run(
                purge_pending(
                    engine=postgres_engine,
                    storage=storage,
                    ledger_ids=[failed_ledger, ready_ledger],
                )
            )
            == 1
        )
        assert storage.calls[1] == (ready_ledger, 1)
        assert set(storage._objects) == failed_keys
        with Session(postgres_engine) as session:
            assert session.get(EvidenceDeletion, ready_key) is None
            assert (
                set(
                    session.scalars(
                        select(EvidenceDeletion.key).where(
                            EvidenceDeletion.ledger_id == failed_ledger
                        )
                    )
                )
                == failed_keys
            )
    finally:
        with postgres_engine.begin() as connection:
            connection.execute(
                delete(EvidenceDeletion).where(
                    EvidenceDeletion.ledger_id.in_((failed_ledger, ready_ledger))
                )
            )
