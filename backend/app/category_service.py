"""Ledger-scoped category operations. Detached results escape only after commit."""

from collections.abc import Iterator
from contextlib import contextmanager
from uuid import UUID, uuid4

from sqlalchemy import Connection, RowMapping, func, insert, select, update
from sqlalchemy.exc import DBAPIError, TimeoutError
from sqlalchemy.orm import Session

from app.auth.ledger import LedgerAccess, require_minimum_role
from app.categories import SYSTEM_FALLBACK
from app.category_contracts import (
    CategoryCreate,
    CategoryListResponse,
    CategoryPatch,
    CategoryResponse,
    CategoryStatus,
)
from app.db.errors import database_unavailable
from app.models import Category


class CategoryNotFound(Exception):
    """No category exists in the authorized ledger."""


class CategoryNameConflict(Exception):
    """Name is reserved or occupied in this ledger."""


class SystemCategoryImmutable(Exception):
    """System categories cannot be changed."""


class CategoryUnavailable(Exception):
    """The database cannot complete this operation."""


_PUBLIC_COLUMNS = (
    Category.id,
    Category.name,
    Category.direction_scope,
    Category.is_active,
    Category.is_system,
    Category.sort_order,
    Category.created_at,
    Category.updated_at,
)


def _name_conflict(error: DBAPIError) -> bool:
    return (
        getattr(error.orig, "sqlstate", None) == "23505"
        and getattr(getattr(error.orig, "diag", None), "constraint_name", None)
        == "ux_categories_ledger_lower_name"
    )


@contextmanager
def _transaction(*, session: Session, read_only: bool) -> Iterator[Connection]:
    if session.in_transaction() or session.new or session.dirty or session.deleted:
        raise ValueError("Category operations require an inactive, clean session")
    bind = session.get_bind()
    if isinstance(bind, Connection) and bind.in_transaction():
        raise ValueError("Category operations require an inactive bound connection")
    try:
        with session.begin():
            try:
                connection = session.connection()
            except TimeoutError:
                raise CategoryUnavailable from None
            except DBAPIError as error:
                if database_unavailable(error, during_acquisition=True):
                    raise CategoryUnavailable from None
                raise
            mode = "READ ONLY" if read_only else "READ WRITE"
            connection.exec_driver_sql(
                f"SET TRANSACTION ISOLATION LEVEL READ COMMITTED, {mode}"
            )
            connection.exec_driver_sql("SET LOCAL TIME ZONE 'UTC'")
            connection.exec_driver_sql("SET LOCAL lock_timeout = '5s'")
            connection.exec_driver_sql("SET LOCAL statement_timeout = '10s'")
            yield connection
    except DBAPIError as error:
        if _name_conflict(error):
            raise CategoryNameConflict from None
        if database_unavailable(error):
            raise CategoryUnavailable from None
        raise


def _reserved_name(connection: Connection, name: str) -> None:
    if connection.scalar(select(func.lower(name) == func.lower(SYSTEM_FALLBACK[0]))):
        raise CategoryNameConflict


def _target(
    connection: Connection, access: LedgerAccess, category_id: UUID
) -> RowMapping:
    row = (
        connection.execute(
            select(*_PUBLIC_COLUMNS)
            .where(Category.id == category_id, Category.ledger_id == access.ledger_id)
            .with_for_update(of=Category)
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise CategoryNotFound
    if row["is_system"]:
        raise SystemCategoryImmutable
    return row


def list_categories(
    *, access: LedgerAccess, session: Session, status: CategoryStatus
) -> bytes:
    require_minimum_role(access=access, minimum_role="viewer")
    if status not in {"active", "inactive", "all"}:
        raise ValueError("Invalid category status")
    with _transaction(session=session, read_only=True) as connection:
        statement = select(*_PUBLIC_COLUMNS).where(
            Category.ledger_id == access.ledger_id
        )
        if status != "all":
            statement = statement.where(Category.is_active == (status == "active"))
        rows = connection.execute(
            statement.order_by(
                Category.is_active.desc(),
                Category.sort_order,
                func.lower(Category.name),
                Category.id,
            )
        ).mappings()
        body = (
            CategoryListResponse(
                categories=[CategoryResponse.model_validate(dict(row)) for row in rows]
            )
            .model_dump_json()
            .encode("utf-8")
        )
    return body


def create_category(
    *, access: LedgerAccess, session: Session, data: CategoryCreate
) -> bytes:
    require_minimum_role(access=access, minimum_role="editor")
    with _transaction(session=session, read_only=False) as connection:
        _reserved_name(connection, data.name)
        row = (
            connection.execute(
                insert(Category)
                .values(
                    id=uuid4(),
                    ledger_id=access.ledger_id,
                    name=data.name,
                    direction_scope=data.direction_scope,
                    sort_order=data.sort_order,
                    is_active=True,
                    is_system=False,
                )
                .returning(*_PUBLIC_COLUMNS)
            )
            .mappings()
            .one()
        )
        body = (
            CategoryResponse.model_validate(dict(row)).model_dump_json().encode("utf-8")
        )
    return body


def update_category(
    *, access: LedgerAccess, session: Session, category_id: UUID, data: CategoryPatch
) -> bytes:
    require_minimum_role(access=access, minimum_role="editor")
    with _transaction(session=session, read_only=False) as connection:
        row = _target(connection, access, category_id)
        changes = {
            name: getattr(data, name)
            for name in data.model_fields_set
            if getattr(data, name) != row[name]
        }
        if "name" in changes:
            assert data.name is not None
            _reserved_name(connection, data.name)
        if changes:
            row = (
                connection.execute(
                    update(Category)
                    .where(
                        Category.id == category_id,
                        Category.ledger_id == access.ledger_id,
                    )
                    .values(**changes, updated_at=func.statement_timestamp())
                    .returning(*_PUBLIC_COLUMNS)
                )
                .mappings()
                .one()
            )
        body = (
            CategoryResponse.model_validate(dict(row)).model_dump_json().encode("utf-8")
        )
    return body


def deactivate_category(
    *, access: LedgerAccess, session: Session, category_id: UUID
) -> None:
    require_minimum_role(access=access, minimum_role="editor")
    with _transaction(session=session, read_only=False) as connection:
        row = _target(connection, access, category_id)
        if row["is_active"]:
            connection.execute(
                update(Category)
                .where(
                    Category.id == category_id, Category.ledger_id == access.ledger_id
                )
                .values(is_active=False, updated_at=func.statement_timestamp())
            )
