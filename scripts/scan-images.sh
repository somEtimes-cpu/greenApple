#!/usr/bin/env bash
# Run from the repository root. Builds the production images with placeholder
# configuration and scans every image the stack runs for vulnerabilities that
# already have a fix. Prints fixable HIGH and CRITICAL findings; exits nonzero
# only for a fixable CRITICAL one not reviewed in .trivyignore.yaml.
# With --build-only, it stops after proving every image still builds.
set -euo pipefail
compose_file=deploy/docker-compose.prod.yml
env_file=$(mktemp)
trap 'rm -f "$env_file"' EXIT
# The build only needs each required variable set; none of these is a secret.
while read -r name; do
  case "$name" in
    NEXT_PUBLIC_SUPABASE_URL) echo "$name=https://placeholder.supabase.co" ;;
    NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY) echo "$name=sb_publishable_placeholder" ;;
    *) echo "$name=placeholder" ;;
  esac
done < <(grep -oE '\$\{[A-Z0-9_]+:\?' "$compose_file" | tr -d '${:?' | sort -u) > "$env_file"
compose=(docker compose -f "$compose_file" --env-file "$env_file")
"${compose[@]}" build --quiet
[[ "${1:-}" == --build-only ]] && exit 0
scan=(trivy image --quiet --scanners vuln --ignore-unfixed --ignorefile .trivyignore.yaml)
failed=0
for image in $("${compose[@]}" config --images | sort -u); do
  echo "== $image"
  "${scan[@]}" --severity HIGH,CRITICAL --format table "$image"
  "${scan[@]}" --severity CRITICAL --exit-code 1 --format json "$image" > /dev/null || failed=1
done
exit "$failed"
