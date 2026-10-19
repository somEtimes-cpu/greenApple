#!/usr/bin/env bash
# Run from the repository root; never update locks or auto-fix findings.
set -euo pipefail
backend_audit=(uvx pip-audit==2.9.0 --no-deps --disable-pip)
frontend_audit=(pnpm audit --prod --audit-level high)
while read -r advisory comment; do
  [[ -z "$advisory" || "$advisory" == \#* ]] && continue
  if [[ ! "$advisory" =~ ^GHSA-[23456789cfghjmpqrvwx]{4}-[23456789cfghjmpqrvwx]{4}-[23456789cfghjmpqrvwx]{4}$ || "$comment" != \#?* ]]; then
    echo 'Invalid audit exception: require GHSA ID and review comment.' >&2
    exit 1
  fi
  backend_audit+=(--ignore-vuln "$advisory")
  frontend_audit+=(--ignore "$advisory")
done < .github/audit-ignores.txt

requirements=$(mktemp)
trap 'rm -f "$requirements"' EXIT
uv export --frozen --package personal-expense-intelligence-backend --no-dev \
  --no-hashes --no-emit-workspace --output-file "$requirements" > /dev/null
failed=0
"${backend_audit[@]}" -r "$requirements" || failed=1
"${frontend_audit[@]}" || failed=1
exit "$failed"
