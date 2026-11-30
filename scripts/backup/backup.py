"""Private operational backup/restore commands; never emit upstream diagnostics."""

import fcntl
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

import boto3
import psycopg
from botocore.config import Config

WORK = Path("/work")
STATUS = Path("/status/status.json")
# The restic tags and `--host pei` predate the greenApple rename. They identify
# existing snapshots, so they never change.
TAG = "pei-complete-v1"
DAY = 24 * 60 * 60
MAX_AGE = 26 * 60 * 60
CHUNK = 1024 * 1024


def utc_now():
    return datetime.now(UTC).isoformat()


def age(timestamp):
    return (datetime.now(UTC) - datetime.fromisoformat(timestamp)).total_seconds()


def read_json(path):
    return json.loads(path.read_text())


def write_json(path, value):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, sort_keys=True) + "\n")
    temporary.replace(path)


def command(*args, stdout=subprocess.DEVNULL, **kwargs):
    # Tool errors can include credentials, object keys or SQL/receipt values.
    return subprocess.run(
        args,
        check=True,
        stdout=stdout,
        stderr=subprocess.DEVNULL,
        stdin=subprocess.DEVNULL,
        **kwargs,
    )


def restic(*args, **kwargs):
    command("restic", "--quiet", "--no-cache", *args, **kwargs)


def database():
    # libpq reads PG* env; credentials never enter argv or printed DSNs.
    return psycopg.connect(connect_timeout=10)


def storage():
    return boto3.client(
        "s3",
        endpoint_url=os.environ["S3_ENDPOINT_URL"],
        aws_access_key_id=os.environ["S3_ACCESS_KEY_ID"],
        aws_secret_access_key=os.environ["S3_SECRET_ACCESS_KEY"],
        region_name=os.environ.get("S3_REGION", "us-east-1"),
        config=Config(
            connect_timeout=10,
            read_timeout=60,
            retries={"max_attempts": 3},
            s3={"addressing_style": "path"},
        ),
    )


def db_manifest(connection):
    revisions = connection.execute("SELECT version_num FROM alembic_version").fetchall()
    if len(revisions) != 1:
        raise ValueError("revision_count")
    return {
        "alembic_revision": revisions[0][0],
        "transactions": connection.execute(
            "SELECT count(*) FROM transactions"
        ).fetchone()[0],
        "evidence_files": connection.execute(
            "SELECT count(*) FROM evidence_files"
        ).fetchone()[0],
    }


def object_path(root, key):
    # S3 keys are not filesystem paths (including ../, absolute paths and Unicode).
    return root / "objects" / hashlib.sha256(key.encode()).hexdigest()


def copy_and_hash(source, destination=None):
    digest = hashlib.sha256()
    size = 0
    while chunk := source.read(CHUNK):
        digest.update(chunk)
        size += len(chunk)
        if destination is not None:
            destination.write(chunk)
    return digest.hexdigest(), size


def capture_objects(client, bucket, root):
    (root / "objects").mkdir()
    count = total = 0
    for page in client.get_paginator("list_objects_v2").paginate(Bucket=bucket):
        for item in page.get("Contents", []):
            key = item["Key"]
            result = client.get_object(Bucket=bucket, Key=key, IfMatch=item["ETag"])
            path = object_path(root, key)
            with closing(result["Body"]) as body, path.open("wb") as output:
                digest, size = copy_and_hash(body, output)
            if size != result["ContentLength"] or size != item["Size"]:
                raise ValueError("object_size")
            metadata = result.get("Metadata", {})
            if digest != metadata.get("sha256"):
                raise ValueError("object_hash")
            write_json(
                path.with_suffix(".json"),
                {
                    "key": key,
                    "sha256": digest,
                    "size": size,
                    "metadata": metadata,
                    "content_type": result.get(
                        "ContentType", "application/octet-stream"
                    ),
                },
            )
            count += 1
            total += size
    return {"object_count": count, "object_bytes": total}


def verify_references(connection, root):
    references = 0
    # A server cursor bounds memory even when the complete ledger is large.
    with connection.cursor(name="evidence_references") as cursor:
        cursor.execute(
            "SELECT original_storage_key, archival_storage_key, "
            "processing_storage_key, thumbnail_storage_key, sha256 "
            "FROM evidence_files"
        )
        for *keys, original_hash in cursor:
            if not any(keys):
                raise ValueError("missing_evidence")
            for index, key in enumerate(keys):
                if key is None:
                    continue
                path = object_path(root, key)
                metadata = read_json(path.with_suffix(".json"))
                if metadata["key"] != key or not path.is_file():
                    raise ValueError("missing_object")
                if index == 0 and metadata["sha256"] != original_hash:
                    raise ValueError("original_hash")
                references += 1
    return references


