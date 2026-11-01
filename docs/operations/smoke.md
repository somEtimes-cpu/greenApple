# Private production smoke checks (PEI-095)

This suite exercises an **already running** production stack through its normal
UI/API and real application authentication. It has no webServer or auth/data
intercepts. Run from the Mac/XPS checkout using installed pnpm dependencies and
Chromium (`pnpm --filter frontend exec playwright install chromium`). The runner
must reach the application's HTTPS hostname through Tailscale and the browser
must reach Supabase. Keep the worker, Redis, private object storage and configured
OCR/semantic providers running. The target must already have its approved schema;
this suite never migrates, seeds directly, or reads environment files.

For a supervisor's local production stack use **mock OCR/semantic providers** and
an available synthetic IdP that actually implements password sign-in and issues
JWTs verifiable by the backend. It must use HTTPS (a synthetic HTTPS domain with a
trusted local certificate is suitable). A stub `/me`, a client token injection,
`AUTH_*` HTTP URLs, or an auth bypass does not meet the prerequisites. If no such
IdP is available, list the tests locally and leave execution to the XPS operator.
On XPS the same suite works with mock or real providers: it checks proposal
availability, not any model-guessed merchant/category/amount. Real providers send
only generated synthetic receipt content and may incur the usual provider charge.
Do not change a real workload's provider configuration during processing.

## Dedicated account and ledger

1. In the configured Supabase project, have an administrator create a separate
   confirmed email/password account used **only** for smoke. No service-role key
   goes into the test runner. Use a distinct account from the owner's real data.
2. Sign in once to provision its personal ledger (default name **Personal**).
   In browser DevTools Network, inspect the authenticated `/api/v1/me` response
   locally and copy only `ledgers[0].id`, its UUID. Do not export the response,
   request headers, HAR or session tokens. No database write or rename is needed.
3. Confirm the smoke account has **exactly one** membership, as owner of that
   ledger, with the normal default categories including Unclassified. Set
   `SMOKE_LEDGER_ID` to its UUID. The suite checks all these membership/currency
   conditions before any financial write. Run one smoke invocation at a time;
   do not add real data or other members to this ledger.

## Run without saving credentials

Use a private interactive **Bash** session, with shell tracing/debugging disabled.
The prompts below keep credentials out of shell history and files. A trusted
secret manager can inject the same environment variables instead.

```bash
set +x
read -r -p 'Private app origin: ' SMOKE_BASE_URL
read -r -p 'Dedicated smoke ledger UUID: ' SMOKE_LEDGER_ID
read -r -s -p 'Smoke email: ' SMOKE_EMAIL; printf '\n'
read -r -s -p 'Smoke password: ' SMOKE_PASSWORD; printf '\n'
export SMOKE_BASE_URL SMOKE_LEDGER_ID SMOKE_EMAIL SMOKE_PASSWORD
make smoke
unset SMOKE_EMAIL SMOKE_PASSWORD SMOKE_LEDGER_ID SMOKE_BASE_URL
```

`SMOKE_BASE_URL` is an origin such as `https://<host>.<tailnet>.ts.net` (no path,
credentials, query, fragment). Loopback HTTP is allowed only for the local app
proxy; production IdP settings still require HTTPS. Only `SMOKE_EMAIL` and
`SMOKE_PASSWORD` supply credentials. Do not put them in command arguments, files,
CI output, `storageState`, traces or screenshots. Do not enable `DEBUG`, `PWDEBUG`,
record HAR, override the reporter or use UI/trace mode for a real smoke account.
The suite has traces/screenshots/video off, no HTML reporter, no console forwarding,
and `preserveOutput: never`. Native `.last-run.json` can contain payload-free test
IDs/status only; no saved session. The browser context is new for every test.

Discovery needs no credentials/server and performs no login:

```sh
pnpm --filter frontend exec playwright test --config playwright.smoke.config.ts --list
```

## Flows and cleanup

One worker, no retries, serial cases, desktop (1440×900) then mobile (390×844):

- Login and verify the dedicated ledger. Every case signs in with a fresh context.
- Manual transaction: create a USD 1.0000 Unclassified purchase with a unique
  `PEI-smoke-<UUID>` merchant/note, then void it through the UI.
- Upload/proposal/evidence: draw a synthetic test receipt PNG in browser memory,
  upload it, wait up to 25 minutes for a pending proposal, open review and reject,
  then open receipt files and verify a private blob image actually loaded.
- Reimbursement: create a second synthetic USD 1.0000 expense, create a uniquely
  named claim, attach the expense, cancel the claim, detach the expense, delete
  the empty claim and void the expense. A previously voided expense cannot be
  attached: this order preserves the backend's existing invariant.
- Reports: open cash flow and personal spending and verify their responses/UI.

Cleanup uses the same authenticated scoped API and only IDs created by the case,
in `finally` blocks; it also runs after an assertion failure. It does not delete
financial audit history: voided transactions, their synthetic merchant records,
rejected bundles/files/extractions/proposals, and audit events remain in the dedicated
smoke ledger. There is no evidence-delete API. Account deletion alone does not purge
application data. Budget storage for these small synthetic records; do not run
this suite against a personal ledger. A run is not a backup/restore test.

Output uses fixed PASS/FAIL/SKIP step names, never payloads/credentials or DOM
snapshots. Exit status is authoritative. If `cleanup` fails, or the process is
killed/network lost after a write commits, open the dedicated smoke ledger:
void remaining `PEI-smoke-…` transactions; cancel matching claims, detach their
members and delete empty claims; reject pending proposals for generated receipts.
If processing continues after the 25-minute deadline, wait for the worker and
reject its eventual proposal manually. Do not erase audit rows/objects directly.
Each retry creates independent names; inspect leftovers before rerunning.

Live success, phone-over-cellular access, rejected-device access and XPS reboot
checks remain **pending operator** until recorded. The suite alone does not prove
tailnet ACLs, firewall posture, real email recovery or offsite backups.
