# rmfog

A reMarkable cloud at home (fog: a cloud at ground level).  It is ddvk's rmfakecloud
v0.0.33 with changes: documents are rendered, their handwriting read and their text
searched by a separate document service (`services/docs`, with `render/` and a hardened
rmc-go in `third_party/`), the web page is plain HTML, CSS and JavaScript (`ui/web`, no
npm), and `services/hwr` answers the tablet's "Convert to text".  How to build, test and
update every part: [MAINTAINING.md](MAINTAINING.md).

It needs one thing from outside: Ollama with a vision model (tested with
`qwen3-vl:8b-instruct`), to read handwriting.  Without it, everything but reading
handwriting still works.

## Setting it up

You need a machine with Docker, Ollama on it or on another machine, and an https address the
tablet can reach (a reverse proxy in front of port 3000:
[nginx](docs/install/reverse-proxy/nginx.md), [apache](docs/install/reverse-proxy/apache.md)).

    git clone https://github.com/howlett/rmfog.git && cd rmfog
    ollama pull qwen3-vl:8b-instruct                  # the model that reads the handwriting
    echo "JWT_SECRET_KEY=$(openssl rand -hex 32)" > .env      # signs the tablet's login; keep it
    echo "STORAGE_URL=https://cloud.example.com" >> .env      # your address, without a port
    docker compose up -d --build

Open that address and log in at once: the first login makes the admin account, with the name and password
you give it.  Then point the tablet at the address: [docs/remarkable/setup.md](docs/remarkable/setup.md).
A firmware update on the tablet undoes that last step; do it again.

[docker-compose.yml](docker-compose.yml) runs four containers: the server, `docs`, `hwr`
and `fetch`.

### Handwriting

Two parts read handwriting.  Both ask the same model in Ollama, so nothing leaves your
machines and no MyScript account is needed.

| Part | What it does | When |
|---|---|---|
| `docs` | Reads each page and makes it searchable in the web page | By itself: every 5 minutes it takes new and changed documents, one at a time, newest first |
| `hwr` | Answers the tablet's "Convert to text" | When you ask on the tablet |

**Ollama has to listen where the containers can reach it.**  By default it answers only on
127.0.0.1, which a container cannot reach.  Where systemd runs it:

    sudo systemctl edit ollama        # add the two lines below, then: sudo systemctl restart ollama

    [Service]
    Environment="OLLAMA_HOST=0.0.0.0"

Ollama has no password: keep port 11434 off the internet with your firewall.  For Ollama on
another machine, or another vision model, add these to `.env`:

    OLLAMA_URL=http://192.0.2.10:11434
    OLLAMA_MODEL=qwen3-vl:8b-instruct

**These three must all be set on the server for "Convert to text"** (the compose file does):

| Setting | Value | Why |
|---|---|---|
| `RMAPI_HWR_HOST` | `http://hwr:8100` | Sends the strokes to `hwr` and not to MyScript |
| `RMAPI_HWR_APPLICATIONKEY`, `RMAPI_HWR_HMAC` | any word, such as `local` | The server refuses to pass strokes on without them; `hwr` ignores both |

**What to expect:** on a GPU a page takes tens of seconds, so the first pass over everything
takes hours; on a CPU, minutes a page.  Switch off the folders you do not want read, such as
Books, in the web page.  "Convert to text" waits while a page is being read.

**Checking it:**

    docker compose logs -f docs       # each document as it is read; "waiting for the model": see below
    docker compose logs hwr           # each "Convert to text"

`waiting for the model` means Ollama is down, cannot be reached, or does not have the model
(`ollama list`).  Nothing is lost: those documents are read once it answers.  More is in
[MAINTAINING.md](MAINTAINING.md), "When something goes wrong".

## The web page, and no npm

ddvk's web page is a React app, and building it pulled 351 npm packages into every build.
Each of those is code from someone else that runs on the build machine or in your browser.
rmfog replaces the page with `ui/web`: plain HTML, CSS and JavaScript files, with no
framework, no packages and no build step.  The server carries the files as they are, and
neither Node, npm nor pnpm is used anywhere.

| Where | What |
|---|---|
| Left | Folders, with Recent; each folder has a switch for reading and indexing its documents |
| Middle | The open folder's documents, under a search box: names as you type and, from three letters on, the text of every document read, handwriting included |
| Right | The document, in the browser's own PDF viewer; a search match opens at its page |

It also does uploads, "+ Link", new folders, renames, deletes, downloads (PDF and `.rmdoc`), pairing
codes, passwords, users and templates for the admin, integrations and screen share.  It is
light or dark with the system, and shows one pane at a time on a phone.

To change it, edit the files in `ui/web` and rebuild the server; `sh tests/web/run.sh` tests
it in a headless Firefox.

The rest of a build is kept as small: Go modules are in `vendor/`, the Python services use
the standard library, and the one package from PyPI (Pillow, in `hwr`) is pinned by version
and hash.  The images still need their base images and Debian's packages.

## Licence and credits

