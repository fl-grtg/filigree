// "Check before submitting": what is still wrong in the document, as one list to work through.
// The server compiles once (backend/services/submit_check.py) and sends the texts it read; the rest is read from them here.
const CHECK_LEVELS = [['must', 'check.must'], ['look', 'check.look'], ['info', 'check.info']]
const CHECK_SHOWN = 6 // rows of one kind before "Show more"
const CHECK_TODO = /\b(?:TODO|FIXME)\b/g
const CHECK_FILLER = /\b(?:(?:Text (?:here|hier)|Texte ici|Texto aqu[ií]|Testo qui|Tekst (?:hier|tutaj)) ?(?:…|\.\.\.)|Lorem ipsum\b)/gi
const CHECK_READS = /^(?:image|read|csv|json|yaml|toml|xml|cbor|bibliography|plugin)$/

function checkOffset(text, line, col) { // of a compiler position: lines from 1, columns count characters
  let from = 0
  for (let i = 1; i < line; i++) { const nl = text.indexOf('\n', from); if (nl < 0) break; from = nl + 1 }
  const nl = text.indexOf('\n', from), end = nl < 0 ? text.length : nl
  return Math.min(end, from + [...text.slice(from, end)].slice(0, col).join('').length)
}
const checkLineOf = (text, pos) => text.slice(0, pos).split('\n').length
const checkWords = s => { s = s.replace(/\s+/g, ' ').trim(); return s.length > 90 ? s.slice(0, 89) + '…' : s }

const CHECK_BIB = /^(?:std\.)?bibliography(?:\.with)?$/
function checkNodes(file) { // what one Typst file calls, quotes and leaves empty
  const { text } = file, tree = typstParser.parse(text), word = n => text.slice(n.from, n.to)
  const out = { tree, calls: [], strings: [], names: new Set(), empty: [], dynamic: false, full: false }
  const renamed = /=\s*(?:std\.)?bibliography\s*(?:[\n;]|$)/.test(text) // #let refs = bibliography
  tree.iterate({ enter({ node: n }) {
    if (n.name === 'Heading' && /^=+\s*$/.test(word(n))) out.empty.push({ from: n.from, to: n.to })
    if (n.name === 'Str') out.strings.push({ from: n.from, to: n.to, value: word(n).slice(1, -1) })
    if (n.name === 'Named') out.names.add(word(n.firstChild).replace(/^"|"$/g, ''))
    if (n.name === 'ModuleInclude' && !n.getChild('Str')) out.dynamic = true
    if (/^(?:FuncCall|SetRule)$/.test(n.name) && (renamed || CHECK_BIB.test(word(n.name === 'SetRule' ? n.getChild('Ident') || n.getChild('FieldAccess') || n : n.firstChild)))) {
      const full = n.getChild('Args')?.getChildren('Named').find(x => word(x.firstChild) === 'full')
      if (full && word(full.lastChild) !== 'false') out.full = true
    }
    if (n.name !== 'FuncCall') return
    const name = word(n.firstChild), args = n.lastChild
    if (name === 'label') out.dynamic = true
    let nested = false, defined = false
    for (let p = n.parent; p; p = p.parent) {
      if (p.name === 'Closure') defined = true
      if (p.name === 'FuncCall' && /figure|grid|subpar/.test(word(p.firstChild))) nested = true
    }
    let next = n.nextSibling
    while (next?.name === 'Space') next = next.nextSibling
    out.calls.push({ name, from: n.from, to: n.to, nested, defined, spread: !!args.getChild('Spread'),
      named: args.getChildren('Named').map(x => word(x.firstChild)), label: next?.name === 'Label' ? word(next).slice(1, -1) : '' })
  } })
  return out
}
function checkPaths(file, nodes) { // project paths the file reads, each at its string
  const { tree } = nodes, out = []
  for (const s of nodes.strings) {
    let p = tree.resolveInner(s.from, 1).parent
    const list = p?.name === 'Array'
    if (list) p = p.parent
    const call = p?.name === 'Args' ? file.text.slice(p.parent.firstChild.from, p.parent.firstChild.to) : ''
    if (!s.value || s.value.startsWith('@') || (list && call !== 'bibliography')) continue
    if (CHECK_READS.test(call) || p?.name === 'ModuleImport' || p?.name === 'ModuleInclude') out.push({ file, from: s.from, to: s.to, path: bibRef(s.value, file.folder) })
  }
  return out
}
function checkLeftovers(file, nodes, templates) { // notes to oneself and text nobody has written yet
  const { text } = file, { tree } = nodes, out = [], lines = new Set()
  const add = (level, kind, from, to) => {
    const line = text.lastIndexOf('\n', from - 1)
    if (lines.has(line)) return
    lines.add(line)
    out.push({ level, kind, name: checkWords(text.slice(from, to).replace(/^[\w.-]*todo\s*\[(.*\S.*)\]$/is, '$1')), hit: { file, from, to } })
  }
  const inside = (pos, names) => { for (let n = tree.resolveInner(pos, 1); n; n = n.parent) if (names.test(n.name)) return true; return false }
  const lineEnd = from => { const nl = text.indexOf('\n', from); return nl < 0 ? text.length : nl }
  for (const c of nodes.calls) {
    if (c.defined) continue
    if (/^(?:[\w-]+\.)?(?:inline-)?todo$/i.test(c.name)) add('must', 'note', c.from, c.to)
    if (c.name === 'lorem') add('must', 'filler', c.from, c.to)
  }
  for (const m of text.matchAll(CHECK_FILLER)) if (!inside(m.index, /^(?:Raw|LineComment|BlockComment)$/)) add('must', 'filler', m.index, m.index + m[0].length)
  for (const sentence of templates) {
    const at = ('\n' + text + '\n').indexOf('\n' + sentence + '\n')
    if (at >= 0) add('must', 'filler', at, at + sentence.length)
  }
  // In a comment nobody else sees it, and a text may be about TODO lists: worth a look, no more.
  for (const m of text.matchAll(CHECK_TODO)) if (!inside(m.index, /^Raw$/)) add('look', 'note', m.index, lineEnd(m.index))
  return out
}
function checkCompiler(result, byPath) { // errors, fonts and other warnings, PDF/A, resolution
  const out = [], seen = new Set()
  const add = (level, kind, name, hit, more) => {
    const key = [kind, name, kind === 'font' ? '' : hit?.file.path + ':' + hit?.from].join('|')
    if (!seen.has(key)) { seen.add(key); out.push({ level, kind, name, hit, ...more }) }
  }
  const place = d => {
    const file = d.line && byPath.get(d.file)
    if (!file) return null
    const from = checkOffset(file.text, d.line, d.col), quoted = /^"[^"\n]*"/.exec(file.text.slice(from))
    return { file, from, to: from + (quoted ? quoted[0].length : 1), quoted: quoted ? quoted[0].slice(1, -1) : '' }
  }
  for (const d of result.errors) {
    const hit = place(d), label = /^label `<(.+)>` does not exist/.exec(d.message)
    if (label) add('must', 'reference', label[1], hit && { ...hit, to: hit.from + label[1].length + 1 })
    else if (hit?.quoted && /file not found|failed to load file|access denied/i.test(d.message)) add('must', 'file', hit.quoted, hit)
    else add('must', 'error', d.message, hit, { where: d.file })
  }
  for (const d of result.warnings) {
    if (d.file && !byPath.has(d.file)) continue // inside a package: nothing the author can change
    const hit = place(d), font = /^unknown font family: (.+)$/.exec(d.message)
    if (font) {
      const at = hit ? hit.file.text.toLowerCase().indexOf(font[1], hit.from) : -1 // Typst names it in small letters
      add('look', 'font', at < 0 ? font[1] : hit.file.text.slice(at, at + font[1].length), hit)
    } else add('look', 'error', d.message, hit)
  }
  for (const d of result.pdfa || []) add('look', 'pdfa', d.message, place(d))
  return out
}

