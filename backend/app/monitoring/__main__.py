"""One-shot private probes and fixed-text alerts; the Compose loop owns scheduling."""

import fcntl
import json
import logging
import os
import signal
import sys
import time
from collections.abc import Callable
from contextlib import closing
from pathlib import Path

import boto3
import httpx
from botocore.config import Config
from rq.registry import FailedJobRegistry
from rq.utils import as_text, utcparse
from rq.worker_registration import WORKERS_BY_QUEUE_KEY

from app.jobs.queue import evidence_queue, redis_connection
from app.monitoring.checks import (
    Alert,
    BackupStatus,
    CheckName,
    ErrorSample,
    Result,
    State,
    alert_due,
    alert_text,
    backup_result,
    disk_result,
    error_result,
    healthy,
    object_result,
    worker_result,
)

STATE = Path("/monitor-state/status.json")
BACKUP = Path("/backup-status/status.json")


def read_state() -> State:
    return State.model_validate_json(STATE.read_bytes())


def write_state(state: State) -> None:
    temporary = STATE.with_suffix(".tmp")
    temporary.write_text(state.model_dump_json() + "\n")
    temporary.replace(STATE)


def disk(path: str) -> Result:
    usage = os.statvfs(path)
    return disk_result(
        usage.f_blocks,
        usage.f_bavail,
        int(os.environ.get("MONITOR_DISK_WARN_PERCENT", "20")),
        int(os.environ.get("MONITOR_DISK_FAIL_PERCENT", "10")),
    )


def objects() -> Result:
    quota_bytes = int(os.environ.get("MONITOR_OBJECT_QUOTA_BYTES", str(100 * 1024**3)))
    quota_objects = int(os.environ.get("MONITOR_OBJECT_QUOTA_COUNT", "1000000"))
    object_result(0, 0, quota_bytes, quota_objects)
    size = count = 0
    started = time.monotonic()
    with closing(
        boto3.client(
            "s3",
            endpoint_url=os.environ["S3_ENDPOINT_URL"],
            aws_access_key_id=os.environ["S3_ACCESS_KEY_ID"],
            aws_secret_access_key=os.environ["S3_SECRET_ACCESS_KEY"],
            region_name=os.environ.get("S3_REGION", "us-east-1"),
            config=Config(
                connect_timeout=3,
                read_timeout=5,
                retries={"max_attempts": 0},
                s3={"addressing_style": "path"},
            ),
        )
    ) as client:
        for index, page in enumerate(
            client.get_paginator("list_objects_v2").paginate(
                Bucket=os.environ["S3_BUCKET"],
                PaginationConfig={"PageSize": 1000},
            )
        ):
            if index >= 1000 or time.monotonic() - started > 60:
                return Result(status="FAIL", code="scan_limit")
            for item in page.get("Contents", []):
                size += item["Size"]
                count += 1
            result = object_result(size, count, quota_bytes, quota_objects)
            if result.status == "FAIL":
                return result
    return object_result(size, count, quota_bytes, quota_objects)


def worker(state: State) -> Result:
    with redis_connection() as connection:
        queue = evidence_queue(connection)
        failed = FailedJobRegistry(queue=queue).get_job_count(cleanup=False)
        # Bounded metadata only; no job deserialization, registry cleanup or payloads.
        keys = connection.srandmember(WORKERS_BY_QUEUE_KEY % queue.name, 101)
        if len(keys) > 100:
            return Result(status="FAIL", code="scan_limit")
        with connection.pipeline(transaction=False) as pipeline:
            for key in keys:
                pipeline.hget(key, "last_heartbeat")
            stamps = pipeline.execute()
        heartbeat = max(
            (utcparse(as_text(stamp)).timestamp() for stamp in stamps if stamp),
            default=None,
        )
        result = worker_result(failed, state.failed_count, heartbeat, time.time())
        state.failed_count = failed
        return result


def server_errors(state: State) -> Result:
    with httpx.Client(trust_env=False, timeout=5) as client:
        response = client.get("http://backend:8000/internal/metrics/errors")
        response.raise_for_status()
        sample = ErrorSample.model_validate_json(response.content)
    result = error_result(sample, state.errors)
    state.errors = sample
    return result


