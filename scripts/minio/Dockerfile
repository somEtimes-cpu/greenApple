# Pinned source build; scope and maintenance risk: ADR 0001 and PEI-090 runtime ADR.
FROM golang:1.24.7-bookworm@sha256:b8bae5bd9ba9b1f89b635c91c24cc75cea335a16fb5076310f38566fc674b1ec AS builder
ENV CGO_ENABLED=0 GOTOOLCHAIN=local
WORKDIR /src/minio
RUN git init && git remote add origin https://github.com/minio/minio.git \
    && git fetch --depth 1 origin 07c3a429bfed433e49018cb0f78a52145d4bedeb \
    && git checkout --detach FETCH_HEAD \
    && test "$(git rev-parse HEAD)" = 07c3a429bfed433e49018cb0f78a52145d4bedeb \
    && go mod download && go mod verify \
    && go build -mod=readonly -trimpath -o /out/minio . \
    && git diff --exit-code -- go.mod go.sum
WORKDIR /src/mc
RUN git init && git remote add origin https://github.com/minio/mc.git \
    && git fetch --depth 1 origin 7394ce0dd2a80935aded936b09fa12cbb3cb8096 \
    && git checkout --detach FETCH_HEAD \
    && test "$(git rev-parse HEAD)" = 7394ce0dd2a80935aded936b09fa12cbb3cb8096 \
    && go mod download && go mod verify \
    && go build -mod=readonly -trimpath -o /out/mc . \
    && git diff --exit-code -- go.mod go.sum

FROM alpine:3.22.8@sha256:49340b346798875b5592e5d420241f2f9cfba5f47e62ebb1446a1b34734e898f
COPY --from=builder /out/ /usr/local/bin/
COPY --from=builder /src/minio/LICENSE /licenses/minio-LICENSE
COPY --from=builder /src/mc/LICENSE /licenses/mc-LICENSE
# BusyBox wget is included in the digest-pinned runtime, with no package install.
RUN mkdir /data && chown 1000:1000 /data
USER 1000:1000
ENV HOME=/tmp
ENTRYPOINT ["minio"]