// What a list of references needs. Only what is a gap for certain: a book needs no pages, a web page often has no author.
const CHECK_NEEDS = {
  article: ['author', 'title', 'year', 'journaltitle'], book: ['author|editor', 'title', 'year', 'publisher'],
  inproceedings: ['author', 'title', 'year', 'booktitle'], incollection: ['author', 'title', 'year', 'booktitle'], inbook: ['author', 'title', 'year', 'booktitle'],
  online: ['title', 'url', 'urldate'], thesis: ['author', 'title', 'year', 'institution'], phdthesis: ['author', 'title', 'year', 'institution'], mastersthesis: ['author', 'title', 'year', 'institution'],
  report: ['title', 'year', 'institution'], techreport: ['title', 'year', 'institution'],
}
const checkDoi = e => zoteroNormDoi((bibField(e, 'doi')?.value || '').replace(/[\\{}]/g, ''))
const checkValue = (e, names) => names.split('|').flatMap(n => BIB_FIELD_ALIASES[n] || [n]).map(n => bibField(e, n)).find(f => f?.value.replace(/[{}\s]/g, ''))
function checkOtherTitle(ours, theirs) { // the DOI of another work, not another spelling of this title
  const words = s => new Set(srcPlain(s).toLowerCase().match(/[\p{L}\p{N}]{3,}/gu) || [])
  const a = words(ours), b = words(theirs)
  return Math.min(a.size, b.size) > 1 && [...a].filter(w => b.has(w)).length < 0.3 * Math.min(a.size, b.size)
}
function checkSources(printed, facts) { // printed: [{ file, e }] of the entries in the list of references. facts: { DOI: what Crossref says }
  const out = [], works = []
  for (const { file, e } of printed) {
    if (e.invalid) continue
    const found = facts[checkDoi(e)], theirs = found && parseBib(found.biblatex)[0], title = bibField(e, 'title')?.value || ''
    const add = (level, kind, more) => out.push({ level, kind, name: srcPlain(title) || '@' + e.key, hit: { file, from: e.keyFrom, to: e.keyTo, name: e.key }, ...more })
    const other = !!found && checkOtherTitle(title, found.title), type = bibCanonicalType(e.type), web = type === 'misc' && checkValue(e, 'url') && !checkDoi(e) && !checkValue(e, 'eprint')
    if (found?.retracted && !other) add('look', 'retracted')
    if (other) add('look', 'otherdoi', { title: found.title })
    if (!checkValue(e, 'crossref') && !checkValue(e, 'xdata')) {
      const missing = (web ? CHECK_NEEDS.online : CHECK_NEEDS[type] || ['title']).filter(names => !checkValue(e, names) && !(names === 'journaltitle' && checkValue(e, 'eprint')))
      const fields = other || !theirs ? [] : missing.flatMap(names => { const f = checkValue(theirs, names); return f ? [{ names: BIB_FIELD_ALIASES[f.name] || [f.name === 'date' ? 'date' : f.name], value: f.value }] : [] })
      if (missing.length) add('look', 'incomplete', { missing: missing.map(names => names.split('|')[0]), ...fields.length && { fix: { path: file.path, key: e.key, fields } } })
    }
    const own = checkValue(e, 'date') || checkValue(e, 'year'), year = own && /\d{4}/.exec(own.value)?.[0]
    if (year && found?.years.length && !other && /^(article|inproceedings)$/.test(type) && !found.years.includes(year)) {
      const date = theirs && checkValue(theirs, 'year')?.value || found.years[0]
      add('look', 'year', { is: year, year: date.slice(0, 4), fix: { path: file.path, key: e.key, was: own.value, name: date.slice(0, 4), fields: [{ names: [own.name], value: own.name.toLowerCase() === 'year' ? date.slice(0, 4) : date }] } })
    }
    if (found?.published_doi && !other) add('info', 'published', { doi: found.published_doi })
    const work = citeEntriesOf(file.text.slice(e.from, e.to), file.path)[0], twin = work && works.find(w => citeSameEntry(w, work))
    if (twin) add('look', 'twin', { a: twin.key, b: e.key })
    else if (work) works.push(work)
  }
  return out
}
function checkFontPlaces(text, font) { // the strings that name this font, not the same words in a sentence
  const out = []
  typstParser.parse(text).iterate({ enter({ node }) {
    if (node.name !== 'Str' || text.slice(node.from, node.to) !== `"${font}"`) return
    for (let p = node.parent; p; p = p.parent) if (p.name === 'Named' && text.slice(p.firstChild.from, p.firstChild.to) === 'font') { out.push({ from: node.from, to: node.to }); break }
  } })
  return out
}
const CHECK_FIXED = /^(?:error|reference|file|comment|proposal)$/ // these end by being solved, nobody can wish them away
function checkKey(row) { // the same row after edits elsewhere: no line numbers, but the words it is about
  if (CHECK_FIXED.test(row.kind) && !(row.kind === 'error' && row.level !== 'must')) return '' // a warning may come from a package
  const { hit } = row, words = !hit || hit.name || row.name ? hit?.name || row.name : hit.file.text.slice(hit.from, hit.to)
  return [row.kind, row.kind === 'font' || row.kind === 'pdfa' ? '' : hit?.file.path || row.path || '', words].join('|').slice(0, 600)
}

