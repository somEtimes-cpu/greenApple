"""Every route declares its authorization; a new unguarded route fails here."""

from collections.abc import Callable, Iterator, Sequence
from inspect import getclosurevars
from typing import Any

from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute
from starlette.routing import BaseRoute

from app.auth.http import get_external_identity
from app.auth.ledger_http import require_ledger_role
from app.main import create_app

LEDGER_PREFIX = "/api/v1/ledgers/{ledger_id}"
UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
# Reviewed exceptions. Adding a route to any of these sets is a security decision.
PUBLIC = {("GET", "/health/live"), ("GET", "/healthz")}
IDENTITY_ONLY = {
    ("GET", "/api/v1/me"),
    ("DELETE", "/api/v1/me"),
    ("POST", "/api/v1/me/mfa"),
}
# Any member may leave a ledger; removing someone else is checked in the service.
VIEWER_WRITES = {("DELETE", f"{LEDGER_PREFIX}/members/{{user_id}}")}
_ROLE_DEPENDENCY = require_ledger_role("viewer").__qualname__


def _api_routes(routes: Sequence[BaseRoute]) -> Iterator[APIRoute]:
    for route in routes:
        if isinstance(route, APIRoute):
            yield route
        elif (router := getattr(route, "original_router", None)) is not None:
            yield from _api_routes(router.routes)


def _dependency_calls(dependant: Dependant) -> Iterator[Callable[..., Any]]:
    for dependency in dependant.dependencies:
        if dependency.call is not None:
            yield dependency.call
        yield from _dependency_calls(dependency)


def _minimum_role(calls: Sequence[Callable[..., Any]]) -> str | None:
    roles = {
        getclosurevars(call).nonlocals["minimum_role"]
        for call in calls
        if getattr(call, "__qualname__", None) == _ROLE_DEPENDENCY
    }
    assert len(roles) <= 1
    return next(iter(roles), None)


def test_every_route_declares_its_authorization() -> None:
    app = create_app()
    operations = {
        (method, route.path): list(_dependency_calls(route.dependant))
        for route in _api_routes(app.routes)
        for method in route.methods or ()
    }
    # The traversal must see exactly the published API, or the checks prove nothing.
    assert set(operations) == {
        (method.upper(), path)
        for path, item in app.openapi()["paths"].items()
        for method in item
    }
    unguarded = set()
    for (method, path), calls in operations.items():
        role = _minimum_role(calls)
        if path.startswith("/api/v1/ledgers/"):
            assert path.startswith(LEDGER_PREFIX), path
            assert role is not None, f"{method} {path} lacks require_ledger_role"
            if method in UNSAFE_METHODS and role == "viewer":
                assert (method, path) in VIEWER_WRITES, f"{method} {path} allows viewer"
            continue
        assert role is None
        unguarded.add((method, path))
        if (method, path) not in PUBLIC:
            assert get_external_identity in calls, f"{method} {path} is unauthenticated"
    assert unguarded == PUBLIC | IDENTITY_ONLY
    assert VIEWER_WRITES <= set(operations)
