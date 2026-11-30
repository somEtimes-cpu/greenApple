# Pinned source build; scope and maintenance risk: ADR 0001 and PEI-090 runtime ADR.
FROM golang:1.26.11-bookworm@sha256:ea47ee45f1284d60f9cc09cb2c3bb4f508c256b640bd8bb30342ff13d1adcb52 AS builder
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

FROM alpine:3.24.4@sha256:f59abe656b692d901e184be3445e084786602108599d2a51d229c0f5a48c71bf
COPY --from=builder /out/ /usr/local/bin/
COPY --from=builder /src/minio/LICENSE /licenses/minio-LICENSE
COPY --from=builder /src/mc/LICENSE /licenses/mc-LICENSE
# BusyBox wget is included in the digest-pinned runtime, with no package install.
RUN mkdir /data && chown 1000:1000 /data
USER 1000:1000
ENV HOME=/tmp
ENTRYPOINT ["minio"]