function checkFindings(result, templates = [], facts = {}) { // everything in the texts and from the compiler: [{level, kind, name, hit: {file, from, to}, ...}]
  const main = { doc_id: '1', path: '', text: result.text, folder: result.entry.split('/').slice(0, -1).join('/') }
  const sources = [main, ...result.texts.map(f => ({ ...f, folder: f.path.split('/').slice(0, -1).join('/') }))]
  for (const file of sources) file.text = file.text.replace(/\r\n?/g, '\n')
  const byPath = new Map(sources.map(f => [f.path || result.entry, f]))
  const index = typstIndex(sources), pages = index.reachableFor(main).files, read = index.bibliographySources(pages) // read: also what is only imported
  const files = sources.filter(f => read.has(f)), nodes = new Map(files.map(f => [f, checkNodes(f)]))
  const paths = files.flatMap(f => checkPaths(f, nodes.get(f)))
  const out = checkCompiler(result, byPath)

  // Names that some code may turn into a reference: a glossary package, label("...").
  const strings = new Set(), dynamic = [...nodes.values()].some(n => n.dynamic)
  for (const n of nodes.values()) { for (const s of n.strings) strings.add(s.value); for (const name of n.names) strings.add(name) }
  const uses = [...index.citations, ...index.labelUses].filter(u => read.has(u.file)), used = new Set(uses.map(u => u.name))
  const bibs = new Map(result.texts.filter(f => /\.bib$/i.test(f.path)).map(f => [f.path, byPath.get(f.path)]))
  const entries = new Map([...bibs].map(([path, file]) => [path, parseBib(file.text).filter(e => e.key)]))

  if (result.errors.length && !dynamic) { // Typst stops at the first error it cannot work around, so look for the others here
    const known = new Set(index.labels.filter(l => read.has(l.file)).map(l => l.name).concat(...[...entries.values()].map(list => list.map(e => e.key))))
    if (!paths.some(p => /\.ya?ml$/i.test(p.path)) && !out.some(x => x.kind === 'reference')) {
      const at = new Set()
      for (const u of uses) if (!known.has(u.name) && !strings.has(u.name) && !at.has(u.file.path + u.from)) {
        at.add(u.file.path + u.from)
        out.push({ level: 'must', kind: 'reference', name: u.name, hit: { file: u.file, from: u.from, to: u.to } })
      }
    }
    const there = new Set(result.files)
    for (const p of paths) if (!there.has(p.path) && !out.some(x => x.hit?.file === p.file && x.hit.from === p.from)) {
      out.push({ level: 'must', kind: 'file', name: p.file.text.slice(p.from + 1, p.to - 1), hit: p })
    }
  }
  for (const f of files) out.push(...checkLeftovers(f, nodes.get(f), templates))
  for (const f of files) for (const h of nodes.get(f).empty) out.push({ level: 'must', kind: 'heading', name: '', hit: { file: f, ...h } })
  for (const p of result.pictures || []) {
    const hit = paths.find(x => x.path === p.path) || null
    out.push({ level: 'look', kind: 'picture', name: p.path.split('/').pop(), path: p.path, dpi: p.dpi, page: p.page, hit })
  }

  const figures = files.filter(f => pages.has(f)).flatMap(f => nodes.get(f).calls.filter(c => c.name === 'figure' && !c.nested && !c.defined && !c.spread).map(c => ({ ...c, hit: { file: f, from: c.from, to: c.to } })))
  if (figures.some(c => c.named.includes('caption'))) { // slides and letters do without captions altogether
    for (const c of figures) if (!c.named.includes('caption')) out.push({ level: 'info', kind: 'caption', name: '', hit: c.hit })
  }
  for (const c of figures) if (c.label && !used.has(c.label) && !strings.has(c.label)) out.push({ level: 'info', kind: 'unmentioned', name: c.label, hit: c.hit })

  // Every .bib file that the document names, also when a template or a variable hands it on to bibliography().
  const cited = new Set(files.flatMap(f => nodes.get(f).strings.map(s => bibRef(s.value, f.folder))).filter(path => entries.has(path)))
  const whole = files.some(f => nodes.get(f).full)
  const named = [...strings].some(s => /\.(?:bib|ya?ml)$/i.test(s)) // a template may offer a list of references that nobody asked for
  out.unread = !cited.size && files.some(f => nodes.get(f).calls.some(c => CHECK_BIB.test(c.name) && (named || !c.defined))) // a list of references from somewhere else: say so instead of an all-clear
  const printed = [...cited].flatMap(path => (entries.get(path) || []).filter(e => whole || used.has(e.key) || strings.has(e.key)).map(e => ({ file: bibs.get(path), e })))
  out.push(...checkSources(printed, facts))
  if (!whole) for (const path of cited) {
    const list = entries.get(path) || [], parents = new Set(list.flatMap(e => ['crossref', 'xdata'].flatMap(k => (bibField(e, k)?.value || '').split(/\s*,\s*/))))
    for (const e of list) if (!used.has(e.key) && !strings.has(e.key) && !parents.has(e.key)) {
      out.push({ level: 'info', kind: 'uncited', name: srcPlain(bibField(e, 'title')?.value || '') || e.key, hit: { file: bibs.get(path), from: e.keyFrom, to: e.keyTo, name: e.key } })
    }
  }
  return out
}
function checkFind(hit, now) { // where the place is by now, -1 when it is gone: people fix one row after the other
  const old = hit.file.text
  if (old === now) return hit.from
  const start = old.lastIndexOf('\n', hit.from - 1) + 1, nl = old.indexOf('\n', start), line = old.slice(start, nl < 0 ? old.length : nl)
  const nearest = (needle, whole) => {
    let best = -1
    for (let i = now.indexOf(needle); i >= 0 && needle; i = now.indexOf(needle, i + 1)) {
      if (whole && ((i && now[i - 1] !== '\n') || (now[i + needle.length] ?? '\n') !== '\n')) continue
      if (best < 0 || Math.abs(i - hit.from) < Math.abs(best - hit.from)) best = i
    }
    return best
  }
  const at = nearest(line, true)
  if (at >= 0) return at + hit.from - start
  const words = old.slice(hit.from, hit.to).split('\n')[0]
  return words.length > 2 ? nearest(words) : -1
}

