<p align="center">
  <img src="./web/static/icon-192.png" width="72" height="72" alt="" />
</p>

<h1 align="center">filigree</h1>

<p align="center">
  <strong>A self-hosted Typst editor for teams and AI agents.</strong>
</p>

<p align="center">
  <a href="https://github.com/fl-grtg/filigree/actions/workflows/ci.yml"><img src="https://github.com/fl-grtg/filigree/actions/workflows/ci.yml/badge.svg" alt="CI" /></a>
  <a href="https://github.com/fl-grtg/filigree/releases/latest"><img src="https://img.shields.io/github/v/release/fl-grtg/filigree" alt="Latest release" /></a>
  <a href="./LICENSE"><img src="https://img.shields.io/github/license/fl-grtg/filigree" alt="License" /></a>
</p>

<p align="center">
  <a href="https://fl-grtg.github.io/filigree/demo/"><picture><source media="(prefers-color-scheme: dark)" srcset="./.github/try-demo-dark.webp" /><img src="./.github/try-demo.webp" width="153" alt="Try the demo" /></picture></a>
  <br />
  <sub>Demo starts in about 20 seconds on <a href="https://mybinder.org">Binder</a>.</sub>
</p>

<a href="./.github/demo.avif">
  <img src="./.github/demo.avif" width="100%" alt="A short film of the editor: two people write a field report together with a live PDF preview, quote a source and ask an agent for a check in a comment." />
</a>

## Features

- **Live collaboration.** Write in the same document and watch the PDF change as you type.

- **Comments and review.** Comment on the source or the PDF. Accept suggested changes one by one.

- **Papers and citations.** Find papers, quote from their PDFs and sync your Zotero collection.

- **Version history.** Compare versions page by page, restore them or keep them in Git.

- **Import and export.** Bring in Word, LaTeX or Markdown. Export to PDF, Word or LaTeX.

- **Presentations.** Present with speaker notes and use your phone as the remote.

## Quick start

With Docker Compose, run this in an empty directory:

```bash
curl -fsSLO https://raw.githubusercontent.com/fl-grtg/filigree/main/compose.yml
docker compose up -d
docker compose logs app | grep invite
```

Open the link from the logs and create the administrator account. The server listens on localhost only until you [set up HTTPS](docs/self-hosting/reverse-proxy.md).

<details>
<summary>Use Docker without Compose</summary>

```bash
docker run -d --name filigree \
  --restart unless-stopped \
  -p 127.0.0.1:8978:8978 \
  -v typst-data:/app/data \
  ghcr.io/fl-grtg/filigree:stable
docker logs filigree 2>&1 | grep invite
```

</details>

The [installation guide](docs/self-hosting/installation.md) covers the full setup, including release channels, the hardened container and running without Docker.

## Agents

Claude Code, Codex, OpenCode and other MCP clients can read projects, edit files, render pages and comment. With a reviewer key, an agent can only comment and suggest changes, and you decide what goes in.

To connect one, copy the setup prompt from **Settings > API and agent** and paste it into your agent. You can also [set it up by hand](docs/usage/agents-and-mcp.md#connecting-a-client).

## Docs

- [Using the editor](docs/usage/using-the-editor.md): projects, review, versions, sources and export
- [Managing accounts](docs/self-hosting/installation.md#managing-accounts): invite people and reset passwords
- [Configuration](docs/self-hosting/configuration.md): registration, storage limits and all other settings
- [Backups and upgrades](docs/self-hosting/backup-and-upgrades.md): read this before your first update

[All docs](docs/README.md) also cover single sign-on, agents and development.

## Contributing

Bug reports and pull requests are welcome. Please [open an issue](https://github.com/fl-grtg/filigree/issues) before you start on a new feature or a larger change. [CONTRIBUTING.md](.github/CONTRIBUTING.md) explains the rules, the [development guide](docs/development/development.md) the local setup. Report vulnerabilities privately, see [SECURITY.md](.github/SECURITY.md).

If you like filigree, leave a star or tell someone who still writes LaTeX by hand.

## License

[Apache 2.0](LICENSE). Third-party components are listed in [NOTICE](NOTICE).
