import pytest
from pydantic import SecretStr, ValidationError

from app.storage.settings import EvidenceStorageSettings


def settings(**changes: object) -> EvidenceStorageSettings:
    return EvidenceStorageSettings.model_validate(
        {
            "endpoint_url": "http://minio:9000",
            "bucket": "greenapple-evidence",
            "access_key_id": SecretStr("private-access-sentinel"),
            "secret_access_key": SecretStr("private-secret-sentinel"),
            **changes,
        }
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"endpoint_url": "http://public.example"},
        {"endpoint_url": "https://storage.example:private-sentinel"},
        {"endpoint_url": "https://[private-sentinel"},
        {"endpoint_url": "https://storage.example\uff1aprivate-sentinel"},
        {"endpoint_url": "https://private-sentinel@storage.example"},
        {"endpoint_url": "https://storage.example/path"},
        {"endpoint_url": "https://storage.example?private-sentinel"},
        {"endpoint_url": "https://storage.example#private-sentinel"},
        {"bucket": "../private-sentinel"},
        {"bucket": "UPPERCASE"},
        {"download_ttl_seconds": 301},
        {"download_ttl_seconds": 0},
        {"download_ttl_seconds": True},
        {"access_key_id": SecretStr("")},
        {"secret_access_key": SecretStr("")},
    ],
)
def test_invalid_storage_configuration_is_private(changes: dict[str, object]) -> None:
    with pytest.raises(ValidationError) as error:
        settings(**changes)
    assert "private-sentinel" not in str(error.value)


def test_storage_environment_wiring(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in EvidenceStorageSettings.model_fields:
        monkeypatch.delenv("S3_" + name.upper(), raising=False)
    with pytest.raises(ValueError):
        EvidenceStorageSettings.from_environment()
    for name, value in {
        "S3_ENDPOINT_URL": "http://localhost:9000",
        "S3_BUCKET": "greenapple-evidence",
        "S3_ACCESS_KEY_ID": "private-access-sentinel",
        "S3_SECRET_ACCESS_KEY": "private-secret-sentinel",
        "S3_DOWNLOAD_TTL_SECONDS": "60",
    }.items():
        monkeypatch.setenv(name, value)
    actual = EvidenceStorageSettings.from_environment()
    assert actual.download_ttl_seconds == 60
    assert actual.region == "us-east-1"
    assert "private-access-sentinel" not in repr(actual)
    assert "private-secret-sentinel" not in repr(actual)
    monkeypatch.setenv("S3_DOWNLOAD_TTL_SECONDS", "301")
    with pytest.raises(ValueError, match="Invalid evidence storage configuration"):
        EvidenceStorageSettings.from_environment()
