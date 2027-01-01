# Installation

[Back to the documentation index](../README.md)

filigree ships as a single container image: `ghcr.io/fl-grtg/filigree:stable`. It contains the Python backend, the prebuilt frontend, the Typst CLI used for server-side rendering and export, and `git` for projects that save their versions as Git commits. All state (SQLite database, uploaded files, invite code) lives in one data directory, `/app/data` inside the container.

## Requirements

- Docker with the Compose plugin (or plain Docker).
- An `amd64` or `arm64` host.
- Outbound HTTPS from the server to `packages.typst.org` if documents use `@preview` packages. Browsers only talk to your server: it downloads each package once and serves it from `DATA_DIR/package-cache`, also while the registry is unreachable.

## Option 1: Docker Compose (recommended)

Download the shipped [`compose.yml`](../../compose.yml) and start it:

```bash
curl -fsSLO https://raw.githubusercontent.com/fl-grtg/filigree/main/compose.yml
docker compose up -d
```

What the Compose file does:

- Publishes port `8978` on loopback only (`127.0.0.1:8978:8978`).
- Stores data in the named volume `typst-data`, mounted at `/app/data`.
- Reads an optional `.env` file next to `compose.yml`. Use it for settings, see [Configuration](configuration.md).
- Pins `DATA_DIR=/app/data`, `HOST=0.0.0.0` and `PORT=8978` inside the container.
- Rotates container logs (3 files of 10 MB).

### Docker channels

Compose uses `stable` unless you set `FILIGREE_TAG` in `.env` next to `compose.yml`. Both services use the same image. With plain Docker, replace `:stable` in the command below instead.

