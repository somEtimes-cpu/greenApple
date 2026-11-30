"""Bounded maintenance operations preserve ledger isolation and retry failures."""

import asyncio
from uuid import UUID

import pytest
from test_evidence_storage import DATA, DIGEST, KEY, OWNER
from test_evidence_storage_s3 import private_bucket, stub_storage

from app.storage import EvidenceObjectNotFound, EvidenceStorageUnavailable
from app.storage.memory import MemoryEvidenceStorage


def test_memory_bulk_delete_is_scoped_and_idempotent() -> None:
    async def run() -> None:
        store = MemoryEvidenceStorage()
        await store.put_private(
            access=OWNER, key=KEY, data=DATA, sha256=DIGEST, media_type="image/png"
        )
        with pytest.raises(EvidenceObjectNotFound):
            await store.delete_objects(ledger_id=UUID(int=99), keys=[KEY])
        assert await store.exists(access=OWNER, key=KEY)
        assert await store.list_objects() == ([KEY], None)
        await store.delete_objects(ledger_id=OWNER.ledger_id, keys=[KEY])
        await store.delete_objects(ledger_id=OWNER.ledger_id, keys=[KEY])
        assert await store.list_objects() == ([], None)

    asyncio.run(run())


def test_s3_bulk_delete_checks_scope_before_io_and_detects_partial_errors() -> None:
    with stub_storage() as (store, stub):
        with pytest.raises(EvidenceObjectNotFound):
            asyncio.run(store.delete_objects(ledger_id=UUID(int=99), keys=[KEY]))
        with pytest.raises(ValueError):
            asyncio.run(
                store.delete_objects(ledger_id=OWNER.ledger_id, keys=[KEY] * 1001)
            )
        private_bucket(stub)
        stub.add_response(
            "delete_objects",
            {"Errors": [{"Key": KEY, "Code": "AccessDenied"}]},
            {
                "Bucket": "greenapple-evidence",
                "Delete": {"Objects": [{"Key": KEY}], "Quiet": True},
            },
        )
        with pytest.raises(EvidenceStorageUnavailable):
            asyncio.run(store.delete_objects(ledger_id=OWNER.ledger_id, keys=[KEY]))
        private_bucket(stub)
        stub.add_response(
            "delete_objects",
            {},
            {
                "Bucket": "greenapple-evidence",
                "Delete": {"Objects": [{"Key": KEY}], "Quiet": True},
            },
        )
        asyncio.run(store.delete_objects(ledger_id=OWNER.ledger_id, keys=[KEY]))


def test_s3_listing_is_bounded_to_private_namespace_and_continuation() -> None:
    with stub_storage() as (store, stub):
        private_bucket(stub)
        stub.add_response(
            "list_objects_v2",
            {
                "Contents": [{"Key": KEY}],
                "NextContinuationToken": "next-page",
            },
            {"Bucket": "greenapple-evidence", "Prefix": "ledgers/", "MaxKeys": 1000},
        )
        assert asyncio.run(store.list_objects()) == ([KEY], "next-page")
        private_bucket(stub)
        stub.add_response(
            "list_objects_v2",
            {},
            {
                "Bucket": "greenapple-evidence",
                "Prefix": "ledgers/",
                "MaxKeys": 1000,
                "ContinuationToken": "next-page",
            },
        )
        assert asyncio.run(store.list_objects(cursor="next-page")) == ([], None)


def test_dry_run_storage_open_never_creates_a_missing_bucket() -> None:
    with stub_storage() as (store, stub):
        stub.add_client_error(
            "head_bucket",
            "NoSuchBucket",
            expected_params={"Bucket": "greenapple-evidence"},
        )
        with pytest.raises(EvidenceStorageUnavailable):
            asyncio.run(
                store._call(
                    lambda: store._initialize(create_bucket=False), check_privacy=False
                )
            )


@pytest.mark.parametrize("pending,expected", [(0, 0), (1, 1)])
def test_cleanup_cli_reports_pending_work_as_failure(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    pending: int,
    expected: int,
) -> None:
    import importlib.util
    import json
    import sys
    from pathlib import Path

    script = Path(__file__).resolve().parents[2] / "scripts/purge_orphaned_evidence.py"
    spec = importlib.util.spec_from_file_location("purge_orphaned_evidence", script)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    counts = {
        "retried": 0,
        "pending": pending,
        "scanned": 0,
        "orphaned": 0,
        "deleted": 0,
        "failed": 0,
        "invalid": 0,
    }

    async def run(*, dry_run: bool) -> dict[str, int]:
        assert not dry_run
        return counts

    monkeypatch.setattr(module, "run", run)
    monkeypatch.setattr(module.logging, "disable", lambda _: None)
    monkeypatch.setattr(sys, "argv", [str(script), "--delete"])
    assert module.main() == expected
    assert json.loads(capsys.readouterr().out) == counts
