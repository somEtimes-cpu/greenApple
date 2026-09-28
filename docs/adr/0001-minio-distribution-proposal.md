# MinIO distribution for local infrastructure

Status: Proposed — Engineer Lead decision required (PERA-5)

The approved stack specifies MinIO. On 2026-09-28, pulling
`minio/minio:RELEASE.2025-09-07T16-13-09Z` failed with pull access denied;
the same tag on `quay.io/minio/minio` failed with HTTP 401.
The upstream README states that community distribution is source-only and the
repository is no longer maintained:
https://github.com/minio/minio/blob/master/README.md

Proposed next action: Engineer Lead review whether to retain MinIO using a
reviewed source commit and a reproducible locally built image, including a
pinned build toolchain and client/health tooling. This preserves the selected
storage interface but introduces ongoing build/security maintenance.
Alternatively the Lead can escalate a storage product change for explicit user
approval. No alternative storage product or third-party mirror is adopted here.

Until resolved, PEI-004 is incomplete: MinIO startup, private object checks and
three-service persistence checks have not passed. The Compose MinIO tag is an
unusable draft pending that decision, not a delivered dependency pin.
