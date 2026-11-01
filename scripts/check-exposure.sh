#!/usr/bin/env bash
set -euo pipefail
# No env files or process arguments are printed by the checker.
exec python3 "$(dirname "$0")/check_exposure.py" "$@"