// --- The list. A click elsewhere closes it like any menu. Once a row was picked it stays while the user works in the text. ---
let checkState = null // { doc, rows, notes, ignored, failed, complete } of the last check
let checkBusy = 0, checkSeq = 0, checkAt = '' // checkAt: the row opened last
let checkDoc = '', checkPost = null // the document being checked, and the request: the server does one at a time
const checkMore = new Set() // kinds shown in full
const checkPicks = new Map() // rows ignored or brought back while a check runs: its answer may be older
window.checkAvailable = () => !!docId && !tplName && !openedTrashed && !window.changeSession && !window.suggestionDraft
window.openSubmitCheck = () => {
  if (!window.checkAvailable()) return
  const p = $('checkPop')
  if (p.style.display === 'none') showPop('checkPop')
  if (checkBusy && checkDoc === docId || checkState?.seen && checkState.seen === checkSeen() && Date.now() - checkState.at < CHECK_FRESH) renderSubmitCheck()
  else runSubmitCheck()
}
const CHECK_FRESH = 300000 // ms. Opened again without a change in between, the list is still true; comments of others may be newer, so not for ever
const checkSeen = () => filesDirty ? '' : [docId, talkChanges, mainText(), ...lastFiles.map(f => f.path + '@' + (f.path === activeFile && TEXT_EXT.test(f.path) ? getT() : cachedText(f.path) || f.version))].join('\n') // '' = a file has changed
function checkTemplates() { // sentences of our own templates that are still there word for word
  return [...new Set(GALLERY.flatMap(g => String(g.src || '').split('\n')).map(s => s.trim()).filter(s => /^\p{Lu}.*\S \S.*[.…]$/u.test(s)))]
}
const checkFieldName = name => ({ author: t('editor.field_author'), title: t('editor.field_title'), year: t('editor.field_year'), journaltitle: t('editor.field_journal'), publisher: t('editor.field_publisher'),
  booktitle: t('editor.field_booktitle'), url: t('editor.field_url'), urldate: t('editor.field_urldate'), institution: t('editor.field_institution') })[name] || name
