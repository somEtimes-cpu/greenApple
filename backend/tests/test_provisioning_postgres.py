from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import psycopg
import pytest
from sqlalchemy import Engine, delete, func, insert, select, text, update
from sqlalchemy.exc import DBAPIError, IntegrityError, OperationalError, TimeoutError
from sqlalchemy.orm import Session

from app.auth.identity import ExternalIdentity
from app.categories.defaults import seed_default_categories
from app.db.errors import database_unavailable
from app.models import Category, Ledger, LedgerMembership, User
from app.provisioning import ProvisioningStateConflict, ProvisioningUnavailable, service
from app.provisioning.service import MeResponse, provision_me
from app.provisioning.settings import ProvisioningSettings

ISSUER = "https://auth.example.invalid/auth/v1"


def identity(subject: str, **metadata: object) -> ExternalIdentity:
    return ExternalIdentity.model_validate(
        {
            "issuer": ISSUER,
            "subject": subject,
            "expires_at": datetime(2030, 1, 1, tzinfo=UTC),
            **metadata,
        }
    )


def run(
    engine: Engine, settings: ProvisioningSettings, subject: str, **metadata: object
) -> tuple[MeResponse, str]:
    with Session(engine) as session:
        return provision_me(
            identity=identity(subject, **metadata),
            session=session,
            settings=settings,
            trusted_issuer=ISSUER,
        )


def counts(engine: Engine) -> tuple[int, ...]:
    with engine.connect() as connection:
        return tuple(
            connection.scalar(select(func.count()).select_from(model)) or 0
            for model in (User, Ledger, LedgerMembership, Category)
        )


def graph_snapshot(engine: Engine) -> list[list[Any]]:
    with engine.connect() as connection:
        return [
            list(connection.execute(select(model).order_by(*keys)).all())
            for model, keys in (
                (User, (User.id,)),
                (Ledger, (Ledger.id,)),
                (
                    LedgerMembership,
                    (LedgerMembership.ledger_id, LedgerMembership.user_id),
                ),
                (Category, (Category.id,)),
            )
        ]