def capture(root):
    with database() as connection:
        connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        snapshot = connection.execute("SELECT pg_export_snapshot()").fetchone()[0]
        manifest = {
            "format": 1,
            "created_at": utc_now(),
            "release": os.environ["GREENAPPLE_IMAGE_TAG"],
            **db_manifest(connection),
        }
        command(
            "pg_dump",
            "--format=custom",
            "--no-owner",
            "--no-acl",
            "--lock-wait-timeout=30s",
            f"--snapshot={snapshot}",
            f"--file={root / 'database.dump'}",
        )
        manifest.update(capture_objects(storage(), os.environ["S3_BUCKET"], root))
        verify_references(connection, root)
        shutil.copytree("/opt/backup/recovery", root / "recovery")
        write_json(root / "manifest.json", manifest)


def load_status():
    try:
        state = read_json(STATUS)
        if not isinstance(state, dict):
            raise ValueError("status_format")
        return state
    except (OSError, ValueError):
        return {"last_success_at": None, "last_status": "never", "last_error": None}


def healthy(status):
    try:
        return (
            status["last_status"] in {"success", "running"}
            and status.get("last_error") is None
            and 0 <= age(status["last_success_at"]) <= MAX_AGE
        )
    except (KeyError, TypeError, ValueError):
        return False


def publish_backup():
    # Restic can save an incomplete snapshot on exit 3; only tag successful ones.
    summary = WORK / "restic-result.jsonl"
    try:
        with summary.open("w") as output:
            command(
                "restic",
                "--no-cache",
                "backup",
                "--json",
                "--host",
                "pei",
                "--tag",
                "pei-pending-v1",
                "snapshot",
                cwd=WORK,
                stdout=output,
            )
        snapshot = None
        with summary.open() as output:
            for line in output:
                item = json.loads(line)
                if item.get("message_type") == "summary":
                    snapshot = item.get("snapshot_id")
        if not isinstance(snapshot, str) or not re.fullmatch(
            r"[0-9a-f]{8,64}", snapshot
        ):
            raise ValueError("snapshot_summary")
        restic("tag", "--add", TAG, "--remove", "pei-pending-v1", snapshot)
    finally:
        summary.unlink(missing_ok=True)


