# Using the editor

[Back to the documentation index](../README.md)

## How it works

The editor shows the Typst source on one side and the compiled PDF on the other. Changes sync live between everyone in the project, and presence indicators show who is working where. The live preview compiles in each user's browser with Typst as WebAssembly. The window icon at the right end of the preview toolbar moves the preview into its own browser window, useful on a second monitor. It keeps following the cursor there, and a click in it still jumps to the source. Close that window, or choose the split or preview view, to bring the preview back. To see where rendering time goes, open the command palette (Ctrl+Shift+P) and choose **Render performance profiler**. The timings start when rendering begins, not at the keystroke.

Errors and warnings of the Typst compiler appear next to the document title and on their lines. A warning, for example for a font that is not installed, does not stop the PDF. Select the counter to see all of them. Hover over a marked line to read the message and, for common mistakes, apply a fix.

If you are signed out while you work, for example because the session was ended on another device, the editor asks for your password (and your code, with [two-factor sign-in](#two-factor-sign-in)) or your [passkey](#passkeys) on top of the page. Your text stays where it is and is saved after you sign in.

### Typst navigation

Use Ctrl+Space for suggestions, including imported functions and their named arguments. While you write a call, the signature help stays above the line until the call is closed, and suggestions open below the line when there is something to pick. Ctrl+Space shows both inside an existing call. Clicking or moving through finished text opens neither. Escape dismisses the suggestions and signature help.

Tab accepts a suggestion. Enter accepts it too once you have typed two letters of the word or chosen an entry with the arrow keys. If the word is already complete, or in a formula, Enter starts a new line.

Brackets, quotes, `$`, `*`, `_` and backticks close themselves where they begin something, and wrap selected text. Typing the closing character steps over the one that was added.

The **Insert** menu and quick search write the code for a table, a figure with a caption, a footnote or a cross-reference. Tab goes to the next field. Tables and figures get a label such as `<tab-1>`, which **Insert cross-reference** then offers together with your other labels and sources.

- Ctrl+Shift+O lists symbols in the current document; Alt+Shift+Y searches the project.
- Alt+F12 jumps to a definition. Alt+Shift+F12 lists references.
- F2 previews a rename. Label lookup follows static `#include` paths. Check the proposed edits before applying them: the editor cannot resolve arbitrary generated Typst code.

## Projects, documents and files

Until you have your first project, your own or one shared with you, **Getting started** on the start page offers ways to begin: write a paper or thesis, import existing work, create a presentation, work with others or learn Typst. Each choice opens the matching dialog or the tutorial. **Hide** removes the list in this browser.

Choose **New project** to start blank or from a template. **More templates** searches the templates of Typst Universe and shows author and license before you create the project. To start from your own work, choose **Upload a file** or drop a `.typ` file or project ZIP anywhere on the dialog. For a ZIP, select which Typst files should open as documents. The rest stay in the project as files.

The same dialog imports a Word file (`.docx`), an OpenDocument text (`.odt`, for example from LibreOffice Writer), a LaTeX file (`.tex`) or a Markdown file (`.md`) and converts it to an editable Typst document. To include the pictures of a Markdown file, choose a ZIP with the file and its pictures. Headings, lists, tables, pictures, equations, footnotes, links and citations are kept. Fonts, colors, margins and page layout are not. If something was left out or needs a check, a message says so after the import, and **Show** lists the places. In a Word or OpenDocument file, text boxes follow the paragraph they belong to. The same list is under **Import summary** in the **File** menu of the same browser. A Word, OpenDocument, LaTeX or Markdown file chosen with **Upload file** in the **File** menu is always converted into a new project. A ZIP with Git history is not converted, it becomes a project that keeps the history.

To put such a file into a project you already have, drop it on the project or on one of its folders in the sidebar, or choose **Upload file** in the **+** menu there. Dropping it on the editor puts it into the folder of the open document. For a Word, OpenDocument or LaTeX file the editor asks what to do:

- **Convert to Typst** adds a new document and its pictures to that project or folder. Nothing is overwritten: if a name is taken, the new one gets a number. A LaTeX file finds the pictures and sources the project already has.
- **Keep unchanged** stores the file as it is.

Markdown files are stored without a question. The editor cannot show the content of these files, so a stored one opens as its name and size with the buttons **Convert to Typst** and **Download**.

For a LaTeX project with several files, choose a ZIP with all of them, for example the one that Overleaf offers with **Download source**. The result is one Typst document with your pictures and a cleaned `references.bib` that holds only the sources you cite. If the ZIP has several documents and it is not clear which one is the main one, the dialog asks.

- Take the result as a draft and compare it with your PDF. A formula can look different from the original without a warning.
- What could not be converted, for example TikZ drawings, EPS pictures and rare macros, is marked in yellow in the text. Search for `#todo` to go from one place to the next.
- Text, headings, numbered formulas, theorems, figures, tables, lists, footnotes, citations and references are kept, and so are your own macros. The page layout of the class or journal is not: the document has one column and a plain look.
- The LaTeX sources are not copied into the project. Keep your ZIP.

**Remove** returns to the previous template without losing a project name you typed.

A project is one file tree of folders, documents and files.

- A **document** is a Typst text that compiles on its own. It is identified by its title and its folder, for example `Chapters/Introduction`. There is no `main.typ`; a project can contain several documents, and each one compiles independently.
- A **file** is everything else: Typst modules (`part.typ`), bibliographies (`refs.bib`), images, fonts and so on.
- Folders can be nested up to two levels inside a project.

Paths in Typst code are relative to the folder of the document or `.typ` file that contains them:

```typst
// In a document inside Chapters/
#include "part.typ"              // Chapters/part.typ
#image("../img/logo.png")        // img/logo.png
#image("/img/logo.png")          // also img/logo.png, from the project root
```

Documents cannot be included in other documents; put shared content into `.typ` files instead.

The **Outline** in the sidebar lists the headings of the whole document, with those of the files it reads with `#include`. A click opens the right file at the heading. It stays the same while you work in one of these files; a `.typ` file that the document does not include shows its own headings.

Packages from the Typst package registry (`#import "@preview/..."`) are loaded through your server. It downloads a package from `packages.typst.org` the first time a document needs it and keeps a copy. While you type the import, the editor suggests package names and then their versions, newest first. After the import it knows the package: names, parameters and descriptions appear in the completion list, while you type arguments and when you point at a name. The same works for functions from your own `.typ` files. Functions that a package only creates while it runs are listed without parameters.

Reloading the page reopens the document you had open. A new browser tab starts on the start page.

### Quick search

**Ctrl+K** (Cmd+K on macOS), or **Quick search** in the **Edit** menu, opens one field that finds files, projects, the headings of the open document, the sources in the `.bib` files of the project, and the commands and settings that are available right now. Letters may be skipped: `mthds` finds `methods.typ`. Choose with the arrow keys and Enter; Esc goes back to where you were. Before you type, it lists what you used last in this browser. Start with `>` to see only commands (Ctrl+Shift+P opens the field this way), with `@` to see only headings.

The last row searches inside all files. Headings of other files appear once the editor has read these files, for example for the completion list. The search box in the sidebar has the shortcut Alt+Shift+K. If you gave Ctrl+K to another action, it stays there.

### Search

The search box at the top of the sidebar matches names and file contents. A number next to a row counts the hits inside it; clicking the row opens it with the first hit selected. The filter icon next to the box chooses where to search: projects, modules, shared projects, trash, the outline of the open document and file contents.

**Ctrl+Shift+F** (Cmd+Shift+F on macOS), or the button beside the search box of a project, opens the search through all text files of the project. It lists every match with its file and line; a click goes there. The buttons in the search field turn these options on:

- **Match case** (`Aa`) and **Whole word** (`ab`).
- **Regular expression** (`.*`): the syntax of [JavaScript](https://developer.mozilla.org/en-US/docs/Web/JavaScript/Guide/Regular_expressions). `^` and `$` stand for the start and end of a line. Matches without any text are left out. An expression that takes longer than three seconds is stopped.
- **Filter files** (folder icon): patterns for the paths to search, separated by commas. `?` stands for one character, `*` for any part of a name, `**` for any folders and files below. `!` leaves files out: `**/*.typ,!vendor/**` searches all Typst files except those in `vendor`. Documents count as `.typ` files.

**Replace** adds a field for the new text and shows each change before it is made. Untick a match or a file to keep it, then choose **Replace selected**. With a regular expression, `$1` inserts what the first pair of brackets matched, `$&` the whole match and `$$` a dollar sign. A search shows at most 10,000 matches, and only those are replaced.

### Tables from a spreadsheet

Copy cells in Excel, LibreOffice Calc or Google Sheets and paste them into a Typst file: they become a `#table` with merged cells, line breaks and bold text. Columns of numbers are aligned right. Tables from Word, web pages and mails are pasted as text. Press Ctrl+Z once to get the plain text instead, or paste with Ctrl+Shift+V (Cmd+Shift+V on macOS). In formulas, comments, strings and raw text, and for more than 10,000 cells, the text is pasted as it is.

### Links to a place in the editor

The address bar always shows what is open: a document, a file, a module or a settings page. Copy the address to bookmark the place or send it to someone. The Back and Forward buttons of the browser go through the places you opened.

A link gives nobody access. Whoever opens it signs in and needs a role in the project (see [Roles](#roles)), otherwise the editor says that it is not shared with them. To invite someone, use **Share**.

- A link to a document still works after the document, its folder or the project was renamed or moved.
- A link to another project file, for example a picture or a `.bib` file, contains its path. After the file was renamed, the link opens the project.
- The names of projects and files in a link end up in the browser history, and in the access log of the server or proxy if it keeps one.

### Web links

Select a word and paste a web link: the word becomes a `#link` with that address. Press Ctrl+Z once to get the plain address instead.

### Selecting several entries

Files, documents and folders in the sidebar can be selected together, also across projects:

- Ctrl+click (Cmd+click on macOS) adds or removes an entry, Shift+click selects a range, Ctrl+Shift+click adds a range.
- Up/Down move between rows, Shift+Up/Down extend the selection, Ctrl+Space toggles a row, Ctrl+A selects every visible entry and Esc clears the selection.
- The menu of a selected row (three dots or right-click) duplicates, copies, moves or trashes the whole selection. Dragging a selected row takes all of them along, Delete moves them to the trash.

### Global modules and trash

- **Global modules** are your own reusable Typst snippets, available in every project. Save the editor text as a global module and insert it at the cursor in any document.
- Deleted documents, files, modules and sources go to the trash first and can be restored from there.
- Trash shows the most recent deletions first. Individual files, documents and modules have their own rows. A deleted folder or project appears as one expandable row: preview the contents, then restore or permanently delete the whole item. Deleting an archived project permanently removes all its files.

## Roles

Every project has one owner. The owner can share the project with other users as **editor** or **reviewer** by entering their username. They need an account on the server first.

| Role | Can do |
|---|---|
| Owner | Everything, including sharing, removing members and deleting the project. |
| Editor | Edit documents and files, accept or discard proposals. |
| Reviewer | Read, comment on lines, @-mention people and propose changes. Cannot change the source directly. |

Downgrading a member from editor to reviewer takes effect immediately, including in open editor sessions.

## Review

- **Comments** are attached to lines. Open the comments sidebar to see discussions across the project. Select a comment to jump to its file and line, reply or resolve it.
- **In the text**: select text in the editor and a small bar offers **Copy** and **Comment**. The comment stands at the selected words.
- **On the pages**: select text in the preview to copy it or comment on it. Drag, double-click a word, triple-click a paragraph, or hold on a phone. Your selection lights up in the editor at the same time and the other way round, and co-authors see it live. The editor opens the file the text is written in; for text from several files it shows the one that includes them. A click ends the selection, the next one jumps to the source. Click a marked passage to open its discussion; a click anywhere else closes it again, unless you have typed something you have not sent yet.
- **Mentions**: write `@username` in a comment to notify someone.
- **Proposals**: reviewers (and agents in proposal mode) hand in their changes as a proposal. Owners and editors look at the diff and accept or discard it change by change, or accept all changes at once. Nothing changes before a human accepts it.
- **When the text moves on**: a proposal or suggestion follows the edits others make meanwhile. If somebody rewrote the same words, the passage is marked and the card shows both texts: use the suggestion or let it go. Everything else can still be accepted.
- **Suggestions on a shared document**: people who were given only one document suggest changes in its text. **Undo** takes a decision back, also later from the resolved comments, where the discussion stays. Authors can withdraw their own suggestion.
- **Inbox**: mentions, proposals and review results arrive in your inbox.

**Optional browser notifications.** Turn on Settings > Notifications > Browser notifications for each browser session. The project bell controls which events reach the inbox. Push works over HTTPS (or localhost); on iOS/iPadOS open the editor from the Home Screen. The server generates its VAPID key in SQLite and needs outbound HTTPS to the browser push service (Google, Microsoft, Mozilla or Apple). No document or comment content is sent. Signing out or revoking the session stops delivery.

## Versions

A version is a saved state of the whole project, including its files. Choose **Save version**, enter an optional name in the timeline and press Enter or select the check mark. Select a saved version to compare it with the current project. Hover over a version or focus it with the keyboard for half a second to see how it was saved, who edited the project, changed files and Git commits when available. On touchscreens, tap the info icon for the same details. The ⋯ menu lets you rename, restore or delete a version.

Ctrl+click (Cmd+click on macOS) to select individual versions and Shift+click to extend a range. With exactly two selected, open the three-dot menu on either version and choose **Compare versions** to see what changed from the older to the newer version. To delete the selection, use the same menu or press Delete, then confirm. Esc clears the selection.

- Versions you save yourself are kept until you delete them. Naming an automatic version keeps it too.
- Automatic versions are saved while you edit, but only when something changed since the last version. The project owner can turn them off. The project owner sets the minimum interval between two automatic versions (from *Immediately* to 7 days, default 30 minutes) and how many of them are kept (default 15) under **Version settings** (the slider icon in the version history). The first version of a project is always kept.

Each version stores a full copy of the project's files, so versions count toward the storage of a project.

### Git

The project owner can turn on **Save versions as Git commits** in the version settings. From then on every version, automatic or manual, becomes a commit in a repository on the server, starting with the newest version. Documents appear as `<folder>/<title>.typ` next to the project files. Unnamed versions without changes add no commit; a named version always gets one, so its name shows up in the history.

- Optionally enter a remote repository (`https://` only, not loopback or link-local addresses) with a branch and an access token with push rights, for example a GitHub fine-grained token with *Contents: read and write* on that repository. You can also save a default access token once under Settings → Integrations and override it per project here. The default token belongs to the Git server entered next to it (`github.com` unless you change it) and is never sent to another one; a project on a different server needs its own token. **Test** checks that a push to this repository and branch would be accepted, without sending anything; the result and recent pushes are shown at the bottom of the dialog. With **Push after every version** each new commit is pushed; otherwise push a version from its ⋯ menu. Tokens are stored encrypted and never shown again. The push never forces: if the remote branch has other commits, the push fails and the reason is shown.
- The project owner is the author of every commit. Everyone else who changed the project since the previous version is listed as `Co-authored-by`, if they entered a **Git email** under Settings → Integrations (saving or naming a version is no change). Use the address of your GitHub account to have the commits linked to your profile.
- Versions without a commit (from before Git was turned on) can be committed from their ⋯ menu; versions the remote does not have yet can be pushed from there too.
- Deleting or renaming a version does not change commits that already exist.
- Uploading such a ZIP as a new project keeps its Git history and fills in the remote and branch; only the access token has to be entered again. Hooks and the repository config from the ZIP are never used.

## Sources: find papers, read them, quote them

The book icon in the left bar opens **Sources** (on a phone: the menu).

- **The list** shows the entries of all `.bib` files of the project, and PDFs that have no entry yet. The number at an entry counts its highlights and notes. A click on an entry opens its PDF where you left it, or its details if there is no PDF, and unfolds its notes; the arrow only folds and unfolds. A click on a note opens the PDF at that place. **Edit details** in the menu shows every field with its name: click one to change it, or the **+** to add one. **Custom field** there adds a field with a name of your own. **File** names the `.bib` files the source stands in: choose one or several. What you change in the details then changes in all of them. A new citation key also changes every citation of it in the project. The braces **{ }** above it show the entry as BibTeX, for rare fields. It is saved only when it is valid; until then your text stays as a draft in this browser. **Remove source** takes the entry out of the `.bib` file together with its PDF and notes; Ctrl+Z in the list or **Undo** in the message brings all of it back, and it stays in the **Trash** of the project's owner until that is emptied. If another source has taken its key meanwhile, it comes back under a new one. The trash marks whether it holds the whole source or only its PDF. A click on a `.bib` file in the project opens this list with only the sources of that file; there is no text editor for the whole file. The menu of an entry also has **Duplicate** (a second source under a new key), **Copy to** and **Move to**: another `.bib` file, or another project. In another project the source gets its own copy of the PDF with your notes; the notes of others stay behind, after a move in the trash. If that project has the work already, it is not added twice. Point at an entry and choose the quotation mark to cite it at the cursor. The `.bib` files stay the only list of sources: a work that several of them hold, with the same DOI or with the same key and title, is one row with one PDF and one set of notes.
- **Mistakes**: a source whose entry is broken, for example by a lost bracket from an import, keeps its place in the list with a red warning sign that names the line. A click on it opens the text of that one entry to repair it. Two entries with one key in a file get the same sign. Typst refuses a file with such a mistake, so the citations of the whole document fail until it is repaired.
- **Search and filter**: the search field looks through authors, titles, tags and notes, and through the text of all PDFs of the project. Passages from the PDFs stand below their source; a click opens the PDF at that place. The first search in a new PDF takes a moment. **Filters** below the field narrows the list to entries that are cited or not cited yet, to entries with notes, highlights or a PDF, to a reading status or a tag, and to what certain people wrote.
- **Reading status and tags**: the menu of an entry marks a source as **To read**, **Reading**, **Read** or **Not relevant**; the bar of an open PDF has a button for it, and one for tags. Only you see your status. **Tags** in the menu are for everyone in the project; click a tag again to take it off the source, and a tag that no source has any more is gone: they stand in the `keywords` field of the entry, so other reference managers read them too.
- **Add sources**: the plus at the top opens the paper search. Type a topic, title, DOI, arXiv ID or ISBN, or upload a PDF you already have: choose the field below or drop the file on it. The results come while you type; press Enter for a DOI, arXiv ID or ISBN. The funnel next to the field sorts the results and narrows them by year, author, citations, language, type, words in the title and free PDF. A click on a result shows its abstract, and **Add a source** puts it on top of the list right away, into the `.bib` file named at the top of the dialog, which you can change there (first the one the open document reads, or a new `references.bib`), and fetches its free PDF when there is one. With the keyboard, the arrow keys walk through the results and Enter adds the chosen one. The dialog stays open for the next one. If you connected Zotero, items of your libraries appear in the same list. For a source no catalogue knows, choose **Enter it yourself** in the empty dialog or below the results. In the empty dialog you give a title and the citation key; the key is suggested from the title. Then fill in the other fields. BibTeX can be pasted into the search field, and a `.bib` file can be dropped on the list or the dialog: sources the project has already are not added twice. **Insert citation** uses the same field, with the sources of the project at the top; Enter cites the first of them.
- **PDFs**: drop a PDF onto a source, or click the icon on its left to upload one or to fetch the free PDF. A PDF dropped beside the entries, or uploaded in the paper search, joins the source with the same DOI or title; **Assign to another source** in the message corrects that. If there is none, it becomes a new source, with the data of its DOI when the PDF names one. While you work on a proposal it stands alone in the list, because the `.bib` files stay as they are. The PDF opens as a tab next to the text, and the preview stays visible.
- **Highlight, note, quote**: select text in the PDF. **Highlight** marks it pink, **Note** marks it yellow and adds your comment, **Quote** marks it green and adds the quote with citation and page at the last cursor position, for example `"..." @key[p. 4]`; quotes of more than 40 words become a block quote. To cite only the page, for what you put in your own words, choose **Cite page** in the menu of a highlight. If the PDF does not show its page numbers, the number in the new quote is selected so that you can correct it. The editor then shows the new quote.
- **Search in one PDF**: Ctrl+F (Cmd+F on a Mac) searches the PDF on screen, with the same bar and keys as in the text. It starts at the page you are reading, marks every hit and also finds words that a line end splits.
- **From paper to paper**: click a citation in a PDF, such as `[12]` or `Kim et al. 2021`, or an entry of its reference list, to see the paper behind it with its authors and abstract. If the project has it, the card opens its PDF. If not, **Add and read** adds it, with its free PDF when there is one, and opens it; **Read later** adds it with the status **To read**. The arrow at the left of the bar (Alt+Left) leads back to where you were, also through several papers. Web links in the PDF open in a new tab. Scanned pages without text have nothing to click.
- Everyone in the project sees all highlights and notes, with the name of the author. Only the author can edit a note; the author and the project owner can delete it. Reviewers can highlight and write notes too. A deleted highlight or note of your own comes back with Ctrl+Z or **Undo**. They are kept when you replace a PDF, and go to the trash with it.
- **Comments and suggestions**: the bar above the details of a source has the same buttons as the text. Mark some words, or only click a part, and choose **Comment**: the comment stands at these words. With **Suggest** on, what you change in the details turns purple and waits in your proposal, and so do comments, highlights and notes. The people who review it see them at the source and in the PDF. A highlight or note joins the project when it is accepted, alone or with the whole proposal, and a rejected one is deleted. Comments stay with the proposal, as they do for the text. Uploading and removing PDFs, and moving or copying a source, are not part of a proposal and need the right to edit.
- Citing works from every `.bib` file of the project. If the document does not read that file yet, it joins the document's `#bibliography(...)`; if both files use the same key, which Typst does not allow, the entry is copied into the document's own file instead.
- Ctrl+click (Cmd+click on a Mac) on a citation opens its PDF, at the cited page if there is one.

The PDFs belong to the project and count towards the storage of its owner. They are not part of the project ZIP, Git, versions or exports, and copying a project does not copy them. The server searches [OpenAlex](https://openalex.org/) and sends only the search words and filters, or the title or DOI of a reference you click in a PDF; a DOI or ISBN goes to the registries named below. It downloads a free PDF only when you add a source from the search or ask for it. Scanned pages without text cannot be quoted.

## Add references by DOI, arXiv ID or ISBN

No reference manager needed: paste a DOI, an arXiv ID, an ISBN or a link to doi.org or arXiv into the search of **Sources** or **Insert citation**, check the entry, and add it. A global `.bib` module has its own button for this, the plus with the small **DOI** in its toolbar.

You can also paste the identifier or its link straight into the text of a `.typ` file. It is pasted as it is, with the offer **Insert as citation** below it. Enter or a click looks it up, adds the entry to the project's `.bib` and puts the citation in place of the pasted text. A source that is already in the project is only cited. Typing on or Esc removes the offer, and nothing is looked up before you accept. Ctrl+Z brings the pasted text back; the entry stays in the `.bib`. In code, formulas, raw text, strings and comments, and while you work on a proposal, there is no offer. An ISBN-10 needs its hyphens or the word ISBN in front, because without them it looks like a phone number.

- Entries already in the file are recognized by DOI, arXiv ID or ISBN, and a taken citation key gets a letter (`lecun2015a`).
- For a preprint with a known journal version, the dialog of a global `.bib` module offers the published version.
- The server asks Crossref, DataCite, Open Library and doi.org (with the registries behind it) and sends only the identifier. Its outgoing connections need direct access to these hosts; an HTTP proxy is not used.
- Open Library lists editors as authors, so check books without a DOI.

## Zotero

[Zotero](https://www.zotero.org/) is a free tool to collect and organize research sources. Typst Editor reads your Zotero libraries through the Zotero Web API, and writes to them only for files you sync both ways. This is not an official Zotero integration.

- **Connect**: under Settings → Integrations, choose *Read* or *Read and write* next to **OAuth sign-in** and then **Sign in**. Confirm the access on zotero.org; you come back to the settings. Both choices include your group libraries, and you need *Read and write* only for two-way sync (below). To change the access later, disconnect and connect again. **Disconnect** removes the key here; to delete it at Zotero too, open [zotero.org/settings/keys](https://www.zotero.org/settings/keys).
- **Connect with a key**: this always works, also if your server does not offer the sign-in. Create a private key on [zotero.org/settings/keys/new](https://www.zotero.org/settings/keys/new) and paste it under Settings → Integrations. Read access to your library and groups is enough, unless you want two-way sync (below). Your Zotero user ID is detected automatically. The key is stored encrypted and never sent back to the browser; every Zotero request goes through the server. If Zotero rejects the key later, the settings say so.
- **Connect a collection**: **Connect a Zotero collection** in the plus of **Sources**, or **Import from Zotero** in the **+** on a project or folder. Pick your own library or a group library, optionally a collection, and a target `.bib` file. The file stays linked and mirrors Zotero: the server syncs it every 5 minutes, and the badge next to the file syncs it right away. The badge turns red when a sync failed or is paused; its tooltip says why. Its sources stand in the same list with a small Z, and their fields are changed in Zotero unless the file syncs both ways. All Zotero actions of the file (sync, replace with Zotero, sync settings, unlink) are in its file menu under **Zotero** and behind the Zotero button in its toolbar.
- **Sync settings**: **Sync settings…** in that menu turns the automatic sync off or on and sets the direction. *Zotero to this file* (default) never overwrites edits made here: they pause the sync until you choose **Replace with Zotero**. *Both ways* writes edits made here back to Zotero (changed fields and new entries; an entry removed here only leaves a linked collection, deleting items is done in Zotero). It needs a key with write access. An edit Zotero has no field for, an entry changed on both sides or a file that does not parse stops the sync with a message instead of losing either side. Only the member who linked a file can change its sync settings.
- **Add single entries**: the search in **Sources** and in **Insert citation** also looks through your Zotero libraries. An entry that is already in the project is cited directly, any other is copied into an unlinked `.bib` of the project. In global `.bib` modules, use the **+** with the red Z in the toolbar. The `.bib` joins the document's `#bibliography(...)` list if needed.
- **Shared projects**: every member connects their own key. A linked file always syncs with the key of the member who linked it, whoever starts the sync, so every editor can sync it; with *Both ways*, every editor's edits reach that member's Zotero library.
- Changes from Zotero go straight into the project files, so the Zotero actions are not available while you work on a proposal.

## Presenting

The play button at the preview starts the presentation: one page at a time, in full screen. Move the mouse to the bottom edge for the bar, or press **?** for all keys.

- **Presenter view** (S) needs a second screen or a projector. This window shows the current and the next slide, your notes, the time of day and a timer; a second window shows the audience only the slide. In Chromium-based browsers the window can go to the other screen by itself after you allow it once. Otherwise drag it there and click the button at its top, or press F. Allow pop-ups for your server if the browser blocks the window.
- **All slides** (O or G) is an overview to jump to a slide.
- **Laser pointer** (L) and **pen** (P): hold L, or press on the slide, to point only that long. U undoes a stroke, E clears the slide. Drawings belong to their slide, stay until you close or reload the tab and never go into the document.
- **Black screen** (B) or white (W): the same key or the next slide ends it.
- **Phone as remote**: scan the code on your phone and sign in with the same account. The phone shows your notes, the next slide and the timer, with large buttons to go on and back. The link itself gives access to nothing: only the account that presents can see and control the presentation, and only while it can read the document. If you end the presentation and start it again in the same tab, even after a reload, the phone goes on by itself. It also tells you when your computer stops responding.

When the document changes during the talk, the page stays. In the presenter view, Esc ends the talk only when pressed twice. Start again within a minute and slide and timer go on where they stopped.

### Speaker notes

Notes of [Touying](https://typst.app/universe/package/touying) (`#speaker-note[...]`), [Polylux](https://typst.app/universe/package/polylux) and other packages that write notes for pdfpc appear by themselves. Without a package, write this anywhere on the slide:

```typst
#metadata[Greet everyone, then ask the first question.] <note>
```

It is not printed. With these packages, the animation steps of a slide count as one slide.

## Export

- A single document as `.typ`, PDF, SVG or PNG. PDF standard, PNG resolution and selected pages are remembered per document and format, for everyone who opens it. An export by an owner or editor saves them; a reviewer's choice counts only for that export.
- A single document as Word (`.docx`) or LaTeX (`.tex`, or a ZIP with its pictures and `references.bib`), to continue the work in another program. The layout is approximate: fonts, colors and page layout are not carried over. Headings, lists, tables, notes, equations, citations and references stay editable, with the numbers from the PDF.
  - Drawings made with packages such as cetz become pictures. If something could not be exported, a message says what is missing or different in the file. The export also compares its text with the document and tells you when words are missing.
  - Numbers that Word or LaTeX cannot count themselves, for example "Step 1" or a list that counts down, are plain text. A note inside a note follows the text of the outer note. Page numbers in the text and your own citation style (`.csl`, LaTeX only) are not carried over.
  - Compile LaTeX with XeLaTeX or LuaLaTeX, and with Biber when the ZIP contains a `references.bib`. In Word, right-click the table of contents and choose **Update Field** to get its page numbers.
- A whole project as ZIP. With Git turned on, the ZIP contains the project's `.git` (history, remote and branch, never the token), and so does the backup under Settings → Backup and storage.

### Check before submitting

**Export → Check before submitting** (also in the **File** menu and in quick search) lists what is still wrong with the open document and the files it includes. Click a row to go to the place. A click elsewhere or Escape closes the list. On a computer it stays open beside the text once you picked a row, so you can fix one after the other, and the arrow at the top checks again. Once nothing is open any more, it says **Nothing left to do**. Opened again without a change in between, it shows the last result for up to five minutes. The check changes nothing and runs only when you ask for it, so reviewers can use it too.

- **Must fix:** errors, references and citations that lead nowhere, missing files, `#todo` notes (also the yellow marks of the LaTeX import), placeholder text such as "Text here …" or `#lorem`, and headings without text.
- **Worth a look:** fonts the server does not have, pictures with less than 150 dpi at their printed size, the reason why a PDF/A export is not possible, other warnings of Typst, `TODO` or `FIXME` in the text or in comments, open comments and open proposals. Of the sources in your list of references: retracted papers, missing details (for example the publisher of a book or the access date of a web page), a year that differs from Crossref, a DOI that belongs to another work, and one work listed under two keys.
- **For your information:** sources in your `.bib` files that are never cited, figures without a caption when others have one, labelled figures and tables the text never refers to, and preprints that have been published since.

Some rows have a button that solves them: it replaces a font by the closest one available, or fills in missing details of a source. **×** leaves a row out of the list for everybody who opens the document, and **Show ignored** at the bottom brings it back. Errors, broken references, missing files, comments and proposals cannot be ignored. Reviewers can run the check but not ignore or fix rows.

To compare your sources, the server sends their DOIs, and nothing else, to Crossref. Sources without a DOI are only checked for missing details, in `.bib` files.

Pictures and PDF/A can only be checked once the document has no errors. Vector pictures (SVG, PDF) are always sharp and not listed. While a proposal is open, the check is not available, because it looks at the accepted text.

## Account settings

**Settings > Editor > Color theme** changes the colors of the source text and its background: VS Code, GitHub, One, Catppuccin or Solarized, each in a light and a dark version that follows the theme under **Appearance**. **Default** takes the colors of the palette. The choice is remembered in this browser.

Under **Settings > Appearance > Language**, choose Deutsch, English, Español, Français, Italiano, Nederlands or Polski. The editor starts in your browser language if supported, otherwise in English. Changes take effect immediately and are remembered in this browser. The spell-check language is a separate account setting that uses your browser's dictionaries. For grammar and commas, install the browser extension [LanguageTool](https://languagetool.org/). It works in the editor; by default it sends the text to the servers of LanguageTool. With the spell check set to **Off** the extension stays off too.

In the settings you can change your password (if you forgot it, your administrator can send you a link to choose a new one), upload an avatar, manage API keys for agents (see [Agents and MCP](agents-and-mcp.md)) and adjust editor preferences such as the spell-check language. A new password signs out your other devices. If you have API keys, the editor asks whether to revoke them too.

### Two-factor sign-in

With two-factor sign-in, your password alone is not enough to sign in: the editor also asks for a 6-digit code from an authenticator app on your phone. Any app for time-based codes (TOTP) works.

1. Open **Settings > Account**, choose **Turn on** next to **Two-factor sign-in** and confirm your password.
2. Scan the QR code with the app, or type in the key, and enter the code the app shows. Only then is it on. Your other devices are signed out.
3. Copy or download the ten backup codes and keep them somewhere other than your phone. They are shown only once.

Every code works once. If you just used one, wait for the next. Without your phone, enter a backup code instead. After ten wrong app codes the account accepts only backup codes for up to an hour. Under **Manage** you can create new backup codes, which replace the old ones, or turn two-factor sign-in off. Both ask for your password and a code.

If you lose the phone and the backup codes, ask your administrator to turn it off for you. A new password does not turn it off. API keys and agents keep working without a code. If you sign in through a provider (single sign-on), the provider is responsible for the second step.

### Passkeys

With a passkey you sign in with the fingerprint, face or PIN of your device, or with a security key, instead of typing a password. Choose **Sign in with a passkey** on the sign-in page; you do not enter a name either. Because the device checks that it is you, no code of two-factor sign-in is asked for.

To add one, open **Settings > Account**, choose **Add** next to **Passkeys** (**Manage > Add passkey** for another one), give it a name and confirm your password, and your code if two-factor sign-in is on. Add one for every device that does not share passkeys through a password manager. The list under **Manage** shows when each was added and last used. Rename or remove them there.

- **Your password keeps working.** Removing a passkey asks for the password (and code) and never locks you out.
- **Lost a device?** Remove its passkey here and end its session under **Settings > Devices**. If you cannot confirm the removal, your administrator can remove all your passkeys.
- Changing your password in the settings does not remove passkeys, and neither does turning on two-factor sign-in. Remove any you do not recognize. A new password through a link from your administrator removes all of them.
- Passkeys need HTTPS and a domain name, or `localhost`. Otherwise the sign-in page does not offer them and the settings say why.
- A passkey belongs to the address it was made at. If your server moves to another domain or port, sign in with your password, remove the old passkeys and add new ones. The list marks those of another address.

Accounts without a password, which sign in through a provider, have no passkeys here.

Administrators see your name, storage, number of projects and when you were last active, but not the titles or contents of your projects.

## Limits

Your administrator sets per-user quotas for documents and storage, see [Configuration](../self-hosting/configuration.md). Independent of those, a document text can be up to 1 MB, a `.bib` file up to 2 MB and any other single file up to 10 MB. Project ZIPs can be up to 100 MB, both compressed and uncompressed. The individual file limits still apply inside the archive.
