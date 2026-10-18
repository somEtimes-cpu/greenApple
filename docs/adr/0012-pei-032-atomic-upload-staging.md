# ADR-0012 — PEI-032 atomic upload staging

Status: Accepted under PEI-032 ticket and supervisor Task 13b authorization
Date: 2026-10-18

## Context

V1 §16 describes JSON bundle creation followed by a multipart append-files call.
The PEI-032 task explicitly requests one upload creating a bundle with ordered
files and compensating storage writes on failure. DESIGN §7.1 treats one Add
operation as one bundle. No evidence HTTP consumers currently exist.

## Decision

Stage the bundle-create route as one multipart request containing files and
optional source_type/title. Keep V1's `/evidence/bundles` spelling. Defer empty
JSON creation and append-to-existing-bundle APIs until a ticket needs them.
Retain the schema/domain model and future split/merge/reorder capabilities.
Add a configurable 100 MiB aggregate default alongside V1's 20 files/20 MiB.

SECURITY §8 requires decoder validation. Task 13b explicitly approves pinned
python-multipart, Pillow and pypdf at stable releases at least two weeks old.
Pillow verifies/decodes without transformation; pypdf strictly parses structure,
with no rendering or text extraction. Bounded subprocess validation rejects
unsafe PDFs and oversized images. Magic checks remain in-repository signatures.

## Consequences

New callers receive atomic bundle creation and predictable file order. A future
append API must enforce existing-bundle counts/bytes and concurrency separately.
Original bytes remain private and unchanged until PEI-033 verifies derivatives.
S3 and PostgreSQL cannot share a distributed transaction: compensation covers
ordinary failures, while crashes, cleanup outages and ambiguous DB commits
require reconciliation and must be reported without deleting valid evidence.
