"""Child-only deliberate failures on real payment paths; never live credentials."""

import json
import logging
import os
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import payment_method_support as support
import test_payment_method_isolation_postgres as isolation
from _pytest.logging import LogCaptureHandler
from sqlalchemy import select, update

from app.models import PaymentMethod
from app.payment_methods.contracts import PaymentMethodResponse


def save_secrets(values: list[str]) -> None:
    Path(os.environ["PEI_PAYMENT_SECRETS"]).write_text(json.dumps(values))


def letters() -> str:
    return uuid4().hex.translate(str.maketrans("0123456789", "abcdefghij"))


def install(setup: Any, monkeypatch: Any) -> None:
    scenario, _, _, _ = setup
    real = support.Methods.commit_method

    def create(owned: Any, **metadata: Any) -> UUID:
        metadata["nickname"] = "private-" + letters()
        if metadata["type"] == "card":
            metadata["last_four"] = f"{uuid4().int % 10000:04d}"
            metadata["network"] = "private-" + letters()[:12]
            metadata["institution"] = "private-" + letters()
        return real(owned, **metadata)

    monkeypatch.setattr(support.Methods, "commit_method", create)
    original = getattr(isolation, "unchanged")

    def mutate(before: support.PrivateSnapshot) -> None:
        secrets = [
            str(value)
            for table in before.rows
            for row in table
            for value in row
            if isinstance(value, UUID)
        ]
        # All metadata columns from the payment snapshot remain in the comparison.
        secrets.extend(
            value
            for row in before.rows[-1]
            for name, value in zip(PaymentMethod.__table__.c.keys(), row, strict=True)
            if name in {"last_four", "nickname", "network", "institution"}
            and isinstance(value, str)
        )
        with scenario.engine.begin() as connection:
            key = connection.scalar(select(PaymentMethod.id).order_by(PaymentMethod.id))
            support.ensure(key is not None)
            connection.execute(
                update(PaymentMethod)
                .where(PaymentMethod.id == key)
                .values(active=~PaymentMethod.active)
            )
        save_secrets(secrets)

    def changed_then_check(engine: Any, before: support.PrivateSnapshot) -> None:
        mutate(before)
        original(engine, before)

    monkeypatch.setattr(isolation, "unchanged", changed_then_check)


@support.private_failures
def direct(setup: Any) -> None:
    scenario, pair, _, _ = setup
    with support.methods(scenario) as owned:
        key = owned.commit_method(
            ledger_id=pair.b.ledger_id,
            type="card",
            last_four=f"{uuid4().int % 10000:04d}",
            nickname="private-" + letters(),
        )
        before = support.snapshot(scenario.engine)
        secrets = [str(pair.b.user_id), str(pair.b.ledger_id), str(key)]
        secrets.extend(
            value
            for row in before.rows[-1]
            for name, value in zip(PaymentMethod.__table__.c.keys(), row, strict=True)
            if name in {"last_four", "nickname", "network", "institution"}
            and isinstance(value, str)
        )
        save_secrets(secrets)
        print("SNAPSHOT_REPR", repr(before))
        with scenario.engine.begin() as connection:
            connection.execute(
                update(PaymentMethod)
                .where(PaymentMethod.id == key)
                .values(active=False)
            )
        support.unchanged(scenario.engine, before)


def ensure_private(samples: list[str], forbidden: list[str]) -> None:
    if any(secret in sample for sample in samples for secret in forbidden):
        for handler in logging.getLogger().handlers:
            if isinstance(handler, LogCaptureHandler):
                handler.clear()
        support.ensure(False)


@support.private_failures
def ancillary(setup: Any, monkeypatch: Any, channel: str, caplog: Any) -> None:
    scenario, pair, client, token_for = setup
    label = "private-" + letters()
    digits = f"{uuid4().int % 10000:04d}"
    rejected = "".join(str(uuid4().int % 10) for _ in range(16))
    token = token_for(subject=pair.a.subject)
    auth = {"Authorization": "Bearer " + token}
    secrets = [
        str(pair.b.user_id),
        str(pair.b.ledger_id),
        label,
        digits,
        rejected,
        token,
    ]
    save_secrets(secrets)
    if channel in {"log", "scanner"}:
        logging.getLogger("payment-privacy-control").warning(label + rejected + token)
        ensure_private([caplog.text], secrets)
        support.ensure(False)
    if channel == "malformed":

        def corrupt(response: Any) -> None:
            if response.status_code == 201:
                response.read()
                response._content = json.dumps(
                    {"id": str(pair.b.user_id), "private": label + rejected}
                ).encode()

        client.event_hooks["response"].append(corrupt)
        try:
            with support.methods(scenario) as owned:
                with support.owned_post(
                    owned,
                    client,
                    pair.a.ledger_id,
                    auth,
                    data={"type": "card", "last_four": digits, "nickname": label},
                ):
                    pass
        finally:
            client.event_hooks["response"].remove(corrupt)
    else:
        real = PaymentMethodResponse.model_validate

        def materialize(*args: Any, **kwargs: Any) -> PaymentMethodResponse:
            witness = support._operation.get()
            support.ensure(witness is not None)
            assert witness is not None
            support.ensure(set(witness.__slots__) == {"key", "allocations", "inserts"})
            support.ensure(witness.allocations == witness.inserts == 1)
            ensure_private([repr(witness)], secrets)
            if channel == "witness":
                raise RuntimeError(label + rejected + token)
            result: PaymentMethodResponse = real(*args, **kwargs)
            return result

        monkeypatch.setattr(PaymentMethodResponse, "model_validate", materialize)
        if channel == "commit":
            real_commit = client.app.state.provisioning_engine.dialect.do_commit

            def commit(connection: Any) -> None:
                witness = support._operation.get()
                if witness is not None and witness.inserts:
                    real_commit(connection)
                    import psycopg
                    from sqlalchemy.exc import DBAPIError

                    raise DBAPIError(
                        None,
                        None,
                        psycopg.OperationalError(label + rejected + token),
                        connection_invalidated=True,
                    )
                real_commit(connection)

            monkeypatch.setattr(
                client.app.state.provisioning_engine.dialect, "do_commit", commit
            )
        with support.methods(scenario) as owned:
            with support.owned_post(
                owned,
                client,
                pair.a.ledger_id,
                auth,
                data={"type": "card", "last_four": digits, "nickname": label},
            ):
                pass
    support.ensure(False)