function checkText(row) {
  const v = { name: row.name, dpi: row.dpi }
  return row.kind === 'reference' ? t('check.reference', v)
    : row.kind === 'file' ? t('preview.fileMissing', { path: row.name })
    : row.kind === 'note' ? t('check.note', v)
    : row.kind === 'filler' ? t('check.filler', v)
    : row.kind === 'heading' ? t('check.heading')
    : row.kind === 'font' ? t('check.font', v)
    : row.kind === 'picture' ? t(row.name ? 'check.picture' : 'check.pictureAny', v)
    : row.kind === 'pdfa' ? t('check.pdfa', v)
    : row.kind === 'caption' ? t('check.caption')
    : row.kind === 'unmentioned' ? t('check.unmentioned', v)
    : row.kind === 'uncited' ? t('check.uncited', v)
    : row.kind === 'retracted' ? t('check.retracted', v)
    : row.kind === 'incomplete' ? t('check.incomplete', { ...v, fields: row.missing.map(checkFieldName).join(', ') })
    : row.kind === 'year' ? t('check.year', { ...v, is: row.is, year: row.year })
    : row.kind === 'otherdoi' ? t('check.otherDoi', { ...v, title: checkWords(row.title) })
    : row.kind === 'published' ? t('check.published', { ...v, doi: row.doi })
    : row.kind === 'twin' ? t('check.twin', { ...v, a: row.a, b: row.b })
    : row.kind === 'comment' ? t('check.comment', v)
    : row.kind === 'proposal' ? t('check.proposal', v) : row.name
}
function checkWhere(row) { // file and line, as in the search over the project
  if (row.hit?.name) return row.hit.file.path + ' · ' + row.hit.name
  if (row.hit) return (row.hit.file.path || docTitle) + ':' + checkLineOf(row.hit.file.text, row.hit.from)
  return row.where || (row.page ? t('check.page', { n: row.page }) : '')
}
function checkIcon(row) {
  const of = id => $(id)?.querySelector('svg')?.outerHTML || ICO_WARN
  return ({ reference: navIcons.definition, unmentioned: navIcons.definition, file: navIcons.document, uncited: navIcons.citations, retracted: navIcons.citations, incomplete: navIcons.citations, year: navIcons.citations, otherdoi: navIcons.citations, published: navIcons.citations, twin: navIcons.citations, note: ICO_EDIT, filler: ICO_EDIT, heading: ICO_EDIT, proposal: ICO_EDIT,
    comment: ICO_COMMENT, font: of('fontBtn'), picture: of('imgBtn'), caption: of('imgBtn'), pdfa: of('exportBtn') })[row.kind] || ICO_WARN
}
async function checkOpenTalk(paths) { // open comments on this document and its files, and proposals
  const project = docProject, member = projects.some(p => p.id === project && p.role !== 'guest')
  const [{ comments }, packages] = await Promise.all([
    member ? api('GET', `/api/projects/${project}/comments`) : api('GET', `/api/docs/${docId}/comments`),
    member ? api('GET', `/api/projects/${project}/proposals`).then(d => d.packages) : [],
  ])
  const doc = docId, rows = []
  for (const c of comments) {
    if (c.resolved || (c.path ? !paths.has(c.path) : c.doc_id && c.doc_id !== doc)) continue
    const name = checkWords(plainMentionText(c.text) || [c.suggestion_old, c.replacement].filter(Boolean).join(' → '))
    rows.push({ level: 'look', kind: 'comment', name, where: [c.path || docTitle, c.author || c.username].join(' · '), key: c.id,
      open: () => goInbox({ type: 'comment', is_read: true, ref: c.id, doc_id: doc, path: c.path || '' }) })
  }
  for (const p of packages) rows.push({ level: 'look', kind: 'proposal', name: p.title, where: p.author_name || p.author, key: p.id,
    open: () => goInbox({ type: 'proposal', is_read: true, ref: p.id, project_id: project }) })
  return rows
}
function checkOwnErrors() { // a server without a compiler: the errors of the preview
  return cmpDiags.filter(d => d.severity === 'error').map(d => {
    const m = /(\d+)\s*:\s*(\d+)/.exec(typeof d.range === 'string' ? d.range : ''), key = d.package ? null : keyForPath(d.path)
    return { file: key ?? '', line: m && key != null ? +m[1] + 1 : 0, col: m ? +m[2] : 0, message: d.message || '' }
  })
}
function checkDois(main, files) { // of the sources that the texts mention
  const typ = [main, ...files.filter(f => /\.typ$/i.test(f.path)).map(f => f.text)].join('\n'), whole = /\bfull\s*:\s*true/.test(typ)
  const entries = files.filter(f => /\.bib$/i.test(f.path)).flatMap(f => parseBib(f.text))
  return [...new Set(entries.filter(e => e.key && (whole || typ.includes(e.key))).map(checkDoi).filter(Boolean))].slice(0, 300)
}
async function runSubmitCheck() {
  if (!window.checkAvailable()) return hidePops() // a proposal was opened meanwhile: the check knows the accepted text only
  const doc = docId, seq = ++checkSeq, current = () => seq === checkSeq && doc === docId
  if (checkState?.doc !== doc) { checkState = null; checkAt = ''; checkMore.clear() }
  checkBusy = seq; checkDoc = doc; checkPicks.clear(); renderSubmitCheck()
  const compare = dois => api('POST', '/api/cite/check', { dois }).catch(() => null)
  const post = async () => {
    await checkPost?.catch(() => {})
    return current() ? checkPost = api('POST', `/api/docs/${doc}/submit-check`) : null
  }
  let state
  try {
    if (!await flushTab()) throw new Error(t('downloads.saveBeforeExport'))
    const synced = await waitForDocumentText()
    if (!current()) return
    if (!synced) throw new Error(t('check.unsynced'))
    const early = checkDois(mainText(), lastFiles.map(f => ({ path: f.path, text: cachedText(f.path) || '' }))), compared = early.length ? compare(early) : null // while the server compiles
    const seen = checkSeen()
    let result = await post()
    if (current() && result.text.replace(/\r\n?/g, '\n') !== mainText().replace(/\r\n?/g, '\n')) result = await post() // typed a moment ago: the server has it by now
    if (!current()) return
    if (result.failed) result.errors = checkOwnErrors().map(d => ({ ...d, file: d.file || (d.line ? result.entry : '') }))
    const talk = await checkOpenTalk(new Set(result.files))
    if (!current()) return
    const dois = checkDois(result.text, result.texts), known = !dois.length ? null
      : await (dois.every(d => early.includes(d)) ? compared : compare(dois))
    if (!current()) return
    const found = checkFindings(result, checkTemplates(), known?.works), rows = [...found, ...talk], notes = []
    if (found.unread) notes.push(t('check.unreadSources'))
    if (dois.length && !known?.complete) notes.push(t('check.uncompared'))
    if (result.failed) notes.push(t('check.unchecked'))
    else if (result.errors.length) notes.push(t('check.afterErrors'))
    else if (!result.pictures) notes.push(t('check.uncheckedPictures'))
    if (result.pdfa && !result.pdfa.length) notes.push(t('check.pdfaWorks'))
    state = { doc, rows, notes, unread: found.unread, at: Date.now(), seen: !result.failed && (!dois.length || known?.complete) ? seen : '', ignored: new Set(result.ignored), complete: !result.failed && !!result.pictures }
  } catch (e) { state = { doc, rows: [], notes: [], failed: e.message } }
  finally { if (checkBusy === seq) checkBusy = 0 }
  if (!current()) return
  for (const [key, on] of checkPicks) if (on) state.ignored?.add(key); else state.ignored?.delete(key)
  checkState = state
  renderSubmitCheck()
}
async function openCheckRow(row) {
  if (row.open) return row.open()
  if (!row.hit) return row.path && switchTab(row.path)
  const { file, from, name } = row.hit
  if (/\.bib$/i.test(file.path) && bibAlone()) return name ? sourceJump(docProject, { file: { path: file.path }, name }) : openSourceIn(file.path, from)
  if (!await switchTab(file.path)) return
  if (!file.path && !await waitForDocumentText()) return
  const at = checkFind(row.hit, getT())
  revealDrawerFile()
  if (document.body.classList.contains('read')) setView('split')
  if (at < 0) return toast(t('check.gone'))
  cmJump(at, false, true)
}
const checkMayEdit = () => docRole !== 'reviewer' && !docResReadonly
function checkFix(row) { // { label, run } when one click solves it
  if (!checkMayEdit()) return null
  const { fix, hit } = row
  if (fix) return srcLocked(fix) ? null : { label: fix.name ? t('editor.fixReplace', { name: fix.name }) : t('check.fill'), run: async () => {
    if (!await flushTab()) throw new Error(t('nav.stale'))
    try { for (const f of fix.fields) await api('PUT', srcUrl('fields'), { path: fix.path, key: fix.key, was: fix.was || '', ...f }) }
    catch (e) { if (e.detail?.code !== 'field_changed') throw e; toast(t('check.kept')) } // written by hand meanwhile: that stays, and the list is checked again
    filesDirty = true; queueRender(); queueSources(0)
  } }
  const font = row.kind === 'font' && hit?.quoted && typstClosest(row.name, availableFonts().map(f => f.family))
  return font ? { label: t('editor.fixReplace', { name: font }), run: async () => {
    if (!await switchTab(hit.file.path) || !hit.file.path && !await waitForDocumentText()) return
    const changes = checkFontPlaces(getT(), hit.quoted).map(at => ({ ...at, insert: `"${font}"` }))
    if (!changes.length) return toast(t('check.gone'))
    cm.dispatch({ changes, userEvent: 'input' })
  } } : null
}
async function ignoreCheckRow(key, on) {
  const { doc } = checkState
  await api('PUT', `/api/docs/${doc}/submit-check/ignored`, { item: key, on })
  checkPicks.set(key, on)
  if (checkState?.doc !== doc || !checkState.ignored) return
  const { ignored } = checkState // a check may have finished meanwhile
  if (on) ignored.add(key); else ignored.delete(key)
  if (on && checkState.rows.every(row => ignored.has(checkKey(row)))) checkMore.delete('ignored') // the last one: end with the result, not with a list of ignored rows
  renderSubmitCheck()
}
function renderSubmitCheck() {
  const p = $('checkPop'), scroll = p.querySelector('.checkList')?.scrollTop, state = checkState
  if (p.style.display === 'none') return
  const focused = p.contains(document.activeElement) && document.activeElement.dataset.key
  p.replaceChildren()
  const top = el('div', 'sTop'), again = icoBtn(null, ICO_RESET), close = icoBtn(null, ICO_X)
  again.title = t('check.again'); again.setAttribute('aria-label', again.title); again.dataset.key = 'again'
  again.disabled = !!checkBusy; again.onclick = e => { e.stopPropagation(); runSubmitCheck() }
  close.title = t('common.close'); close.setAttribute('aria-label', close.title); close.dataset.key = 'close'
  close.onclick = e => { e.stopPropagation(); hidePops() }
  if (checkBusy && state) again.replaceChildren(el('span', 'spin'))
  top.append(el('b', null, t('check.title')), again, close); p.append(top)
  const say = (cls, ...nodes) => { const box = el('div', cls); box.setAttribute('role', 'status'); box.append(...nodes); p.append(box) }
  if (!state) { say('histEmpty', el('span', 'spin'), t('check.running')); return }
  p.setAttribute('aria-busy', String(!!checkBusy))
  if (state.failed) { say('histEmpty', t('check.failed', { msg: state.failed })); return }
  const left = state.rows.filter(row => !state.ignored.has(checkKey(row))), ignored = state.rows.filter(row => state.ignored.has(checkKey(row))), all = checkMore.has('ignored')
  if (!left.length && !(all && ignored.length)) delete p.dataset.pinned // nothing to work through any more: a click in the text closes it too
  if (!left.length) {
    const ok = navGlyph(ICO_CHECK)
    say('histEmpty', ok, el('b', null, t('check.clean')), el('span', null, ignored.length ? t(ignored.length === 1 ? 'check.restOne' : 'check.restMany', { n: ignored.length }) : state.unread ? '' : t(state.complete ? 'check.cleanAll' : 'check.cleanText')))
  }
  if (left.length || (all && ignored.length)) {
    const list = el('div', 'checkList')
    for (const [level, title] of CHECK_LEVELS) {
      const rows = left.filter(row => row.level === level), kinds = new Map()
      if (!rows.length) continue
      list.append(el('div', 'inDay', t(title) + ' · ' + rows.length))
      for (const row of rows) kinds.set(row.kind, [...(kinds.get(row.kind) || []), row])
      for (const [kind, all] of kinds) {
        const id = level + kind, shown = checkMore.has(id) || all.length <= CHECK_SHOWN + 1 ? all : all.slice(0, CHECK_SHOWN) // never "Show 1 more"
        for (const row of shown) list.append(checkRow(row, list))
        if (shown === all) continue
        const more = el('button', 'inItem checkMore', t('check.more', { n: all.length - shown.length }))
        more.type = 'button'; more.onclick = e => { e.stopPropagation(); checkMore.add(id); renderSubmitCheck() }
        list.append(more)
      }
    }
    if (all && ignored.length) {
      list.append(el('div', 'inDay', t('check.ignored') + ' · ' + ignored.length))
      for (const row of ignored) list.append(checkRow(row, list, true))
    }
    p.append(list); fadeEdges(list, scroll)
  }
  if (state.notes.length || ignored.length) {
    const foot = el('div', 'checkNote', state.notes.join(' '))
    if (ignored.length) {
      const toggle = el('button', 'checkToggle', t(all ? 'check.hideIgnored' : 'check.showIgnored', { n: ignored.length })); toggle.type = 'button'; toggle.dataset.key = 'ignored'
      toggle.onclick = e => { e.stopPropagation(); if (!checkMore.delete('ignored')) checkMore.add('ignored'); renderSubmitCheck() }
      foot.append(toggle)
    }
    p.append(foot)
  }
  if (focused) [...p.querySelectorAll('[data-key]')].find(x => x.dataset.key === focused)?.focus({ preventScroll: true })
}
function checkRow(row, list, ignored = false) {
  const key = [row.kind, row.name, row.key || checkWhere(row)].join('|'), node = el('div', 'inItem ' + row.level + (key === checkAt ? ' selected' : '') + (ignored ? ' ignored' : ''))
  const icon = el('span', 'av'), tx = el('span', 'tx'), sub = el('span', 'sub'), text = checkText(row)
  icon.innerHTML = checkIcon(row); icon.setAttribute('aria-hidden', 'true')
  sub.append(el('span', null, checkWhere(row)))
  tx.append(el('span', 'ln', text)); if (sub.textContent) tx.append(sub)
  node.append(icon, tx); node.title = [text, sub.textContent].filter(Boolean).join('\n'); node.dataset.key = key
  const busy = (button, run) => { button.type = 'button'; button.onclick = async e => { e.stopPropagation(); button.disabled = true; try { await run() } catch (x) { button.disabled = false; toast(x.message) } } }
  const fix = !ignored && checkFix(row), item = checkMayEdit() && checkKey(row)
  if (fix) {
    const b = el('button', 'btn checkFix', fix.label)
    busy(b, async () => { pinPop('checkPop'); await fix.run(); await runSubmitCheck() }); tx.append(b)
  }
  if (item) {
    const b = icoBtn('inDismiss', ignored ? ICO_RESET : ICO_X); b.title = t(ignored ? 'check.restore' : 'check.ignore'); b.setAttribute('aria-label', b.title)
    busy(b, () => ignoreCheckRow(item, !ignored)); node.append(b)
  }
  if (!row.open && !row.hit && !row.path) { node.classList.add('still'); return node } // a package: nowhere to go
  const open = () => {
    checkAt = key
    for (const other of list.children) other.classList.toggle('selected', other === node)
    if (row.kind === 'proposal') hidePops(); else pinPop('checkPop')
    hidePops(true) // a phone shows the text now; elsewhere the list stays
    openCheckRow(row).catch(e => toast(e.message))
  }
  node.onclick = e => { e.stopPropagation(); open() }; kb(node, open)
  return node
}