@pytest.mark.parametrize(
    "topology", ["private", "shared", "multiple", "editor", "viewer", "invalid"]
)
@pytest.mark.parametrize(
    "fallback", ["valid", "missing", "inactive", "ordinary", "wrong_scope"]
)
def test_established_graph_and_fallback_are_independent(
    provisioning_engine: Engine,
    provisioning_settings: ProvisioningSettings,
    owned_rows: tuple[list[str], list[UUID]],
    monkeypatch: pytest.MonkeyPatch,
    topology: str,
    fallback: str,
) -> None:
    subject = owned_rows[0][0]
    body, _ = run(provisioning_engine, provisioning_settings, subject)
    payload = body.model_dump(mode="json")
    user_id, ledger_id = UUID(payload["user"]["id"]), UUID(payload["ledgers"][0]["id"])
    with Session(provisioning_engine) as session, session.begin():
        if topology == "shared":
            other = str(uuid4())
            owned_rows[0].append(other)
            user = User(id=uuid4(), auth_subject=other)
            session.add(user)
            session.flush()
            session.add(
                LedgerMembership(user_id=user.id, ledger_id=ledger_id, role="viewer")
            )
        elif topology == "multiple":
            ledger = Ledger(id=uuid4(), name="Other", timezone="UTC")
            session.add(ledger)
            session.flush()
            session.add(
                LedgerMembership(user_id=user_id, ledger_id=ledger.id, role="owner")
            )
            session.flush()
            seed_default_categories(
                session=session, user_id=user_id, ledger_id=ledger.id
            )
        elif topology in {"editor", "viewer"}:
            session.execute(
                update(LedgerMembership)
                .where(
                    LedgerMembership.ledger_id == ledger_id,
                    LedgerMembership.user_id == user_id,
                )
                .values(role=topology)
            )
        elif topology == "invalid":
            session.execute(
                update(Ledger)
                .where(Ledger.id == ledger_id)
                .values(timezone="Invalid/Zone")
            )
        session.execute(
            delete(Category).where(
                Category.ledger_id == ledger_id, Category.name != "Unclassified"
            )
        )
        if fallback == "missing":
            session.execute(delete(Category).where(Category.ledger_id == ledger_id))
        elif fallback != "valid":
            variants: dict[str, dict[str, object]] = {
                "inactive": {"is_active": False},
                "ordinary": {"is_system": False},
                "wrong_scope": {"direction_scope": "inflow"},
            }
            changes = variants[fallback]
            session.execute(
                update(Category)
                .where(Category.ledger_id == ledger_id)
                .values(**changes)
            )
    before = graph_snapshot(provisioning_engine)
    calls: list[UUID] = []
    real_checker = getattr(service, "check_system_fallback_category", None)

    def forbidden_seed(**kwargs: Any) -> int:
        pytest.fail("Established graphs must never seed ordinary defaults")

    def checker(**kwargs: Any) -> None:
        calls.append(kwargs["ledger_id"])
        assert callable(real_checker), (
            "System checker must be used for accepted owner graphs"
        )
        real_checker(**kwargs)

    monkeypatch.setattr(service, "seed_default_categories", forbidden_seed)
    monkeypatch.setattr(
        service, "check_system_fallback_category", checker, raising=False
    )
    if topology == "invalid" or (
        topology in {"private", "shared", "multiple"} and fallback != "valid"
    ):
        with pytest.raises(ProvisioningStateConflict):
            run(
                provisioning_engine,
                provisioning_settings,
                subject,
                email="changed@example.invalid",
            )
    else:
        _, outcome = run(provisioning_engine, provisioning_settings, subject)
        assert outcome == "existing"
    assert graph_snapshot(provisioning_engine) == before, (
        "Provisioning must preserve customized or conflicting graphs"
    )
    if topology in {"invalid", "editor", "viewer"}:
        assert not calls, (
            "Graph rejection/non-owner classification must precede category work"
        )
    else:
        assert ledger_id in calls


def test_first_and_repeat_provisioning(
    provisioning_engine: Engine,
    provisioning_settings: ProvisioningSettings,
    owned_rows: tuple[list[str], list[UUID]],
) -> None:
    subject = owned_rows[0][0]
    first, outcome = run(provisioning_engine, provisioning_settings, subject)
    assert outcome == "created"
    with provisioning_engine.connect() as connection:
        before = [
            connection.execute(select(model)).all()
            for model in (User, Ledger, LedgerMembership, Category)
        ]
    repeated, outcome = run(provisioning_engine, provisioning_settings, subject)
    assert first == repeated and outcome == "existing"
    assert counts(provisioning_engine) == (1, 1, 1, 21)
    assert first.model_dump(mode="json")["ledgers"][0] == {
        "id": str(before[1][0].id),
        "name": "Personal",
        "role": "owner",
        "base_currency": "USD",
        "timezone": "America/Chicago",
    }
    with provisioning_engine.connect() as connection:
        assert before == [
            connection.execute(select(model)).all()
            for model in (User, Ledger, LedgerMembership, Category)
        ]


def test_existing_user_without_memberships_is_completed(
    provisioning_engine: Engine,
    provisioning_settings: ProvisioningSettings,
    owned_rows: tuple[list[str], list[UUID]],
) -> None:
    subject = owned_rows[0][0]
    user_id = uuid4()
    with provisioning_engine.begin() as connection:
        connection.execute(insert(User).values(id=user_id, auth_subject=subject))
        created = connection.scalar(select(User.created_at).where(User.id == user_id))
    body, outcome = run(provisioning_engine, provisioning_settings, subject)
    assert outcome == "completed" and body.model_dump(mode="json")["user"]["id"] == str(
        user_id
    )
    with provisioning_engine.connect() as connection:
        assert (
            connection.scalar(select(User.created_at).where(User.id == user_id))
            == created
        )
    assert counts(provisioning_engine) == (1, 1, 1, 21)


