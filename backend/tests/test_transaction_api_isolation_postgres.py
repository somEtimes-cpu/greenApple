from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import update
from tenant_support import assert_no_foreign_ids, auth_headers
from test_transaction_api_http import call, path
from test_transaction_api_writes_postgres import audits, data, parent
from transaction_api_support import AggregateSetup, snapshot_aggregate_database
from transaction_support import ensure, private_transaction_failures

from app.models import Category

pytest_plugins = ["transaction_support", "transaction_api_support"]


def created(setup: AggregateSetup, actor: str = "a", **changes: Any) -> UUID:
    response = call(
        setup,
        "POST",
        actor=actor,
        json=data(setup, actor, **changes).model_dump(mode="json"),
    )
    ensure(response.status_code == 201)
    return UUID(response.json()["id"])


@pytest.mark.parametrize("actor", ["a", "b"])
@pytest.mark.parametrize("operation", ["list", "create", "detail", "patch", "void"])
@private_transaction_failures
def test_transaction_http_tenant_matrix(
    transaction_api_setup: AggregateSetup, actor: str, operation: str
) -> None:
    setup = transaction_api_setup
    other = "b" if actor == "a" else "a"
    own, foreign = created(setup, actor), created(setup, other)
    tenant, stranger = (
        (setup.pair.a, setup.pair.b) if actor == "a" else (setup.pair.b, setup.pair.a)
    )
    method = (
        "POST"
        if operation in {"create", "void"}
        else "PATCH"
        if operation == "patch"
        else "GET"
    )
    key = own if operation in {"detail", "patch", "void"} else None
    kwargs: dict[str, Any] = (
        {"json": data(setup, actor).model_dump(mode="json")}
        if operation == "create"
        else {"json": {"notes": "Private tenant HTTP edit"}}
        if operation == "patch"
        else {}
    )
    response = call(
        setup, method, actor=actor, key=key, void=operation == "void", **kwargs
    )
    ensure(response.status_code == (201 if operation == "create" else 200))
    assert_no_foreign_ids(
        response.json(),
        forbidden=(
            stranger.user_id,
            stranger.ledger_id,
            foreign,
            *setup.categories[other],
        ),
    )
    before = snapshot_aggregate_database(setup.engine)
    response = call(
        setup,
        method,
        actor=actor,
        ledger_id=stranger.ledger_id,
        key=foreign if key else None,
        void=operation == "void",
        **kwargs,
    )
    ensure(
        response.status_code == 404
        and response.json()
        == {"error": {"code": "not_found", "message": "Not found.", "details": {}}}
    )
    ensure(snapshot_aggregate_database(setup.engine) == before)
    if operation == "list":
        ensure(
            [UUID(row["id"]) for row in call(setup, actor=actor).json()["transactions"]]
            == [own]
        )


@pytest.mark.parametrize("actor", ["a", "b"])
@pytest.mark.parametrize("state", ["confirmed", "voided", "legacy", "inactive_payment"])
@pytest.mark.parametrize("operation", ["detail", "patch", "void"])
@private_transaction_failures
def test_foreign_parent_matches_missing_in_own_ledger(
    transaction_api_setup: AggregateSetup, actor: str, state: str, operation: str
) -> None:
    setup = transaction_api_setup
    other = "b" if actor == "a" else "a"
    stranger = setup.pair.b if other == "b" else setup.pair.a
    if state == "legacy":
        key = setup.commit_parent(other)
    else:
        method_id = setup.payments.commit_method(
            ledger_id=stranger.ledger_id, type="cash"
        )
        key = created(setup, other, payment_method_id=method_id)
        if state == "voided":
            call(setup, "POST", actor=other, key=key, void=True)
        if state == "inactive_payment":
            from app.models import PaymentMethod

            with setup.engine.begin() as connection:
                connection.execute(
                    update(PaymentMethod)
                    .where(PaymentMethod.id == method_id)
                    .values(active=False)
                )
    before = snapshot_aggregate_database(setup.engine)
    responses = []
    extra: dict[str, Any] = (
        {"json": {"notes": "Private denied foreign edit"}}
        if operation == "patch"
        else {}
    )
    for target in (key, uuid4()):
        responses.append(
            call(
                setup,
                "PATCH"
                if operation == "patch"
                else "POST"
                if operation == "void"
                else "GET",
                actor=actor,
                key=target,
                void=operation == "void",
                **extra,
            )
        )
    ensure(
        all(response.status_code == 404 for response in responses)
        and responses[0].content == responses[1].content
    )
    ensure(snapshot_aggregate_database(setup.engine) == before)