def http_health(url: str) -> Result:
    with httpx.Client(trust_env=False, timeout=5) as client:
        if client.get(url).status_code != 200:
            return Result(status="FAIL", code="unavailable")
    return Result()


def send_alert(body: str) -> None:
    with httpx.Client(trust_env=False, timeout=10, follow_redirects=False) as client:
        response = client.post(
            os.environ["ALERT_WEBHOOK_URL"],
            content=body.encode("ascii"),
            headers={"Title": "greenApple monitoring", "Content-Type": "text/plain"},
        )
        response.raise_for_status()


def notify(state: State, now: float) -> None:
    state.delivery_ok = True
    if (
        not os.environ.get("ALERT_WEBHOOK_URL")
        or os.environ.get("MONITOR_SILENCED") == "true"
    ):
        return
    for name, result in state.results.items():
        alert = state.alerts.setdefault(name, Alert())
        if alert.pending is None and alert_due(result, alert, now):
            alert.pending = result
    state.delivery_ok = False
    write_state(state)
    delivered = True
    for name, result in state.results.items():
        alert = state.alerts[name]
        # An undelivered failure survives recovery; deliver it before resolved.
        for desired in (alert.pending, result):
            if desired is None or not alert_due(desired, alert, now):
                continue
            alert.pending = desired
            write_state(state)
            try:
                send_alert(alert_text(name, desired))
            except Exception:
                delivered = False
                break
            else:
                alert.notified = desired
                alert.pending = None
                alert.sent_at = now
                write_state(state)
    state.delivery_ok = delivered


def run() -> State:
    # Prevent a manual check from racing the scheduled run or acknowledging twice.
    with STATE.with_suffix(".lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        state_valid = True
        try:
            state = read_state()
        except FileNotFoundError:
            state = State()
        except (OSError, ValueError):
            state = State()
            state_valid = False
        checks: dict[CheckName, Callable[[], Result]] = {
            "backup": lambda: backup_result(
                BackupStatus.model_validate_json(BACKUP.read_bytes()), time.time()
            ),
            "disk_postgres": lambda: disk("/volumes/postgres"),
            "disk_minio": lambda: disk("/volumes/minio"),
            "objects": objects,
            "worker": lambda: worker(state),
            "backend": lambda: http_health("http://backend:8000/healthz"),
            "frontend": lambda: http_health("http://frontend:3000/login"),
            "proxy": lambda: http_health("http://reverse_proxy/login"),
            "errors": lambda: server_errors(state),
            "monitor": lambda: Result()
            if state_valid
            else Result(status="FAIL", code="state_invalid"),
        }
        state.results = {}
        for name, check in checks.items():
            try:
                state.results[name] = check()
            except Exception:
                state.results[name] = Result(status="FAIL", code="unavailable")
        state.checked_at = time.time()
        notify(state, state.checked_at)
        write_state(state)
        return state


def deadline(signum: int, frame: object) -> None:
    # Exit outside Exception handlers; old status will become stale if IO stalls.
    raise SystemExit(1)


def main() -> int:
    logging.disable(logging.CRITICAL)
    signal.signal(signal.SIGALRM, deadline)
    signal.alarm(240)
    try:
        command = sys.argv[1] if len(sys.argv) == 2 else ""
        if command == "run":
            state = run()
        elif command in {"status", "health"}:
            state = read_state()
        elif command == "test-alert":
            send_alert("greenApple test: monitor FAIL test_alert")
            print("OK test_alert_sent")
            return 0
        else:
            raise ValueError("invalid_command")
        if command != "health":
            print(
                json.dumps(
                    {
                        name: result.model_dump()
                        for name, result in state.results.items()
                    },
                    sort_keys=True,
                )
            )
            if not state.delivery_ok:
                print("FAIL alert_delivery")
            if not 0 <= time.time() - state.checked_at <= 900:
                print("FAIL monitor_stale")
        return 0 if healthy(state, time.time()) else 1
    except Exception:
        print("FAIL monitor_unavailable")
        return 1
    finally:
        signal.alarm(0)


if __name__ == "__main__":
    raise SystemExit(main())
