"""Exercise only disposable synthetic infrastructure in a unique Compose project."""

import argparse
import json
import os
from pathlib import Path
import secrets
import shlex
import subprocess

parser = argparse.ArgumentParser()
parser.add_argument("--without-minio", action="store_true", help="Partial verification only")
PARTIAL = parser.parse_args().without_minio
SERVICES = ["postgres", "redis"] if PARTIAL else ["postgres", "redis", "minio"]

ROOT = Path(__file__).resolve().parents[1]
PROJECT = f"greenapple-check-{secrets.token_hex(6)}"
ENV = {**os.environ, **{name: secrets.token_hex(24) for name in (
    "POSTGRES_PASSWORD", "S3_ACCESS_KEY_ID", "S3_SECRET_ACCESS_KEY"
)}}
COMPOSE = shlex.split(os.environ.get("COMPOSE", "docker compose")) + [
    "--project-name", PROJECT, "--file", str(ROOT / "docker-compose.yml")
]


def run(args: list[str]) -> str:
    return subprocess.check_output(args, env=ENV, cwd=ROOT, text=True).strip()


def compose(*args: str) -> str:
    return run([*COMPOSE, *args])


def execute(service: str, *args: str) -> str:
    return compose("exec", "-T", service, *args)


def storage(command: str) -> str:
    return execute("minio", "sh", "-ec", command)


def verify() -> None:
    assert execute("postgres", "psql", "-U", "expense_app", "-d", "expense_app",
                   "-Atc", "SELECT value FROM infra_probe") == "synthetic-persistence"
    assert execute("redis", "redis-cli", "GET", "infra-probe") == "synthetic-persistence"
    if not PARTIAL:
        assert storage("mc cat local/infra-probe/probe.txt") == "synthetic-persistence"
    if not PARTIAL:
        assert "403 Forbidden" in storage("wget -S -O /dev/null http://localhost:9000/infra-probe/probe.txt 2>&1 && exit 1 || true")
    for service in SERVICES:
        container = json.loads(run(["docker", "inspect", compose("ps", "-q", service)]))[0]
        assert container["State"]["Health"]["Status"] == "healthy"
        assert not container["HostConfig"]["PortBindings"]
        assert all(not value for value in container["NetworkSettings"]["Ports"].values())
        assert any(mount["Type"] == "volume" for mount in container["Mounts"])
        for network in container["NetworkSettings"]["Networks"]:
            assert json.loads(run(["docker", "network", "inspect", network]))[0]["Internal"]


try:
    if not PARTIAL:
        subprocess.run([*COMPOSE, "build", "minio"], env=ENV, cwd=ROOT, check=True)
    compose("up", "-d", "--wait", "--wait-timeout", "120", *SERVICES)
    execute("postgres", "psql", "-U", "expense_app", "-d", "expense_app", "-v",
            "ON_ERROR_STOP=1", "-c", "CREATE TABLE infra_probe(value text); INSERT INTO infra_probe VALUES ('synthetic-persistence')")
    execute("redis", "redis-cli", "SET", "infra-probe", "synthetic-persistence")
    if not PARTIAL:
        storage('mc alias set local http://localhost:9000 "$MINIO_ROOT_USER" "$MINIO_ROOT_PASSWORD" >/dev/null; '
            'mc mb local/infra-probe >/dev/null; printf synthetic-persistence | mc pipe local/infra-probe/probe.txt >/dev/null')
    verify()
    compose("restart")
    compose("up", "-d", "--wait", "--wait-timeout", "120", *SERVICES)
    verify()
    compose("down")
    compose("up", "-d", "--wait", "--wait-timeout", "120", *SERVICES)
    if not PARTIAL:
        storage('mc alias set local http://localhost:9000 "$MINIO_ROOT_USER" "$MINIO_ROOT_PASSWORD" >/dev/null')
    verify()
    print(f"PASS {SERVICES}: health, internal network/no host bindings, persistence after restart and recreation; private object checked only with MinIO")
finally:
    # Only this randomly named test project's synthetic volumes are removed.
    compose("down", "--volumes")