@pytest.mark.parametrize("actor", ["a", "b"])
@pytest.mark.parametrize(
    "kind",
    [
        "cash",
        "card",
        "inactive_cash",
        "inactive_card",
        "category",
        "inactive_category",
        "fallback",
    ],
)
@pytest.mark.parametrize("operation", ["create", "patch"])
@private_transaction_failures
def test_transaction_foreign_child_is_private(
    transaction_api_setup: AggregateSetup, actor: str, kind: str, operation: str
) -> None:
    setup = transaction_api_setup
    other = "b" if actor == "a" else "a"
    stranger = setup.pair.b if other == "b" else setup.pair.a
    key = created(setup, actor) if operation == "patch" else None
    if kind in {"category", "inactive_category", "fallback"}:
        foreign = setup.categories[other][3 if kind == "fallback" else 0]
        if kind == "inactive_category":
            with setup.engine.begin() as connection:
                connection.execute(
                    update(Category)
                    .where(Category.id == foreign)
                    .values(is_active=False)
                )
    else:
        foreign = setup.payments.commit_method(
            ledger_id=stranger.ledger_id,
            type="card" if "card" in kind else "cash",
            active=not kind.startswith("inactive"),
            **({"last_four": "7391"} if "card" in kind else {}),
        )
    before = snapshot_aggregate_database(setup.engine)
    responses = []
    for target in (foreign, uuid4()):
        desired = (
            data(setup, actor).model_dump(mode="json")
            if operation == "create"
            else {"notes": "Private pre-denial note"}
        )
        if "category" in kind or kind == "fallback":
            desired["allocations"] = [{"category_id": str(target), "amount": "12"}]
        else:
            desired["payment_method_id"] = str(target)
        responses.append(
            call(
                setup,
                "POST" if operation == "create" else "PATCH",
                actor=actor,
                key=key,
                json=desired,
            )
        )
    ensure(
        all(response.status_code == 404 for response in responses)
        and responses[0].content == responses[1].content
    )
    ensure(snapshot_aggregate_database(setup.engine) == before)


@private_transaction_failures
def test_real_routes_use_fresh_shared_roles_and_preserve_history_on_removal(
    transaction_api_setup: AggregateSetup,
) -> None:
    setup = transaction_api_setup
    shared = setup.pair.shared_ledger_id
    assert shared is not None
    headers = auth_headers(setup.token_for(subject=setup.pair.b.subject))
    for role in ("viewer", "editor", "owner", "viewer"):
        setup.scenario.commit_role_change(
            user_id=setup.pair.b.user_id, ledger_id=shared, role=role
        )
        own_response = call(
            setup,
            "POST",
            ledger_id=shared,
            json=data(setup, "shared").model_dump(mode="json"),
        )
        ensure(own_response.status_code == 201)
        key = UUID(own_response.json()["id"])
        before = snapshot_aggregate_database(setup.engine)
        ensure(
            call(setup, actor="b", ledger_id=shared, headers=headers).status_code == 200
        )
        ensure(
            call(
                setup, actor="b", ledger_id=shared, headers=headers, key=key
            ).status_code
            == 200
        )
        response = call(
            setup,
            "POST",
            actor="b",
            ledger_id=shared,
            headers=headers,
            json=data(setup, "shared").model_dump(mode="json"),
        )
        ensure(response.status_code == (403 if role == "viewer" else 201))
        for method, void, payload in (
            ("PATCH", False, {"notes": "Private shared role edit"}),
            ("POST", True, None),
        ):
            extra: dict[str, Any] = {"json": payload} if payload is not None else {}
            response = call(
                setup,
                method,
                actor="b",
                ledger_id=shared,
                headers=headers,
                key=key,
                void=void,
                **extra,
            )
            ensure(response.status_code == (403 if role == "viewer" else 200))
        if role == "viewer":
            ensure(snapshot_aggregate_database(setup.engine) == before)
    history = snapshot_aggregate_database(setup.engine)
    setup.scenario.commit_membership_removal(
        user_id=setup.pair.b.user_id, ledger_id=shared
    )
    after_removal = snapshot_aggregate_database(setup.engine)
    ensure(
        history.rows[:2] == after_removal.rows[:2]
        and history.rows[3:] == after_removal.rows[3:]
    )
    ensure(call(setup, actor="b", ledger_id=shared, headers=headers).status_code == 404)
    ensure(
        call(
            setup,
            "POST",
            actor="b",
            ledger_id=shared,
            headers=headers,
            json=data(setup, "shared").model_dump(mode="json"),
        ).status_code
        == 404
    )
    ensure(snapshot_aggregate_database(setup.engine) == after_removal)
    for method, void in (("GET", False), ("PATCH", False), ("POST", True)):
        extra = (
            {"json": {"notes": "Private removed-member edit"}}
            if method == "PATCH"
            else {}
        )
        ensure(
            call(
                setup,
                method,
                actor="b",
                ledger_id=shared,
                headers=headers,
                key=key,
                void=void,
                **extra,
            ).status_code
            == 404
        )
    ensure(snapshot_aggregate_database(setup.engine) == after_removal)


