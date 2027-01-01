# Agents and MCP

[Back to the documentation index](../README.md)

filigree has a built-in [Model Context Protocol](https://modelcontextprotocol.io) server. AI agents such as Claude Code, OpenCode and other MCP clients can read and edit your projects, render pages, export documents, comment and hand in proposals. They work on the live text, so people typing at the same time are not disturbed.

## Endpoint

- URL: `https://typst.example.com/mcp` (your server address plus `/mcp`).
- Transport: Streamable HTTP.
- Authentication: `Authorization: Bearer tpe_...` with an API key.

## API keys

Create keys in the app under **Settings > API keys**. The full key is shown once; the server only stores its hash.

Each key has:

| Property | Values | Meaning |
|---|---|---|
| Agent name | public | Choose a recognizable name. Comments, proposals and mention suggestions show the agent and its owner. Older keys without profiles keep their previous author name. |
| Role | `reader`, `reviewer`, `editor`, `manager` | Read and render; additionally comment and propose; additionally write directly and merge; additionally manage sharing and Git on owned projects. Your actual access always limits the key. |
| Webhook | optional public HTTPS URL | Sends a best-effort POST with `{"event":"inbox","agent":"..."}` when an item arrives. Can be changed, tested or removed per key. No document or comment content is included. |
| Expiry | optional | The key stops working after this date. |
| Scope | optional, `/Project` or `/Project/Folder` | Only this project is visible. A folder restricts writes and reference rewrites, not reading or comments. Folder keys cannot merge packages or correct another author's proposal. |

Keys can be revoked at any time. Open upload and download links of a key end with it. The app keeps a log of the last 500 tool calls per key.

### Collaboration

Only the key owner's account (including its API keys) can mention an agent. The `@` menu lists only your own agents. If a webhook is configured, other members' replies and reviews also stay out of that agent's inbox and cannot wake the webhook.

Choose the agent from the `@` menu to insert `@[Math helper](alice)`. A unique, simple name also works as `@Proofreader`. Each key has its own inbox. Acknowledging a message does not mark the owner's notifications or another agent's messages as read. If a webhook is offline, the message stays in the inbox. Configure the receiving automation to read `inbox()` and acknowledge handled IDs with `inbox(ack=[...])`.

Use `package=<id>` with listing, reading, searching, rendering and exporting to inspect a proposal without writing live. The editor shows proposals as suggestions. Pass the same ID on edits. An edit without it joins the open proposal the agent changed within the last hour, and the answer says `joined`; if it does not fit there, it becomes a proposal of its own. Use `propose` to start a separate one. `render` also accepts a list of compatible packages. Use `snapshot=<id>` instead for a saved project. `review` records feedback as a revision-specific discussion comment, not a merge gate.

### Legacy and API modes

The settings UI uses one role selector. New editors and managers edit directly, including in shared projects. Existing keys retain their mode until changed.

| Mode | Behaviour |
|---|---|
| `auto` (default) | Edits apply directly in projects nobody else is a member of. In shared projects, changes become proposals. |
| `direct` | Edits apply directly wherever the key's role allows it. |
| `propose` | Changes to documents and files always become proposals. |

Reviewer keys always create proposals. Creating projects, folders and personal templates is never turned into a proposal.

Keys are created, changed and revoked only in the settings of a signed-in user. A key cannot manage keys, not even itself.

## Connecting a client

### Claude Code

```bash
claude mcp add --transport http filigree https://typst.example.com/mcp \
  --header "Authorization: Bearer tpe_xxxxxxxx_xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"
```

### OpenCode

In `opencode.json`:

```json
{
  "mcp": {
    "filigree": {
      "type": "remote",
      "url": "https://typst.example.com/mcp",
      "headers": {
        "Authorization": "Bearer {env:FILIGREE_KEY}"
      }
    }
  }
}
```

### Other clients

Register a Streamable HTTP MCP server with the URL above and the `Authorization` header. Keep the key out of files you commit. Check the connection by asking the agent to list `/`.

## The skill

[`skills/filigree/SKILL.md`](../../skills/filigree/SKILL.md) is a short skill that teaches an agent the workflow, the writing rules and recipes for common tasks such as proofreading or finding a source for a claim. Copy the `skills/filigree` folder into your client's skills directory (for Claude Code, for example `~/.claude/skills/`). Copy it again after an update of the server.

## Tools

The server describes its tools to the client. Overview:

| Tool | Purpose |
|---|---|
| `ls` | List projects, folders, documents and files. |
| `read` | Read a document or file with its open comments; `offset` and `limit` read a part. `outline=true` adds headings, labels and imports, `outline="only"` returns them without the text. |
| `write` | Create or overwrite a document or file. |
| `edit` | Replace exact text passages; all edits of one call apply atomically. `check` compiles a document afterwards and returns its errors. |
| `move` | Rename or move documents, files, folders and projects, rewriting references. |
| `delete` | Move something to the trash. |
| `search` | Search across projects; every matching line is listed with its number, up to 20 per file (100 when `path` names one file). |
| `render` | Compile a document and return errors, or images of selected pages. |
| `export` | Export as PDF, SVG, PNG, ZIP, Word or LaTeX; returns a download link valid for 5 minutes, and with `inline=true` also the content of small files. For Word and LaTeX, `issues` lists what to check; the code `text` means that words are missing and comes with samples. |
| `upload` | Get a one-time curl link for large files. With `convert` the file is a Word (`docx`), OpenDocument (`odt`), Markdown or LaTeX file, or a ZIP with one, and becomes a new project. |
| `comment` | Add, answer, edit, resolve or delete comments, on documents and on text files such as `.typ` and `.bib`. |
| `propose` | Hand in several changes as one proposal package. |
| `inbox` | Wait for mentions and review results, and acknowledge them. |
| `capabilities` | Check effective rights before making changes. |
| `history`, `snapshot`, `diff`, `restore` | Inspect, save and compare versions; restore as a proposal by default. |
| `review`, `merge`, `suggestion` | Discuss packages, preview or accept a selection, decide standalone suggestions. |
| `fonts`, `library` | Inspect fonts and copy modules with dependencies. |
| `git`, `share` | Manage a GitHub mirror, commits, pushes, project membership and invitations. |
| `sources` | List the sources of a project with their citations, PDFs and notes; search for papers (with the start of each abstract, `full_abstracts` for all of it); read the text of a PDF, or search in one or in all of them; look at its pages; download it. |
| `source_edit` | Add sources (by DOI, arXiv ID, ISBN or title), fetch or upload their PDFs, assign and remove them, rename, move, copy, duplicate, remove and restore sources, also into other projects, change a citation key with all its citations, highlight passages and write notes on them, and set the reading status, which only you see. An agent may do what its key and its user may: with a key that proposes, adding, renaming and removing become a proposal; `package` puts these and notes into an open proposal, and `accept_note` takes a proposed note into the project. PDFs, moves and copies need a key with direct editing. Both tools need a key that is not limited to a folder. |
| `zotero` | Search connected libraries and retrieve items with an unscoped key. Link, cite and sync operations affect live bibliographies; use item data in a proposal instead for review. |

## Paths

Agents address everything by path:

- `/Project/Folder/Document` for a document (a document is its title).
- `/Project/img/logo.png` for a file.
- `/Project/.proposals/` for proposal packages, `/.templates/` for personal templates, `/.trash/` for deleted items.
- `Title@owner` for projects shared with you by another user.

## Limits

- A change that would leave a `.bib` file Typst cannot read is refused with `bib_invalid`, the line and the reason. A file that is broken already can still be repaired.
- Tool calls are rate-limited per key, see `RATE_MCP_PER_MIN` in [Configuration](../self-hosting/configuration.md).
- A document text can be up to 1 MB, a file up to 10 MB. Use `upload` for files larger than about 100 KB.
- `render` and `export` need the Typst CLI on the server. The Docker image includes it.

Tool errors are returned as JSON with `code`, `message` and usually a `hint`, for example `stale_version`, `compile_error` or `rate_limited`. The skill lists how an agent should react to each.
