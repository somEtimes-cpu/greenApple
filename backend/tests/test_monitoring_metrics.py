from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.responses import Response
from fastapi.testclient import TestClient
from starlette.routing import Match

from app.main import create_app


def test_counter_counts_5xx_once_and_hides_request_data() -> None:
    app = create_app()

    @app.get("/synthetic/{status}")
    def respond(status: int) -> Response:
        if status == 500:
            raise RuntimeError("private-sentinel 99.99")
        if status == 503:
            raise HTTPException(503, "private-sentinel")
        return Response(status_code=status)

    client = TestClient(app, raise_server_exceptions=False)
    first = client.get("/internal/metrics/errors").json()
    for status in (200, 400, 404, 500, 503, 599):
        assert (
            client.get(f"/synthetic/{status}?secret=private-sentinel").status_code
            == status
        )
    response = client.get("/internal/metrics/errors")
    assert response.json() == {"process": first["process"], "count": 3}
    assert response.headers["cache-control"] == "no-store"
    assert "private" not in response.text
    assert client.get("/internal/metrics/errors").json() == response.json()
    assert client.post("/internal/metrics/errors").status_code == 405
    restarted = TestClient(create_app()).get("/internal/metrics/errors").json()
    assert restarted["count"] == 0 and restarted["process"] != first["process"]


@pytest.mark.parametrize(
    "path",
    [
        "/internal/metrics/errors",
        "/api/internal/metrics/errors",
        "/api/v1/internal/metrics/errors",
    ],
)
def test_metrics_are_not_a_public_router_or_openapi_route(path: str) -> None:
    app = create_app()
    assert path not in app.openapi()["paths"]
    scope = {"type": "http", "path": path, "method": "GET", "root_path": ""}
    assert all(route.matches(scope)[0] == Match.NONE for route in app.router.routes)
    if path.startswith("/api/"):
        assert TestClient(app).get(path).status_code == 404


def test_proxy_blocks_internal_metrics_and_frontend_rewrites_only_api() -> None:
    root = Path(__file__).parents[2]
    caddy = (root / "deploy/Caddyfile").read_text()
    assert "@internal path /internal /internal/* /api/internal /api/internal/*" in caddy
    assert "handle @internal {\n\t\trespond 404\n\t}" in caddy
    assert caddy.index("handle @internal") < caddy.index("handle /api/*")
    assert "reverse_proxy backend:8000" in caddy
    assert 'source: "/api/v1/:path*"' in (root / "frontend/next.config.ts").read_text()
