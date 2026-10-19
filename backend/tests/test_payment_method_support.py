from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from uuid import UUID

import httpx
import pytest
from conftest import SigningKey
from fastapi.testclient import TestClient
from payment_method_support import (
    PrivateFailure,
    ensure,
    methods,
    owned_post,
    private_failures,
    snapshot,
    unchanged,
)
from pydantic import SecretStr
from sqlalchemy import Engine, func, select
from tenant_support import TenantScenario
from test_category_http import HTTPSetup, headers
from test_category_http import category_http_setup as _setup
from test_payment_method_schema_postgres import owned_database

from app.auth.settings import AuthSettings
from app.main import create_app
from app.models import PaymentMethod
from app.payment_methods import service as payment_method_service
from app.provisioning.settings import ProvisioningSettings

category_http_setup = _setup


@pytest.fixture
def ambiguity_setup(
    postgres_engine: Engine,
    auth_settings: AuthSettings,
    signing_keys: list[SigningKey],
    token_for: Callable[..., str],
) -> Iterator[HTTPSetup]:
    # Own this database. Ambiguous candidates stay intact, independently verified,
    # until this fixture removes exactly the database it actually created.
    with owned_database(postgres_engine) as engine:
        from conftest import migration_config

        from alembic import command

        command.upgrade(migration_config(engine), "head")
        scenario = TenantScenario(engine)
        app = create_app(
            auth_settings=auth_settings,
            provisioning_settings=ProvisioningSettings(
                database_url=SecretStr(
                    engine.url.render_as_string(hide_password=False)
                ),
                default_ledger_timezone="UTC",
            ),
            auth_transport=httpx.MockTransport(
                lambda _: httpx.Response(200, json={"keys": [signing_keys[0].jwk()]})
            ),
        )
        try:
            with TestClient(app) as client:
                yield scenario, scenario.commit_pair(), client, token_for
        finally:
            scenario._close()


@private_failures
def test_creation_witness_receipt_and_exact_cleanup(
    category_http_setup: HTTPSetup,
) -> None:
    scenario, pair, client, token_for = category_http_setup
    original = getattr(payment_method_service, "uuid4")
    before_hooks = list(client.event_hooks["response"])
    with methods(scenario) as owned:
        independent = owned.commit_method(
            ledger_id=pair.a.ledger_id, type="card", last_four="0012", nickname="Same"
        )
        with owned_post(
            owned,
            client,
            pair.a.ledger_id,
            headers(token_for, pair.a.subject),
            data={"type": "card", "last_four": "0012", "nickname": "  Same  "},
        ) as response:
            ensure(response.status_code == 201)
            created = UUID(response.json()["id"])
            ensure(created != independent)
        ensure(set(owned._ids) == {independent, created})
        ensure(getattr(payment_method_service, "uuid4") is original)
        ensure(client.event_hooks["response"] == before_hooks)
    with scenario.engine.connect() as observer:
        ensure(
            not list(
                observer.execute(
                    select(PaymentMethod).where(
                        PaymentMethod.ledger_id == pair.a.ledger_id
                    )
                )
            )
        )


@private_failures
def test_cash_conflict_never_adopts_another_operations_row(
    category_http_setup: HTTPSetup,
) -> None:
    scenario, pair, client, token_for = category_http_setup
    with methods(scenario) as independent, methods(scenario) as rejected:
        independent.commit_method(ledger_id=pair.a.ledger_id, type="cash", active=False)
        before = snapshot(scenario.engine)
        with owned_post(
            rejected,
            client,
            pair.a.ledger_id,
            headers(token_for, pair.a.subject),
            data={"type": "cash"},
        ) as response:
            ensure(response.status_code == 409)
        ensure(not rejected._ids)
        unchanged(scenario.engine, before)


