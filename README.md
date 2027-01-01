<p align="center">
  <img src="./web/static/icon-192.png" width="72" height="72" alt="" />
</p>

<h1 align="center">filigree</h1>

<p align="center">
  <strong>A self-hosted Typst editor for teams and AI agents.</strong>
  <br />
  <sub>Formerly Typst Editor. <a href="docs/self-hosting/backup-and-upgrades.md#upgrading">What changes for existing installations</a></sub>
</p>

<p align="center">
  <a href="#quick-start"><strong>Quick start</strong></a> ·
  <a href="docs/usage/using-the-editor.md">Editor guide</a> ·
  <a href="docs/self-hosting/installation.md">Self-hosting</a> ·
  <a href="docs/usage/agents-and-mcp.md">Agents</a> ·
  <a href="docs/README.md">All docs</a>
</p>

<p align="center">
  <a href="https://github.com/fl-grtg/filigree/actions/workflows/ci.yml"><img src="https://github.com/fl-grtg/filigree/actions/workflows/ci.yml/badge.svg" alt="CI" /></a>
  <a href="https://github.com/fl-grtg/filigree/releases/latest"><img src="https://img.shields.io/github/v/release/fl-grtg/filigree" alt="Latest release" /></a>
  <a href="./LICENSE"><img src="https://img.shields.io/github/license/fl-grtg/filigree" alt="License" /></a>
</p>

<p align="center">
  <a href="https://mybinder.org/v2/gh/fl-grtg/filigree/demo?urlpath=typst/"><picture><source media="(prefers-color-scheme: dark)" srcset="./.github/try-demo-dark.webp" /><img src="./.github/try-demo.webp" width="153" alt="Try the demo" /></picture></a>
  <br />
  <sub>No account needed. Starts in about 20 seconds on <a href="https://mybinder.org">Binder</a>.</sub>
</p>

<a href="./.github/demo.avif">
  <img src="./.github/demo.avif" width="100%" alt="A short film of the editor: two people write a field report together with a live PDF preview, quote a source and ask an agent for a check in a comment." />
</a>

- **Write together.** Everyone works in the same [Typst](https://typst.app/) document and sees the PDF change as they type.
- **Cite what you read.** Find papers, mark passages in their PDFs and quote them with citation and page.
- **Let agents help.** They read, comment and propose edits. You decide what goes in.
- **Keep it yours.** Your projects stay on your server. Export to PDF, Word or LaTeX whenever you like.

## Quick start

You need Docker with the Compose plugin. In an empty directory, run:

```bash
curl -fsSLO https://raw.githubusercontent.com/fl-grtg/filigree/main/compose.yml
docker compose up -d
docker compose logs app | grep invite
```

Open the link from the logs and choose a name and password. This first account is the administrator. Then choose **New project** and pick a template.

The editor listens on localhost only. To open it to your team, set up [HTTPS](docs/self-hosting/reverse-proxy.md) and [invite people](docs/self-hosting/installation.md#managing-accounts).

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

## What you can do

| | |
| --- | --- |
| **Write** | Start from a template or import Word, OpenDocument, LaTeX or Markdown. Get suggestions for functions, files and citations. Click in the PDF to jump to the source. |
| **Research** | Search for papers, read and highlight PDFs, add references by DOI, arXiv ID or ISBN, or sync a Zotero collection. |
| **Review** | Comment on the source or the PDF, mention people and suggest changes. Accept them one by one or all at once. |
| **Compare** | See what changed between two versions, in the source or on the pages. Restore an old one or keep versions as Git commits. |
| **Present** | Show slides with speaker notes and a timer, and use your phone as the remote. |
| **Publish** | Check for missing references and leftover notes, then export to PDF, SVG, PNG, Word or LaTeX. |

The [editor guide](docs/usage/using-the-editor.md) explains all of it.

## Work with agents

Connect Claude Code, OpenCode or another client to the built-in [MCP server](docs/usage/agents-and-mcp.md). Then mention the agent in a comment or ask it directly:

> Check the first flowering dates against the survey data and propose corrections.

The agent can render its proposal and check the pages before you see it. With a reviewer key it can only comment and propose, so your document stays as it is until you accept a change. You can limit a key to one project.

## Host it for your team

- [Installation](docs/self-hosting/installation.md): hardened container, release channels, running without Docker
- [Configuration](docs/self-hosting/configuration.md): registration, storage limits, rate limits
- [Single sign-on](docs/self-hosting/single-sign-on.md) with OpenID Connect
- [Backups and upgrades](docs/self-hosting/backup-and-upgrades.md): read this before you update

The preview is compiled in each browser, so the server has little to do. Compiler, fonts and packages come from your server, and browsers need no other host.

## Contribute

Start with the [development guide](docs/development/development.md) and [CONTRIBUTING.md](.github/CONTRIBUTING.md). Please report security problems privately, as described in [SECURITY.md](.github/SECURITY.md).

Licensed under [Apache 2.0](LICENSE). Third-party components are listed in [NOTICE](NOTICE).
