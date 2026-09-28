# ADR 0001: Source-built MinIO for isolated local development

Status: Bounded approach authorized by Engineer Lead in PERA-5 on 2026-09-28;
implementation pending independent review.

## Context and decision

The approved stack specifies MinIO. Docker Hub and Quay release-image pulls
failed in this environment. The upstream README states that community
MinIO is source-only and no longer maintained:
https://github.com/minio/minio/blob/master/README.md

Retain MinIO for isolated, synthetic Milestone 0 local development by building
from official upstream source. No substitute product or third-party mirror is
introduced. This is not approval for XPS production or real financial evidence.
A separate reviewed storage/security decision is required before either use.
A source build does not restore security maintenance.

## Exact inputs and provenance

On 2026-09-28, `git ls-remote` against the official HTTPS repositories resolved:

- `https://github.com/minio/minio.git`, annotated release
  `RELEASE.2025-09-07T16-13-09Z`: tag object
  `01ce918d8279a20e4706b96a64396146894adee4`, peeled source commit
  `07c3a429bfed433e49018cb0f78a52145d4bedeb`.
- `https://github.com/minio/mc.git`, annotated release
  `RELEASE.2025-08-13T08-35-41Z`: tag object
  `d6541ea280b73a834b64d4097e21f2be77676104`, peeled source commit
  `7394ce0dd2a80935aded936b09fa12cbb3cb8096`.
- Official builder `golang:1.24.7-bookworm`, registry index digest
  `sha256:b8bae5bd9ba9b1f89b635c91c24cc75cea335a16fb5076310f38566fc674b1ec`.
- Official runtime `alpine:3.22.1`, registry index digest
  `sha256:4bcff63911fcb4448bd4fdacec207030997caf25e9bea4045fa6c8c44de311d1`.

Registry digests were resolved with `docker buildx imagetools inspect`.
Provenance here is the official repository release-to-commit mapping over HTTPS,
not an independently verified release signature. The Dockerfile fetches exact
commits and asserts checkout identity. It preserves upstream `go.mod`/`go.sum`,
verifies downloaded modules, builds with `-mod=readonly`, and checks the lockfiles
remain unchanged. `GOTOOLCHAIN=local` prevents implicit toolchain upgrades.
BusyBox wget comes from the pinned runtime and supplies health/anonymous probes;
the pinned source-built mc supplies authenticated synthetic object operations.
The runtime retains both upstream licenses and runs as UID/GID 1000.

## Consequences and validation

First startup requires Internet access for official build inputs and Go modules,
plus compilation time/disk. Subsequent starts reuse Docker build cache. Services
run on an internal Docker network with no published ports. Only synthetic data
is authorized for this foundation validation. Upstream vulnerabilities remain
possible, including in these frozen historical inputs; pins provide repeatable
inputs, not a security-maintenance guarantee or bit-for-bit multi-platform output.

`make infra-up` initializes ignored random local credentials and builds/starts all
services. `make infra-check` uses a unique disposable project to verify healthy
startup, zero host bindings, internal networks, private object reads and denied
anonymous reads, plus persistence after restart and container recreation.