rmfog is a modified version of ddvk's
[rmfakecloud](https://github.com/ddvk/rmfakecloud) v0.0.33, changed from
2026-12-10 on.  It is not ddvk's release: report problems with it here, not there.

The whole is under the GNU Affero General Public License, version 3 ([LICENSE](LICENSE)), as
rmfakecloud is.  Anyone who runs a changed copy for others over a network must offer them
its source (section 13).

| Part | From | Licence |
|---|---|---|
| The server | ddvk/rmfakecloud | AGPL-3.0 |
| `render/` | giovi321's and joagonca's v6 work on rmfakecloud | AGPL-3.0 |
| `third_party/rmc-go` | [joagonca/rmc-go](https://github.com/joagonca/rmc-go), a Go port of Rick Lupton's [rmc](https://github.com/ricklupton/rmc) | Its README says MIT, "same as the original rmc project"; it has no licence file.  rmc's own is in [LICENSE.rmc](third_party/rmc-go/LICENSE.rmc) |
| `vendor/`, `render/vendor/` | Go modules | Each module's own licence file |

What follows is ddvk's README for rmfakecloud, with the table's handwriting and rendering
rows changed to what rmfog does.

---

# rmfakecloud

This is a replacement of the cloud, in case you want to sync/backup your files and have full control of the hosting environment.

See the [project documentation](https://ddvk.github.io/rmfakecloud/) for setup and configuration.

## Supported Devices

| Device               | Is Supported |
| -------------------- | ------------ |
| reMarkable 1         | ✅           |
| reMarkable 2         | ✅           |
| reMarkable Paper Pro | ✅           |
| reMarkable Paper Pro Move | ✅           |
| reMarkable Paper Pure| ✅           |

The current release of rmfakecloud supports file synchronization up to **reMarkable software 3.27.1**. Newer releases have not been tested yet.

See the [documentation](https://ddvk.github.io/rmfakecloud/remarkable/setup/) for how to setup your device to use rmfakecloud.


## Feature Parity With Official Cloud

| Features | Supported | Notes |
| -------- | --------- | ----- |
| File synchronization (1.0) | ✅ |  |
| File synchronization (1.5, 2, 3, 4) | ✅ |  |
| [Send document by email](https://ddvk.github.io/rmfakecloud/install/configuration/#email-settings) | ✅ |  |
| [Handwriting recognition](#handwriting) | ✅ | By your own Ollama, not MyScript |
| [Handwriting search](#handwriting) | ✅ | In the web page |
| [Screen sharing](https://ddvk.github.io/rmfakecloud/install/configuration/#screen-sharing) | ✅ |  |
| [Storage integrations](https://ddvk.github.io/rmfakecloud/usage/integrations/) | ✅ |  |
| Integration with Dropbox | 🟡 | [WIP](https://github.com/ddvk/rmfakecloud/blob/master/internal/integrations/dropbox.go) |
| Integration with Google Drive | 🟡 | [WIP](https://github.com/ddvk/rmfakecloud/pull/241) |
| Integration with OneDrive | ❌ |  |
| Integration with WebDAV | ✅ | Nextcloud, Owncloud, ... |
| Integration with FTP | ✅ |  |
| Messaging integrations | ✅ |  |
| [Messaging integration through webhook](https://ddvk.github.io/rmfakecloud/usage/integrations/#messaging-webhook) | ✅ |  |
| Calendar integration | ✅ | ICS currently supported
| Messaging integration to Slack | 🟡 | Not directly, use a webhook with zapier/make/n8n |
| Archive document to cloud | 🟡 | It works but the information is not saved |
| [Passcode (PIN) reset](https://ddvk.github.io/rmfakecloud/usage/passcode-reset/) | ✅ | reMarkable 1 / reMarkable 2 only |
| Document rendering in web interface | ✅ | By the document service |


## Breaking Changes

- For SW >= 3.15 `STORAGE_URL` should not be set (or only https://some.ho.st without a port should be used)
- after v0.0.3 the files in `/data` will have to be manually moved to the user that will be created
- with v0.0.5 the new diff sync15 is added as an option, in order to use it modify the user with `setuser -u user -s`
  or modify the profile and add `sync15:true`
  a full resync will be needed (the tablet will do it), the old files are kept as they were and everything is put in a new directory

## Development

run `./dev.sh`, which starts the server with the web page in it, and again after each change

### Caveats/ WARNING

- (applies when you don't have security, version <= 0.0.3) connecting to the api will delete all your files, unless you mark them as not synced `synced:false` prior to syncing (advisable just to disconnect, reconnect the cloud)
- **if you delete files from the users directory** on the host, on the next sync those will be deleted from the device
- if you delete the whole user directory (by mistake) on the host, you should disconnect the cloud from the device and reconnect it
- after an official update, the proxy and hosts file changes will be removed, the tablet will automatically disconnect from the cloud (by sending an invalid token to the official cloud and getting 403)
  just reinstall the proxy and reconnect to your cloud

## Troubleshooting
- check the connectivity between the tablet and the host:
    ping my.remarkable.com (should be localhost)
    ping local.remarkable.com (should be localhost)
    ping thehostpc
    wget -qO- http://host:3000 (or relevant ports, should get Working...)
    wget -qO- https://local.appspot.com (should get Working...)

- check that the proxy is running and certs are installed:
    ```
    echo Q | openssl s_client -connect localhost:443  -verify_hostname local.appspot.com -CAfile /etc/ssl/certs/ca-certificates.crt 2>&1 | grep Verify
    ```
    You should see: *Verify return code: 0 (ok)*

- if both (host and tablet) are on a wifi make sure "Client Isolation" is not activated on the AP

- check if the proxy is configured correctly
    ```
    systemctl status proxy

    #or

    journalctl -u proxy
    ```
- check whether the CA cert was installed correctly
    when doing `update-ca-certificates` there should have been `1 added`
    check the logs

- check xochitls's logs, stop the service, start manually with more logging
    ```
    systemctl stop xochitl
    QT_LOGGING_RULES=rm.network.*=true xochitl | grep -A3 QUrl

    ```
    if you see *SSL Handshake failed* then something is wrong with the certs
- check sync logs
   ```
   journalctl -u rm-sync
   ```