def backup():
    with (STATUS.parent / "run.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        state = load_status()
        state.update(last_status="running", last_attempt_at=utc_now())
        write_json(STATUS, state)
        root = WORK / "snapshot"
        stage = "capture_failed"
        try:
            shutil.rmtree(root, ignore_errors=True)
            root.mkdir()
            capture(root)
            stage = "restic_backup_failed"
            publish_backup()
            stage = "retention_failed"
            restic(
                "forget",
                "--tag",
                TAG,
                "--host",
                "pei",
                "--group-by",
                "host,paths",
                "--keep-daily",
                "7",
                "--keep-weekly",
                "4",
                "--keep-monthly",
                "6",
                "--prune",
            )
            stage = "check_failed"
            if not state.get("last_check_at") or age(state["last_check_at"]) >= 7 * DAY:
                restic("check")
                state["last_check_at"] = utc_now()
            stage = "cleanup_failed"
            shutil.rmtree(root)
            state.update(
                last_success_at=utc_now(), last_status="success", last_error=None
            )
        except BaseException:
            state.update(last_status="failed", last_error=stage)
            raise
        finally:
            shutil.rmtree(root, ignore_errors=True)
            if root.exists():
                state.update(last_status="failed", last_error="cleanup_failed")
            write_json(STATUS, state)
    print("PASS backup", flush=True)


def schedule():
    with (STATUS.parent / "run.lock").open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            pass  # A manual run still owns the status.
        else:
            state = load_status()
            if state.get("last_status") == "running":
                state.update(last_status="failed", last_error="interrupted")
                write_json(STATUS, state)
    while True:
        state = load_status()
        delay = (
            max(0, DAY - age(state["last_attempt_at"]))
            if state.get("last_attempt_at")
            else 0
        )
        if delay:
            time.sleep(min(delay, 60))
            continue
        # Failure exits nonzero; Docker restart waits until the next daily attempt.
        backup()


def restore_objects(root):
    client, bucket = storage(), os.environ["S3_BUCKET"]
    # A drill/DR target must be new, never a merge into a live bucket.
    if client.list_buckets()["Buckets"]:
        raise ValueError("target_not_empty")
    options = {"Bucket": bucket}
    region = os.environ.get("S3_REGION", "us-east-1")
    if region != "us-east-1":
        options["CreateBucketConfiguration"] = {"LocationConstraint": region}
    client.create_bucket(**options)
    for entry in (root / "objects").glob("*.json"):
        item = read_json(entry)
        path = object_path(root, item["key"])
        if entry != path.with_suffix(".json"):
            raise ValueError("object_path")
        with path.open("rb") as source:
            if copy_and_hash(source) != (item["sha256"], item["size"]):
                raise ValueError("staged_hash")
            source.seek(0)
            client.put_object(
                Bucket=bucket,
                Key=item["key"],
                Body=source,
                ContentType=item["content_type"],
                Metadata=item["metadata"],
            )


def restored_root():
    # restic 0.18 restores the relative backup path under the target directory.
    return WORK / "restore" / "snapshot"


def restore(snapshot):
    if snapshot != "latest" and not re.fullmatch(r"[0-9a-f]{8,64}", snapshot):
        raise ValueError("snapshot_id")
    destination = WORK / "restore"
    destination.mkdir()  # Refuse reuse/partial restores; caller creates fresh volumes.
    restic(
        "restore", snapshot, "--tag", TAG, "--host", "pei", "--target", str(destination)
    )
    root = restored_root()
    if read_json(root / "manifest.json")["format"] != 1:
        raise ValueError("manifest_format")
    with database() as connection:
        if connection.execute(
            "SELECT count(*) FROM pg_tables WHERE schemaname = 'public'"
        ).fetchone()[0]:
            raise ValueError("target_not_empty")
    command(
        "pg_restore",
        "--exit-on-error",
        "--single-transaction",
        "--no-owner",
        "--no-acl",
        "--dbname",
        os.environ["PGDATABASE"],
        str(root / "database.dump"),
    )
    restore_objects(root)
    print("PASS restore", flush=True)


def verify():
    root = restored_root()
    manifest = read_json(root / "manifest.json")
    with database() as connection:
        for key, value in db_manifest(connection).items():
            if value != manifest[key]:
                raise ValueError("manifest_mismatch")
        references = verify_references(connection, root)
    client, bucket = storage(), os.environ["S3_BUCKET"]
    count = total = 0
    for page in client.get_paginator("list_objects_v2").paginate(Bucket=bucket):
        for item in page.get("Contents", []):
            metadata = read_json(object_path(root, item["Key"]).with_suffix(".json"))
            result = client.get_object(Bucket=bucket, Key=item["Key"])
            with closing(result["Body"]) as body:
                digest, size = copy_and_hash(body)
            if (digest, size) != (metadata["sha256"], metadata["size"]):
                raise ValueError("restored_hash")
            if result.get("Metadata") != metadata["metadata"]:
                raise ValueError("restored_metadata")
            count += 1
            total += size
    if (count, total) != (manifest["object_count"], manifest["object_bytes"]):
        raise ValueError("object_totals")
    shutil.rmtree(WORK / "restore")
    print(
        f"PASS transactions={manifest['transactions']} "
        f"evidence_files={manifest['evidence_files']} "
        f"objects={count} bytes={total} references={references}",
        flush=True,
    )


def interrupted(_signal, _frame):
    raise SystemExit(1)


def main():
    os.umask(0o077)
    signal.signal(signal.SIGTERM, interrupted)
    try:
        action = sys.argv[1]
        if action == "init":
            restic("init")
            print("PASS repository_init")
        elif action == "run":
            backup()
        elif action == "schedule":
            schedule()
        elif action in {"health", "status"}:
            state = load_status()
            if action == "status":
                print(json.dumps(state, sort_keys=True))
            return 0 if healthy(state) else 1
        elif action == "restore":
            restore(sys.argv[2] if len(sys.argv) > 2 else "latest")
        elif action == "verify":
            verify()
        else:
            raise ValueError("command")
        return 0
    except (Exception, KeyboardInterrupt) as error:
        # The class name identifies the failing step without exposing values.
        print(f"FAIL backup_operation {type(error).__name__}", flush=True)
        return 1


if __name__ == "__main__":
    sys.exit(main())
