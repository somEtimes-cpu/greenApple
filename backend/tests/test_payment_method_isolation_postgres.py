from uuid import UUID, uuid4

import pytest
from payment_method_support import (
    ensure,
    methods,
    owned_post,
    private_failures,
    snapshot,
    unchanged,
)
from sqlalchemy import Connection, delete, event, select
from test_category_http import HTTPSetup, headers
from test_category_http import category_http_setup as _setup
from test_payment_method_http import payment_path

from app.models import PaymentMethod

category_http_setup = _setup


def private_denial(response: object) -> None:
    import httpx

    ensure(isinstance(response, httpx.Response))
    assert isinstance(response, httpx.Response)
    ensure(
        response.status_code == 404
        and response.json()
        == {"error": {"code": "not_found", "message": "Not found.", "details": {}}}
    )
    ensure(
        response.headers.get("cache-control") == "no-store"
        and "www-authenticate" not in response.headers
    )


@private_failures
def test_exact_lists_and_wrong_ledger_matrix(category_http_setup: HTTPSetup) -> None:
    scenario, pair, client, token_for = category_http_setup
    with methods(scenario) as owned:
        keys: dict[UUID, list[UUID]] = {}
        for actor in (pair.a, pair.b):
            cash = owned.commit_method(
                ledger_id=actor.ledger_id, type="cash", nickname="Z"
            )
            cards = [
                owned.commit_method(
                    ledger_id=actor.ledger_id,
                    type="card",
                    last_four="0012",
                    nickname="Same",
                    network="Visa",
                    institution="Issuer",
                )
                for _ in range(2)
            ]
            inactive = owned.commit_method(
                ledger_id=actor.ledger_id,
                type="card",
                last_four="0001",
                nickname="Same",
                active=False,
            )
            keys[actor.ledger_id] = [cash, *sorted(cards), inactive]
        for own, foreign in ((pair.a, pair.b), (pair.b, pair.a)):
            auth = headers(token_for, own.subject)
            for status, expected in [
                ("active", keys[own.ledger_id][:-1]),
                ("inactive", keys[own.ledger_id][-1:]),
                ("all", keys[own.ledger_id]),
            ]:
                response = client.get(
                    payment_path(own.ledger_id) + "?status=" + status, headers=auth
                )
                ensure(response.status_code == 200)
                ensure(
                    [UUID(row["id"]) for row in response.json()["payment_methods"]]
                    == expected
                )
            for method in ("GET", "POST", "PATCH", "DELETE"):
                before = snapshot(scenario.engine)
                target = payment_path(
                    foreign.ledger_id,
                    keys[foreign.ledger_id][0]
                    if method in {"PATCH", "DELETE"}
                    else None,
                )
                response = client.request(
                    method,
                    target,
                    headers=auth,
                    json={"type": "card", "last_four": "0012"}
                    if method == "POST"
                    else {"active": False}
                    if method == "PATCH"
                    else None,
                )
                private_denial(response)
                unchanged(scenario.engine, before)
            with owned_post(
                owned,
                client,
                own.ledger_id,
                auth,
                data={"type": "card", "last_four": "0012", "nickname": "Same"},
            ) as created:
                ensure(created.status_code == 201)
                key = UUID(created.json()["id"])
            ensure(
                client.patch(
                    payment_path(own.ledger_id, key),
                    headers=auth,
                    json={"nickname": "Changed"},
                ).status_code
                == 200
            )
            ensure(
                client.delete(
                    payment_path(own.ledger_id, key), headers=auth
                ).status_code
                == 204
            )
            ensure(
                client.patch(
                    payment_path(own.ledger_id, key),
                    headers=auth,
                    json={"active": True},
                ).status_code
                == 200
            )


@pytest.mark.parametrize("method", ["PATCH", "DELETE"])
@pytest.mark.parametrize("kind", ["active_card", "inactive_card", "cash"])
@private_failures
def test_foreign_child_matches_missing_and_preserves_complete_state(
    category_http_setup: HTTPSetup, method: str, kind: str
) -> None:
    # This is the actual payload-bearing HTTP caller exercised by privacy controls.
    scenario, pair, client, token_for = category_http_setup
    with methods(scenario) as owned:
        keys = {
            actor.ledger_id: owned.commit_method(
                ledger_id=actor.ledger_id,
                type="cash" if kind == "cash" else "card",
                **(
                    {}
                    if kind == "cash"
                    else {
                        "last_four": "0012",
                        "network": "Visa",
                        "institution": "Issuer",
                    }
                ),
                nickname="Private matching label",
                active=kind != "inactive_card",
            )
            for actor in (pair.a, pair.b)
        }
        for own, foreign in ((pair.a, pair.b), (pair.b, pair.a)):
            auth = headers(token_for, own.subject)
            before = snapshot(scenario.engine)
            foreign_response = client.request(
                method,
                payment_path(own.ledger_id, keys[foreign.ledger_id]),
                headers=auth,
                json={"network": None} if method == "PATCH" else None,
            )
            missing_response = client.request(
                method,
                payment_path(own.ledger_id, uuid4()),
                headers=auth,
                json={"network": None} if method == "PATCH" else None,
            )
            private_denial(foreign_response)
            private_denial(missing_response)
            ensure(
                foreign_response.content == missing_response.content
                and foreign_response.headers == missing_response.headers
            )
            unchanged(scenario.engine, before)


