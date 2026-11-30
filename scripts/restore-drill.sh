#!/usr/bin/env bash
set -euo pipefail
set +x
umask 077
cd "$(dirname "$0")/.."

snapshot=${1:-latest}
if [[ "$snapshot" != latest && ! "$snapshot" =~ ^[0-9a-f]{8,64}$ ]]; then
  echo 'FAIL snapshot_id'
  exit 1
fi

# Never accept a caller-supplied project name or reuse another project's volumes.
project="greenapple-drill-$(openssl rand -hex 12)"
export DRILL_POSTGRES_PASSWORD="$(openssl rand -hex 32)"
export DRILL_S3_ACCESS_KEY_ID="$(openssl rand -hex 16)"
export DRILL_S3_SECRET_ACCESS_KEY="$(openssl rand -hex 32)"
read -r -a compose_command <<< "${COMPOSE:-docker compose}"
compose=("${compose_command[@]}" --project-name "$project"
  --env-file "${BACKUP_ENV_FILE:-deploy/.env.prod}"
  -f deploy/docker-compose.restore-drill.yml)

cleanup() {
  result=$?
  trap - EXIT
  if ! "${compose[@]}" down --volumes --remove-orphans >/dev/null 2>&1; then
    echo 'FAIL drill_cleanup'
    result=1
  fi
  if (( result != 0 )); then echo 'FAIL restore_drill'; fi
  exit "$result"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

"${compose[@]}" config --quiet >/dev/null 2>&1
"${compose[@]}" up -d --wait --wait-timeout 180 postgres minio >/dev/null 2>&1
"${compose[@]}" run --rm -T --no-deps backup restore "$snapshot" 2>/dev/null
"${compose[@]}" run --rm -T --no-deps migrate >/dev/null 2>&1
"${compose[@]}" run --rm -T --no-deps backup verify 2>/dev/null
# Cleanup must succeed before reporting the drill's final result.
"${compose[@]}" down --volumes --remove-orphans >/dev/null 2>&1
trap - EXIT
echo 'PASS restore_drill'
