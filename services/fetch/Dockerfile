# The fetch service, built from its own folder:  docker build services/fetch
#
# Debian's Firefox and Python's standard library; nothing from PyPI or npm.  The fonts
# are what pages are printed with: DejaVu and Liberation for Latin text, Noto for CJK
# and for emoji.
FROM debian:bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends python3 firefox-esr \
        ca-certificates fonts-dejavu-core fonts-liberation2 fonts-noto-cjk fonts-noto-color-emoji \
    && rm -rf /var/lib/apt/lists/*
COPY fetch.py websocket.py /app/
EXPOSE 8300
USER nobody
# Firefox keeps each page's profile in a new folder under /tmp, removed after the page
ENV TMPDIR=/tmp
CMD ["python3", "-u", "/app/fetch.py"]