@private_failures
def test_roles_freshness_and_no_resource_query_on_denial(
    category_http_setup: HTTPSetup,
) -> None:
    scenario, pair, client, token_for = category_http_setup
    assert pair.shared_ledger_id is not None
    ledger = pair.shared_ledger_id
    with methods(scenario) as owned:
        key = owned.commit_method(ledger_id=ledger, type="cash")
        viewer = headers(token_for, pair.b.subject)
        editor = headers(token_for, pair.a.subject)
        ensure(client.get(payment_path(ledger), headers=viewer).status_code == 200)
        for verb in ("POST", "PATCH", "DELETE"):
            response = client.request(
                verb,
                payment_path(ledger, "malformed" if verb != "POST" else None)
                + "?bad=value",
                headers=viewer,
                content=b"x" * 4097,
            )
            ensure(response.status_code == 403)
        ensure(
            client.patch(
                payment_path(ledger, key),
                headers=editor,
                json={"nickname": "Renamed", "active": False},
            ).status_code
            == 200
        )
        before = snapshot(scenario.engine)
        with owned_post(
            owned, client, ledger, editor, data={"type": "cash"}
        ) as duplicate:
            ensure(duplicate.status_code == 409)
        unchanged(scenario.engine, before)
        scenario.commit_role_change(
            user_id=pair.a.user_id, ledger_id=ledger, role="viewer"
        )
        ensure(
            client.patch(
                payment_path(ledger, key), headers=editor, json={"active": True}
            ).status_code
            == 403
        )
        scenario.commit_role_change(
            user_id=pair.a.user_id, ledger_id=ledger, role="owner"
        )
        ensure(
            client.patch(
                payment_path(ledger, key), headers=editor, json={"active": True}
            ).status_code
            == 200
        )
        scenario.commit_membership_removal(user_id=pair.a.user_id, ledger_id=ledger)
        resource_queries: list[bool] = []

        def observe(connection: Connection, statement: object, *args: object) -> None:
            table = getattr(statement, "table", None)
            tables = getattr(statement, "get_final_froms", lambda: [table])()
            if any(
                getattr(table, "name", None) == "payment_methods" for table in tables
            ):
                resource_queries.append(True)

        from fastapi import FastAPI

        assert isinstance(client.app, FastAPI)
        engine = client.app.state.provisioning_engine
        event.listen(engine, "before_execute", observe)
        try:
            private_denial(
                client.patch(
                    payment_path(ledger, key), headers=editor, json={"active": True}
                )
            )
        finally:
            event.remove(engine, "before_execute", observe)
        ensure(not resource_queries)


@private_failures
def test_unknown_subject_never_provisions_and_input_cannot_choose_authority(
    category_http_setup: HTTPSetup,
) -> None:
    scenario, pair, client, token_for = category_http_setup
    before = snapshot(scenario.engine)
    unknown = headers(token_for, "synthetic-unknown-" + uuid4().hex)
    private_denial(client.get(payment_path(pair.a.ledger_id), headers=unknown))
    forged = {
        **headers(token_for, pair.a.subject),
        "X-User-ID": str(pair.b.user_id),
        "X-Ledger-ID": str(pair.b.ledger_id),
        "X-Role": "owner",
    }
    private_denial(
        client.post(
            payment_path(pair.b.ledger_id),
            headers=forged,
            json={"ledger_id": str(pair.a.ledger_id), "role": "owner", "type": "cash"},
        )
    )
    unchanged(scenario.engine, before)


@private_failures
def test_real_me_never_initializes_or_repairs_payment_methods(
    category_http_setup: HTTPSetup,
) -> None:
    scenario, pair, client, token_for = category_http_setup
    # Pair supplies an accepted category graph only after /me's real completion.
    actor = scenario.commit_personal_via_me(client, token_for=token_for)
    auth = headers(token_for, actor.subject)
    with methods(scenario) as owned:
        ensure(
            client.get(payment_path(actor.ledger_id), headers=auth).json()
            == {"payment_methods": []}
        )
        cash = owned.commit_method(
            ledger_id=actor.ledger_id, type="cash", nickname="Edited", active=False
        )
        owned.commit_method(
            ledger_id=actor.ledger_id,
            type="card",
            last_four="0012",
            nickname="Edited",
            active=False,
        )
        before = snapshot(scenario.engine)
        for _ in range(2):
            ensure(client.get("/api/v1/me", headers=auth).status_code == 200)
            unchanged(scenario.engine, before)
        with scenario.engine.begin() as connection:
            connection.execute(delete(PaymentMethod).where(PaymentMethod.id == cash))
        before = snapshot(scenario.engine)
        ensure(client.get("/api/v1/me", headers=auth).status_code == 200)
        unchanged(scenario.engine, before)


@private_failures
def test_twenty_first_logins_create_no_payment_rows(
    category_http_setup: HTTPSetup,
) -> None:
    scenario, _, client, token_for = category_http_setup
    for _ in range(20):
        scenario.commit_personal_via_me(client, token_for=token_for)
    with scenario.engine.connect() as observer:
        ensure(not list(observer.execute(select(PaymentMethod))))
