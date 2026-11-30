import fcntl
import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock
from uuid import uuid4

import boto3
import httpx
import pytest
from botocore.stub import Stubber
from rq.utils import utcformat

from app.monitoring import __main__ as monitor
from app.monitoring.checks import (
    Alert,
    BackupStatus,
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

NOW = datetime(2026, 11, 1, tzinfo=UTC)
FAIL = Result(status="FAIL", code="unavailable")
WARN = Result(status="WARN", code="disk_low")


@pytest.mark.parametrize(
    "age,status,error,expected",
    [
        (0, "success", None, "OK"),
        (26 * 3600, "success", None, "OK"),
        (26 * 3600 + 1, "success", None, "FAIL"),
        (-1, "success", None, "FAIL"),
        (0, "failed", "private-sentinel", "FAIL"),
        (0, "never", None, "FAIL"),
        (0, "running", None, "OK"),
        (0, "running", "private-sentinel", "FAIL"),
    ],
)
def test_backup_boundaries(
    age: int, status: str, error: str | None, expected: str
) -> None:
    sample = BackupStatus.model_validate(
        {
            "last_status": status,
            "last_success_at": NOW - timedelta(seconds=age),
            "last_error": error,
        }
    )
    assert backup_result(sample, NOW.timestamp()).status == expected


@pytest.mark.parametrize("stamp", [None, datetime(2026, 11, 1)])
def test_missing_or_naive_backup_time_fails(stamp: datetime | None) -> None:
    assert (
        backup_result(
            BackupStatus(last_status="success", last_success_at=stamp), NOW.timestamp()
        ).status
        == "FAIL"
    )


# POSIX df fixtures: total and available blocks (reserved blocks are not available).
@pytest.mark.parametrize(
    "available,expected",
    [
        (1000, "OK"),
        (200, "OK"),
        (199, "WARN"),
        (100, "WARN"),
        (99, "FAIL"),
        (0, "FAIL"),
    ],
)
def test_disk_df_boundaries(available: int, expected: str) -> None:
    assert disk_result(1000, available, 20, 10).status == expected


@pytest.mark.parametrize(
    "values",
    [
        (0, 0, 20, 10),
        (100, 101, 20, 10),
        (100, -1, 20, 10),
        (100, 20, 10, 20),
        (100, 20, 101, 10),
    ],
)
def test_invalid_disk_samples_fail(values: tuple[int, int, int, int]) -> None:
    with pytest.raises(ValueError):
        disk_result(*values)


def test_disk_reads_mounted_filesystem_and_config(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stat = MagicMock(
        return_value=os.statvfs_result((4096, 4096, 1000, 500, 299, 0, 0, 0, 0, 255))
    )
    monkeypatch.setattr(os, "statvfs", stat)
    monkeypatch.setenv("MONITOR_DISK_WARN_PERCENT", "40")
    monkeypatch.setenv("MONITOR_DISK_FAIL_PERCENT", "30")
    assert monitor.disk("/volumes/postgres").status == "FAIL"
    stat.assert_called_once_with("/volumes/postgres")


@pytest.mark.parametrize(
    "size,count,expected",
    [
        (0, 0, "OK"),
        (799, 79, "OK"),
        (800, 0, "WARN"),
        (0, 80, "WARN"),
        (1000, 0, "FAIL"),
        (0, 100, "FAIL"),
        (2000, 200, "FAIL"),
    ],
)
def test_object_boundaries(size: int, count: int, expected: str) -> None:
    assert object_result(size, count, 1000, 100).status == expected


@pytest.mark.parametrize(
    "values", [(-1, 0, 100, 100), (0, -1, 100, 100), (0, 0, 0, 100), (0, 0, 100, 0)]
)
def test_invalid_object_samples_fail(values: tuple[int, int, int, int]) -> None:
    with pytest.raises(ValueError):
        object_result(*values)


@pytest.mark.parametrize(
    "count,previous,age,expected",
    [
        (0, 0, 0, "OK"),
        (1, 0, 0, "FAIL"),
        (2, 2, 600, "OK"),
        (1, 2, 0, "OK"),
        (0, 0, 601, "FAIL"),
        (0, 0, -1, "FAIL"),
        (0, 0, None, "FAIL"),
    ],
)
def test_worker_boundaries(
    count: int, previous: int, age: int | None, expected: str
) -> None:
    stamp = NOW.timestamp() - age if age is not None else None
    assert worker_result(count, previous, stamp, NOW.timestamp()).status == expected


def test_error_deltas_and_process_restart() -> None:
    process = uuid4()
    sample = ErrorSample(process=process, count=2)
    assert error_result(sample, None).status == "FAIL"
    assert error_result(sample, sample).status == "OK"
    assert error_result(ErrorSample(process=process, count=3), sample).status == "FAIL"
    assert error_result(ErrorSample(process=uuid4(), count=0), sample).status == "OK"
    assert error_result(ErrorSample(process=uuid4(), count=1), sample).status == "FAIL"
    with pytest.raises(ValueError):
        error_result(ErrorSample(process=process, count=1), sample)


@pytest.mark.parametrize(
    "current,previous,elapsed,expected",
    [
        (Result(), Result(), 0, False),
        (FAIL, Result(), 0, True),
        (WARN, Result(), 0, True),
        (FAIL, FAIL, 21599, False),
        (FAIL, FAIL, 21600, True),
        (WARN, WARN, 21600, True),
        (FAIL, WARN, 1, True),
        (Result(), FAIL, 1, True),
        (Result(), WARN, 1, True),
    ],
)
def test_alert_state_machine(
    current: Result, previous: Result, elapsed: int, expected: bool
) -> None:
    assert (
        alert_due(current, Alert(notified=previous, sent_at=100), 100 + elapsed)
        == expected
    )


@pytest.fixture
def monitor_state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "status.json"
    monkeypatch.setattr(monitor, "STATE", path)
    monkeypatch.delenv("ALERT_WEBHOOK_URL", raising=False)
    monkeypatch.delenv("MONITOR_SILENCED", raising=False)
    return path


def test_delivery_retries_survive_restart_and_recovery(
    monitor_state: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ALERT_WEBHOOK_URL", "https://private.invalid/topic-secret")
    send = MagicMock(side_effect=RuntimeError("private-sentinel amount=99.99"))
    monkeypatch.setattr(monitor, "send_alert", send)
    state = State(checked_at=100, results={"worker": FAIL})
    monitor.notify(state, 100)
    monitor.write_state(state)
    assert not state.delivery_ok
    assert state.alerts["worker"].notified == Result()
    state = monitor.read_state()
    state.results["worker"] = Result()
    send.side_effect = None
    send.reset_mock()
    monitor.notify(state, 400)
    assert [call.args[0] for call in send.call_args_list] == [
        "greenApple alert: worker FAIL unavailable",
        "greenApple resolved: worker OK healthy",
    ]
    assert state.delivery_ok and state.alerts["worker"].pending is None
    monitor.write_state(state)
    monitor.notify(monitor.read_state(), 700)
    assert send.call_count == 2
    assert "private" not in monitor_state.read_text()


@pytest.mark.parametrize("silenced", [False, True])
def test_no_webhook_or_silence_keeps_unhealthy_checks(
    monitor_state: Path, monkeypatch: pytest.MonkeyPatch, silenced: bool
) -> None:
    send = MagicMock()
    monkeypatch.setattr(monitor, "send_alert", send)
    if silenced:
        monkeypatch.setenv("ALERT_WEBHOOK_URL", "https://private.invalid")
        monkeypatch.setenv("MONITOR_SILENCED", "true")
    state = State(checked_at=100, results={"backup": FAIL})
    monitor.notify(state, 100)
    assert not healthy(state, 100)
    send.assert_not_called()


def test_health_requires_fresh_complete_delivery() -> None:
    state = State(checked_at=100, results={"backup": Result()})
    assert healthy(state, 1000)
    assert not healthy(state, 1001)
    assert not healthy(state, 99)
    state.delivery_ok = False
    assert not healthy(state, 100)
    assert not healthy(State(), 100)


@pytest.mark.parametrize("status", [200, 302, 500])
def test_webhook_fixed_plain_payload_and_no_redirects(
    monkeypatch: pytest.MonkeyPatch, status: int
) -> None:
    original = httpx.Client
    requests: list[httpx.Request] = []

    def receiver(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(status, headers={"Location": "https://elsewhere.invalid"})

    monkeypatch.setattr(
        httpx,
        "Client",
        lambda **kwargs: original(transport=httpx.MockTransport(receiver), **kwargs),
    )
    monkeypatch.setenv("ALERT_WEBHOOK_URL", "https://receiver.invalid/secret-topic")
    if status == 200:
        monitor.send_alert(alert_text("worker", FAIL))
    else:
        with pytest.raises(httpx.HTTPStatusError):
            monitor.send_alert(alert_text("worker", FAIL))
    assert len(requests) == 1
    request = requests[0]
    assert request.method == "POST"
    assert request.content == b"greenApple alert: worker FAIL unavailable"
    assert request.headers["title"] == "greenApple monitoring"
    assert request.headers["content-type"] == "text/plain"
    assert b"secret" not in request.content
    with pytest.raises(ValueError):
        alert_text(
            "worker", Result.model_construct(status="FAIL", code="private-sentinel")
        )


def test_paginated_s3_sums_only_metadata(monkeypatch: pytest.MonkeyPatch) -> None:
    client = boto3.client(
        "s3",
        endpoint_url="https://synthetic.invalid",
        aws_access_key_id="synthetic",
        aws_secret_access_key="synthetic",
        region_name="us-east-1",
    )
    monkeypatch.setattr(boto3, "client", lambda *args, **kwargs: client)
    for name, value in {
        "S3_ENDPOINT_URL": "https://synthetic.invalid",
        "S3_ACCESS_KEY_ID": "synthetic",
        "S3_SECRET_ACCESS_KEY": "synthetic",
        "S3_BUCKET": "synthetic",
        "MONITOR_OBJECT_QUOTA_BYTES": "1000",
        "MONITOR_OBJECT_QUOTA_COUNT": "100",
    }.items():
        monkeypatch.setenv(name, value)
    with Stubber(client) as stub:
        stub.add_response(
            "list_objects_v2",
            {
                "Contents": [{"Key": "private-sentinel", "Size": 400}],
                "IsTruncated": True,
                "NextContinuationToken": "page2",
            },
            {"Bucket": "synthetic", "MaxKeys": 1000},
        )
        stub.add_response(
            "list_objects_v2",
            {
                "Contents": [{"Key": "private-financial-value", "Size": 400}],
                "IsTruncated": False,
            },
            {"Bucket": "synthetic", "MaxKeys": 1000, "ContinuationToken": "page2"},
        )
        assert monitor.objects() == Result(status="WARN", code="quota_near")
        stub.assert_no_pending_responses()


def test_worker_reads_only_metadata_without_cleanup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    connection = MagicMock()
    connection.__enter__.return_value = connection
    connection.srandmember.return_value = [b"rq:worker:synthetic"]
    connection.pipeline.return_value.__enter__.return_value.execute.return_value = [
        utcformat(NOW)
    ]
    registry = MagicMock()
    registry.get_job_count.return_value = 1
    monkeypatch.setattr("app.monitoring.__main__.time.time", lambda: NOW.timestamp())
    monkeypatch.setattr(monitor, "redis_connection", lambda: connection)
    monkeypatch.setattr(monitor, "FailedJobRegistry", lambda **kwargs: registry)
    state = State()
    assert monitor.worker(state).code == "worker_failures"
    assert state.failed_count == 1
    assert monitor.worker(state).status == "OK"
    registry.get_job_count.assert_called_with(cleanup=False)
    connection.srandmember.assert_called_with("rq:workers:evidence", 101)


def test_run_failures_are_private_and_locked(
    monitor_state: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def failed(*args: object) -> Result:
        raise RuntimeError("private-sentinel 99.99 password=secret")

    monkeypatch.setattr(monitor, "BACKUP", monitor_state.parent / "missing.json")
    for name in ("disk", "objects", "worker", "http_health", "server_errors"):
        monkeypatch.setattr(monitor, name, failed)
    state = monitor.run()
    assert len(state.results) == 10
    assert all(
        result.status == "FAIL"
        for name, result in state.results.items()
        if name != "monitor"
    )
    assert "private" not in monitor_state.read_text() + capsys.readouterr().out
    with monitor_state.with_suffix(".lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with pytest.raises(BlockingIOError):
            monitor.run()
    monitor_state.write_text("invalid private-sentinel")
    assert monitor.run().results["monitor"].code == "state_invalid"
    assert "private" not in json.dumps(monitor.read_state().model_dump(mode="json"))


@pytest.mark.parametrize("status", [200, 204, 302, 404, 503])
def test_service_health_accepts_only_200(
    monkeypatch: pytest.MonkeyPatch, status: int
) -> None:
    original = httpx.Client
    monkeypatch.setattr(
        httpx,
        "Client",
        lambda **kwargs: original(
            transport=httpx.MockTransport(lambda _: httpx.Response(status)), **kwargs
        ),
    )
    assert monitor.http_health("http://synthetic.invalid/login").status == (
        "OK" if status == 200 else "FAIL"
    )


def test_scan_deadline_is_explicit_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    client = MagicMock()
    client.get_paginator.return_value.paginate.return_value = [{"Contents": []}]
    monkeypatch.setattr(boto3, "client", lambda *args, **kwargs: client)
    times = iter([0, 61])
    monkeypatch.setattr("app.monitoring.__main__.time.monotonic", lambda: next(times))
    for name in (
        "S3_ENDPOINT_URL",
        "S3_ACCESS_KEY_ID",
        "S3_SECRET_ACCESS_KEY",
        "S3_BUCKET",
    ):
        monkeypatch.setenv(name, "synthetic")
    assert monitor.objects() == Result(status="FAIL", code="scan_limit")
    client.close.assert_called_once()


def test_completed_checks_use_time_after_io(
    monitor_state: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    backup = monitor_state.parent / "backup.json"
    backup.write_text(
        json.dumps({"last_status": "success", "last_success_at": NOW.isoformat()})
    )
    monkeypatch.setattr(monitor, "BACKUP", backup)
    clock = [NOW.timestamp()]
    monkeypatch.setattr("app.monitoring.__main__.time.time", lambda: clock[0])
    monkeypatch.setattr(monitor, "disk", lambda path: Result())

    def slow_objects() -> Result:
        clock[0] += 60
        return Result()

    monkeypatch.setattr(monitor, "objects", slow_objects)
    monkeypatch.setattr(monitor, "http_health", lambda url: Result())
    monkeypatch.setattr(monitor, "server_errors", lambda state: Result())
    connection = MagicMock()
    connection.__enter__.return_value = connection
    connection.srandmember.return_value = [b"rq:worker:synthetic"]
    connection.pipeline.return_value.__enter__.return_value.execute.side_effect = (
        lambda: [utcformat(datetime.fromtimestamp(clock[0], UTC))]
    )
    registry = MagicMock()
    registry.get_job_count.return_value = 0
    monkeypatch.setattr(monitor, "redis_connection", lambda: connection)
    monkeypatch.setattr(monitor, "FailedJobRegistry", lambda **kwargs: registry)
    state = monitor.run()
    assert all(result.status == "OK" for result in state.results.values())
    assert state.checked_at == NOW.timestamp() + 60


def test_counter_read_updates_only_valid_samples(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = httpx.Client
    process = uuid4()
    samples = iter(
        [
            {"process": str(process), "count": 2},
            {"process": str(process), "count": 2},
            {"process": str(process), "count": -1},
        ]
    )
    monkeypatch.setattr(
        httpx,
        "Client",
        lambda **kwargs: original(
            transport=httpx.MockTransport(
                lambda _: httpx.Response(200, json=next(samples))
            ),
            **kwargs,
        ),
    )
    state = State()
    assert monitor.server_errors(state).status == "FAIL"
    assert monitor.server_errors(state).status == "OK"
    with pytest.raises(ValueError):
        monitor.server_errors(state)
    assert state.errors == ErrorSample(process=process, count=2)


def test_status_explains_delivery_failure_and_staleness(
    monitor_state: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monitor.write_state(
        State(checked_at=1, results={"backup": Result()}, delivery_ok=False)
    )
    monkeypatch.setattr("app.monitoring.__main__.sys.argv", ["monitor", "status"])
    monkeypatch.setattr("app.monitoring.__main__.signal.signal", lambda *args: None)
    monkeypatch.setattr("app.monitoring.__main__.signal.alarm", lambda *args: None)
    monkeypatch.setattr("app.monitoring.__main__.logging.disable", lambda *args: None)
    assert monitor.main() == 1
    output = capsys.readouterr().out
    assert "FAIL alert_delivery" in output and "FAIL monitor_stale" in output
