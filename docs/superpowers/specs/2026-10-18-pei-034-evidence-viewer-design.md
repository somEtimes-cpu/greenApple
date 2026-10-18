# PEI-034 — Evidence viewer design and implementation plan

2026-10-18 · Full tier · Supervisor-authorized scope; no git writes.

## Contract and ownership

Reuse PEI-032 upload, PEI-033 preprocessing, PEI-031 private storage and the
ledger role dependency. Add viewer reads to the evidence service/HTTP boundary.
After acknowledged upload commit, sequentially preprocess each raster file in
the request. Catch each processing exception independently; return the original
201 upload receipt even on failure. Never compensate an acknowledged upload.
PDFs retain originals and show document tiles. Complete verified derivative keys
and recorded original retirement determine `processed`; otherwise the raster is
`not_processed`. PDF state is `document`. A post-completion acknowledgement or
unlock error does not undo a durably completed stage or recreate retired bytes.
No new persisted state, dependency, job, extraction or financial behavior.

## HTTP shapes

All paths below are under `/api/v1/ledgers/{ledger_id}/evidence`.
All responses/errors are `Cache-Control: no-store`. Reads require viewer+.

- `GET /bundles?limit=20&cursor=<last bundle UUID>`: newest `(created_at,id)`
  first; limit 1..50; `{items: [{id,title,created_at,file_count,first_file}],
  next_cursor: UUID|null}`. Cursor resolves only inside the authorized ledger.
  Bound result rows; batch first-file metadata/counts, no per-bundle queries.
- `GET /bundles/{bundle_id}?after_file_order=-1`: `{id,title,created_at,files,
  next_file_order}`; ordered file pages of 100, continuation is last file order
  or null. Current upload cap is 20; continuation avoids future unbounded reads.
- File metadata: `{id,file_order,media_type,state}`; no names, hashes, keys,
  storage URLs, raw failures or model output.
- `GET /files/{file_id}/download?variant=thumbnail|processing|archival`:
  authenticated, bounded binary response (storage contract ≤20 MiB), fixed
  WEBP/PNG MIME, `nosniff`, private/no-store. Missing variant/unprocessed/PDF is
  404. Match the exact deterministic ledger/bundle/file/variant key before IO.
  Unrelated ledger, file and missing resources have the same fixed 404 envelope.

Authenticated bytes avoid browser-direct bearer URLs, presigned URL logging or
persistence, expiry races and object-storage CSP/CORS origins. Existing storage
`get` buffers a bounded object; transport returns it without extra decoding.
The frontend fetches through the session-aware API transport, creates only
temporary blob URLs, revokes on cleanup/scope changes and never persists bytes.
Only `blob:` is added to CSP `img-src`; evidence routes join its matcher.

## Screen

Reuse shared controls, shell, dialog and calm-paper tokens. `/evidence` has a
multi-file upload card (JPEG/PNG/WEBP/PDF; mobile capture), pending/error states,
paginated bundle grid (first thumbnail, count, date), ordered bundle thumbnails,
and dialog with previous/next, arrow keys, Escape, focus trap and restoration.
Unprocessed image or failed content fetch shows “Preview unavailable”; PDF a
document tile. Hide upload for viewer role; backend remains authoritative.
Navigation uses five equal mobile slots: History, Reports, +, Evidence, Targets;
read-only mode uses four equal destinations. Desktop adds Evidence.

## Plan / proof

1. [x] Add ADR and regression tests for reads/auth/fallback/inline failure.
2. [x] Implement scoped metadata queries, content delivery and inline hook;
   update exact route inventories and affected upload expectations.
3. [x] Implement contracts/session-aware multipart and blob transport, screen,
   navigation/CSP, unit tests and synthetic desktop/mobile Playwright flow.
4. [x] Run focused PostgreSQL/backend gates and frontend type/lint/unit/build;
   independent security/code review, fix findings, document ≤60-line validation
   and ticket status. Browser execution follows HANDOFF sandbox restrictions.

## Risks and rollback

Inline sequential work can take up to the existing per-file decoder/storage
timeouts times 20; the upload client and existing Next rewrite use a fixed
30-minute deadline, without automatic retries. Next's body clone cap is raised
from 10 MiB to 100 MiB + 64 KiB to carry the default bounded multipart bundle;
backend limits remain authoritative. These existing rewrite settings are global;
ordinary browser JSON/image calls still time out after 20 seconds. See ADR-0013
for the interim deployment exception. PEI-040 replaces the hook with queue
dispatch and can shorten upload timeouts.
Revocation blocks subsequent content requests; bytes already delivered cannot
be recalled. Disable routes/screen/hook to roll back; retain private derivatives
and existing audit/original-retirement semantics. No schema/data migration.
