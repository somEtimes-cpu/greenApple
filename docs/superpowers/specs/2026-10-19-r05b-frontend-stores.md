# R05b — frontend store refactor

Goal: preserve UI, requests, contracts, errors, cooldowns and session/ledger behavior.
Readers: existing providers/hooks, transaction components and controller tests; public exports stay put.
Writers: four controllers; APIs/auth coordinator and persisted data are unchanged.
State shapes stay identical; transaction working data remains separate from its published snapshot.
`lib/external-store.ts` owns snapshots, synchronous subscription and publication for all four stores.
Silent snapshot replacement preserves evidence cleanup and workspace scope-before-observer ordering.
`lib/operation-tracker.ts` owns per-channel attempt identity, abort, cancellation and safe completion.
Attempt metadata stays typed at each feature; identity replaces redundant numeric sequences.
Scope checks stay feature-owned: evidence requires scope identity; reports compare epoch/user/ledger;
targets additionally require role, selection, revision and baseline identity; transactions own auth recovery.
Transactions split into state, scope/session, references, history, detail/void and draft/save modules.
A small factory composes them; shared working state carries revisions and history reset invariants.
The React provider/hooks and all action names/signatures remain unchanged.
Scope publication must purge private consumers synchronously before workspace observer notification.
Session epoch invalidates old attempts even when the user and ledger return to the same IDs.
Every existing post-await guard remains; remove only synchronous duplicate checks with a proven owner.
Targets retain revision/role guards; evidence retains object-URL cleanup and bounded polling.
No new dependencies, API helpers, request behavior, schema changes or durable migration.
Forward/rollback: deploy/revert the frontend bundle as a unit; old and new clients use identical APIs.

Plan:
1. Add/test the store and tracker primitives, then migrate the four stores.
2. Move transaction responsibilities behind small typed interfaces and preserve public re-exports.
3. Audit removed checks and request calls; independent security/quality review against the old code.
4. Run format, format:check, lint, typecheck, Vitest and make check-frontend.
5. Supervisor runs browser and backend-hosted e2e; no Playwright in this sandbox.
Deduplicated gates: evidence selection; report/target read starts; workspace write, history and edit starts; same-turn session assignments. Post-await and post-publication gates stay.
Independent security/quality review passed; all 22 request calls and public signatures match. Format, lint, types, 790 tests and production build passed; browser checks remain with supervisor.
