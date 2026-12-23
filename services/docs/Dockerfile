# The document service, built from the top of this tree:
#   docker build -f services/docs/Dockerfile .
#
# rmrender is compiled from render/ and its vendored modules (nothing fetched), on
# Go's official image with Debian's cairo; the service itself runs on Debian with
# Debian's packages only: cairo for rmrender, Python's standard library, ghostscript,
# qpdf, poppler and libtesseract5's blank font for reading.  Nothing from PyPI or npm.
FROM golang:1.25-bookworm AS build
RUN apt-get update && apt-get install -y --no-install-recommends libcairo2-dev pkg-config \
    && rm -rf /var/lib/apt/lists/*
COPY render /src/render
COPY third_party /src/third_party
WORKDIR /src/render
RUN CGO_ENABLED=1 GOFLAGS=-mod=vendor GOPROXY=off go build -tags cairo -trimpath \
        -ldflags "-s -w" -o /rmrender ./cmd/rmrender

FROM debian:bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends libcairo2 python3 \
        ghostscript qpdf poppler-utils libtesseract5 \
    && rm -rf /var/lib/apt/lists/*
COPY --from=build /rmrender /usr/local/bin/rmrender
COPY services/docs/docs.py services/docs/reader.py /app/
RUN test -s /usr/share/tesseract-ocr/5/tessdata/pdf.ttf && mkdir /cache && chown nobody /cache
USER nobody
CMD ["python3", "-u", "/app/docs.py"]
