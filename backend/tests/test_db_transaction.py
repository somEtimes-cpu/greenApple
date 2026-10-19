from typing import Literal

import psycopg
import pytest
from sqlalchemy import Connection, Engine, create_engine
from sqlalchemy.exc import DBAPIError, TimeoutError
from sqlalchemy.orm import Session

from app.db.transaction import db_transaction


class Unavailable(Exception):
    pass


@pytest.mark.parametrize("isolation", ["READ COMMITTED", "REPEATABLE READ"])
@pytest.mark.parametrize("read_only", [True, False])
def test_transaction_policy_and_pool_cleanup(
    postgres_engine: Engine,
    isolation: Literal["READ COMMITTED", "REPEATABLE READ"],
    read_only: bool,
) -> None:
    with Session(postgres_engine) as session:
        with db_transaction(
            session=session,
            isolation=isolation,
            read_only=read_only,
            unavailable=Unavailable,
        ) as connection:
            assert connection.exec_driver_sql(
                "SELECT current_setting('transaction_isolation'), "
                "current_setting('transaction_read_only'), "
                "current_setting('TimeZone'), current_setting('lock_timeout'), "
                "current_setting('statement_timeout')"
            ).one() == (
                isolation.lower(),
                "on" if read_only else "off",
                "UTC",
                "5s",
                "10s",
            )
        assert not session.in_transaction()
    with postgres_engine.connect() as connection:
        assert connection.exec_driver_sql("SHOW lock_timeout").scalar_one() == "0"
        assert connection.exec_driver_sql("SHOW statement_timeout").scalar_one() == "0"


@pytest.mark.parametrize(
    "failure",
    [
        TimeoutError("private"),
        DBAPIError(None, None, psycopg.OperationalError("private")),
    ],
)
def test_acquisition_failures_use_the_callers_unavailable_type(
    monkeypatch: pytest.MonkeyPatch, failure: Exception
) -> None:
    def fail(session: Session) -> Connection:
        raise failure

    monkeypatch.setattr(Session, "connection", fail)
    engine = create_engine("sqlite://")
    try:
        with Session(engine) as session, pytest.raises(Unavailable):
            with db_transaction(
                session=session,
                isolation="READ COMMITTED",
                read_only=False,
                unavailable=Unavailable,
            ):
                pytest.fail("An unavailable connection must not run the operation")
        assert not session.in_transaction()
    finally:
        engine.dispose()


def test_autocommit_is_rejected_before_operation(postgres_engine: Engine) -> None:
    engine = postgres_engine.execution_options(isolation_level="AUTOCOMMIT")
    with (
        Session(engine) as session,
        pytest.raises(ValueError, match="database transaction"),
    ):
        with db_transaction(
            session=session,
            isolation="READ COMMITTED",
            read_only=False,
            unavailable=Unavailable,
        ):
            pytest.fail("Autocommit cannot provide the required rollback boundary")
    assert not session.in_transaction()