@pytest.mark.parametrize(
    "mode", ["same", "foreign", "missing", "malformed", "no_witness", "concurrent"]
)
@private_failures
def test_untrustworthy_success_does_not_adopt_identical_or_foreign_row(
    ambiguity_setup: HTTPSetup, mode: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenario, pair, client, token_for = ambiguity_setup
    with methods(scenario) as independent, methods(scenario) as attempted:
        other = independent.commit_method(
            ledger_id=pair.b.ledger_id if mode == "foreign" else pair.a.ledger_id,
            type="card",
            last_four="0012",
            nickname="Same",
        )
        hooks = list(client.event_hooks["response"])
        processing = False

        def corrupt(response: httpx.Response) -> None:
            nonlocal other, processing
            if processing:
                return
            if response.status_code == 201:
                if mode == "concurrent":
                    processing = True
                    with owned_post(
                        independent,
                        client,
                        pair.a.ledger_id,
                        headers(token_for, pair.a.subject),
                        data={"type": "card", "last_four": "0012", "nickname": "Same"},
                    ) as competitor:
                        ensure(competitor.status_code == 201)
                        other = UUID(competitor.json()["id"])
                response.read()
                data = response.json()
                if mode == "missing":
                    del data["id"]
                else:
                    data["id"] = "malformed" if mode == "malformed" else str(other)
                import json

                response._content = json.dumps(data).encode()

        if mode != "no_witness":
            client.event_hooks["response"].append(corrupt)
        try:
            with monkeypatch.context() as patch:
                if mode == "no_witness":
                    from payment_method_support import _operation

                    real = client.post

                    def uncorrelated(*args: Any, **kwargs: Any) -> httpx.Response:
                        token = _operation.set(None)
                        try:
                            result: httpx.Response = real(*args, **kwargs)
                            return result
                        finally:
                            _operation.reset(token)

                    patch.setattr(client, "post", uncorrelated)
                with pytest.raises(PrivateFailure):
                    with owned_post(
                        attempted,
                        client,
                        pair.a.ledger_id,
                        headers(token_for, pair.a.subject),
                        data={"type": "card", "last_four": "0012", "nickname": "Same"},
                    ):
                        pass
            ensure(not attempted._ids)
            with scenario.engine.connect() as observer:
                ensure(
                    observer.scalar(select(func.count()).select_from(PaymentMethod))
                    == (3 if mode == "concurrent" else 2)
                )
                ensure(
                    observer.scalar(
                        select(PaymentMethod.id).where(PaymentMethod.id == other)
                    )
                    == other
                )
        finally:
            if mode != "no_witness":
                client.event_hooks["response"].remove(corrupt)
        ensure(client.event_hooks["response"] == hooks)


@private_failures
def test_lost_outer_response_uses_completed_receipt_and_witness(
    category_http_setup: HTTPSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenario, pair, client, token_for = category_http_setup
    real = client.post

    def lost(*args: Any, **kwargs: Any) -> httpx.Response:
        real(*args, **kwargs)
        raise RuntimeError("Lost response")

    with methods(scenario) as owned:
        with monkeypatch.context() as patch:
            patch.setattr(client, "post", lost)
            with pytest.raises(RuntimeError, match="Lost response"):
                with owned_post(
                    owned,
                    client,
                    pair.a.ledger_id,
                    headers(token_for, pair.a.subject),
                    data={"type": "card", "last_four": "0012", "nickname": "  Same  "},
                ):
                    pass
        ensure(len(owned._ids) == 1)


@private_failures
def test_concurrent_identical_cards_have_independent_witnesses(
    category_http_setup: HTTPSetup,
) -> None:
    scenario, pair, client, token_for = category_http_setup
    auth = headers(token_for, pair.a.subject)
    with methods(scenario) as first, methods(scenario) as second:

        def create(owned: Any) -> None:
            with owned_post(
                owned,
                client,
                pair.a.ledger_id,
                auth,
                data={"type": "card", "last_four": "0012", "nickname": "Same"},
            ) as response:
                ensure(response.status_code == 201)

        with ThreadPoolExecutor(max_workers=2) as workers:
            futures = [workers.submit(create, owned) for owned in (first, second)]
            for future in futures:
                future.result(timeout=10)
        ensure(len(first._ids) == len(second._ids) == 1 and first._ids != second._ids)
