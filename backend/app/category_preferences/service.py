"""Authorized preference CRUD; confirmation writers share the ledger lock."""

from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    Connection,
    Insert,
    RowMapping,
    Update,
    delete,
    func,
    insert,
    select,
    update,
)
from sqlalchemy.orm import Session

from app.auth.ledger import LedgerAccess, require_minimum_role
from app.category_preferences.contracts import (
    PreferenceList,
    PreferenceResponse,
    PreferenceWrite,
)
from app.db.transaction import db_transaction
from app.models import AuditEvent, Category, Ledger
from app.models import UserCategoryPreference as Preference


class PreferenceNotFound(Exception):
    pass


class PreferenceConflict(Exception):
    pass


class PreferenceUnavailable(Exception):
    pass


def lock_preference_ledger(connection: Connection, access: LedgerAccess) -> None:
    require_minimum_role(access=access, minimum_role="editor")
    # NO KEY UPDATE permits concurrent FK KEY SHARE while serializing absent keys.
    connection.execute(
        select(Ledger.id)
        .where(Ledger.id == access.ledger_id)
        .with_for_update(key_share=True)
    ).scalar_one()


def _response(row: RowMapping) -> PreferenceResponse:
    return PreferenceResponse.model_validate(
        {name: row[name] for name in PreferenceResponse.model_fields}
    )


def _target(
    connection: Connection, access: LedgerAccess, preference_id: UUID
) -> RowMapping:
    row = (
        connection.execute(
            select(Preference).where(
                Preference.ledger_id == access.ledger_id, Preference.id == preference_id
            )
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise PreferenceNotFound
    return row


def _audit(
    connection: Connection, access: LedgerAccess, preference_id: UUID, action: str
) -> None:
    connection.execute(
        insert(AuditEvent).values(
            id=uuid4(),
            ledger_id=access.ledger_id,
            user_id=access.user_id,
            event_type=f"category_preference.{action}",
            resource_type="category_preference",
            resource_id=preference_id,
            request_id=str(uuid4()),
            metadata_json=None,
        )
    )


def list_preferences(
    *,
    session: Session,
    access: LedgerAccess,
    limit: int = 100,
    after: UUID | None = None,
) -> PreferenceList:
    require_minimum_role(access=access, minimum_role="viewer")
    if not 1 <= limit <= 100:
        raise ValueError("Invalid preference limit")
    with db_transaction(
        session=session,
        isolation="READ COMMITTED",
        read_only=True,
        unavailable=PreferenceUnavailable,
    ) as connection:
        statement = select(Preference).where(Preference.ledger_id == access.ledger_id)
        if after is not None:
            statement = statement.where(Preference.id > after)
        rows = list(
            connection.execute(
                statement.order_by(Preference.id).limit(limit + 1)
            ).mappings()
        )
        return PreferenceList(
            preferences=[_response(row) for row in rows[:limit]],
            next_after=rows[limit - 1]["id"] if len(rows) > limit else None,
        )


def write_preference(
    *,
    session: Session,
    access: LedgerAccess,
    data: PreferenceWrite,
    preference_id: UUID | None = None,
) -> PreferenceResponse:
    require_minimum_role(access=access, minimum_role="editor")
    data = PreferenceWrite.model_validate(data.model_dump(mode="python"))
    with db_transaction(
        session=session,
        isolation="READ COMMITTED",
        read_only=False,
        unavailable=PreferenceUnavailable,
    ) as connection:
        lock_preference_ledger(connection, access)
        previous = _target(connection, access, preference_id) if preference_id else None
        category = connection.scalar(
            select(Category.id)
            .where(
                Category.ledger_id == access.ledger_id,
                Category.id == data.preferred_category_id,
                Category.is_active,
                Category.direction_scope.in_(("outflow", "both")),
            )
            .with_for_update(read=True)
        )
        if category is None:
            raise PreferenceNotFound
        existing = (
            connection.execute(
                select(Preference).where(
                    Preference.ledger_id == access.ledger_id,
                    Preference.concept_key == data.concept_key,
                )
            )
            .mappings()
            .one_or_none()
        )
        if existing is not None:
            if preference_id is None and existing["source"] == "learned":
                previous = existing
                preference_id = existing["id"]
            elif preference_id != existing["id"]:
                raise PreferenceConflict
        values = dict(
            concept_key=data.concept_key,
            preferred_category_id=data.preferred_category_id,
            source="user",
            confidence=Decimal("1.0000"),
            observation_count=0,
            created_by_user_id=access.user_id,
        )
        statement: Insert | Update
        if preference_id is None:
            preference_id = uuid4()
            statement = insert(Preference).values(
                id=preference_id, ledger_id=access.ledger_id, **values
            )
        else:
            statement = (
                update(Preference)
                .where(
                    Preference.ledger_id == access.ledger_id,
                    Preference.id == preference_id,
                )
                .values(**values, updated_at=func.statement_timestamp())
            )
        row = (
            connection.execute(statement.returning(*Preference.__table__.columns))
            .mappings()
            .one()
        )
        _audit(connection, access, preference_id, "updated" if previous else "created")
        return _response(row)


def delete_preference(
    *, session: Session, access: LedgerAccess, preference_id: UUID
) -> None:
    require_minimum_role(access=access, minimum_role="editor")
    with db_transaction(
        session=session,
        isolation="READ COMMITTED",
        read_only=False,
        unavailable=PreferenceUnavailable,
    ) as connection:
        lock_preference_ledger(connection, access)
        _target(connection, access, preference_id)
        connection.execute(
            delete(Preference).where(
                Preference.ledger_id == access.ledger_id, Preference.id == preference_id
            )
        )
        _audit(connection, access, preference_id, "deleted")
