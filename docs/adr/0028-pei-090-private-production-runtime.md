# ADR 0028: PEI-090 private production runtime

Status: implemented for the explicitly requested PEI-090 stack; independent
review recorded in the ticket validation. Runtime acceptance belongs to supervisor.

The user's PEI-090 instruction calls for MinIO in a private production Compose
stack. ADR-0001 previously limited the pinned source build to synthetic local
development. Reuse that exact official-source build and its recorded provenance
for this requested deployment; do not silently substitute an unavailable release
image, third-party distribution or another storage product. This changes the
deployment scope, not the upstream maintenance status: community MinIO is no
longer maintained, and a source build does not fix that risk. The operator must
account for it before storing real evidence; this ticket does not claim a
maintained storage distribution or complete production security acceptance.

MinIO and its console remain on an internal Docker network without published
ports. Idempotent initialization creates the bucket and removes anonymous policy;
the existing application independently rejects bucket policies/public ACLs.
The initial single-bucket installation retains the existing shared MinIO root/S3
credentials. This gives the app storage administration authority within this
isolated instance; finer-grained service credentials are a separate hardening task.

The ticket's one-shot migrate and minio-init requirements take precedence over
the blanket restart policy: those two use restart: no; all daemons use
unless-stopped. Restarting successful jobs forever would defeat completion gates.
The migration runner owns schema upgrades. prod-up stops old app writers before
rerunning one-shots, preventing a mixed-version schema window on this single host.
No schema/data migration or destructive volume operation is introduced.

V1 §41 describes a broader /health/ready including configured storage. The explicit
PEI-090 /healthz contract checks only DB and Redis under a three-second deadline;
/health/live remains unchanged. MinIO has its own Compose health gate and startup
privacy check. /healthz does not claim ongoing storage/provider availability.
The DB check authenticates and closes without a query, avoiding psycopg's query
cancellation roundtrip that could otherwise extend the probe deadline.

Next standalone serializes rewrites at build time. Its pre-existing config needs
a valid internal origin while building; the image uses fixed http://backend:8000,
also supplied at runtime. Only NEXT_PUBLIC auth values are operator build args;
backend/worker secrets remain runtime-only. Caddy owns production API routing.