def test_private_owner_ledger_seed_recovery(
    provisioning_engine: Engine,
    provisioning_settings: ProvisioningSettings,
    owned_rows: tuple[list[str], list[UUID]],
) -> None:
    subject = owned_rows[0][0]
    body, _ = run(provisioning_engine, provisioning_settings, subject)
    ledger_id = UUID(body.model_dump(mode="json")["ledgers"][0]["id"])
    with provisioning_engine.begin() as connection:
        connection.execute(
            update(Ledger)
            .where(Ledger.id == ledger_id)
            .values(name="Renamed", base_currency="EUR", timezone="Europe/Paris")
        )
        preserved = connection.execute(
            select(Category.id, Category.created_at).where(Category.name == "Food")
        ).one()
        connection.execute(
            delete(Category).where(
                Category.ledger_id == ledger_id, Category.name != "Food"
            )
        )
    before = graph_snapshot(provisioning_engine)
    with pytest.raises(ProvisioningStateConflict):
        run(provisioning_engine, provisioning_settings, subject, display_name="Changed")
    assert graph_snapshot(provisioning_engine) == before
    with provisioning_engine.connect() as connection:
        assert (
            connection.execute(
                select(Category.id, Category.created_at).where(Category.name == "Food")
            ).one()
            == preserved
        )
    assert counts(provisioning_engine) == (1, 1, 1, 1)


@pytest.mark.parametrize("shared", [False, True])
def test_shared_or_ambiguous_owned_seed_recovery_is_refused(
    provisioning_engine: Engine,
    provisioning_settings: ProvisioningSettings,
    owned_rows: tuple[list[str], list[UUID]],
    shared: bool,
) -> None:
    subject = owned_rows[0][0]
    body, _ = run(provisioning_engine, provisioning_settings, subject)
    user_id, ledger_id = (
        UUID(body.model_dump(mode="json")["user"]["id"]),
        UUID(body.model_dump(mode="json")["ledgers"][0]["id"]),
    )
    with Session(provisioning_engine) as session, session.begin():
        if shared:
            other_subject = str(uuid4())
            owned_rows[0].append(other_subject)
            other = User(id=uuid4(), auth_subject=other_subject)
            session.add(other)
            session.flush()
            session.add(
                LedgerMembership(user_id=other.id, ledger_id=ledger_id, role="viewer")
            )
        else:
            other_ledger = Ledger(id=uuid4(), name="Other", timezone="UTC")
            session.add(other_ledger)
            session.flush()
            session.add(
                LedgerMembership(
                    user_id=user_id, ledger_id=other_ledger.id, role="owner"
                )
            )
            session.flush()
            seed_default_categories(
                session=session, user_id=user_id, ledger_id=other_ledger.id
            )
    run(provisioning_engine, provisioning_settings, subject)
    with provisioning_engine.begin() as connection:
        connection.execute(
            delete(Category).where(
                Category.ledger_id == ledger_id, Category.name == "Unclassified"
            )
        )
    before = counts(provisioning_engine)
    with pytest.raises(ProvisioningStateConflict):
        run(
            provisioning_engine,
            provisioning_settings,
            subject,
            email="changed@example.invalid",
        )
    assert counts(provisioning_engine) == before
    with provisioning_engine.connect() as connection:
        assert connection.scalar(select(User.email).where(User.id == user_id)) is None