@private_transaction_failures
def test_body_headers_query_and_jwt_metadata_never_supply_authority(
    transaction_api_setup: AggregateSetup, request: pytest.FixtureRequest
) -> None:
    setup = transaction_api_setup
    shared = setup.pair.shared_ledger_id
    assert shared is not None
    token = request.getfixturevalue("signing_keys")[0].token(
        {
            **request.getfixturevalue("claims"),
            "sub": setup.pair.b.subject,
            "user_metadata": {
                "user_id": str(setup.pair.a.user_id),
                "ledger_id": str(setup.pair.a.ledger_id),
                "role": "owner",
            },
        }
    )
    correlation_hint = str(uuid4())
    headers = {
        **auth_headers(token),
        "X-User-ID": str(setup.pair.a.user_id),
        "X-Ledger-ID": str(setup.pair.a.ledger_id),
        "X-Role": "owner",
        "X-Request-ID": correlation_hint,
    }
    before = snapshot_aggregate_database(setup.engine)
    ensure(
        call(
            setup,
            "POST",
            actor="b",
            ledger_id=shared,
            headers=headers,
            json=data(setup, "shared").model_dump(mode="json"),
        ).status_code
        == 403
    )
    ensure(snapshot_aggregate_database(setup.engine) == before)
    setup.scenario.commit_role_change(
        user_id=setup.pair.b.user_id, ledger_id=shared, role="editor"
    )
    response = call(
        setup,
        "POST",
        actor="b",
        ledger_id=shared,
        headers=headers,
        json=data(setup, "shared").model_dump(mode="json"),
    )
    ensure(response.status_code == 201)
    key = UUID(response.json()["id"])
    ensure(
        parent(setup, key)["created_by_user_id"] == setup.pair.b.user_id
        and parent(setup, key)["ledger_id"] == shared
    )
    ensure(
        audits(setup, key)[0]["user_id"] == setup.pair.b.user_id
        and audits(setup, key)[0]["request_id"] != correlation_hint
    )
    before = snapshot_aggregate_database(setup.engine)
    for field in ("user_id", "ledger_id", "role", "status"):
        raw = {**data(setup, "shared").model_dump(mode="json"), field: "owner"}
        ensure(
            call(
                setup, "POST", actor="b", ledger_id=shared, headers=headers, json=raw
            ).status_code
            == 422
        )
        response = setup.client.get(
            path(setup, ledger_id=shared) + "?" + field + "=owner", headers=headers
        )
        ensure(response.status_code == 422)
    ensure(snapshot_aggregate_database(setup.engine) == before)
