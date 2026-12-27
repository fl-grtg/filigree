---
name: typst-editor
description: Work on the user's self-hosted Typst projects through MCP (ls, read, write, edit, move, delete, search, render, export, upload, comment, propose, inbox, capabilities, diff, history, snapshot, restore, review, merge, suggestion, fonts, library, git, share, zotero, sources, source_edit). Use for any document or project file in the typst-editor server.
---

# Typst Editor (MCP)

The server describes its tools itself; this file only holds the workflow and the rules.
Tool errors are JSON `{code, message, hint, ...}`; a 200 does not mean success.

## Setup

If the server is not connected yet: ask the user for the server address (as reachable from where you run) and an API key (Settings → API keys), then register `<server>/mcp` as a Streamable HTTP MCP server in your own client with the header `Authorization: Bearer tpe_...`. Find out how your client does that; keep the key out of committed files. Check with `ls("/")`.

## Model

- Each project is **one file tree** of folders, documents and files. A document is `/{Project}/{folder}/{Title}` and **is its title** (a trailing `.typ` is accepted when no file has that name); there is no main.typ. Everything else is a file at its path: `/P/Chapters/part.typ`, `/P/img/logo.png`, `/P/refs.bib`. A new path with a suffix creates a file, without one a document.
- Quoted paths in Typst are **relative to the folder** of the document or `.typ` file that contains them: a document in `Chapters/` reads `#include "part.typ"` from `/P/Chapters/part.typ` and `#image("../img/logo.png")` from `/P/img/logo.png`; `"/img/logo.png"` starts at the project root. Documents cannot be included; `outline` shows what each import resolves to.
- Proposals sit under `/P/.proposals/`, private templates under `/.templates/`, deleted things under `/.trash/`. Other people's projects are `Title@owner`.
- Copy paths from `ls`/`search`, never guess. `version` (from `read`) is a content hash of the live text.

## Loop

`ls` → `read(outline=true)` → `edit` / `write` → `render` (errors) → `render(pages="1-3")` to look → `export`.

- `read` shows open comments (id, line, quote). Answer with `comment(reply_to=…)`, close with `comment(id, resolved=true)`.
- `edit`: `old` is exact text with 2-3 lines of context; all edits of one call apply atomically. Prefer `edit` over `write`.
- `write` over an existing text needs `base_version` (or `force=true`). Binary files: `content_base64`, or `upload` (one-time curl link) above ~100 KB. `copy_from` copies server-side.
- `move` renames/moves documents, files, folders (paths end with `/`), projects; quoted references keep reaching their files (also for moved folders and documents moved to another folder; `updated_references` counts the texts changed). A `.typ` file moved to a document path becomes a document (`broken_references` lists texts that still include it); a document moved to a `.typ` path becomes a file.
- `render` without `pages` is the cheap check; fix every error before looking at images.
- `export` returns a `url` valid for 5 minutes (curl it) and, when small, `content_base64`; `upload` links work once. Roughly 40 calls per 16 s are allowed.

## Sources (literature and PDFs)

The `.bib` files hold the entries; PDFs and notes hang on them. Everything goes by citation key (or PDF id).

- Find: `sources(action="find", query=…, filters={…})` → `source_edit(project, action="add", query=<id or DOI>)` writes the entry and fetches the free PDF. Cite with the returned `cite`.
- Read: `sources(project)` lists; `action="text"` with `query` finds a passage and its page, with `pages="3-5"` reads; `action="pages"` shows figures, tables and scans; `action="download"` gives a link.
- PDFs: `source_edit(action="upload_pdf")` returns a one-time curl link, without `source` it makes a new source; also `get_pdf`, `assign_pdf`, `remove_pdf`.
- Notes: `source_edit(action="note", source, quote, note)` marks a passage of one page, quoted exactly as `text` shows it.
- Without direct rights `add`, `rename` and `remove` become a proposal by themselves. `package=<id>` puts them and `note` into your open proposal; `sources(project, package=<id>)` shows its entries and notes. A reviewer takes one note with `action="accept_note"`, or all with `merge`. PDFs, `move` and `copy` need direct rights.
- `comment` works on `.bib` and `.typ` files too, for example at the line of an entry.
- `source_edit(action="rename", source, to="newkey")` changes the citation key and every citation of it; with `title` it changes the title. Do not rename keys by hand.
- `source_edit(action="move" or "copy", source, to="other.bib" or "/Other project")`; `copy` without `to` duplicates under a new key. Another project gets its own copy of the PDF with your notes.
- A `.bib` you write or edit must be valid for Typst, else `bib_invalid` names the line; a file that is broken already may be repaired step by step.
- `remove` returns a `trash_id` for `restore`. Quote only what you read in the PDF, with its page: `@key[p. 4]` (use `label`, the printed page number).

## Proposals

Check `capabilities(project)` first. Direct editors write live, including in shared projects. Reviewer keys and legacy proposal modes submit changes instead. Use `propose` explicitly for review even with direct rights.

- Send related changes as **one package**: `propose(project, ops=[…], title)`, or pass `package=<id>` to every following call. Never one package per line.
- Correct a package by adding to it, or remove it: `delete("/P/.proposals/<id>")`. Your own comments go with `comment(id, delete=true)`.
- Use the returned `package` ID with `ls`, `read`, `search`, `render`, `export` and subsequent edits. `render(package=[...])` previews compatibility. Fork with `propose(from_package=..., base_revision=..., ops=...)`.
- Inspect `diff(path, after="package:...")`, then `review` a revision. Only when asked to accept it: `merge(dry_run=true, render_path=...)`, check the preview, then `merge` the same revision and selection. Use `suggestion` for standalone inline suggestions.
- `history` lists versions. Use `snapshot` to save, `snapshot=<project version>` to inspect, `restore` for a recovery proposal. Document versions use `read(version=...)`.
- `fonts` lists installed families. `library` previews a dependency copy before applying. `zotero` can retrieve bibliography data for proposals; cite/link/sync write live. `git` manages the project mirror and `share` manages membership and invites. Never push, invite or sync as a side effect of a preview.

## Errors

| code | do |
| --- | --- |
| `anchor_ambiguous` | add context from `candidates`, or `all=true` |
| `anchor_gone` | `read` again; `closest` points at the likely line |
| `bib_invalid` | nothing was saved; fix the named line of your BibTeX and send it again |
| `stale_version` | `read` again, redo the change |
| `compile_error` | fix `diagnostics` (path, line, col), `render` again |
| `forbidden` | ask the human for a stronger key or a project share |
| `rate_limited` / `busy` | wait `retry_after`, retry once |
| `too_large` | text ≤ 1 MB, files ≤ 10 MB; use `upload` |

`inbox(wait=25)` waits for mentions, replies and review results. Use `@[Agent name](owner)` for unambiguous mentions. Only `ack` handled items.
