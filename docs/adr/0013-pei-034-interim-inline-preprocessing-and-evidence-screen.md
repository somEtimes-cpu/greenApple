# ADR-0013: Interim inline preprocessing and Evidence screen

Status: D1 superseded by [ADR-0015](0015-pei-040-rq-worker.md); D2 remains accepted.

PEI-032 stores originals, PEI-033 provides a callable preprocessing stage, and
PEI-040 will add the queue. A viewer needs derivatives and an upload entry point.

**D1:** Until PEI-040, call PEI-033 sequentially after successful PEI-032 upload
commit, inside the same request and existing upload/decoder/storage limits.
Preprocessing failure never fails or compensates the successful upload. Retain
originals according to PEI-033 verification rules; incomplete derivatives or
retained original metadata mean `not_processed` and “Preview unavailable”.
An acknowledgement/unlock failure after durable original retirement does not
recreate retired bytes or undo completed preprocessing. Continue other files. PEI-040
must replace this hook with queued preprocessing; no background task is added.
This explicitly supersedes the interim separate upload/process invocation in
the PEI-033 design and V1 asynchronous workflow for this stage only.

**D2:** PEI-034 owns a minimal `/evidence` upload-and-view screen because no other
ticket owns upload UI. It does not implement PEI-084 processing inbox behavior,
reordering, transaction attachment, OCR, proposals or queue management.

Use authorized binary content responses, not presigned URLs. Membership is
checked for every metadata/content request; fixed MIME, nosniff and no-store
headers bound browser handling. Session-aware fetch creates ephemeral blob URLs;
CSP admits only `blob:` for images, no object-storage origin or PDF embedding.
URLs/bytes are never logged or persisted. PDFs show document tiles.

Five equally sized mobile destinations keep the capture action centered:
History · Reports · + · Evidence · Targets; viewer mode has four equal links.
Desktop includes Evidence in the existing SideNav.

Tradeoffs: inline work extends request latency until PEI-040; storage buffers at
most one bounded object per content request. Next's existing external rewrite
clones request bodies with a 10 MiB default cap and a 30-second upstream timeout.
Set its existing `experimental.proxyClientMaxBodySize` to 100 MiB + 64 KiB,
matching the UI/default backend bundle limit and PEI-032 multipart overhead,
and `experimental.proxyTimeout` to 30 minutes, matching the interim upload
client deadline. These settings apply globally to Next rewrites; normal browser
JSON/image calls retain their 20-second deadline and backend validation remains
authoritative. Next may buffer about 100 MiB per upload in Node before backend
authorization completes; concurrent uploads multiply that memory. This uses the
existing private/personal V1 deployment boundary; no new proxy is added.
PEI-040 should restore a short upload timeout when queued processing replaces
inline work. No migration or new dependency.
Rollback removes invocation/screen/routes while preserving private evidence.