@pytest.mark.parametrize("role", ["editor", "viewer"])
def test_existing_nonowner_memberships_prevent_creation_in_v1(
    provisioning_engine: Engine,
    provisioning_settings: ProvisioningSettings,
    owned_rows: tuple[list[str], list[UUID]],
    role: str,
) -> None:
    subject = owned_rows[0][0]
    user_id, ledger_id = uuid4(), uuid4()
    owned_rows[1].append(ledger_id)
    with provisioning_engine.begin() as connection:
        connection.execute(insert(User).values(id=user_id, auth_subject=subject))
        connection.execute(
            insert(Ledger).values(id=ledger_id, name="Shared", timezone="UTC")
        )
        connection.execute(
            insert(LedgerMembership).values(
                user_id=user_id, ledger_id=ledger_id, role=role
            )
        )
    body, outcome = run(provisioning_engine, provisioning_settings, subject)
    assert (
        outcome == "existing"
        and body.model_dump(mode="json")["ledgers"][0]["role"] == role
    )
    assert counts(provisioning_engine) == (1, 1, 1, 0)


def test_metadata_changes_never_remap_identity(
    provisioning_engine: Engine,
    provisioning_settings: ProvisioningSettings,
    owned_rows: tuple[list[str], list[UUID]],
) -> None:
    subject = owned_rows[0][0]
    first, _ = run(
        provisioning_engine,
        provisioning_settings,
        subject,
        email="same@example.invalid",
        display_name="First",
    )
    changed, _ = run(
        provisioning_engine, provisioning_settings, subject, display_name="Second"
    )
    assert (
        first.model_dump(mode="json")["user"]["id"]
        == changed.model_dump(mode="json")["user"]["id"]
    )
    assert changed.model_dump(mode="json")["user"]["email"] == "same@example.invalid"
    repeated, _ = run(provisioning_engine, provisioning_settings, subject)
    assert repeated == changed
    other = subject.upper()
    owned_rows[0].append(other)
    other_body, _ = run(
        provisioning_engine, provisioning_settings, other, email="same@example.invalid"
    )
    assert (
        other_body.model_dump(mode="json")["user"]["id"]
        != first.model_dump(mode="json")["user"]["id"]
    )


def test_stored_timezone_currency_and_order(
    provisioning_engine: Engine,
    provisioning_settings: ProvisioningSettings,
    owned_rows: tuple[list[str], list[UUID]],
) -> None:
    subject = owned_rows[0][0]
    body, _ = run(provisioning_engine, provisioning_settings, subject)
    user_id = UUID(body.model_dump(mode="json")["user"]["id"])
    with Session(provisioning_engine) as session, session.begin():
        first = session.scalar(
            select(LedgerMembership).where(LedgerMembership.user_id == user_id)
        )
        assert first is not None
        ledger = Ledger(id=uuid4(), name="Another", timezone="UTC", base_currency="GBP")
        session.add(ledger)
        session.flush()
        session.add(
            LedgerMembership(
                user_id=user_id,
                ledger_id=ledger.id,
                role="viewer",
                created_at=first.created_at,
            )
        )
        ledger_id = ledger.id
    body, _ = run(provisioning_engine, provisioning_settings, subject)
    ledgers = body.model_dump(mode="json")["ledgers"]
    assert [row["id"] for row in ledgers] == sorted(row["id"] for row in ledgers)
    for field, invalid in [("timezone", "private-sentinel"), ("base_currency", "usd")]:
        with provisioning_engine.begin() as connection:
            connection.execute(
                update(Ledger).where(Ledger.id == ledger_id).values(**{field: invalid})
            )
        with pytest.raises(ProvisioningStateConflict):
            run(provisioning_engine, provisioning_settings, subject)
        with provisioning_engine.begin() as connection:
            connection.execute(
                update(Ledger)
                .where(Ledger.id == ledger_id)
                .values(timezone="UTC", base_currency="GBP")
            )


