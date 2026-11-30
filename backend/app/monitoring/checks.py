"""Check thresholds and acknowledged alert state, independent of service IO."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

Status = Literal["OK", "WARN", "FAIL"]
CheckName = Literal[
    "backup",
    "disk_postgres",
    "disk_minio",
    "objects",
    "worker",
    "errors",
    "backend",
    "frontend",
    "proxy",
    "monitor",
]
Code = Literal[
    "healthy",
    "unavailable",
    "backup_failed",
    "backup_stale",
    "disk_low",
    "quota_near",
    "quota_full",
    "scan_limit",
    "worker_missing",
    "worker_failures",
    "server_errors",
    "state_invalid",
]


class Result(BaseModel):
    status: Status = "OK"
    code: Code = "healthy"


class ErrorSample(BaseModel):
    model_config = ConfigDict(extra="forbid")
    process: UUID
    count: int = Field(ge=0, strict=True)


class Alert(BaseModel):
    notified: Result = Field(default_factory=Result)
    pending: Result | None = None
    sent_at: float = 0


class State(BaseModel):
    checked_at: float = 0
    results: dict[CheckName, Result] = Field(default_factory=dict)
    alerts: dict[CheckName, Alert] = Field(default_factory=dict)
    failed_count: int = Field(default=0, ge=0)
    errors: ErrorSample | None = None
    delivery_ok: bool = True


class BackupStatus(BaseModel):
    last_status: Literal["success", "running", "failed", "never"]
    last_success_at: datetime | None
    # Backup diagnostics are never copied to results, logs or webhook messages.
    last_error: str | None = None


def backup_result(status: BackupStatus, now: float) -> Result:
    if status.last_status not in {"success", "running"} or status.last_error:
        return Result(status="FAIL", code="backup_failed")
    stamp = status.last_success_at
    if (
        stamp is None
        or stamp.tzinfo is None
        or not 0 <= now - stamp.timestamp() <= 26 * 3600
    ):
        return Result(status="FAIL", code="backup_stale")
    return Result()


def disk_result(total: int, available: int, warn: int, fail: int) -> Result:
    if total <= 0 or not 0 <= available <= total or not 0 < fail < warn <= 100:
        raise ValueError("invalid_disk_sample")
    if available * 100 < total * fail:
        return Result(status="FAIL", code="disk_low")
    if available * 100 < total * warn:
        return Result(status="WARN", code="disk_low")
    return Result()


def object_result(
    size: int, count: int, quota_bytes: int, quota_objects: int
) -> Result:
    if min(size, count) < 0 or min(quota_bytes, quota_objects) <= 0:
        raise ValueError("invalid_quota")
    if size >= quota_bytes or count >= quota_objects:
        return Result(status="FAIL", code="quota_full")
    if size * 100 >= quota_bytes * 80 or count * 100 >= quota_objects * 80:
        return Result(status="WARN", code="quota_near")
    return Result()


def worker_result(
    failed: int, previous: int, heartbeat: float | None, now: float
) -> Result:
    if min(failed, previous) < 0:
        raise ValueError("invalid_registry_count")
    if heartbeat is None or not 0 <= now - heartbeat <= 600:
        return Result(status="FAIL", code="worker_missing")
    if failed > previous:
        return Result(status="FAIL", code="worker_failures")
    return Result()


def error_result(current: ErrorSample, previous: ErrorSample | None) -> Result:
    baseline = previous.count if previous and current.process == previous.process else 0
    if current.count < baseline:
        raise ValueError("counter_decreased")
    return (
        Result(status="FAIL", code="server_errors")
        if current.count > baseline
        else Result()
    )


def alert_due(result: Result, alert: Alert, now: float) -> bool:
    return result != alert.notified or (
        result.status != "OK" and now - alert.sent_at >= 6 * 3600
    )


def alert_text(name: CheckName, result: Result) -> str:
    # Revalidate at the outbound boundary: persisted state is not arbitrary text.
    safe = Result.model_validate(result.model_dump())
    State(results={name: safe})
    event = "resolved" if safe.status == "OK" else "alert"
    return f"greenApple {event}: {name} {safe.status} {safe.code}"


def healthy(state: State, now: float) -> bool:
    return (
        bool(state.results)
        and 0 <= now - state.checked_at <= 900
        and state.delivery_ok
        and all(result.status == "OK" for result in state.results.values())
    )
