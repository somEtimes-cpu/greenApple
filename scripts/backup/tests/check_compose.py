"""Static Compose contract check using only synthetic environment values."""

import json
import os
import shlex
import subprocess

environment = {
    "PATH": os.environ["PATH"],
    "COMPOSE_DISABLE_ENV_FILE": "1",
    "PEI_IMAGE_TAG": "synthetic",
    "POSTGRES_PASSWORD": "synthetic",
    "REDIS_PASSWORD": "synthetic",
    "S3_ACCESS_KEY_ID": "synthetic",
    "S3_SECRET_ACCESS_KEY": "synthetic",
    "RESTIC_PASSWORD": "synthetic",
    "RESTIC_REPOSITORY": "/repository",
    "RESTIC_LOCAL_PATH": "/tmp/pei-synthetic-repo",
    "OCR_PROVIDER": "mock",
    "SEMANTIC_PROVIDER": "mock",
    "NEXT_PUBLIC_SUPABASE_URL": "https://synthetic.invalid",
    "NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY": "synthetic",
    "AUTH_ISSUER": "https://synthetic.invalid/auth/v1",
    "AUTH_JWKS_URL": "https://synthetic.invalid/auth/v1/.well-known/jwks.json",
    "DRILL_POSTGRES_PASSWORD": "synthetic",
    "DRILL_S3_ACCESS_KEY_ID": "synthetic",
    "DRILL_S3_SECRET_ACCESS_KEY": "synthetic",
}


def config(file):
    result = subprocess.run(
        [
            *shlex.split(os.environ.get("COMPOSE", "docker compose")),
            "--env-file",
            "/dev/null",
            "--project-name",
            "pei-static",
            "-f",
            file,
            "config",
            "--format",
            "json",
        ],
        env=environment,
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(result.stdout)


prod = config("deploy/docker-compose.prod.yml")
drill = config("deploy/docker-compose.restore-drill.yml")
assert sum(len(service.get("ports", [])) for service in prod["services"].values()) == 1
service = prod["services"]["backup"]
assert set(service["networks"]) == {"data", "backup_egress"}
assert prod["networks"]["data"]["internal"]
assert service["restart"] == "unless-stopped"
assert service["read_only"]
assert service["healthcheck"]["test"][-1] == "health"
assert {v["target"] for v in service["volumes"]} == {"/work", "/status", "/repository"}
assert service["build"]["additional_contexts"] == {"backend_image": "service:backend"}
assert not service["build"].get("args")
assert service["environment"]["RESTIC_REPOSITORY"] == "/repository"
assert "data" not in drill["networks"] and drill["networks"]["drill"]["internal"]
assert set(drill["services"]) == {"postgres", "minio", "backup", "migrate"}
assert all(not value.get("external") for value in drill["volumes"].values())
for name, service in drill["services"].items():
    assert not service.get("ports") and not service.get("container_name")
    assert set(service["networks"]) == (
        {"drill", "restore_egress"} if name == "backup" else {"drill"}
    )
    assert all(
        "docker.sock" not in str(volume) for volume in service.get("volumes", [])
    )
print("PASS production_and_drill_compose")
