import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "restore-drill.sh"


class DrillShellTests(unittest.TestCase):
    def test_private_random_project_and_cleanup_on_every_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            fake = root / "compose"
            events = root / "events"
            fake.write_text(
                f"#!{sys.executable}\n"
                + """
import json, os, sys
from pathlib import Path
args = sys.argv[1:]
with Path(os.environ["EVENTS"]).open("a") as output:
    output.write(json.dumps(args) + "\\n")
failure = os.environ["FAIL_STEP"]
if failure and failure in args:
    print("SECRET upstream diagnostics", file=sys.stderr)
    sys.exit(1)
if "verify" in args:
    print("PASS transactions=1 evidence_files=2 objects=4")
"""
            )
            fake.chmod(0o700)
            for failure in ["", "config", "up", "restore", "migrate", "verify", "down"]:
                with self.subTest(failure=failure):
                    events.write_text("")
                    env = {
                        **os.environ,
                        "COMPOSE": str(fake),
                        "EVENTS": str(events),
                        "FAIL_STEP": failure,
                        "BACKUP_ENV_FILE": "/dev/null",
                        "COMPOSE_PROJECT_NAME": "greenapple-prod",
                    }
                    result = subprocess.run(
                        ["bash", str(SCRIPT)],
                        env=env,
                        text=True,
                        capture_output=True,
                        check=False,
                    )
                    self.assertEqual(result.returncode == 0, failure == "")
                    self.assertNotIn("SECRET", result.stdout + result.stderr)
                    calls = [
                        json.loads(line) for line in events.read_text().splitlines()
                    ]
                    project = calls[0][calls[0].index("--project-name") + 1]
                    self.assertRegex(project, r"^greenapple-drill-[0-9a-f]{24}$")
                    for call in calls:
                        self.assertEqual(
                            call[call.index("--project-name") + 1], project
                        )
                        self.assertNotIn("deploy/docker-compose.prod.yml", call)
                    self.assertIn("down", calls[-1])
                    self.assertIn("--volumes", calls[-1])
                    self.assertEqual(
                        "PASS restore_drill" in result.stdout, failure == ""
                    )


if __name__ == "__main__":
    unittest.main()
