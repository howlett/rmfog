# Maintaining rmfog

rmfog is ddvk's rmfakecloud (release v0.0.33) with our changes, plus the services around it.
It lets a reMarkable Paper Pro sync with a home server instead of reMarkable's cloud, shows
its notebooks in a browser, and makes the handwriting searchable.

Everything here can be built and updated by hand, with the commands below.  Nothing is
fetched during a build: Go modules are in `vendor/`, and the Python services use only
Python's standard library and Debian's packages (one pinned package in `hwr`).

## What it needs

One thing from outside: **Ollama with a vision model**, reached at `OLLAMA_URL`.  It is
tested with `qwen3-vl:8b-instruct` (`ollama pull qwen3-vl:8b-instruct`), on a GPU; on a
CPU it works, minutes a page.  The document service asks it to read handwriting for the
search, and hwr asks it for the tablet's "Convert to text".  Nothing else: no paperless,
no cloud service, no account anywhere.

Without it, syncing, the web page, PDFs and the search over names and typed text all
work.  Documents with handwriting wait unread (`waiting for the model` in the document
service's log) and are read once the model answers again; "Convert to text" fails on the
tablet.

## What is where

| Path | What | Whose |
|---|---|---|
| `cmd/`, `internal/` | the server: sync, storage, the web page's API | ddvk, with our patch (below) |
| `vendor/` | the server's Go modules | copies, checked against `go.sum` |
| `ui/web/` | the web page: plain HTML, CSS, JavaScript; no build step | ours |
| `render/` | `rmrender`: turns a document (an `.rmdoc` archive) into a PDF | giovi321's and joagonca's code, with our fixes |
| `render/vendor/` | `rmrender`'s Go modules | copies |
| `third_party/rmc-go/` | the v6 page parser and renderer `rmrender` uses | joagonca's rmc-go, hardened by us |
| `services/docs/` | the document service: renders, reads handwriting, indexes, searches | ours |
| `services/hwr/` | the tablet's "Convert to text", answered by a vision model | ours |
| `services/fetch/` | the fetch service: a web page or a PDF by its address, for the tablet | ours |
| `tests/web/` | the web page's tests, in a headless Firefox | ours |

Our patch to ddvk's server, in short: documents are rendered by the document service, not
the server (`internal/docs`, `Export` in `internal/storage/fs/blobstore.go`,
`ExportDocument` in `documents.go`); a background pass sends changed documents to it
(`internal/storage/fs/readpass.go`); `/ui/api/search` asks it; `/ui/api/documents/link` adds a document by its address through
the fetch service (`internal/fetch`, `addLink` in `internal/ui/handlers.go`); ddvk's renderer
(`internal/storage/exporter`, with unipdf) is removed; the React web page is replaced by
`ui/web`.  `git log v0.0.33..` lists every change.

## How it fits together

    tablet  <-- sync -->  server       (ddvk's rmfakecloud: sync, storage, the web page)
                              |   \
                              |    \-- "Convert to text" --> hwr --> Ollama (vision model)
                              |
                              +-- "+ Link": an address --> fetch service --> the web
                              |                              +-- Firefox (headless, a new
                              |                                  one for each page)
                              +-- PDFs, search, new documents --> document service
                                                                    |-- rmrender (a child process,
                                                                    |   time and memory limited)
                                                                    +-- reader.py --> Ollama

- The server never parses a page.  It hands the document service the document's raw files
  (`ExportRmDoc`, an `.rmdoc` zip).  A page that crashes or runs away costs one `rmrender`
  run, never the server.
- Every 5 minutes the server sends each new or changed document, newest first, one at a
  time.  The service renders it, reads the pages with writing (tens of seconds a page),
  lays the text over them invisibly, and indexes every page's text (SQLite).
- Viewing a document asks the service for its PDF: the searchable copy once that version
  is read, else a plain rendering (milliseconds).

- "+ Link" in the web page (beside Upload) takes an address and adds its document to the
  folder shown; the tablet gets it on its next sync.  The server hands the address to the
  fetch service.  A PDF or an EPUB is fetched as it is (told by how the file starts, not
  by the address), named as the site names it.  Any other page is printed to PDF by a
  headless Firefox and named by its title, on paper the size of the Paper Pro's screen
  (17.97 x 23.96 cm: 1620 x 2160 at 229 to the inch, 1 cm margins), so sites lay out as on a
  narrow screen and the text is at a reading size without zooming.  About 3 s a page.

- "Rename…" is in the open document's menu.  The server writes the document's metadata and
  index again and tells the tablet to sync.  The sizes in the index come from the one
  stored before, not from the cached tree (`RefreshSizes`), whose sizes are old once the
  tablet has changed the document.  The request sets the folder with the name, so the page
  fetches the list again before it sends it.  Only the name, folder and version change in
  the stored metadata (`MetadataReader`): the tablet's other fields stay, the ones the
  server does not know (`MetadataFile`) included.  Not yet tried against a real tablet
  (2026-12-23).

Settings: the server takes `RM_DOCS_URL` (the document service), `RM_FETCH_URL` (the fetch
service) and `RMAPI_HWR_HOST` (hwr), besides ddvk's own.  The fetch service takes `PORT`,
`FIREFOX`, `PAGE_WIDTH`, `PAGE_HEIGHT`, `PAGE_MARGIN` (cm), `LOAD_SECONDS`, `RUN_SECONDS`,
`MAX_BYTES`, `FETCH_LOCAL`; `services/fetch/fetch.py`'s header says what each is.

Which folders are read and indexed is a switch on each folder in the web page (in the
sidebar, and under the open folder's name), all on to start.  A folder's switch covers the
documents directly in it; flipping a folder flips its subfolders with it, and any of them
can be flipped back by itself.  My Files has a switch for the documents at the top.  It
is kept per user in `.indexing.json` in the user's data folder, by folder id.  Documents
in a folder switched off leave the index on the next pass; switched on, they are read over
the next passes.  Either way they still open, and are found by name.  The document service takes `OLLAMA_URL`, `OLLAMA_MODEL`, `CACHE_DIR`,
`RMRENDER`, `TEMPLATES_DIR`, `RENDER_SECONDS`, `RENDER_MEMORY`, `VLM_LONGEST_SIDE`.  hwr
takes `OLLAMA_URL`, `OLLAMA_MODEL`, `DEBUG_DIR`.

## Building

What a build machine needs: Go 1.25 or newer (Debian's `golang-go` fetches 1.25.1 by
itself the first time), `libcairo2-dev` and `pkg-config` (for `rmrender` only).  For the
tests also: `python3`, `firefox-esr`, `poppler-utils`, `ghostscript`, and `qpdf`.

    go build -o rmfakecloud ./cmd/rmfakecloud                            # the server, static
    (cd render && go build -tags cairo -o rmrender ./cmd/rmrender)        # needs cairo

The Docker images, from the top of the tree:

    docker build -t rmfog-server .                                        # the server
    docker build -t rmfog-docs -f services/docs/Dockerfile .              # document service + rmrender
    docker build -t rmfog-hwr services/hwr                                # hwr
    docker build -t rmfog-fetch services/fetch                            # the fetch service

## Testing: after every change

    go vet ./... && go test ./...                                          # the server
    (cd render && go vet -tags cairo ./... && go test -tags cairo ./...)   # rmrender
    (cd third_party/rmc-go && go vet -tags cairo ./... && go test -tags cairo ./...)
    (cd services/docs && python3 -m unittest)                               # the document service
    (cd services/fetch && python3 -m unittest)                              # the fetch service, 10 s
    sh tests/web/run.sh                                                    # the web page, about 90 s

`tests/web/run.sh` builds the server and `rmrender`, starts them with the document service,
the fetch service (and a site on 127.0.0.1 for it to fetch from) and a headless Firefox on spare ports and a throwaway data folder, and runs every test;
`sh tests/web/run.sh library` runs one.  All should pass (templates is skipped: ddvk's
server has no template routes).

## Updating

Nothing updates by itself.  Each part changes only when you choose, by these steps.

### ddvk's releases (the server)

    git fetch upstream --tags
    git log --oneline v0.0.33..v0.0.34          # what changed (use the real new tag)
    git diff --stat v0.0.33 v0.0.34
    git merge v0.0.34

Read what changed before merging, above all anything about logins, storage, the sync
routes, network calls, and new modules in `go.mod`.  Conflicts to expect:

- files under `ui/` other than `ui/web` and `ui/assets.go` (the React page we removed):
  keep them removed, `git rm` each one git names;
- `internal/storage/exporter/` (ddvk's renderer): keep it removed;
- `internal/storage/fs/blobstore.go`, `documents.go`: keep our `Export` and
  `ExportDocument` (they call `docs.Render`); take ddvk's other changes;
- `go.mod`, `go.sum`: take ddvk's, then `go mod tidy`.

Then:

    go mod tidy && go mod vendor
    git diff go.mod                    # new or changed modules: look each one up
    git diff --stat vendor | tail -n 3
    # the tests above, then commit, build and deploy

### The page format (rmc-go)

When reMarkable changes the notebook format, pages come out blank in the web page and the
search, and the document service's log says `rmrender exited ...` for those documents.
Syncing keeps working: the server never reads inside a page.

1. Download a failing document as `.rmdoc` (the web page: the `...` menu, Download .rmdoc).
2. Run `rmrender -info < doc.rmdoc` and `rmrender < doc.rmdoc > doc.pdf` to see the error.
3. Look at rmscene (github.com/ricklupton/rmscene), the reference parser, which follows the
   format: its recent changes show what moved.  Port the change into
   `third_party/rmc-go/parser` (Go).  joagonca's rmc-go itself is dormant.
4. Add the failing page to `third_party/rmc-go/tests/` with a test, run the tests, rebuild
   the document service's image.
5. Clear the document service's `plain` and `pdf` folders in its cache volume, so every
   document renders again with the fix.

### Go modules (security fixes)

    go list -m -u all | grep '\['                    # modules with newer versions
    go get example.com/module@v1.2.3 && go mod tidy && go mod vendor
    git diff vendor/example.com/module | less        # read what changed
    # the tests, then commit

`govulncheck` lists known vulnerabilities in what the code really calls
(`go install golang.org/x/vuln/cmd/govulncheck@latest`, then `govulncheck ./...`).  The same
in `render/`.

### hwr's Pillow

`services/hwr/requirements.txt` pins Pillow by version and by the hashes of its files, and
pip refuses anything else.  To move to a new version, take the hashes from PyPI:

    curl -s https://pypi.org/pypi/pillow/11.2.1/json | python3 -c '
    import json, sys
    for u in json.load(sys.stdin)["urls"]:
        n = u["filename"]
        if "cp312" in n and "x86_64" in n and "manylinux" in n and "musllinux" not in n:
            print(n, u["digests"]["sha256"])'

put the version and those hashes in the file, and rebuild.  If the image moves to a newer
Python, use its tag (cp313 for Python 3.13) instead of cp312.

### Base images and Debian packages

The images start from official ones (`golang:1.25-bookworm`, `golang:bookworm`,
`debian:bookworm-slim`, `python:3.12-slim`).  The fetch service's image carries Debian's
`firefox-esr`, the package most in need of those updates.  Rebuild with `--pull` about monthly, to take
Debian's security updates.  When moving to a newer Debian,
change `bookworm` in the Dockerfiles, and check that `libtesseract5` still puts its blank
font at `/usr/share/tesseract-ocr/5/tessdata/pdf.ttf` (the document service's Dockerfile
tests for it).

### The web page

Edit the files in `ui/web` directly; there is nothing to build.  Rebuild the server's image;
browsers pick the new files up on their next load (the server marks them `no-cache`, so a
browser asks each time and gets a 304 while its copy is current; before that, a browser kept
an old script for an hour or more after an update).  The reader loads `/ui/api/documents/<id>`
straight into its `<iframe>` as `application/pdf` (`private, no-store`) rather than through a
`blob:` URL, which Firefox's PDF.js rejects as an invalid `docBaseUrl` for relative links.
Run `tests/web/run.sh`.

### The document service

`services/docs/docs.py` and `reader.py` use only Python's standard library.

- Changing the model (`OLLAMA_MODEL`) or the prompt in `reader.py` makes every page read
  again: the page cache is keyed by model, prompt and image.  Reading everything takes hours.
- To read everything again: stop the container, delete `index.db` in its cache volume (the
  page cache stays), start it.  The server's next pass sends every document.
- `VLM_LONGEST_SIDE` (1400) is the page image's size for the model: larger reads small
  writing better and takes longer.

### The fetch service

`services/fetch/fetch.py` uses Python's standard library and Debian's `firefox-esr`, which
it drives over WebDriver BiDi (`websocket.py`, which the web page's tests use too).  It is
the one part that reaches the internet, with a browser, at addresses a user gives it:

- It runs in its own container, which holds no documents.  Each page gets a new Firefox
  with an empty profile (no cookies or logins carried from one page to the next), killed
  with its child processes when the page is printed or after `RUN_SECONDS` (120).  One
  page at a time.
- Every request a page makes (the page, redirects, frames, pictures, scripts' fetches) is
  held until the service has checked it, by BiDi's network intercept: http and https only,
  and only to public addresses, so a page cannot pull the house's own services (or
  `file:` paths) into its PDF.  `FETCH_LOCAL=1` allows private addresses, for printing
  pages of the house's own; with it, any user of the web page can read whatever the
  fetch container can reach.
- Known gap: the check resolves a name just before Firefox does, so a name that answers
  with a public address and then a private one (DNS rebinding) gets through.  Keep the
  container off the networks of services that trust their callers: it should not share
  one with the document service or hwr, which take a `user` from whoever asks.
- A page still loading after `LOAD_SECONDS` (30) is printed as it stands.  A page the
  site answers with an error (404, 403) is refused, with the code.
- Not done: pages behind a login or a cookie wall print as the wall; pictures loaded only
  when scrolled to are given one scroll to the end and a second, no more; there is no
  reader mode, so a page prints with its menus and banners as its print style leaves them.
- After a Firefox update in Debian, run its tests and `sh tests/web/run.sh link`: BiDi's
  `browsingContext.print` and `network.addIntercept` are what it stands on.

## What the tablet does with "Convert to text"

Learned on the Paper Pro (firmware 3.29.1) in December 2026, by converting test pages and
reading the page files back.  `services/hwr/hwr.py`'s header says what the answer holds;
this is what the tablet does with it, and what cannot be changed from hwr.

- **Where the text lands.**  Converted text always goes into the page's one typed-text block
  (a single full-width column: x -576, width 1152 on a new Pro page; -370 on an older page),
  inserted at a line near the handwriting's height, never at its x.  That is the tablet's
  design: no answer from hwr moves it.  Handwriting is anchored to characters of that text
  (or to a special end anchor, 2^48-1, with an x of its own), so it moves down as text is
  inserted above it.
- **Line breaks.**  The tablet drops a newline however it is sent (as a word, a
  reflow-label, glued to a word, a new element).  A `\n` word with reflow-label `" "` joins
  wrapped lines; reflow-label U+2029 (paragraph separator) makes a real new paragraph.
  U+2028 stays a break inside the paragraph, spaced unevenly; CR and CR LF act as U+2029.
- **Lists.**  The tablet makes a converted line a bullet when it starts with one of
  `* • ° ◦ → -` and a space, and a checkbox for `0 o O ✓ ☐ ☑ ☒` and a space; there is no
  numbered list for handwriting (that is the keyboard's).  hwr asks the model for ☐ and ☑
  and maps other markers (`· ▪ ● ⁃ – —`, `[ ]`, `[x]`) onto the tablet's.  Before such a
  line it sends reflow-label `""`, since the tablet starts that paragraph itself; U+2029 there
  left an empty line between items.  Four bullets, one paragraph each, no gaps: checked
  2026-12-09.
- **Ink colour is lost.**  The request carries no colour and JIIX has none, so converted text
  is black.
- **Coordinates.**  The request's stroke points are scene units times ten, x measured from
  the page's centre.
- **When the web page shows it.**  The tablet writes the page's `.rm` file when the notebook
  is closed; the web page shows the conversion after the next sync.
- **Reading a page file by hand.**  In the page's scene: groups anchor to text characters;
  paragraph styles are 2 for a heading and 4 for a bullet; the text block's position is
  stored as untagged doubles.

## When something goes wrong

- The server: `docker logs rmfog`.  `read for search:` lines are the background pass;
  `the document service:` lines are failed requests to it.
- The document service: `docker logs rmfog-docs`.  `queued`, `read NAME in N s`,
  `failed NAME: why`, `render DOC: why`.
- A document will not show: its `rmrender` error is in the document service's log; see "The
  page format" above.
- `waiting for the model` in the document service's log: Ollama is down, unreachable, or
  has not got `OLLAMA_MODEL` (`ollama list` on its machine).  Those documents are read on
  a later pass once it answers; nothing is lost.
- The search misses a document: documents are read one at a time, every pass (5 minutes),
  hours for a first pass over everything.  A document that failed is indexed with its own
  text, and is not tried again until it changes or the document service is updated: a new
  build (its code or rmrender) tries every failure once more.
- The screen share stays black: open the browser's console (F12) on the page; each frame the
  page could not read logs `[screenshare] message dropped:` with why.  The tablet ends each
  frame's zlib data with a flush, not the stream's end, which the browser's own
  decompressor counts as an error; `inflate()` in `ui/web/assets/screenshare.js` keeps what
  was unpacked, as ddvk's page did with pako 1.  `tests/web/fake_tablet.js` packs frames the
  tablet's way, so `sh tests/web/run.sh screenshare_e2e` catches a page that cannot.
- "+ Link" fails: the web page's notice gives the fetch service's reason (`is not a public
  address`, `the site answered 403`, `the page did not load`, `took over 120 s`);
  `docker logs rmfog-fetch` has `fetched`, `refused` and `failed` lines with the address.
  `This server has no fetch service` means `RM_FETCH_URL` is not set; `did not answer`,
  that the container is down.  Some sites answer a browser without a person behind it
  with 403: save the page as PDF in your own browser and upload that.
- "Convert to text" fails on the tablet: `docker logs rmfog-hwr`; set `DEBUG_DIR` to
  keep the last request and answer.
- The tablet stops syncing after a firmware update: the update removes the cloud proxy from
  the tablet; install it again.

## Before publishing on GitHub

- Licence: the README says what comes from where and under which licence.  Open: joagonca's
  rmc-go has no licence file, only its README's word that it is MIT.  Ask joagonca
  (github.com/joagonca/rmc-go) to add one.  `third_party/rmc-go/LICENSE.rmc` is Rick
  Lupton's, for the original rmc, not joagonca's.
- Check that no host name, domain or address of the house is in the tree.  The history of
  `main` has some, so publish the branch `github`: the same tree as one commit on ddvk's.
- Fork ddvk/rmfakecloud on GitHub, rename the fork rmfog, and make `main` its default.
- Turn Actions off before the first push: ddvk's `mkdocs.yml` deploys the documentation on
  every push to `main`, and a `v*` tag starts the release and Docker Hub workflows.
- Push `github` as the fork's `main`, and no tags: `git push github github:main`.

## Where the pieces came from

- The server: ddvk/rmfakecloud v0.0.33 (2026-12-04).
- `render/`: giovi321/rmfakecloud, branch v6-upstream-sync at 06ede5d: joagonca's v6
  support (ddvk/rmfakecloud#441, not merged) with giovi321's fixes
  (joagonca/rmfakecloud#4), with ours.
- `third_party/rmc-go`: joagonca/rmc-go v1.1.1 with giovi321's c5a2ecc (the last page),
  hardened; rmc-go is a Go port of Rick Lupton's rmc.
- Security reviews of the v6 branch and of rmc-go (2026-12-10) found nothing malicious and
  many crash bugs, fixed here.  The branch `v6-in-server` keeps the earlier layout, with
  the renderer inside the server.
