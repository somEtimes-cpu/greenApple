"""No Docker, network, database or real financial fixtures required."""

import contextlib
import fcntl
import hashlib
import importlib.util
import io
import json
import os
import subprocess
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

spec = importlib.util.spec_from_file_location(
    "backup", Path(__file__).resolve().parents[1] / "backup.py"
)
backup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(backup)


class BackupTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.enterContext(patch.object(backup, "WORK", self.root))
        self.enterContext(patch.object(backup, "STATUS", self.root / "status.json"))
        self.enterContext(
            patch.dict(
                os.environ,
                S3_BUCKET="synthetic",
                PGDATABASE="synthetic",
                GREENAPPLE_IMAGE_TAG="synthetic",
            )
        )
        self.output = self.enterContext(contextlib.redirect_stdout(io.StringIO()))

    def s3(self, values):
        client = MagicMock()
        # Separate pages exercise pagination, including a truly empty page.
        client.get_paginator.return_value.paginate.return_value = [
            {},
            *[
                {"Contents": [{"Key": key, "ETag": '"etag"', "Size": len(data)}]}
                for key, data in values.items()
            ],
        ]

        def get_object(**kwargs):
            data = values[kwargs["Key"]]
            return {
                "Body": io.BytesIO(data),
                "ContentLength": len(data),
                "Metadata": {"sha256": hashlib.sha256(data).hexdigest()},
                "ContentType": "image/png",
            }

        client.get_object.side_effect = get_object
        return client

    def connection(self, rows):
        connection = MagicMock()
        connection.cursor.return_value.__enter__.return_value.__iter__.return_value = (
            iter(rows)
        )
        return connection

    def test_round_trip_preserves_hash_metadata_and_bounds_paths(self):
        values = {
            "../../outside": b"synthetic original",
            "/absolute/\u96ea": b"derivative",
        }
        client = self.s3(values)
        totals = backup.capture_objects(client, "synthetic", self.root)
        self.assertEqual(
            totals, {"object_count": 2, "object_bytes": sum(map(len, values.values()))}
        )
        for key in values:
            self.assertEqual(
                backup.object_path(self.root, key).parent, self.root / "objects"
            )
        source_hash = hashlib.sha256(values["../../outside"]).hexdigest()
        references = backup.verify_references(
            self.connection(
                [["../../outside", "/absolute/\u96ea", None, None, source_hash]]
            ),
            self.root,
        )
        self.assertEqual(references, 2)
        restored = MagicMock()
        restored.list_buckets.return_value = {"Buckets": []}
        with patch.object(backup, "storage", return_value=restored):
            backup.restore_objects(self.root)
        self.assertEqual(restored.put_object.call_count, 2)
        for call in restored.put_object.call_args_list:
            self.assertEqual(
                call.kwargs["Metadata"]["sha256"],
                hashlib.sha256(values[call.kwargs["Key"]]).hexdigest(),
            )

    def test_capture_rejects_corruption_and_truncation(self):
        for data, size, digest in [
            (b"bad", 3, "0" * 64),
            (b"short", 10, hashlib.sha256(b"short").hexdigest()),
        ]:
            with self.subTest(data=data):
                root = self.root / data.decode()
                root.mkdir()
                client = self.s3({"original": b"x" * size})
                client.get_object.side_effect = None
                client.get_object.return_value = {
                    "Body": io.BytesIO(data),
                    "ContentLength": size,
                    "Metadata": {"sha256": digest},
                }
                with self.assertRaises(ValueError):
                    backup.capture_objects(client, "synthetic", root)

    def test_missing_reference_and_original_db_hash_fail_closed(self):
        backup.capture_objects(
            self.s3({"original": b"synthetic"}), "synthetic", self.root
        )
        for row in [
            ["missing", None, None, None, "0" * 64],
            ["original", None, None, None, "0" * 64],
            [None, None, None, None, "0" * 64],
        ]:
            with (
                self.subTest(row=row),
                self.assertRaises((ValueError, FileNotFoundError)),
            ):
                backup.verify_references(self.connection([row]), self.root)

    def test_health_fails_on_never_failed_stale_future_or_corrupt_status(self):
        self.assertFalse(backup.healthy(backup.load_status()))
        for hours, status, expected in [
            (0, "success", True),
            (25, "running", True),
            (27, "success", False),
            (0, "failed", False),
            (-1, "success", False),
        ]:
            state = {
                "last_success_at": (
                    datetime.now(UTC) - timedelta(hours=hours)
                ).isoformat(),
                "last_status": status,
            }
            self.assertEqual(backup.healthy(state), expected)
        self.assertFalse(
            backup.healthy({"last_success_at": "bad", "last_status": "success"})
        )
        backup.STATUS.write_text("broken json")
        self.assertFalse(backup.healthy(backup.load_status()))
        backup.STATUS.write_text("[]")
        self.assertFalse(backup.healthy(backup.load_status()))
        self.assertFalse(
            backup.healthy(
                {
                    "last_status": "running",
                    "last_success_at": backup.utc_now(),
                    "last_error": "capture_failed",
                }
            )
        )

    def test_failed_run_retains_success_redacts_error_and_cleans_staging(self):
        previous = backup.utc_now()
        backup.write_json(backup.STATUS, {"last_success_at": previous})
        with (
            patch.object(backup, "capture", side_effect=RuntimeError("SECRET receipt")),
            patch.object(backup, "publish_backup") as publish,
        ):
            with self.assertRaises(RuntimeError):
                backup.backup()
        state = backup.load_status()
        self.assertEqual(state["last_success_at"], previous)
        self.assertEqual(state["last_error"], "capture_failed")
        self.assertEqual(state["last_status"], "failed")
        self.assertNotIn("SECRET", backup.STATUS.read_text() + self.output.getvalue())
        self.assertFalse((self.root / "snapshot").exists())
        publish.assert_not_called()

    def test_retention_and_weekly_check_failure_are_not_success(self):
        for failure in ["forget", "check"]:

            def run(*args, **kwargs):
                if args[0] == failure:
                    raise RuntimeError("SECRET")

            with (
                self.subTest(failure=failure),
                patch.object(backup, "capture"),
                patch.object(backup, "publish_backup"),
                patch.object(backup, "restic", side_effect=run),
            ):
                with self.assertRaises(RuntimeError):
                    backup.backup()
                self.assertEqual(backup.load_status()["last_status"], "failed")

    def test_retention_and_check_cadence(self):
        with (
            patch.object(backup, "capture"),
            patch.object(backup, "publish_backup"),
            patch.object(backup, "restic") as restic,
        ):
            backup.backup()
            self.assertTrue(backup.healthy(backup.load_status()))
            forget = restic.call_args_list[0].args
            self.assertIn("--prune", forget)
            self.assertEqual(forget[forget.index("--keep-daily") + 1], "7")
            self.assertEqual(forget[forget.index("--keep-weekly") + 1], "4")
            self.assertEqual(forget[forget.index("--keep-monthly") + 1], "6")
            self.assertEqual(restic.call_args_list[1].args, ("check",))
            restic.reset_mock()
            backup.backup()
            self.assertEqual(restic.call_count, 1)
            state = backup.load_status()
            state["last_check_at"] = (datetime.now(UTC) - timedelta(days=8)).isoformat()
            backup.write_json(backup.STATUS, state)
            backup.backup()
            self.assertEqual(restic.call_args.args, ("check",))

    def test_concurrent_run_does_not_overwrite_status(self):
        with (self.root / "run.lock").open("w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaises(BlockingIOError):
                backup.backup()
        self.assertFalse(backup.STATUS.exists())

    def test_only_successful_restic_snapshot_gets_complete_tag(self):
        def result(*args, **kwargs):
            kwargs["stdout"].write(
                json.dumps({"message_type": "summary", "snapshot_id": snapshot}) + "\n"
            )

        for snapshot in ["a" * 8, "a" * 64]:
            with (
                self.subTest(snapshot=snapshot),
                patch.object(backup, "command", side_effect=result),
                patch.object(backup, "restic") as restic,
            ):
                backup.publish_backup()
                restic.assert_called_once_with(
                    "tag", "--add", backup.TAG, "--remove", "pei-pending-v1", snapshot
                )
        with (
            patch.object(
                backup,
                "command",
                side_effect=subprocess.CalledProcessError(3, "restic"),
            ),
            patch.object(backup, "restic") as restic,
        ):
            with self.assertRaises(subprocess.CalledProcessError):
                backup.publish_backup()
            restic.assert_not_called()
        self.assertFalse((self.root / "restic-result.jsonl").exists())

    def test_snapshot_and_restore_target_validation(self):
        with patch.object(backup, "restic") as restic:
            with self.assertRaises(ValueError):
                backup.restore("--malicious")
            restic.assert_not_called()
            (self.root / "restore").mkdir()
            with self.assertRaises(FileExistsError):
                backup.restore("latest")
            restic.assert_not_called()
        client = MagicMock()
        client.list_buckets.return_value = {"Buckets": [{"Name": "occupied"}]}
        with (
            patch.object(backup, "storage", return_value=client),
            self.assertRaises(ValueError),
        ):
            backup.restore_objects(self.root)
        client.put_object.assert_not_called()

    def test_verify_rejects_db_mismatch_missing_objects_and_corruption(self):
        root = backup.restored_root()
        root.mkdir(parents=True)
        values = {"original": b"synthetic"}
        counts = {"transactions": 1, "evidence_files": 1, "alembic_revision": "test"}
        totals = backup.capture_objects(self.s3(values), "synthetic", root)
        backup.write_json(root / "manifest.json", {**counts, **totals})
        with (
            patch.object(backup, "database"),
            patch.object(backup, "verify_references", return_value=1),
            patch.object(backup, "db_manifest", return_value=counts) as db_manifest,
            patch.object(backup, "storage", return_value=self.s3(values)) as storage,
            patch.object(backup.shutil, "rmtree") as cleanup,
        ):
            backup.verify()
            cleanup.assert_called_once_with(backup.WORK / "restore")
            self.assertIn(
                "PASS transactions=1 evidence_files=1 objects=1", self.output.getvalue()
            )
            for mismatch in ["transactions", "evidence_files", "alembic_revision"]:
                db_manifest.return_value = {**counts, mismatch: "different"}
                with self.assertRaises(ValueError):
                    backup.verify()
            db_manifest.return_value = counts
            for objects in [{}, {"original": b"corrupted"}]:
                storage.return_value = self.s3(objects)
                with self.assertRaises(ValueError):
                    backup.verify()

    def test_restart_marks_interrupted_run_failed_and_waits_before_retry(self):
        backup.write_json(
            backup.STATUS,
            {
                "last_status": "running",
                "last_attempt_at": backup.utc_now(),
                "last_success_at": backup.utc_now(),
            },
        )
        with (
            patch.object(
                backup.time, "sleep", side_effect=RuntimeError("stop test")
            ) as sleep,
            patch.object(backup, "backup") as run,
            self.assertRaises(RuntimeError),
        ):
            backup.schedule()
        self.assertEqual(backup.load_status()["last_error"], "interrupted")
        self.assertFalse(backup.healthy(backup.load_status()))
        run.assert_not_called()
        sleep.assert_called_once_with(60)

    def test_dump_and_counts_share_exported_snapshot_before_publication(self):
        connection = MagicMock()
        connection.execute.return_value.fetchone.return_value = ["snapshot-token"]
        with (
            patch.object(backup, "database") as database,
            patch.object(
                backup, "db_manifest", return_value={"transactions": 7}
            ) as counts,
            patch.object(backup, "capture_objects", return_value={"object_count": 0}),
            patch.object(backup, "storage"),
            patch.object(backup, "verify_references") as references,
            patch.object(backup, "command") as command,
            patch.object(backup.shutil, "copytree") as recovery,
        ):
            database.return_value.__enter__.return_value = connection
            backup.capture(self.root)
            self.assertEqual(
                connection.execute.call_args_list[0].args,
                ("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY",),
            )
            self.assertEqual(
                connection.execute.call_args_list[1].args,
                ("SELECT pg_export_snapshot()",),
            )
            counts.assert_called_once_with(connection)
            references.assert_called_once_with(connection, self.root)
            self.assertIn("--snapshot=snapshot-token", command.call_args.args)
            self.assertIn("--format=custom", command.call_args.args)
            recovery.assert_called_once_with(
                "/opt/backup/recovery", self.root / "recovery"
            )
            self.assertEqual(
                backup.read_json(self.root / "manifest.json")["transactions"], 7
            )


if __name__ == "__main__":
    unittest.main()
