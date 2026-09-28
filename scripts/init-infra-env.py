"""Create local-only credentials without overwriting an existing configuration."""

import os
import secrets
from pathlib import Path

path = Path(__file__).resolve().parents[1] / ".env"
try:
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
except FileExistsError:
    print("Using existing .env (unchanged).")
else:
    with os.fdopen(descriptor, "w") as config:
        for name in ("POSTGRES_PASSWORD", "S3_ACCESS_KEY_ID", "S3_SECRET_ACCESS_KEY"):
            config.write(f"{name}={secrets.token_hex(24)}\n")
    print("Created private local .env.")
