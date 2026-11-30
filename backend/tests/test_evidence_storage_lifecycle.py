import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event

from app.auth.settings import AuthSettings
from app.main import create_app
from app.storage import EvidenceStorageUnavailable
from app.storage.memory import MemoryEvidenceStorage
from app.storage.settings import EvidenceStorageSettings


class TrackingStorage(MemoryEvidenceStorage):
    closed = False

    async def aclose(self) -> None:
        self.closed = True


def test_unconfigured_storage_does_not_change_liveness(
    auth_settings: AuthSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("S3_ENDPOINT_URL", raising=False)
    app = create_app(auth_settings=auth_settings)
    with TestClient(app) as client:
        assert app.state.evidence_storage is None
        assert client.get("/health/live").status_code == 200


def test_configured_storage_is_available_and_closed(
    auth_settings: AuthSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name, value in {
        "S3_ENDPOINT_URL": "http://minio:9000",
        "S3_BUCKET": "greenapple-evidence",
        "S3_ACCESS_KEY_ID": "synthetic",
        "S3_SECRET_ACCESS_KEY": "synthetic",
    }.items():
        monkeypatch.setenv(name, value)
    fake = TrackingStorage()

    async def open_storage(settings: EvidenceStorageSettings) -> TrackingStorage:
        assert settings.bucket == "greenapple-evidence"
        return fake

    monkeypatch.setattr("app.main.S3EvidenceStorage.open", open_storage)
    app = create_app(auth_settings=auth_settings)
    with TestClient(app):
        assert app.state.evidence_storage is fake and not fake.closed
    assert fake.closed


@pytest.mark.parametrize("close_fails", [False, True])
def test_storage_failure_always_disposes_database_engine(
    auth_settings: AuthSettings, monkeypatch: pytest.MonkeyPatch, close_fails: bool
) -> None:
    monkeypatch.setenv("S3_ENDPOINT_URL", "http://minio:9000")
    engine = create_engine("sqlite://")
    disposed: list[bool] = []
    event.listen(engine, "engine_disposed", lambda _: disposed.append(True))
    monkeypatch.setattr("app.main.make_engine", lambda _: engine)

    async def failing_close() -> None:
        raise EvidenceStorageUnavailable

    async def open_storage(settings: EvidenceStorageSettings) -> TrackingStorage:
        if not close_fails:
            raise EvidenceStorageUnavailable
        fake = TrackingStorage()
        monkeypatch.setattr(fake, "aclose", failing_close)
        return fake

    monkeypatch.setattr("app.main.S3EvidenceStorage.open", open_storage)
    monkeypatch.setenv("S3_BUCKET", "greenapple-evidence")
    monkeypatch.setenv("S3_ACCESS_KEY_ID", "synthetic")
    monkeypatch.setenv("S3_SECRET_ACCESS_KEY", "synthetic")
    with pytest.raises(EvidenceStorageUnavailable):
        with TestClient(create_app(auth_settings=auth_settings)):
            pass
    assert disposed == [True]
