FROM golang:1.24.8-bookworm@sha256:4ed690d6649d63c312b99a6120025ec79ce3b542968a37da53d6236c7c61a848 AS builder
ARG GOPROXY=https://proxy.golang.org,direct
ENV CGO_ENABLED=0 GOTOOLCHAIN=local
WORKDIR /src
ADD https://codeload.github.com/minio/minio/tar.gz/9e49d5e7a648f00e26f2246f4dc28e6b07f8c84a /tmp/minio.tgz
ADD https://codeload.github.com/minio/mc/tar.gz/7394ce0dd2a80935aded936b09fa12cbb3cb8096 /tmp/mc.tgz
RUN mkdir /src/server /src/client \
    && tar -xzf /tmp/minio.tgz -C /src/server --strip-components=1 \
    && tar -xzf /tmp/mc.tgz -C /src/client --strip-components=1
WORKDIR /src/server
RUN go build -mod=readonly -trimpath -o /out/minio .
WORKDIR /src/client
RUN go build -mod=readonly -trimpath -o /out/mc .

FROM debian:bookworm-slim@sha256:e67eeead736ff7bbe258ef088bff683635c561b1fcfefad0806c1df4ab49ce0e
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl \
    && rm -rf /var/lib/apt/lists/*
COPY --from=builder /out/minio /out/mc /usr/local/bin/
COPY infra/minio/init.sh /usr/local/share/arcade/init.sh
CMD ["minio", "server", "/data", "--console-address", ":9001"]
