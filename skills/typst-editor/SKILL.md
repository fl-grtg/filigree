---
name: typst-editor
description: Writes, edits and reviews documents in the user's self-hosted Typst editor through its MCP server. Covers theses, papers, reports, slides and .typ files; chapters, figures, citations, bibliographies, source PDFs and Zotero; proofreading, comments and proposals; versions; PDF, Word and LaTeX export; Word, OpenDocument, LaTeX and Markdown import. Use when the user mentions their thesis, paper, report, bibliography or a Typst project, asks to proofread, cite, restructure or export it, or names the typst-editor server.
---

# Typst Editor (MCP)

The tools of the `typst-editor` server describe their own parameters. This file holds what they do not say: the order of work and the rules.

Not connected? Ask the user for the server address and an API key (Settings → API keys), register `<server>/mcp` as a Streamable HTTP MCP server with the header `Authorization: Bearer tpe_...`, and check with `ls("/")`. Keep the key out of committed files.

## Writing rules

- Keep the author's voice, language and terms. Change only what was asked; mention other problems instead of fixing them.
- Never invent a source, quote, page or number. Cite only entries of the project, and quote only what you read in the PDF.
- Write Typst, not LaTeX or Markdown: `= Heading`, `*bold*`, `_italic_`, `$x^2$`, `@key`, `<label>`.
- Report what you changed, and where you were unsure.

## Paths

- A document is `/Project/Folder/Title` and has no suffix; everything else is a file with one (`/P/refs.bib`, `/P/Chapters/one.typ`). Copy paths from `ls` or `search`, never guess.
- Quoted paths in Typst start at the folder of the text that contains them, `"/img/a.png"` at the project root.
- Only `.typ` files can be included, documents cannot. `move` changes one into the other and rewrites references.

## Loop

1. `capabilities(project)`: may you write live, or only propose?
2. `read(path, outline="only")`, then only the part you need with `offset` and `limit`. In a long document, `search(query, path)` lists every matching line.
3. `edit` with exact text, all changes of one text in one call, and `check=<document>` to compile it. `write` is for new texts; replacing one needs `base_version`.
4. Fix every error (`render` shows them again), then look at the changed pages: `render(pages="3-4")`.
5. `export` gives a link for curl. `upload` takes local files; with `convert` it imports Word, OpenDocument (`odt`), LaTeX or Markdown as a new project.

## Recipes

**Proofread:** read chapter by chapter → collect the corrections → hand them in as one `propose(project, ops, title)`, also with direct rights, so the author can decide on each. Use `comment` with a `quote` for questions of content.

**Work through comments:** `read` returns the open ones with line and quote → `edit` → `comment(reply_to=…)` says what changed → `comment(id, resolved=true)` only if it is settled.

**Back a claim with a source:** `sources(project, action="text", query=…)` searches the project's PDFs → if nothing fits, `sources(action="find")` and `source_edit(action="add")` → read the passage (`action="text"` with `source` and `pages`) → cite as `@key[p. 4]` with the printed page number (`label`). No PDF? Say that you did not read it.

**Restructure:** `snapshot` first → `move` chapters, never delete and rewrite them → check that all labels and citations still resolve.

## Sources

- Entries live in `.bib` files; PDFs, notes and reading status hang on them. `sources` reads, `source_edit` changes; a source is named by its citation key or PDF id.
- Change a citation key with `source_edit(action="rename", to=…)`, never by hand: every citation follows.
- Look at figures, tables and scans with `action="pages"`.
- `zotero` works on the user's own libraries; its link, cite and sync write live.

## Proposals and versions

- One task is one proposal. Pass its id as `package` to every further call; `ls`, `read`, `search`, `render` and `export` then show the project as proposed. A change without it joins your open proposal of the last hour (`joined`); start a separate task with `propose`. Withdraw your own with `delete("/P/.proposals/<id>")`.
- Review with `diff(path, after="package:<id>")` and `review`. Accept only when asked: `merge(dry_run=true, render_path=…)`, look, then `merge` the same revision. `suggestion` decides single inline suggestions. `conflicts` are changes whose words somebody rewrote meanwhile: they stay open, with the text of `now`; edit the proposal to settle them.
- `history` lists versions, `restore` brings one back as a proposal.
- `share`, `git` push and Zotero sync reach other people: only on request. `fonts` lists what is installed, `library` copies a module with its dependencies.
- `inbox(wait=25)` waits for mentions and review results; `ack` only what is done.

## Errors

Errors are JSON `{code, message, hint, …}`; follow `hint`.

| code | do |
| --- | --- |
| `anchor_gone` | compare with `closest`, or `read` again |
| `anchor_ambiguous` | add context from `candidates`, or `all=true` |
| `stale_version` | `read` again and redo the change; do not use `force` |
| `compile_error` | fix `diagnostics`, `render` again |
| `bib_invalid` | nothing was saved; fix the named line |
| `forbidden` | ask the user for a stronger key or a share |
| `rate_limited`, `busy` | wait `retry_after` seconds, retry once |
| `too_large` | text up to 1 MB, files up to 10 MB with `upload` |
