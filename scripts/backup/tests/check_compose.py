"""Static Compose contract check using only synthetic environment values."""

import json
import os
import shlex
import subprocess
from pathlib import Path

environment = {
    "PATH": os.environ["PATH"],
    "COMPOSE_DISABLE_ENV_FILE": "1",
    "GREENAPPLE_IMAGE_TAG": "synthetic",
    "POSTGRES_PASSWORD": "synthetic",
    "REDIS_PASSWORD": "synthetic",
    "S3_ACCESS_KEY_ID": "synthetic",
    "S3_SECRET_ACCESS_KEY": "synthetic",
    "RESTIC_PASSWORD": "synthetic",
    "RESTIC_REPOSITORY": "/repository",
    "RESTIC_LOCAL_PATH": "/tmp/greenapple-synthetic-repo",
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


def config(file, **overrides):
    result = subprocess.run(
        [
            *shlex.split(os.environ.get("COMPOSE", "docker compose")),
            "--env-file",
            "/dev/null",
            "--project-name",
            "greenapple-static",
            "-f",
            file,
            "config",
            "--format",
            "json",
        ],
        env={**environment, **overrides},
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(result.stdout)


# Without RESTIC_LOCAL_PATH both files fall back to the local repository volume.
prod = config("deploy/docker-compose.prod.yml", RESTIC_LOCAL_PATH="")
drill = config("deploy/docker-compose.restore-drill.yml", RESTIC_LOCAL_PATH="")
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
# The drill reads production's local repository volume and owns everything else.
assert {key for key, value in drill["volumes"].items() if value.get("external")} == {
    "repository"
}
assert drill["volumes"]["repository"]["name"] == "pei-prod_backup_repository"
assert "backup_repository" in prod["volumes"]
assert Path("deploy/docker-compose.prod.yml").read_text().startswith(
    "name: greenapple-prod\n"
)
# Volumes keep their pre-rename pei-prod names so the live data is reused.
assert all(
    volume["name"] == "pei-prod_" + key for key, volume in prod["volumes"].items()
)
for name, service in drill["services"].items():
    assert not service.get("ports") and not service.get("container_name")
    assert set(service["networks"]) == (
        {"drill", "restore_egress"} if name == "backup" else {"drill"}
    )
    assert all(
        "docker.sock" not in str(volume) for volume in service.get("volumes", [])
    )
print("PASS production_and_drill_compose")

monitor = prod["services"]["monitor"]
assert monitor["image"] == prod["services"]["backend"]["image"]
assert set(monitor["networks"]) == {"app", "data"}
assert not monitor.get("ports") and not prod["services"]["backend"].get("ports")
assert monitor["read_only"] and monitor["cap_drop"] == ["ALL"]
assert "no-new-privileges:true" in monitor["security_opt"]
assert monitor["healthcheck"]["test"] == [
    "CMD",
    "python",
    "-m",
    "app.monitoring",
    "health",
]
assert "sleep 300" in monitor["command"][-1]
mounts = {volume["target"]: volume for volume in monitor["volumes"]}
assert set(mounts) == {
    "/backup-status",
    "/volumes/postgres",
    "/volumes/minio",
    "/monitor-state",
}
assert all(mounts[path]["read_only"] for path in mounts if path != "/monitor-state")
assert mounts["/volumes/postgres"]["source"] == "postgres_data"
assert mounts["/volumes/minio"]["source"] == "minio_data"
assert (
    not {"DATABASE_URL", "RESTIC_PASSWORD", "GEMINI_API_KEY"}
    & monitor["environment"].keys()
)
assert not any(
    "docker.sock" in str(volume)
    for service in prod["services"].values()
    for volume in service.get("volumes", [])
)
print("PASS monitor_compose")
