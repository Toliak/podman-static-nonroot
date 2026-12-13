FROM docker.io/library/alpine:3.24 AS fetch
ARG UPSTREAM_REPO=
ARG UPSTREAM_REF=
COPY upstream.lock /tmp/upstream.lock
RUN set -eu; \
    repo=${UPSTREAM_REPO:-$(awk -F= '$1 == "UPSTREAM_REPO" {print $2; exit}' /tmp/upstream.lock)}; \
    ref=${UPSTREAM_REF:-$(awk -F= '$1 == "UPSTREAM_REF" {print $2; exit}' /tmp/upstream.lock)}; \
    apk add --no-cache git \
 && git init -q /src \
 && git -C /src remote add origin "$repo" \
 && git -C /src fetch --depth=1 origin "$ref" \
 && git -C /src checkout -q FETCH_HEAD \
 && git -C /src rev-parse HEAD > /src/.pinned-rev \
 && rm -rf /src/.git

FROM scratch AS export
COPY --from=fetch /src/ /