| Tag | What you get |
|---|---|
| `stable` (default) or `latest` | Most recent [stable release](https://github.com/fl-grtg/filigree/releases/latest). |
| `nightly` or `main` | Rolling builds after successful `main` CI, not a scheduled nightly build. |
| `0.2` | Updates within the 0.2 series. |
| `0.2.1` | A specific release, without the Git tag's `v` prefix. |
| `sha-14d8a5b` | Example of a specific main build. |

To pin a release, set `FILIGREE_TAG=0.2.1`. To follow development instead, use:

```dotenv
FILIGREE_TAG=nightly
```

Changing the tag does not update a running installation. Follow the [upgrade steps](backup-and-upgrades.md#upgrading). Moving from nightly to an older stable image is a downgrade.

### Compiler isolation

The shipped Compose file runs the same image twice. Only `app` gets `typst-data` and the optional `.env` file. It sends document sources and the project files available to the caller to `compiler` over a private Unix socket. The compiler runs as a non-root user with no Linux capabilities, a read-only root filesystem, a PID limit and no published ports. It has its own network with outbound access for `@preview` downloads. Temporary documents live in memory. Downloaded packages persist in `compiler-cache`.

Keep custom fonts on `app` as before (`DATA_DIR/fonts` or a font mount). The app automatically makes server fonts and previously cached `@preview` packages available to the compiler through the read-only `compiler-assets` mount. Project fonts travel with the project.

When [upgrading an existing installation](backup-and-upgrades.md#upgrading), update `compose.yml` as well as the image to enable isolation. If the compiler is unavailable, new server-side compiles fail instead of running inside `app`. Source ZIP downloads and browser previews do not require the compiler service. Plain `docker run` and non-Docker installs still run Typst locally without this boundary.

### Hardened variant

[`compose.hardened.yml`](../../docker/compose.hardened.yml) is an overlay that adds a read-only root filesystem, a `tmpfs` for `/tmp`, `cap_drop: ALL`, `no-new-privileges` and a PID limit. Download it next to `compose.yml` and start both:

```bash
curl -fsSLO https://raw.githubusercontent.com/fl-grtg/filigree/main/docker/compose.hardened.yml
docker compose -f compose.yml -f compose.hardened.yml up -d
```

## Option 2: docker run

```bash
docker run -d --name filigree \
  --restart unless-stopped \
  -p 127.0.0.1:8978:8978 \
  -v typst-data:/app/data \
  ghcr.io/fl-grtg/filigree:stable
```

Pass settings with `-e NAME=value` or `--env-file .env`.

## First sign-in

Registration is invite-only by default. As long as there is no account, the server writes a setup link to the log at every start:

```bash
docker compose logs app | grep invite          # Compose
docker logs filigree 2>&1 | grep invite    # docker run
```

Open it and choose a name and password. From another machine, replace `http://127.0.0.1:8978` with the address of your server. This first account is the administrator, and the link stops working. There is no setup link with `REGISTRATION=open` or `closed`, or if only single sign-on is allowed: choose the administrator [on the command line](#managing-accounts) there. Invite everybody else from the [administration page](#managing-accounts).

If you prefer one permanent code for everybody, set `REGISTRATION_INVITE_TOKEN`. The setup link in the log then contains this code, which stays valid afterwards. The first account created with it becomes the administrator.

```bash
echo "REGISTRATION_INVITE_TOKEN=$(openssl rand -hex 32)" >> .env
```

The token must have at least 16 characters, otherwise the server refuses to start. Restart with `docker compose up -d` after changing it.

## Managing accounts

Administrators open **Administration** from their avatar menu, or go to `/admin`. There they can:

- see all accounts with their storage, number of projects and when they were last active,
- invite people with a link, for one person or for a whole team. Everybody chooses their own name and password,
- create an account themselves and pass on the name and password,
- send a link for a new password, turn off two-factor sign-in or remove the passkeys of somebody who lost their phone, sign somebody out everywhere, block or delete an account,
- turn the Git and Zotero integrations on or off for the whole server, and set up the [sign-in with Zotero](configuration.md#zotero),
- make other people administrators and see who changed what.

Administrators do not see the titles or contents of other people's projects there. Someone who can create a password link could use it to sign in as that user, so the log records every link. With two-factor sign-in the link alone is not enough; turning that off for a user is recorded too, and so is removing their passkeys. API keys and agents cannot manage accounts.

An integration that is off disappears from the editor for everyone: no commits, pushes or syncs run, and its settings are hidden. Nothing is deleted. Tokens, Zotero connections and linked files work again once it is back on. Files linked to Zotero stay protected until someone unlinks them in the file menu.

**Blocking** keeps everything and can be undone. The user is signed out and API keys stop working. Public read links to their documents keep working. **Deleting** cannot be undone. A project with other editors goes to one of them, everything else is deleted, including projects of which only single documents are shared. The page shows what will happen first.

On a server without an administrator, for example after an upgrade or with single sign-on, choose one on the command line:

```bash
docker compose exec app python scripts/admin.py add alice
```

`remove alice` takes the role away and `list` shows all administrators. Without Docker, run `python scripts/admin.py add alice` with the same `DATA_DIR` as the app.

### Storage limits

Everybody starts with `MAX_BYTES_PER_USER` (2 GB). To change that for one user, open the account and choose **Change storage limit**: the server default, an own limit or unlimited. A project counts for its owner. If more is already in use, nothing is deleted, but new files, versions and longer documents are not saved until there is room. Shortening a text in the editor is always saved, and open editors say when the storage is full. The limits per file always apply.

## Forgotten passwords

Open the account under **Administration** and choose **New password**. You get a link to pass on; it works once, for 24 hours. Setting the password signs the user out everywhere.

If you cannot sign in yourself, set a password on the command line. The script asks for it twice, signs the user out everywhere and deletes their login links. API keys keep working; add `--revoke-keys` to revoke them too, for example after a break-in:

```bash
docker compose exec app python scripts/reset_password.py alice
```

Without Docker, run `python scripts/reset_password.py alice` with the same `DATA_DIR` as the app. `--stdin` reads the password from standard input instead of a prompt.

## Lost second factor

Users can turn on [two-factor sign-in](../usage/using-the-editor.md#two-factor-sign-in) for their own account. Somebody who lost both the authenticator app and the backup codes needs an administrator: open the account under **Administration** and choose **Turn off two-factor sign-in**. Make sure the request really comes from that person. Afterwards the password alone signs in, and they can set it up again.

If you are the only administrator, or locked out yourself, use the command line:

```bash
docker compose exec app python scripts/admin.py reset-2fa alice
```

Both ways appear in the log. A new password, by link or with `scripts/reset_password.py`, leaves two-factor sign-in on. Codes depend on the time: if nobody's codes are accepted, check the clock of the server. It may be off by up to 30 seconds.

## Passkeys

Users with a password can add [passkeys](../usage/using-the-editor.md#passkeys) themselves. There is nothing to configure, but the address matters:

- The app has to be reached over HTTPS at a domain name, or at `localhost`. Plain HTTP and bare IP addresses do not work, and the option stays hidden there.
- **Changing the domain or the port makes all existing passkeys useless.** Browsers bind them to the address, so they cannot be moved. Nobody is locked out: people sign in with their password (and code), remove the old passkeys and add new ones. Decide on the final domain before people add passkeys.

If somebody lost a device and cannot remove its passkey, open the account under **Administration** and choose **Remove passkeys**. This removes all passkeys of the account and appears in the log. Their password keeps working. Devices stay signed in, so also use **Sign out everywhere**.

If an account was taken over, choose **Sign out everywhere** and send a password link. Setting the new password through the link ends all sessions and removes all passkeys of the account, also those somebody else added. `scripts/reset_password.py` does the same.

## Health check

The image defines a Docker health check against `GET /healthz`. Check the state with:

```bash
docker compose ps
curl -fsS http://127.0.0.1:8978/healthz
```

## Using a bind mount instead of a volume

The container runs as user `app` (UID and GID `999`). If you mount a host directory instead of the named volume, make it writable for that user:

```bash
mkdir -p data && sudo chown -R 999:999 data
```

The entrypoint exits with a clear message if the data directory is not writable.

## Running without Docker

You can run the backend directly with Python 3.14 or newer:

```bash
git clone https://github.com/fl-grtg/filigree.git
cd filigree
python -m venv .venv && . .venv/bin/activate
pip install -r requirements/app.txt
python web/build.py                  # builds the frontend (index.html)
cp docker/config.example.toml config.toml   # optional, edit as needed
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8978 --workers 1 --no-proxy-headers
```

Notes:

- Keep `--workers 1`. Live sync keeps its rooms in memory, so the server refuses to start with more than one worker.
- Install the Typst CLI (the version pinned as `TYPST_VERSION` in the [`Dockerfile`](../../Dockerfile)) and put it on `PATH`. Without it, server-side export and rendering for agents are unavailable. Editing and the in-browser preview still work.
- Install [Pandoc](https://github.com/jgm/pandoc/releases) 3.15 or newer and put it on `PATH` to import Word, OpenDocument, LaTeX and Markdown files and to export Word and LaTeX. Without it, the editor does not offer these formats and everything else works.
- Install `git` if projects should be able to save their versions as Git commits. Without it, that setting is unavailable.
- The setup link is in the output of the server, see [First sign-in](#first-sign-in).
- For development with auto-reload, see [Development](../development/development.md).

## Next steps

- [Configuration](configuration.md): quotas, rate limits, registration mode.
- [Reverse proxy and TLS](reverse-proxy.md): make the app reachable under your domain.
- [Single Sign-On (OIDC)](single-sign-on.md): use your identity provider for logins.
- [Backups and upgrades](backup-and-upgrades.md): keep your data safe.
