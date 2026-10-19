# ADR-0015: RQ evidence preprocessing worker

Status: accepted — supervisor D1–D6, 2026-10-18.

- **D1:** RQ uses the existing Compose Redis. `worker` builds the backend image
  and changes its command; `make dev-worker` runs the same package on the host.
  Pin rq/redis with uv; no additional infrastructure or duplicated domain logic.
  The opt-in `worker` profile preserves existing infrastructure-only dev checks.
- **D2:** Supersedes ADR-0013 D1: after upload commits, enqueue one
  `preprocess_evidence` job per bundle and return without preprocessing.
  Enqueue failure retains the committed upload and pending files. The exported
  enqueue function is the re-enqueue seam for PEI-041; no endpoint/outbox now.
- **D3:** Queue arguments contain only ledger/bundle UUID strings, serialized as
  JSON. Reload both IDs together; recover the creator and current editor/owner
  membership from the DB, then reuse the PEI-033 authorized stage. Revocation
  prevents new work. Verified completed files and terminal failures are skipped.
  Existing per-file advisory locks protect duplicate jobs and original retirement.
- **D4:** Three total attempts, delays 10s then 30s, for unavailable storage/DB
  and advisory-lock contention. Deterministic content/integrity failures end
  immediately. Continue independent files. A nullable constrained per-file
  `preprocessing_failure_code` records terminal failure; no bundle transitions.
  Jobs log only IDs/stable codes as JSON; exceptions are sanitized before RQ.
  If DB remains unavailable at exhaustion, persisting failure is impossible:
  the job fails visibly in Redis/logs and files remain pending until PEI-041
  recovery. Redis is a trusted private runtime boundary, never public.
- **D5:** Existing `not_processed` means pending; add `failed`. The bundle view
  polls every 2s while any displayed file is pending, at most 2 minutes per open
  bundle; cancel on close, route/scope change and unmount. Preserve selection
  and loaded pages; no overlapping polls. Tiles show “Processing…” / existing
  “Preview unavailable”. PDFs retain document behavior. No failure dashboard.
- **D6:** Reduce Next proxy timeout from 30 to **8 minutes**, also used by the
  browser upload deadline. At the default maximum 100 MiB plus 64 KiB framing,
  a 2 Mbit/s uplink takes ~420s; 60s for bounded validation/object writes gives
  480s. This is the smallest rounded minute covering that explicit slow-link
  budget. Slower links may time out with uncertain outcomes; refresh first.
  JSON/image calls retain 20s limits; global rewrite body buffering is unchanged.

Migration is additive/null by default, no backfill/data rewrite. Deploy migration
before API/worker, then frontend. Application rollback retains the column and
originals; do not downgrade a populated database during routine rollback.
