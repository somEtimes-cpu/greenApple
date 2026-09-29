from fastapi.testclient import TestClient

from app.auth.settings import AuthSettings
from app.main import create_app


def test_liveness_is_available_without_external_services(
    auth_settings: AuthSettings,
) -> None:
    with TestClient(create_app(auth_settings=auth_settings)) as client:
        response = client.get("/health/live")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    assert response.json() == {"status": "ok"}
