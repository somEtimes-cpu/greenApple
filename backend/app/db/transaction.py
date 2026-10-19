"""Transaction ownership and transient failure handling for scoped services."""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Literal

import psycopg
from sqlalchemy import Connection
from sqlalchemy.exc import DBAPIError, TimeoutError
from sqlalchemy.orm import Session

from app.db.errors import database_unavailable


@contextmanager
def db_transaction(
    *,
    session: Session,
    isolation: Literal["READ COMMITTED", "REPEATABLE READ"],
    read_only: bool,
    unavailable: type[Exception],
    utc: bool = True,
) -> Iterator[Connection]:
    """Own commit/rollback without touching caller work; auth inherits engine UTC."""
    if isolation not in {"READ COMMITTED", "REPEATABLE READ"}:
        raise ValueError("Invalid database transaction isolation")
    if (
        not session.is_active
        or session.in_transaction()
        or session.new
        or session.dirty
        or session.deleted
    ):
        raise ValueError("Database operations require an inactive, clean session")
    bind = session.get_bind()
    if isinstance(bind, Connection) and bind.in_transaction():
        raise ValueError("Database operations require an inactive bound connection")
    acquiring = False
    try:
        with session.begin():
            acquiring = True
            connection = session.connection()
            acquiring = False
            driver = connection.connection.driver_connection
            # A logical BEGIN cannot provide rollback when the driver autocommits.
            if (
                connection.dialect.name != "postgresql"
                or connection.dialect.driver != "psycopg"
                or not isinstance(driver, psycopg.Connection)
                or driver.autocommit
            ):
                raise ValueError(
                    "Database operations require PostgreSQL database transactions"
                )
            mode = "READ ONLY" if read_only else "READ WRITE"
            connection.exec_driver_sql(
                f"SET TRANSACTION ISOLATION LEVEL {isolation}, {mode}"
            )
            if utc:
                connection.exec_driver_sql("SET LOCAL TIME ZONE 'UTC'")
            connection.exec_driver_sql("SET LOCAL lock_timeout = '5s'")
            connection.exec_driver_sql("SET LOCAL statement_timeout = '10s'")
            yield connection
    except TimeoutError:
        if acquiring:
            raise unavailable from None
        raise
    except DBAPIError as error:
        if database_unavailable(error, during_acquisition=acquiring):
            raise unavailable from None
        raise
