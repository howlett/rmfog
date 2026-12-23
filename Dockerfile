ARG VERSION=0.0.0

FROM golang:bookworm AS gobuilder
ARG VERSION
WORKDIR /src
COPY . .
#RUN apk add git
# from vendor/, fetching nothing
RUN CGO_ENABLED=0 GOFLAGS=-mod=vendor GOPROXY=off go build -ldflags "-s -w -X main.version=${VERSION}" -o rmfakecloud-docker ./cmd/rmfakecloud/

FROM scratch
EXPOSE 3000
ADD ./docker/rootfs.tar /
COPY --from=gobuilder /etc/ssl/certs/ca-certificates.crt /etc/ssl/certs/
COPY --from=gobuilder /src/rmfakecloud-docker /
ENTRYPOINT ["/rmfakecloud-docker"]
