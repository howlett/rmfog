#!/bin/sh
# Test the web page in a headless Firefox, against the server, the document service and
# the fetch service from this tree, on a throwaway data folder.  From the top of the tree:
#
#     sh tests/web/run.sh                 all the tests
#     sh tests/web/run.sh library users   some of them
#
# Needs Go, libcairo2-dev and pkg-config (to build), python3, poppler-utils, ghostscript
# and Firefox.  Nothing is fetched: the server and rmrender build from vendor/.  The ports
# (PORT, DOCS_PORT, FETCH_PORT, SITE_PORT, FIREFOX_PORT) can be set if the defaults are taken.  Screenshots are
# left in the work folder it prints; everything else is removed at the end.
set -e
top=$(cd "$(dirname "$0")/../.." && pwd)
PORT=${PORT:-3990}
DOCS_PORT=${DOCS_PORT:-8290}
FETCH_PORT=${FETCH_PORT:-8390}
SITE_PORT=${SITE_PORT:-8391}
FIREFOX_PORT=${FIREFOX_PORT:-9330}
work=$(mktemp -d /tmp/rmfog-webtest.XXXXXX)
echo "work folder: $work"

pids=""
cleanup() {
	for p in $pids; do kill "$p" 2>/dev/null || true; done
	rm -rf "$work/data" "$work/cache" "$work/ff" "$work/scratch-fs"
}
trap cleanup EXIT

echo "building the server and rmrender"
cd "$top" && GOFLAGS=-mod=vendor go build -tags cairo -o "$work/rmfakecloud" ./cmd/rmfakecloud/
cd "$top/render" && GOFLAGS=-mod=vendor go build -tags cairo -o "$work/rmrender" ./cmd/rmrender/

CACHE_DIR="$work/cache" PORT=$DOCS_PORT RMRENDER="$work/rmrender" \
	python3 "$top/services/docs/docs.py" > "$work/docs.log" 2>&1 &
pids="$pids $!"
# the fetch service, and a site on this machine for it to fetch from (FETCH_LOCAL allows it)
PORT=$FETCH_PORT FETCH_LOCAL=1 python3 "$top/services/fetch/fetch.py" > "$work/fetch.log" 2>&1 &
pids="$pids $!"
python3 -m http.server "$SITE_PORT" --bind 127.0.0.1 --directory "$top/tests/web/fixtures" \
	> /dev/null 2>&1 &
pids="$pids $!"
DATADIR="$work/data" PORT=$PORT JWT_SECRET_KEY=test-only STORAGE_URL=http://127.0.0.1:$PORT \
	RM_DOCS_URL=http://127.0.0.1:$DOCS_PORT RM_FETCH_URL=http://127.0.0.1:$FETCH_PORT \
	"$work/rmfakecloud" > "$work/server.log" 2>&1 &
pids="$pids $!"
for i in $(seq 50); do
	curl -s -o /dev/null "http://127.0.0.1:$PORT/" && break
	sleep 0.2
done
# the first login makes the user, an admin
curl -s -o /dev/null -H 'Content-Type: application/json' \
	-d '{"email":"tester","password":"test-only-pw"}' "http://127.0.0.1:$PORT/ui/api/login"

mkdir -p "$work/ff" && cp -r "$top/tests/web/fixtures/scratch-fs" "$work/scratch-fs" && rm -f "$work/scratch-fs/Empty/.keep"
firefox --headless --no-remote --profile "$work/ff" --remote-debugging-port "$FIREFOX_PORT" about:blank \
	> "$work/firefox.log" 2>&1 &
pids="$pids $!"
for i in $(seq 30); do
	grep -q listening "$work/firefox.log" 2>/dev/null && break
	sleep 1
done

export RMFOG_URL=http://127.0.0.1:$PORT RMFOG_DATA="$work/data" RMFOG_USER=tester \
	RMFOG_PASSWORD=test-only-pw FIREFOX_PORT DOCS_URL=http://127.0.0.1:$DOCS_PORT \
	SITE_URL=http://127.0.0.1:$SITE_PORT SHOTS_DIR="$work/shots"
tests=${*:-smoke library link users templates integrations screenshare_unit screenshare_e2e screenshare_timeout narrow}
failed=""
for t in $tests; do
	echo "--- $t"
	python3 "$top/tests/web/$t.py" || failed="$failed $t"
done
if [ -n "$failed" ]; then
	echo "FAILED:$failed (logs: $work/server.log, $work/docs.log, $work/fetch.log)"
	exit 1
fi
echo "all passed (screenshots: $work/shots)"