def test_orphan_is_not_adopted_and_duplicates_are_not_repaired(
    provisioning_engine: Engine,
    provisioning_settings: ProvisioningSettings,
    owned_rows: tuple[list[str], list[UUID]],
) -> None:
    orphan = uuid4()
    owned_rows[1].append(orphan)
    with provisioning_engine.begin() as connection:
        connection.execute(
            insert(Ledger).values(id=orphan, name="Personal", timezone="UTC")
        )
    body, _ = run(provisioning_engine, provisioning_settings, owned_rows[0][0])
    assert body.model_dump(mode="json")["ledgers"][0]["id"] != str(orphan)
    assert counts(provisioning_engine) == (1, 2, 1, 21)


def test_dangling_membership_read_is_not_treated_as_empty(
    provisioning_engine: Engine,
    provisioning_settings: ProvisioningSettings,
    owned_rows: tuple[list[str], list[UUID]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        service,
        "_memberships",
        lambda **kwargs: [(LedgerMembership(role="owner"), None)],
    )
    with pytest.raises(ProvisioningStateConflict):
        run(provisioning_engine, provisioning_settings, owned_rows[0][0])
    assert counts(provisioning_engine) == (0, 0, 0, 0)


def test_issuer_guard_performs_no_sql(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(*args: object, **kwargs: object) -> None:
        pytest.fail("Issuer mismatch must not acquire a connection")

    monkeypatch.setattr(Session, "connection", forbidden)
    from pydantic import SecretStr

    settings = ProvisioningSettings(
        database_url=SecretStr("postgresql+psycopg://localhost/test"),
        default_ledger_timezone="UTC",
    )
    with Session() as session, pytest.raises(ValueError):
        provision_me(
            identity=identity("subject"),
            session=session,
            settings=settings,
            trusted_issuer="other",
        )


@pytest.mark.parametrize(
    "phase",
    ["user", "ledger", "membership", "category", "validation", "metadata", "model"],
)
def test_each_provisioning_failure_rolls_back(
    provisioning_engine: Engine,
    provisioning_settings: ProvisioningSettings,
    owned_rows: tuple[list[str], list[UUID]],
    monkeypatch: pytest.MonkeyPatch,
    phase: str,
) -> None:
    subject = owned_rows[0][0]
    if phase == "metadata":
        run(
            provisioning_engine, provisioning_settings, subject, display_name="Original"
        )
    before = counts(provisioning_engine)
    original_execute = Session.execute
    original_flush = Session.flush

    def execute(session: Session, statement: Any, *args: Any, **kwargs: Any) -> Any:
        result = original_execute(session, statement, *args, **kwargs)
        if phase == "user" and str(statement).startswith("INSERT INTO users"):
            raise RuntimeError("private-sentinel")
        if phase == "metadata" and str(statement).startswith("UPDATE users"):
            raise RuntimeError("private-sentinel")
        return result

    def flush(session: Session, *args: Any, **kwargs: Any) -> None:
        original_flush(session, *args, **kwargs)
        if phase in {"ledger", "membership"}:
            model = Ledger if phase == "ledger" else LedgerMembership
            if session.scalar(select(func.count()).select_from(model)):
                raise RuntimeError("private-sentinel")

    real_seed = seed_default_categories

    def seed(**kwargs: Any) -> int:
        if phase == "category":
            kwargs["session"].execute(
                insert(Category).values(
                    ledger_id=kwargs["ledger_id"],
                    name="Partial",
                    direction_scope="both",
                )
            )
            raise RuntimeError("private-sentinel")
        inserted = real_seed(**kwargs)
        if phase == "validation":
            raise RuntimeError("private-sentinel")
        return inserted

    def json_failure(*args: Any, **kwargs: Any) -> str:
        raise RuntimeError("private-sentinel")

    with monkeypatch.context() as patch:
        patch.setattr(Session, "execute", execute)
        patch.setattr(Session, "flush", flush)
        patch.setattr(service, "seed_default_categories", seed)
        if phase == "model":
            patch.setattr(service.MeResponse, "__init__", json_failure)
        with pytest.raises(RuntimeError):
            run(
                provisioning_engine,
                provisioning_settings,
                subject,
                display_name="Changed",
            )
    assert counts(provisioning_engine) == before
    if phase == "metadata":
        with provisioning_engine.connect() as connection:
            assert connection.scalar(select(User.display_name)) == "Original"
    run(provisioning_engine, provisioning_settings, subject)
    assert counts(provisioning_engine) == (1, 1, 1, 21)


def test_production_connection_and_transaction_policy(
    provisioning_engine: Engine,
    provisioning_settings: ProvisioningSettings,
    owned_rows: tuple[list[str], list[UUID]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real_seed = seed_default_categories

    def seed(**kwargs: Any) -> int:
        session = kwargs["session"]
        assert session.scalar(text("SHOW transaction_isolation")) == "read committed"
        assert session.scalar(text("SHOW timezone")) == "UTC"
        assert session.scalar(text("SHOW lock_timeout")) == "5s"
        assert session.scalar(text("SHOW statement_timeout")) == "10s"
        return real_seed(**kwargs)

    monkeypatch.setattr(service, "seed_default_categories", seed)
    run(provisioning_engine, provisioning_settings, owned_rows[0][0])
    with provisioning_engine.connect() as connection:
        assert connection.scalar(text("SHOW lock_timeout")) == "0"
        assert connection.scalar(text("SHOW statement_timeout")) == "0"


@pytest.mark.parametrize(
    "failure,unavailable",
    [
        (TimeoutError("private-sentinel"), True),
        (
            OperationalError(None, None, psycopg.OperationalError("private-sentinel")),
            True,
        ),
        (
            OperationalError(None, None, psycopg.InterfaceError("private-sentinel")),
            True,
        ),
        (OperationalError(None, None, RuntimeError("private-sentinel")), False),
        (DBAPIError(None, None, RuntimeError("private-sentinel")), False),
        (IntegrityError(None, None, psycopg.IntegrityError("private-sentinel")), False),
        (RuntimeError("private-sentinel"), False),
    ],
)
def test_acquisition_without_sqlstate_is_classified_narrowly(
    monkeypatch: pytest.MonkeyPatch, failure: Exception, unavailable: bool
) -> None:
    from pydantic import SecretStr

    settings = ProvisioningSettings(
        database_url=SecretStr("postgresql+psycopg://localhost/test"),
        default_ledger_timezone="UTC",
    )

    def fail(*args: Any, **kwargs: Any) -> Any:
        raise failure

    monkeypatch.setattr(Session, "connection", fail)
    with (
        Session() as session,
        pytest.raises(ProvisioningUnavailable if unavailable else type(failure)),
    ):
        provision_me(
            identity=identity("subject"),
            session=session,
            settings=settings,
            trusted_issuer=ISSUER,
        )


def test_arbitrary_statement_operational_error_is_not_availability(
    provisioning_engine: Engine,
    provisioning_settings: ProvisioningSettings,
    owned_rows: tuple[list[str], list[UUID]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail(**kwargs: Any) -> int:
        raise OperationalError(None, None, psycopg.OperationalError("private-sentinel"))

    monkeypatch.setattr(service, "seed_default_categories", fail)
    with pytest.raises(OperationalError):
        run(provisioning_engine, provisioning_settings, owned_rows[0][0])
    assert counts(provisioning_engine) == (0, 0, 0, 0)


@pytest.mark.parametrize(
    "state,available",
    [
        ("55P03", True),
        ("57014", True),
        ("40P01", True),
        ("40001", True),
        ("08006", True),
        ("57P01", True),
        ("57P02", True),
        ("57P03", True),
        ("53300", True),
        ("53400", True),
        ("25006", False),
        ("23505", False),
        ("23503", False),
        ("42601", False),
        ("XX000", False),
    ],
)
def test_sqlstate_classification_is_narrow(state: str, available: bool) -> None:
    driver_error = psycopg.errors.lookup(state)("private-sentinel")
    assert database_unavailable(DBAPIError(None, None, driver_error)) is available
