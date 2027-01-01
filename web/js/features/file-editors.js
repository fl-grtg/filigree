const fileLanguages = { typ: projectTypst, json: CMV.json(), yaml: CMV.yaml(), yml: CMV.yaml(), xml: CMV.xml(), csl: CMV.xml(), toml: CMV.StreamLanguage.define(CMV.toml) }
const fileStatus = el('div', 'fileStatus'); fileStatus.hidden = true; $('leftCol').insertBefore(fileStatus, $('editWrap'))
const bibPanel = el('div', 'bibEditor'); bibPanel.hidden = true; $('editWrap').append(bibPanel)
const bibBarBox = el('div'); bibBarBox.id = 'bibBar'; bibBarBox.hidden = true; $('tools').after(bibBarBox) // the bar of the details, in the place of the text's toolbar
const emptyFileLanguage = []
let bibEditing = false
let bibQuery = ''
let bibSource = null, bibSelected = 0, bibRaw = false, bibIdentity = '', bibEditable = false, bibWasAlone = false, bibProposal = null, bibOriginal = false, validationTimer = 0, bibPending = new Map(), bibAddEntry = null, bibUsage = new Map(), bibUsageProject = '', bibUsageAt = 0, bibUsageReq = 0, bibFieldSeq = 0
const bibModes = new Map()
const bibPicked = new Map() // .bib file -> number of the entry shown last
function parseBib(text) {
  const entries = [], re = /@(\w+)\s*([{(])/y
  let i = 0
  while (i < text.length) {
    while (i < text.length && /\s/.test(text[i])) i++
    if (i >= text.length) break
    if (text[i] === '%') { const nl = text.indexOf('\n', i); i = nl < 0 ? text.length : nl + 1; continue } // skip top-level % comment lines
    re.lastIndex = i
    const match = re.exec(text)
    if (!match) { const at = text.indexOf('@', i + 1), nl = text.indexOf('\n', i + 1); const nxt = [at, nl >= 0 ? nl + 1 : -1].filter(p => p > i); i = nxt.length ? Math.min(...nxt) : text.length; continue }
    const from = match.index, open = match[2], close = open === '{' ? '}' : ')', body = re.lastIndex
    let depth = 1, quote = false, braces = 0, end = body
    for (; end < text.length; end++) {
      const ch = text[end]
      if (ch === '\\') { end++; continue }
      if (ch === '"' && depth === 1) quote = !quote
      if (quote) continue
      if (open === '(') { if (ch === '{') braces++; if (ch === '}') braces--; if (braces || ch === '}') continue }
      if (ch === open) depth++
      else if (ch === close && --depth === 0) break
    }
    if (depth) { // a lost bracket hides only its own entry: the next line that starts one is read again
      const next = /^[ \t]*(?=@\w+\s*[{(])/gm
      next.lastIndex = body
      const found = next.exec(text), to = found ? next.lastIndex : text.length
      entries.push({ from, to, type: match[1], key: /^\s*([^\s,={}"#]+)\s*,/.exec(text.slice(body, to))?.[1], invalid: true, wrong: { kind: 'brace', at: bibOpenAt(text, body, to) }, fields: [] })
      i = to; continue
    }
    i = end + 1
    if (/^(comment|string|preamble)$/i.test(match[1])) continue
    const comma = text.indexOf(',', body)
    if (comma < body || comma >= end) { entries.push({ from, to: end + 1, type: match[1], key: /^\s*([^\s,={}"#]+)\s*$/.exec(text.slice(body, end))?.[1], invalid: true, wrong: { kind: 'comma', at: from }, fields: [] }); continue }
    const entry = { from, to: end + 1, type: match[1], typeFrom: from + 1, typeTo: from + 1 + match[1].length, key: text.slice(body, comma).trim(), keyFrom: body, keyTo: comma, fields: [], end }
    const wrong = (kind, at) => { entry.invalid = true; entry.wrong ||= { kind, at } }
    if (!entry.key || /[\s={}",#]/.test(entry.key)) { wrong('key', from); entry.key = '' }
    let pos = comma + 1
    while (pos < end) {
      const field = /^\s*,?\s*([\w-]+)\s*=\s*/.exec(text.slice(pos, end))
      if (!field) { const rest = text.slice(pos, end); if (rest.trim()) wrong('other', pos + rest.search(/\S/)); break }
      const valueFrom = pos + field[0].length
      let stop = valueFrom, braces = 0, quoted = false
      for (; stop < end; stop++) {
        const ch = text[stop]
        if (ch === '\\') { stop++; continue }
        if (ch === '"' && !braces) quoted = !quoted
        if (!quoted) { if (ch === '{') braces++; else if (ch === '}') braces--; else if (ch === ',' && !braces) break }
      }
      const raw = text.slice(valueFrom, stop).trimEnd(), valueTo = valueFrom + raw.length
      if (!bibValidValue(raw) || braces !== 0 || quoted) wrong(/^(\{[^]*\}|"[^]*"|\w+)\s+[\w-]+\s*=/.test(raw) ? 'comma' : 'other', valueFrom)
      const simple = bibSimpleValue(raw)
      entry.fields.push({ statementFrom: pos, statementTo: Math.min(end, stop + 1), name: field[1], from: valueFrom, to: valueTo, value: simple && (raw.startsWith('{') || raw.startsWith('"')) ? raw.slice(1, -1) : raw, simple })
      pos = stop + 1
    }
    entries.push(entry)
  }
  return entries
}
function bibOpenAt(text, body, to) { // where a bracket stays open: the line above the first field that starts inside another one
  let depth = 1, line = body
  for (let i = body; i < to; i++) {
    const ch = text[i]
    if (ch === '\\') { i++; continue }
    if (ch === '\n') { if (depth > 1 && /^\s*[\w-]+\s*=\s*[{"\d]/.test(text.slice(i + 1, i + 200))) return line; line = i + 1 }
    if (ch === '{') depth++
    if (ch === '}') depth--
  }
  return body
}
const bibLine = (text, at) => text.slice(0, at).split('\n').length
const BIB_WRONG = { brace: 'sources.wrongBrace', comma: 'sources.wrongComma', key: 'sources.wrongKey', double: 'sources.wrongDouble', other: 'sources.wrongOther' }
const BIB_VERBATIM = /^(url|doi|file|eprint)$/i // taken as written
const bibTexOdd = value => (value.replace(/\\[^]/g, '').match(/\$/g) || []).length % 2 > 0 || /(^|[^\\])(\\\\)*\\$/.test(value) // Typst cannot read a formula without an end, nor a backslash before the closing brace
function bibTexSafe(value) { // a price is no formula, and a last backslash says nothing
  value = value.replace(/((?:^|[^\\])(?:\\\\)*)\\$/, '$1')
  return bibTexOdd(value) ? value.replace(/\\[^]|\$/g, m => m === '$' ? '\\$' : m) : value
}
function bibTextWrong(text, taken = []) { // what is wrong with the text of one entry, '' when it may be saved
  const [entry, more] = parseBib(text)
  if (!entry || more || text.slice(0, entry.from).trim() || text.slice(entry.to).trim()) return t(BIB_WRONG.other, { n: more ? bibLine(text, more.from) : 1 })
  if (entry.invalid) return t(BIB_WRONG[entry.wrong.kind], { n: bibLine(text, entry.wrong.at) })
  const odd = entry.fields.find(f => !BIB_VERBATIM.test(f.name) && bibTexOdd(f.value))
  if (odd) return t(BIB_WRONG.other, { n: bibLine(text, odd.from) })
  return taken.includes(entry.key) ? t(BIB_WRONG.double, { key: entry.key }) : ''
}
function bibValidValue(raw) { // one or more '#'-joined braced/quoted values, numbers or macro names (catches missing field commas)
  if (!raw) return false
  const parts = []; let depth = 0, quoted = false, start = 0
  for (let i = 0; i < raw.length; i++) {
    const ch = raw[i]
    if (ch === '\\') { i++; continue }
    if (ch === '"' && !depth) quoted = !quoted
    else if (!quoted) { if (ch === '{') depth++; else if (ch === '}') depth--; else if (ch === '#' && !depth) { parts.push(raw.slice(start, i).trim()); start = i + 1 } }
  }
  if (depth !== 0 || quoted) return false
  parts.push(raw.slice(start).trim())
  return parts.every(p => p && (bibSimpleValue(p) || /^[A-Za-z0-9_-]+$/.test(p)))
}
function bibSimpleValue(raw) {
  if (/^\d+$/.test(raw)) return true
  if (raw[0] !== '{' && raw[0] !== '"') return false
  let depth = 0
  for (let i = 0; i < raw.length; i++) {
    const ch = raw[i]
    if (ch === '\\') { i++; continue }
    if (raw[0] === '"') { if (i && ch === '"') return i === raw.length - 1 }
    else { if (ch === '{') depth++; if (ch === '}' && --depth === 0) return i === raw.length - 1 }
  }
  return false
}
const BIB_ENTRY_TYPES = [
  'article', 'book', 'inproceedings', 'incollection', 'inbook', 'online', 'thesis', 'report', 'proceedings', 'misc',
  'booklet', 'manual', 'mastersthesis', 'phdthesis', 'techreport', 'unpublished', 'collection', 'reference', 'periodical',
  'patent', 'software', 'dataset', 'mvbook', 'mvcollection', 'mvproceedings', 'mvreference', 'bookinbook', 'suppbook',
  'suppcollection', 'suppperiodical', 'inreference', 'set', 'xdata', 'conference', 'electronic', 'www',
  'artwork', 'audio', 'bibnote', 'commentary', 'image', 'jurisdiction', 'legislation', 'legal', 'letter', 'movie', 'music',
  'performance', 'review', 'standard', 'video'
]
const BIB_TYPE_ALIASES = { conference: 'inproceedings', electronic: 'online', www: 'online' }
const BIB_COMMON_ENTRY_TYPES = ['article', 'book', 'inproceedings', 'incollection', 'inbook', 'online', 'thesis', 'report', 'proceedings', 'misc', 'manual', 'software', 'dataset', 'patent', 'periodical', 'unpublished']
const BIB_TYPE_DESC_KEYS = {
  article: 'editor.typeDesc_article',
  book: 'editor.typeDesc_book',
  bookinbook: 'editor.typeDesc_bookinbook',
  booklet: 'editor.typeDesc_booklet',
  collection: 'editor.typeDesc_collection',
  conference: 'editor.typeDesc_conference',
  dataset: 'editor.typeDesc_dataset',
  electronic: 'editor.typeDesc_electronic',
  inbook: 'editor.typeDesc_inbook',
  incollection: 'editor.typeDesc_incollection',
  inproceedings: 'editor.typeDesc_inproceedings',
  inreference: 'editor.typeDesc_inreference',
  manual: 'editor.typeDesc_manual',
  mastersthesis: 'editor.typeDesc_mastersthesis',
  misc: 'editor.typeDesc_misc',
  mvbook: 'editor.typeDesc_mvbook',
  mvcollection: 'editor.typeDesc_mvcollection',
  mvproceedings: 'editor.typeDesc_mvproceedings',
  mvreference: 'editor.typeDesc_mvreference',
  online: 'editor.typeDesc_online',
  patent: 'editor.typeDesc_patent',
  periodical: 'editor.typeDesc_periodical',
  phdthesis: 'editor.typeDesc_phdthesis',
  proceedings: 'editor.typeDesc_proceedings',
  reference: 'editor.typeDesc_reference',
  report: 'editor.typeDesc_report',
  set: 'editor.typeDesc_set',
  software: 'editor.typeDesc_software',
  suppbook: 'editor.typeDesc_suppbook',
  suppcollection: 'editor.typeDesc_suppcollection',
  suppperiodical: 'editor.typeDesc_suppperiodical',
  techreport: 'editor.typeDesc_techreport',
  thesis: 'editor.typeDesc_thesis',
  unpublished: 'editor.typeDesc_unpublished',
  www: 'editor.typeDesc_www',
  xdata: 'editor.typeDesc_xdata'
}
const BIB_TYPE_CORE = {
  article: ['title', 'author', 'journaltitle', 'year', 'volume', 'number', 'pages', 'doi'],
  book: ['title', 'author', 'editor', 'publisher', 'year', 'edition', 'isbn'],
  bookinbook: ['title', 'author', 'booktitle', 'publisher', 'year', 'pages'],
  booklet: ['title', 'author', 'year', 'howpublished', 'pagetotal'],
  collection: ['title', 'editor', 'publisher', 'year', 'series', 'volume', 'isbn'],
  dataset: ['title', 'author', 'year', 'version', 'publisher', 'doi', 'url'],
  inbook: ['title', 'author', 'booktitle', 'publisher', 'year', 'pages', 'chapter'],
  incollection: ['title', 'author', 'editor', 'booktitle', 'publisher', 'year', 'pages'],
  inproceedings: ['title', 'author', 'booktitle', 'year', 'pages', 'publisher', 'organization', 'venue'],
  inreference: ['title', 'author', 'editor', 'booktitle', 'publisher', 'year', 'pages'],
  manual: ['title', 'author', 'organization', 'year', 'edition', 'version'],
  mastersthesis: ['title', 'author', 'institution', 'type', 'year'],
  misc: ['title', 'author', 'year', 'howpublished', 'url'],
  mvbook: ['title', 'author', 'editor', 'publisher', 'year', 'volumes', 'series', 'isbn'],
  mvcollection: ['title', 'editor', 'publisher', 'year', 'volumes', 'series', 'isbn'],
  mvproceedings: ['title', 'editor', 'publisher', 'year', 'volumes', 'series', 'organization'],
  mvreference: ['title', 'editor', 'publisher', 'year', 'volumes', 'series', 'isbn'],
  online: ['title', 'author', 'organization', 'year', 'url', 'urldate'],
  patent: ['title', 'author', 'holder', 'number', 'type', 'year'],
  periodical: ['title', 'editor', 'year', 'volume', 'number', 'issue', 'issn'],
  phdthesis: ['title', 'author', 'institution', 'type', 'year'],
  proceedings: ['title', 'editor', 'publisher', 'year', 'volume', 'series', 'organization', 'isbn'],
  reference: ['title', 'editor', 'publisher', 'year', 'series', 'volume', 'isbn'],
  report: ['title', 'author', 'institution', 'type', 'number', 'year'],
  set: ['entryset'],
  software: ['title', 'author', 'organization', 'year', 'version', 'url'],
  suppbook: ['title', 'author', 'booktitle', 'publisher', 'year', 'pages'],
  suppcollection: ['title', 'author', 'editor', 'booktitle', 'publisher', 'year', 'pages'],
  suppperiodical: ['title', 'author', 'journaltitle', 'year', 'volume', 'number', 'pages', 'doi'],
  techreport: ['title', 'author', 'institution', 'type', 'number', 'year'],
  thesis: ['title', 'author', 'institution', 'type', 'year'],
  unpublished: ['title', 'author', 'year', 'note'],
  xdata: ['title']
}
const BIB_FIELD_ALIASES = {
  journaltitle: ['journaltitle', 'journal'],
  institution: ['institution', 'school'],
  location: ['location', 'address'],
  year: ['year', 'date'],
  urldate: ['urldate'],
}
const BIB_TEXTAREA_FIELDS = new Set(['title', 'author', 'editor', 'booktitle', 'abstract', 'note', 'addendum'])
const BIB_ALL_FIELDS = [
  'title', 'author', 'editor', 'year', 'date', 'publisher', 'journaltitle', 'journal', 'booktitle', 'institution', 'school',
  'url', 'urldate', 'doi', 'isbn', 'issn', 'pages', 'volume', 'number', 'series', 'edition', 'version', 'type', 'organization',
  'location', 'address', 'note', 'abstract', 'chapter', 'month', 'day', 'subtitle', 'titleaddon', 'booksubtitle', 'booktitleaddon',
  'maintitle', 'mainsubtitle', 'maintitleaddon', 'volumes', 'part', 'pagetotal', 'pagination', 'bookpagination',
  'issue', 'issuetitle', 'issuesubtitle', 'eid', 'eprint', 'eprinttype', 'eprintclass', 'archiveprefix', 'primaryclass',
  'eventtitle', 'eventtitleaddon', 'eventdate', 'venue', 'holder', 'editora', 'editorb', 'editorc', 'editortype', 'editoratype',
  'editorbtype', 'editorctype', 'translator', 'commentator', 'annotator', 'afterword', 'foreword', 'introduction', 'bookauthor',
  'authortype', 'shortauthor', 'shorteditor', 'shorttitle', 'shorthand', 'shorthandintro', 'shortjournal', 'shortseries',
  'language', 'origlanguage', 'origlocation', 'origdate', 'langid', 'keywords', 'label', 'options', 'pubstate', 'entrysubtype',
  'entryset', 'crossref', 'xref', 'xdata', 'ids', 'file', 'pdf', 'library', 'howpublished', 'isan', 'ismn', 'isrn', 'iswc',
  'addendum', 'annotation', 'annote', 'gender', 'key', 'sortkey', 'nameaddon', 'reprinttitle', 'indextitle'
]
const BIB_MORE_FIELDS = ['url', 'urldate', 'doi', 'editor', 'booktitle', 'publisher', 'location', 'edition', 'series', 'volume', 'number', 'pages', 'isbn', 'note']
function bibCanonicalType(type) {
  const clean = String(type || '').toLowerCase()
  return BIB_TYPE_ALIASES[clean] || (BIB_TYPE_CORE[clean] ? clean : 'misc')
}
function bibField(entry, name) {
  const lower = String(name).toLowerCase()
  return entry.fields.find(f => f.name === name) || entry.fields.find(f => f.name.toLowerCase() === lower)
}
function bibResolveName(entry, name) {
  for (const candidate of BIB_FIELD_ALIASES[name] || [name]) {
    const field = bibField(entry, candidate)
    if (field) return field.name
  }
  return name
}
function bibCoreFields(entry) {
  return [...new Set((BIB_TYPE_CORE[bibCanonicalType(entry.type)] || BIB_TYPE_CORE.misc).map(name => bibResolveName(entry, name)))]
}
function bibAliasKey(name) {
  const lower = String(name).toLowerCase()
  for (const group of Object.values(BIB_FIELD_ALIASES)) if (group.includes(lower)) return group[0]
  return lower
}
function replaceBib(from, to, text) {
  if (!cm.state.facet(EditorView.editable)) return
  if (getT().slice(from, to) === text) return
  if (bibEditing) bibSource = getT().slice(0, from) + text + getT().slice(to)
  cm.dispatch({ changes: { from, to, insert: text }, userEvent: 'input' })
  srcFollow()
}
function addBibField(e, name, text) { // text: with its braces
  const before = getT().slice(e.from, e.end).trimEnd()
  replaceBib(e.from + before.length, e.end, (before.endsWith(',') ? '' : ',') + '\n  ' + name + ' = ' + text + ',\n')
}

function loadBibUsage() {
  if (tplName || !docProject) { bibUsage = new Map(); bibUsageProject = ''; return }
  const now = Date.now()
  if (bibUsageProject === docProject && now - bibUsageAt < 30000) return
  const project = docProject, token = ++bibUsageReq
  bibUsageProject = project; bibUsageAt = now
  api('GET', `/api/projects/${project}/bib-usage`).then(result => {
    if (token !== bibUsageReq || project !== docProject) return
    const next = new Map(Object.entries(result?.usage || {}))
    const unchanged = bibUsage.size === next.size && [...next].every(([key, count]) => bibUsage.get(key) === count)
    if (unchanged) return
    bibUsage = next; paintBibCited()
    const entriesNow = parseBib(getT())
    bibPanel.querySelectorAll('.bibEntry').forEach((button, i) => {
      const key = entriesNow[i]?.key, count = bibUsage.get(key) || 0, usage = button.querySelector('.bibEntryUsage')
      if (!key || !usage) return
      usage.textContent = count + '×'; usage.title = t('editor.citationCount', { count }); usage.classList.toggle('zero', !count)
    })
  }).catch(() => {})
}
function fitBibField(input) { // as tall as its text, up to six lines
  const least = uiPx(38)
  input.style.height = least + 'px'
  const fitted = Math.min(uiPx(134), Math.max(least, input.scrollHeight + 2))
  input.style.height = fitted + 'px'
  input.dataset.bibH = Math.min(134, Math.max(38, fitted * 100 / uiScale)) // unscaled height, reapplied at a new interface size below
}
const bibFits = new ResizeObserver(rows => { // once it is on screen, and when its width changes
  for (const { target } of rows) {
    const width = String(target.clientWidth)
    if (width === '0' || width === target.dataset.width) continue
    target.dataset.width = width
    fitBibField(target)
  }
})
addEventListener('resize', () => { if (!bibPanel.hidden) bibPanel.querySelectorAll('textarea[data-bib-h]').forEach(t => t.style.height = uiPx(+t.dataset.bibH) + 'px') }) // field heights follow the interface size without a repaint (focus would be lost); the width observer above stays silent then
function paintBib() {
  const on = /\.bib$/i.test(tplName || tabName(activeFile)) && !!(docId || tplName)
  bibPanel.hidden = !on || bibRaw
  $('cmWrap').style.paddingTop = ''
  if (!on) { bibSource = null; bibAddEntry = null; return }
  const identity = [docId, tplName, activeFile].join('/')
  if (identity !== bibIdentity) { bibIdentity = identity; bibSelected = !tplName && bibPicked.get(activeFile) || 0; bibRaw = !!bibModes.get(identity); bibQuery = ''; bibPending.clear(); bibUsageAt = 0 }
  $('cmWrap').hidden = !bibRaw
  bibPanel.hidden = bibRaw
  const alone = bibAlone() // the Sources panel is the list
  const source = getT(), locked = alone && srcLocked({ path: activeFile }), editable = cm.state.facet(EditorView.editable) && !locked
  const proposal = window.changeSession?.files.get(sessionKey(sessionCurrent())) || null, original = window.changeSession ? !!window.changeSession.original : null
  if (alone && proposal) bibToChange(proposal)
  if (alone) paintBibBar()
  if (source === bibSource && alone === bibWasAlone && editable === bibEditable && proposal === bibProposal && original === bibOriginal) return
  if (alone && bibWasAlone && editable === bibEditable && source !== bibSource && bibSource !== null && bibCm?.follow()) { bibSource = source; paintBibBar(); paintTabs(); srcFollow(); return }
  if (alone && bibWasAlone && (bibHeld() || bibNaming()) && editable) { bibLate = true; return } // not under someone's hands
  bibLate = false; bibCm = null; bibBarBox.querySelector('.bibState')?.replaceChildren()
  const listScroll = bibPanel.querySelector('.bibEntries')?.scrollTop || 0
  bibSource = source; bibWasAlone = alone; bibEditable = editable; bibProposal = proposal; bibOriginal = original; bibPanel.replaceChildren()
  if (alone) { bibPicked.set(activeFile, bibSelected); paintBibBar(); paintTabs(); srcFollow() }
  const entries = parseBib(source)
  loadBibUsage()
  const bibInlinePrompt = (host, ph, label, maxLen, onSubmit, suggestions = []) => { // inline 1-field input inside BibTeX UI (Enter saves, Esc/blur cancels)
    const old = host.querySelector('.bibInlineAdd')
    if (old) { old.querySelector('input')?.focus(); return }
    const box = el('div', 'bibInlineAdd')
    const inp = el('input'); inp.placeholder = ph; inp.autocomplete = 'off'; inp.setAttribute('aria-label', label); if (maxLen) inp.maxLength = maxLen
    let menu = null, matches = [], active = -1, navigated = false
    const closeMenu = () => {
      menu?.remove(); menu = null; matches = []
      inp.setAttribute('aria-expanded', 'false'); inp.removeAttribute('aria-activedescendant')
    }
    const paintActive = () => {
      if (!menu) return
      ;[...menu.children].forEach((option, i) => {
        option.classList.toggle('on', i === active)
        option.setAttribute('aria-selected', String(i === active))
      })
      const current = menu.children[active]
      if (current) inp.setAttribute('aria-activedescendant', current.id)
      else inp.removeAttribute('aria-activedescendant')
    }
    const paintMenu = () => {
      if (!suggestions.length) return
      const q = inp.value.trim().toLowerCase(), first = [], rest = []
      suggestions.forEach(value => {
        const lower = value.toLowerCase()
        if (!q) first.push(value)
        else if (lower.startsWith(q)) first.push(value)
        else if (lower.includes(q)) rest.push(value)
      })
      matches = [...first, ...rest].slice(0, 8)
      if (!matches.length) { closeMenu(); return }
      if (!menu) {
        menu = el('div', 'bibSuggest'); menu.id = 'bibInlineSuggest'; menu.setAttribute('role', 'listbox')
        box.append(menu)
      }
      if (active >= matches.length) active = matches.length - 1
      menu.replaceChildren()
      matches.forEach((value, i) => {
        const option = el('div', null, value)
        option.id = 'bibInlineSuggest-' + i; option.setAttribute('role', 'option')
        bindPick(option, () => { inp.value = value; finish(true) })
        option.onpointerenter = e => { if (e.pointerType !== 'touch' && active !== i) { active = i; paintActive() } }
        menu.append(option)
      })
      inp.setAttribute('aria-expanded', 'true')
      paintActive()
    }
    if (suggestions.length) {
      inp.setAttribute('role', 'combobox')
      inp.setAttribute('aria-autocomplete', 'list')
      inp.setAttribute('aria-controls', 'bibInlineSuggest')
      inp.setAttribute('aria-expanded', 'false')
    }
    let done = false
    const finish = save => {
      if (done) return; done = true
      const v = inp.value.trim()
      box.remove()
      if (save && v) onSubmit(v)
    }
    inp.oninput = () => { active = -1; navigated = false; paintMenu() }
    inp.onfocus = paintMenu
    inp.onkeydown = e => {
      if ((e.key === 'ArrowDown' || e.key === 'ArrowUp') && menu) {
        e.preventDefault()
        active = active < 0 ? (e.key === 'ArrowDown' ? 0 : matches.length - 1) : (active + (e.key === 'ArrowDown' ? 1 : -1) + matches.length) % matches.length
        navigated = true
        paintActive()
      } else if (e.key === 'Enter') {
        e.preventDefault()
        if (menu && navigated && matches[active]) inp.value = matches[active]
        finish(true)
      } else if (e.key === 'Escape') {
        e.preventDefault(); e.stopPropagation()
        finish(false)
      }
    }
    inp.onblur = () => finish(false)
    box.append(inp)
    host.append(box)
    setTimeout(() => inp.focus(), 0)
  }
  bibAddEntry = () => {
    const identity = bibIdentity
    const host = (!bibRaw && (bibPanel.querySelector('.bibList') || bibBarBox.querySelector('.bibState'))) || bibTools
    bibInlinePrompt(host, 'author2026', t('editor.entryKey'), 100, key => {
      if (identity !== bibIdentity || !cm.state.facet(EditorView.editable)) return
      const clean = key.replace(/[^\w:.-]/g, '_')
      if (!clean) { toast(t('editor.entryKeyInvalid')); return }
      if (parseBib(getT()).some(e => e.key === clean)) { toast(t('common.nameExists')); return }
      bibSelected = parseBib(getT()).length
      const before = getT(), gap = before.trim() && !before.endsWith('\n') ? '\n' : ''
      replaceBib(before.length, before.length, `${gap}@book{${clean},\n}\n`)
      setTimeout(() => {
        if (identity !== bibIdentity) return
        bibPanel.querySelector('.bibPiece[data-field="title"], .bibField[data-field="title"] textarea, .bibField[data-field="title"] input')?.focus()
      }, 0)
    })
  }
  if (bibRaw) return
  const body = el('div', 'bibBody'), list = el('div', 'bibList'), form = el('div', 'bibForm')
  bibSelected = Math.min(bibSelected, Math.max(0, entries.length - 1))
  const searchWrap = el('div', 'bibListSearch'), search = el('input'), entryList = el('div', 'bibEntries'), noMatches = el('div', 'bibListEmpty', t('editor.noEntriesFound'))
  search.type = 'search'; search.placeholder = t('sources.filter'); search.setAttribute('aria-label', search.placeholder)
  search.value = bibQuery
  searchWrap.append(search); list.append(searchWrap, entryList, noMatches)
  entries.forEach((entry, i) => {
    const b = el('button', 'bibEntry' + (i === bibSelected ? ' on' : '') + (entry.invalid ? ' invalid' : ''))
    b.classList.toggle('bibEntryPending', !!proposal && sessionBibEntryPending(proposal, entry))
    if (b.classList.contains('bibEntryPending')) b.title = t('comments.suggestionpending')
    const type = el('span', 'bibEntryType', entry.type), usageCount = bibUsage.get(entry.key) || 0
    const usage = el('span', 'bibEntryUsage' + (usageCount ? '' : ' zero'), usageCount + '×')
    usage.title = t('editor.citationCount', { count: usageCount })
    usage.onclick = event => {
      if (!entry.key || !window.navAvailable('citations')) return
      event.stopPropagation(); projectTools('citations', entry.key)
    }
    const title = bibField(entry, 'title')?.value || entry.type
    b.append(el('span', 'bibEntryKey', entry.key || '@' + entry.type), usage, el('span', 'bibEntryTitle', title), type)
    if (!b.title) b.title = `${entry.key}\n${title}`
    b.onclick = () => { bibSelected = i; bibSource = null; paintBib() }
    const row = el('div', 'bibRow'), more = icoBtn('srcAct', ICO_MORE)
    row.append(b); entryList.append(row)
    if (!editable) return
    more.type = 'button'; more.title = t('sources.actions'); more.setAttribute('aria-label', more.title); more.setAttribute('aria-haspopup', 'menu')
    more.onclick = async event => { event.stopPropagation(); const items = await bibEntryMenu(entry); if (more.isConnected) window.showMenuAt(more, items, 'left') }
    b.oncontextmenu = event => { event.preventDefault(); more.click() }
    row.append(more)
  })
  const paintFilter = () => {
    let visible = 0
    entryList.querySelectorAll('.bibRow').forEach(row => { row.hidden = !row.textContent.toLowerCase().includes(bibQuery.toLowerCase()); if (!row.hidden) visible++ })
    noMatches.hidden = visible > 0 || !entries.length
  }
  search.oninput = () => { bibQuery = search.value; paintFilter() }
  paintFilter()
  entryList.onscroll = () => searchWrap.style.setProperty('--fade', Math.min(1, entryList.scrollTop / 32))
  body.classList.toggle('alone', alone)
  body.append(...alone ? [form] : [list, form]); bibPanel.append(body); entryList.scrollTop = listScroll
  entryList.onscroll()
  const formInner = el('div', 'bibFormInner'); form.append(formInner)
  const entry = entries[bibSelected]
  if (!entry) { const empty = el('div', 'bibEmpty'); empty.append(el('p', null, t('editor.emptyEntries'))); if (editable && (tplName || !window.projectZoteroLink?.(docProject, activeFile))) { const find = el('button', 'btn', t(alone ? 'sources.addSource' : 'cite.title')); find.onclick = () => alone ? openPaperSearch() : openCiteLookup(); empty.append(find) } formInner.append(empty); return }
  if (locked) formInner.append(el('p', 'bibLocked', bibText(bibFrom(window.projectZoteroLink?.(docProject, activeFile)), 'sources.ofZotero')))
  if (entry.invalid || alone && (bibAsText || bibDraft(entry))) { bibEntryText(formInner, entry, editable); return }
  const labels = bibLabels = new Map([
    ['title', t('editor.field_title')], ['author', t('editor.field_author')], ['year', t('editor.field_year')], ['date', t('editor.field_date')],
    ['doi', t('editor.field_doi')], ['url', t('editor.field_url')], ['editor', t('editor.field_editor')], ['booktitle', t('editor.field_booktitle')],
    ['publisher', t('editor.field_publisher')], ['journaltitle', t('editor.field_journal')], ['journal', t('editor.field_journal')],
    ['institution', t('editor.field_institution')], ['school', t('editor.field_institution')], ['type', t('editor.field_type')],
    ['pages', t('editor.field_pages')], ['volume', t('editor.field_volume')], ['number', t('editor.field_number')], ['edition', t('editor.field_edition')],
    ['isbn', t('editor.field_isbn')], ['organization', t('editor.field_organization')], ['version', t('editor.field_version')],
    ['urldate', t('editor.field_urldate')], ['holder', t('editor.field_holder')], ['location', t('editor.field_location')], ['address', t('editor.field_location')],
    ['note', t('editor.field_note')], ['howpublished', t('editor.field_howpublished')], ['entryset', t('editor.field_entryset')],
    ['series', t('editor.field_series')], ['issue', t('editor.field_issue')], ['issn', t('editor.field_issn')], ['chapter', t('editor.field_chapter')],
    ['volumes', t('editor.field_volumes')], ['pagetotal', t('editor.field_pagetotal')], ['venue', t('editor.field_venue')],
  ])
  const pending = bibPending.get(entry.key) || new Set()
  const coreNames = bibCoreFields(entry), coreKeys = new Set(coreNames.map(name => name.toLowerCase())), extraNames = [], extraSeen = new Set()
  for (const name of [...entry.fields.map(f => f.name), ...pending]) {
    const key = bibAliasKey(name)
    if (!coreKeys.has(name.toLowerCase()) && !extraSeen.has(key)) { extraSeen.add(key); extraNames.push(name) }
  }
  const saveField = name => (e, value) => {
    const f = bibField(e, name)
    if (f && !f.simple) return
    // Keep macros, unknown fields and comments outside the edited value intact.
    if (!value) {
      if (f) replaceBib(f.statementFrom, f.statementTo, '')
      if (!coreKeys.has(name.toLowerCase())) {
        const pending = bibPending.get(e.key) || new Set()
        pending.add(name); bibPending.set(e.key, pending)
      }
      return
    }
    bibPending.get(e.key)?.delete(name)
    const text = '{' + value + '}'
    if (f) replaceBib(f.from, f.to, text)
    else addBibField(e, name, text)
  }
  if (alone) { bibSheet(formInner, entry, editable, labels, saveField); return }
  const proposalPainters = []
  function field(container, label, value, save, multiline, disabled, name = label, options = {}) {
    const row = el('div', 'bibField' + (multiline ? ' wide' : '')); row.dataset.field = name
    const input = el(multiline ? 'textarea' : 'input')
    const fieldId = 'bibField-' + (++bibFieldSeq); input.id = fieldId
    let labelTarget = input
    if (multiline) input.rows = 1
    let control = input
    if (options.typeSelect) {
      const custom = !BIB_COMMON_ENTRY_TYPES.includes(value.toLowerCase())
      if (custom) row.classList.add('wide')
      const typeTitle = type => t(BIB_TYPE_DESC_KEYS[type] || 'editor.typeDesc_custom')
      const button = el('button', 'bibTypeButton'); button.type = 'button'; button.disabled = !editable || !!disabled; button.id = fieldId + '-type'; labelTarget = button
      const buttonLabel = el('span', 'bibTypeButtonLabel', custom ? t('editor.customType') : value.toLowerCase())
      const chevron = el('span', 'bibTypeChevron'); chevron.innerHTML = svgI('<path d="M5 7l3 3 3-3"/>')
      button.append(buttonLabel, chevron)
      button.title = custom ? t('editor.typeDesc_custom') : typeTitle(value.toLowerCase())
      input.hidden = !custom
      input.classList.add('bibCustomType')
      input.placeholder = t('editor.customTypePh')
      control = el('div', 'bibTypeCombo' + (custom ? ' custom' : ''))
      let typeMenu = null, typeActive = -1
      const closeTypeMenu = () => { typeMenu?.remove(); typeMenu = null; typeActive = -1; button.setAttribute('aria-expanded', 'false'); button.removeAttribute('aria-activedescendant') }
      const paintTypeActive = () => {
        if (!typeMenu) return
        ;[...typeMenu.children].forEach((option, i) => { option.classList.toggle('on', i === typeActive); option.setAttribute('aria-selected', String(i === typeActive)) })
        typeMenu.children[typeActive]?.scrollIntoView({ block: 'nearest' })
        if (typeMenu.children[typeActive]) button.setAttribute('aria-activedescendant', typeMenu.children[typeActive].id)
      }
      const chooseType = type => {
        closeTypeMenu()
        if (type === '$custom') {
          input.value = ''; input.hidden = false; row.classList.add('wide'); control.classList.add('custom')
          buttonLabel.textContent = t('editor.customType'); button.title = t('editor.typeDesc_custom')
          input.focus(); return
        }
        input.value = type
        input.onchange()
      }
      const typeOption = (type, desc, i) => {
        const option = el('div', 'bibTypeOption')
        option.setAttribute('role', 'option'); option.dataset.type = type; option.title = desc; option.id = 'bibTypeOption-' + i
        option.append(el('span', 'bibTypeName', type === '$custom' ? t('editor.customType') : type))
        bindPick(option, () => { chooseType(type) })
        option.onpointerenter = e => { if (e.pointerType !== 'touch' && typeActive !== i) { typeActive = i; paintTypeActive() } }
        return option
      }
      const openTypeMenu = () => {
        if (typeMenu) { closeTypeMenu(); return }
        typeMenu = el('div', 'bibSuggest bibTypeMenu'); typeMenu.id = 'bibTypeMenu'; typeMenu.setAttribute('role', 'listbox')
        const items = [...BIB_COMMON_ENTRY_TYPES, '$custom']
        items.forEach((type, i) => typeMenu.append(typeOption(type, type === '$custom' ? t('editor.typeDesc_custom') : typeTitle(type), i)))
        control.append(typeMenu); button.setAttribute('aria-expanded', 'true')
        typeActive = input.hidden ? Math.max(0, items.indexOf(input.value.toLowerCase())) : items.length - 1
        paintTypeActive()
      }
      button.setAttribute('aria-haspopup', 'listbox'); button.setAttribute('aria-expanded', 'false'); button.setAttribute('aria-controls', 'bibTypeMenu')
      button.onclick = openTypeMenu
      button.onkeydown = e => {
        if (['ArrowDown', 'ArrowUp'].includes(e.key)) {
          e.preventDefault()
          if (!typeMenu) { openTypeMenu(); return }
          const count = typeMenu.children.length
          typeActive = (typeActive + (e.key === 'ArrowDown' ? 1 : -1) + count) % count
          paintTypeActive()
        } else if ((e.key === 'Enter' || e.key === ' ') && typeMenu) {
          e.preventDefault(); chooseType(typeMenu.children[typeActive]?.dataset.type || '$custom')
        } else if (e.key === 'Escape' && typeMenu) { e.preventDefault(); closeTypeMenu() }
      }
      button.onblur = () => setTimeout(() => { if (!control.contains(document.activeElement)) closeTypeMenu() }, 0)
      const inputWrap = el('div', 'bibCustomTypeWrap'); inputWrap.append(input)
      let sug = null, sugMatches = [], sugActive = -1, sugNavigated = false
      const closeSug = () => { sug?.remove(); sug = null; sugMatches = []; sugActive = -1; sugNavigated = false; input.setAttribute('aria-expanded', 'false'); input.removeAttribute('aria-activedescendant') }
      const paintSugActive = () => {
        if (!sug) return
        ;[...sug.children].forEach((option, i) => { option.classList.toggle('on', i === sugActive); option.setAttribute('aria-selected', String(i === sugActive)) })
        if (sug.children[sugActive]) input.setAttribute('aria-activedescendant', sug.children[sugActive].id)
        else input.removeAttribute('aria-activedescendant')
      }
      const chooseSuggestion = type => { input.value = type; closeSug(); input.onchange() }
      const paintSug = () => {
        if (input.hidden) return
        const q = input.value.trim().toLowerCase(), first = [], rest = []
        BIB_ENTRY_TYPES.forEach(type => {
          if (!q || type.startsWith(q)) first.push(type)
          else if (type.includes(q)) rest.push(type)
        })
        sugMatches = [...first, ...rest].slice(0, 8)
        if (!sugMatches.length) { closeSug(); return }
        if (!sug) { sug = el('div', 'bibSuggest bibTypeSuggest'); sug.id = 'bibTypeSuggest'; sug.setAttribute('role', 'listbox'); inputWrap.append(sug) }
        sug.replaceChildren()
        sugMatches.forEach((type, i) => {
          const option = typeOption(type, typeTitle(type), i)
          bindPick(option, () => { chooseSuggestion(type) })
          option.onpointerenter = e => { if (e.pointerType !== 'touch' && sugActive !== i) { sugActive = i; paintSugActive() } }
          sug.append(option)
        })
        paintSugActive()
        input.setAttribute('aria-expanded', 'true')
      }
      input.setAttribute('role', 'combobox'); input.setAttribute('aria-autocomplete', 'list'); input.setAttribute('aria-controls', 'bibTypeSuggest'); input.setAttribute('aria-expanded', 'false')
      input.addEventListener('input', () => { sugActive = -1; sugNavigated = false; paintSug() })
      input.addEventListener('focus', () => { closeTypeMenu(); paintSug() })
      input.addEventListener('keydown', e => {
        if ((e.key === 'ArrowDown' || e.key === 'ArrowUp') && sug) {
          e.preventDefault()
          sugActive = sugActive < 0 ? (e.key === 'ArrowDown' ? 0 : sugMatches.length - 1) : (sugActive + (e.key === 'ArrowDown' ? 1 : -1) + sugMatches.length) % sugMatches.length
          sugNavigated = true; paintSugActive()
        } else if (e.key === 'Enter' && sug && sugNavigated && sugMatches[sugActive]) {
          e.preventDefault(); chooseSuggestion(sugMatches[sugActive])
        } else if (e.key === 'Enter') {
          e.preventDefault(); input.blur()
        } else if (e.key === 'Escape' && sug) { e.preventDefault(); e.stopPropagation(); closeSug() }
      })
      input.addEventListener('blur', () => setTimeout(() => { closeSug(); if (document.contains(input) && !input.hidden) input.onchange() }, 0))
      control.append(button, inputWrap)
    }
    const caption = el('label', null, label), note = el('small', 'bibFieldNote'); note.hidden = true
    caption.htmlFor = labelTarget.id; note.id = fieldId + '-note'; input.setAttribute('aria-describedby', note.id)
    function paintProposal() {
      const original = window.changeSession?.files.get(sessionKey(sessionCurrent()))
      const sessionName = name === '$entryKey' ? '$key' : name === '$entryType' ? '$type' : name
      const field = original && sessionBibField(original, { entry: bibSelected, name: sessionName })
      const range = e => !e ? null : name === '$entryKey' ? { from: e.keyFrom, to: e.keyTo, value: e.key } : name === '$entryType' ? { from: e.typeFrom, to: e.typeTo, value: e.type } : e.fields.find(f => f.name === name)
      const current = range(parseBib(getT())[bibSelected]), old = field?.before
      const proposed = !!original && !field.ambiguous && (old?.value || '') !== (current?.value || '') && sessionFieldIndex(current?.from, current?.to, old) >= 0
      row.classList.toggle('bib-proposed', proposed); caption.classList.toggle('proposalFieldAction', proposed)
      caption.onclick = input.onclick = caption.onkeydown = null
      caption.removeAttribute('role'); caption.removeAttribute('tabindex'); caption.removeAttribute('title')
      if (proposed) {
        caption.tabIndex = 0; caption.setAttribute('role', 'button'); caption.title = t('comments.suggestMode')
        caption.onclick = input.onclick = e => {
          if (e.currentTarget === caption) e.preventDefault()
          const latest = range(parseBib(getT())[bibSelected])
          openSessionField(latest?.from, latest?.to, row, old, null, { entry: bibSelected, name: sessionName })
        }
        caption.onkeydown = e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); caption.click() } }
      }
    }
    function validation(value) {
      if (options.validate) return options.validate(value) || ''
      if (name.startsWith('$')) return ''
      let depth = 0
      for (let i = 0; i < value.length; i++) {
        if (value[i] === '\\') { i++; continue }
        if (value[i] === '{') depth++
        if (value[i] === '}') depth--
        if (depth < 0) return t('editor.fieldBracesInvalid')
      }
      return depth ? t('editor.fieldBracesInvalid') : ''
    }
    function paintNote(message = '') {
      const text = message || (disabled ? t('editor.complexValue') : '')
      note.textContent = text; note.hidden = !text; note.classList.toggle('error', !!message)
    }
    proposalPainters.push(paintProposal); paintProposal()
    row.append(caption); input.value = value; input.spellcheck = false
    if (multiline) bibFits.observe(input)
    input.readOnly = !editable || !!disabled
    input.oninput = () => {
      if (multiline) fitBibField(input)
      const latest = parseBib(getT())[bibSelected]
      if (!latest || latest.invalid) return
      const invalid = validation(input.value)
      input.setCustomValidity(invalid); input.setAttribute('aria-invalid', invalid ? 'true' : 'false'); paintNote(invalid)
      if (invalid) return
      if (options.typeSelect && !input.hidden) return
      bibEditing = true
      try { save(latest, input.value) } finally { bibEditing = false }
      bibSource = getT()
      if (options.typeSelect && BIB_COMMON_ENTRY_TYPES.includes(input.value.toLowerCase())) { bibSource = null; paintBib(); return }
      proposalPainters.forEach(paint => paint())
      const button = bibPanel.querySelectorAll('.bibList .bibEntry')[bibSelected], current = parseBib(bibSource)[bibSelected]
      if (button && current) {
        button.classList.toggle('bibEntryPending', !!proposal && sessionBibEntryPending(proposal, current))
        button.querySelector('.bibEntryKey').textContent = current.key || '@' + current.type
        button.querySelector('.bibEntryType').textContent = current.type
        const count = bibUsage.get(current.key) || 0, usage = button.querySelector('.bibEntryUsage')
        usage.textContent = count + '×'; usage.title = t('editor.citationCount', { count }); usage.classList.toggle('zero', !count)
        const title = bibField(current, 'title')?.value || current.type
        button.querySelector('.bibEntryTitle').textContent = title
        if (!button.classList.contains('bibEntryPending')) button.title = `${current.key}\n${title}`
      }
    }
    input.onchange = () => {
      if (options.typeSelect && !input.hidden) {
        const type = input.value.trim(); input.value = type
        const latest = parseBib(getT())[bibSelected]
        if (!type) { bibSource = null; paintBib(); return }
        const invalid = validation(type)
        input.setCustomValidity(invalid); input.setAttribute('aria-invalid', invalid ? 'true' : 'false'); paintNote(invalid)
        if (!invalid && latest && !latest.invalid) {
          if (type !== latest.type) { bibEditing = true; try { save(latest, type) } finally { bibEditing = false } }
          if (type !== latest.type || BIB_COMMON_ENTRY_TYPES.includes(type.toLowerCase())) { bibSource = null; paintBib() }
        }
        return
      }
      input.oninput()
      if (options.repaint && !input.validationMessage) { bibSource = null; paintBib() }
    }
    paintNote(name === '$entryKey' ? validation(value) : '')
    row.append(control, note); container.append(row)
  }
  const metadata = el('div', 'bibMetadata'); formInner.append(metadata)
  const keyFree = value => !/^[\w:.-]+$/.test(value) ? t('editor.entryKeyInvalid') : parseBib(getT()).some((x, i) => i !== bibSelected && x.key === value) ? t('common.nameExists') : ''
  field(metadata, t('editor.entryKey'), entry.key, (e, value) => {
    if (!/^[\w:.-]+$/.test(value) || parseBib(getT()).some((x, i) => i !== bibSelected && x.key === value)) return
    // Pending rows are keyed by entry key: move them along when the key changes.
    const pending = bibPending.get(e.key)
    if (pending) { bibPending.delete(e.key); bibPending.set(value, pending) }
    replaceBib(e.keyFrom, e.keyTo, value)
  }, false, false, '$entryKey', {
    validate: keyFree
  })
  field(metadata, t('editor.entryType'), entry.type, (e, value) => { if (/^[A-Za-z]\w*$/.test(value)) replaceBib(e.typeFrom, e.typeTo, value) }, false, false, '$entryType', {
    typeSelect: true, repaint: true,
    validate: value => /^[A-Za-z]\w*$/.test(value) ? '' : t('editor.entryTypeInvalid')
  })
  const mainFields = el('div', 'bibMainFields'), extraFields = el('div', 'bibExtraFields')
  const fieldControls = el('div', 'bibFieldControls'), fieldPrompt = el('div', 'bibFieldPrompt')
  function focusField(name) {
    const row = [...bibPanel.querySelectorAll('.bibField')].find(r => r.dataset.field?.toLowerCase() === name.toLowerCase())
    if (!row) return
    row.scrollIntoView({ block: 'nearest' }); row.querySelector('input, textarea')?.focus()
  }
  const addField = el('button', 'ibtn bibAddField'); addField.innerHTML = svgI('<path d="M8 3v10M3 8h10"/>')
  addField.title = t('editor.addField'); addField.setAttribute('aria-label', addField.title); addField.disabled = !editable
  addField.onclick = () => {
    const identity = bibIdentity, key = entry.key
    const takenNow = new Set([...coreNames, ...extraNames].map(bibAliasKey))
    const suggestions = [...new Set(BIB_ALL_FIELDS)].filter(name => !takenNow.has(bibAliasKey(name)))
    bibInlinePrompt(fieldPrompt, t('editor.fieldNamePh'), t('editor.addField'), 64, name => {
      if (identity !== bibIdentity || !cm.state.facet(EditorView.editable)) return
      if (!/^[A-Za-z][\w-]*$/.test(name)) { toast(t('editor.fieldNameInvalid')); return }
      const latest = parseBib(getT()).find(e => e.key === key)
      if (!latest || latest.invalid) return
      const pending = bibPending.get(key) || new Set()
      const taken = new Set([...bibCoreFields(latest), ...latest.fields.map(f => f.name), ...pending].map(bibAliasKey))
      if (taken.has(bibAliasKey(name))) { toast(t('editor.fieldExists')); focusField(name); return }
      // Keep the new row in the form only. It reaches the file once it has a value.
      pending.add(name); bibPending.set(key, pending)
      bibSource = null; paintBib(); focusField(name)
    }, suggestions)
  }
  fieldControls.append(el('span', 'bibFieldsLabel', t('editor.fields')), addField)
  coreNames.forEach(name => {
    const existing = bibField(entry, name)
    field(mainFields, labels.get(name) || name, existing?.value || '', saveField(name), BIB_TEXTAREA_FIELDS.has(name), existing && !existing.simple, name)
  })
  const deleteExtraField = name => {
    const pending = bibPending.get(entry.key)
    const wasPending = !!pending?.delete(name)
    if (pending && !pending.size) bibPending.delete(entry.key)
    const latest = parseBib(getT()).find(e => e.key === entry.key), existing = latest && bibField(latest, name)
    if (existing) replaceBib(existing.statementFrom, existing.statementTo, '')
    if (wasPending && !existing) { bibSource = null; paintBib() }
  }
  extraNames.forEach(name => {
    const existing = bibField(entry, name)
    field(extraFields, labels.get(name) || name, existing?.value || '', saveField(name), BIB_TEXTAREA_FIELDS.has(name), existing && !existing.simple, name)
    const row = extraFields.lastElementChild
    const removeField = el('button', 'ibtn bibRemoveField')
    removeField.innerHTML = svgI('<path d="M4 4l8 8M12 4l-8 8"/>')
    removeField.title = t('editor.deleteField')
    removeField.setAttribute('aria-label', t('editor.deleteField') + ': ' + (labels.get(name) || name))
    removeField.disabled = !editable
    removeField.onclick = event => { event.preventDefault(); event.stopPropagation(); deleteExtraField(name) }
    row.append(removeField)
  })
  formInner.append(fieldControls, fieldPrompt, mainFields, extraFields)
  const remove = el('button', 'btn', t('editor.deleteEntry')); remove.disabled = !editable
  remove.onclick = () => deleteBibEntry(entry)
  const footer = el('div', 'bibFooter'), asText = el('button', 'btn bibAsText', 'BibTeX')
  asText.onclick = () => { formInner.replaceChildren(); bibEntryText(formInner, entry, editable) }
  footer.append(asText, remove); formInner.append(footer)
}
function bibFace(k) { // the source whose details the tab of a .bib file shows: { entry, pdf, tab: of its PDF, name }; null for all others
  if (!k || !/\.bib$/i.test(k) || k === activeFile && bibRaw) return null
  if (!bibAlone()) return !tplName && docProject && srcProject !== docProject && projects.find(p => p.id === docProject)?.role !== 'guest' ? { entry: null, pdf: null, tab: '', name: '' } : null // its sources are not read yet
  const live = k === activeFile && bibIdentity === [docId, tplName, k].join('/'), text = live ? getT() : cachedText(k) || srcTexts.get(k)?.text || ''
  const at = live ? bibSelected : bibPicked.get(k) || 0, sig = [srcPdfRev, at, live, k === activeFile ? '' : JSON.stringify(srcTitles), text].join('|')
  if (bibFaces.get(k)?.sig !== sig) {
    const all = citeEntriesOf(text, k, true), found = all.find(e => e.at === at), before = live || found ? null : bibFaces.get(k) // while its text loads, what one knew of it
    const entry = found || before?.entry || null, pdf = found ? matchSourcePdfs(all, srcPdfs || []).map.get(found) || null : before?.pdf || null
    bibFaces.set(k, { sig, entry, pdf, tab: pdf ? '@source/' + pdf.id : '', name: entry ? !live && k !== activeFile && srcTitles[entry.key] || srcNameOf(entry) : live ? t('sources.title') : '' })
  }
  return bibFaces.get(k)
}
const bibFaces = new Map()
let bibLabels = new Map() // names of the fields as people read them
function paintBibBar() { // the bar of the paper, with the details switched on
  const face = bibFace(activeFile), old = bibBarBox.firstElementChild
  if (!face?.entry) return old?.remove()
  const { entry, pdf } = face, sig = [entry.path, entry.key, entry.at, pdf?.id, langCur, srcMayAttach(), bibAsText, !!bibDraft(entry), !!entry.wrong, bibReviewSig()].join('|')
  if (old?.dataset.sig === sig) return
  const bar = el('div', 'srcBar'), start = el('div', 'srcSizes'), end = el('div', 'srcSizes'), more = icoBtn('ibtn', ICO_MORE)
  bar.dataset.sig = sig
  more.type = 'button'; more.title = t('sources.actions'); more.setAttribute('aria-label', more.title)
  more.onclick = e => {
    e.stopPropagation()
    const now = bibFace(activeFile), link = now?.entry && srcLink(now.entry)
    if (now?.entry) window.showMenuAt(more, [...srcMenuItems(now.entry, now.pdf).filter(item => item.shows !== activeFile), ...link ? [{ sep: true }, { label: t('zotero.syncNow'), run: () => window.syncZoteroFile(docProject, activeFile) }, ...window.zoteroMenuItems(docProject, activeFile)] : []], 'right')
  }
  start.append(...bibReviewButtons())
  const ways = pdf || !srcMayAttach() || window.changeSession ? [] : srcPdfWays(entry).filter(i => !i.disabled)
  if (!entry.wrong || entry.wrong.kind === 'double') {
    const code = icoBtn('ibtn', svgI('<path d="M6 3c-1.700 0-2 .7-2 2v1.400C4 7.400 3.500 8 2.600 8 3.500 8 4 8.600 4 9.600V11c0 1.300.3 2 2 2M10 3c1.700 0 2 .7 2 2v1.400c0 1 .5 1.600 1.400 1.600-.9 0-1.400.6-1.400 1.600V11c0 1.300-.3 2-2 2"/>'))
    code.type = 'button'; code.title = 'BibTeX'; code.setAttribute('aria-label', code.title); code.setAttribute('aria-pressed', String(bibAsText || !!bibDraft(entry)))
    code.onclick = () => { if (bibDraft(entry)) return bibCm?.view.focus(); /* only the text shows what is not saved yet */ bibAsText = !bibAsText; bibSource = null; paintBib() }
    end.append(code)
  }
  if (pdf) end.append(srcDetailsButton(true, () => openSourceTab(pdf.id)))
  else if (ways.length) {
    const get = el('button', 'srcGetPdf', t('sources.addPdf'))
    get.type = 'button'; get.onclick = e => { e.stopPropagation(); ways.length > 1 ? window.showMenuAt(get, ways, 'right') : ways[0].run() }
    end.append(get)
  }
  end.append(more); const state = el('div', 'bibState'), steps = bibSteps()
  if (steps) end.prepend(steps)
  if (bibCm) state.append(bibCm.foot)
  bar.classList.add('bibBar'); bar.append(start, state, end)
  bibBarBox.replaceChildren(bar)
}
let bibAsText = false // like the details themselves: stays on from source to source
let bibGo = '' // the .bib file whose source is being opened
const bibShut = path => bibAlone() && /\.bib$/i.test(path) && bibGo !== path && !(bibPicked.has(path) && openTabs.includes(tabAbs(path))) // the file itself never opens: its sources are in their panel
async function openBibAt(path, at) { // the details of one source: the number of its entry
  bibPicked.set(path, at); bibGo = path
  try { return await switchTab(path) } finally { bibGo = '' }
}
const bibAlone = () => !tplName && !!srcProject && srcProject === docProject
async function rekeySource(key, next) { // of the open .bib file, with every citation of it in the project
  const project = docProject, path = activeFile, doc = docId
  if (!await flushTab()) throw new Error(t('nav.stale'))
  const { texts } = await api('PUT', srcUrl('keys'), { path, key, new: next })
  if (project !== docProject) return
  filesDirty = true; bibUsageAt = 0; srcCitedAt = 0; queueRender()
  if (docId === doc && activeFile === path && !liveTab(path) && !tabDirty) await loadTabTheirs(doc, path)
  srcRecent = srcRecent.map(k => k === key ? next : k)
  if (bibPending.has(key)) { bibPending.set(next, bibPending.get(key)); bibPending.delete(key); bibSource = null; paintBib() } // a field added but still empty
  if (texts) toast(t('sources.keyChanged'), null, null, 3000)
  await loadSourcePdfs(); queueSources(0)
}
async function bibSourceOf(entry) { // { found, pdf } when it is a source of the open project
  if (tplName || !entry.key) return {}
  try {
    if (srcProject && srcPdfProject !== docProject) await loadSourcePdfs()
    const all = await srcProjectEntries(), found = all.find(e => e.path === activeFile && e.key === entry.key)
    return { found, pdf: found && matchSourcePdfs(all, srcPdfs || []).map.get(found) }
  } catch { return {} }
}
async function bibEntryMenu(entry) { // what the list of sources offers for it
  const { found, pdf } = await bibSourceOf(entry), items = found ? srcMenuItems(found, pdf, true).filter(item => item.shows !== activeFile) : []
  return items.length ? items : [{ label: t('editor.deleteEntry'), icon: ICO_TRASH, danger: true, run: () => deleteBibEntry(entry) }]
}
async function deleteBibEntry(entry) { // a source goes to the trash with its PDF; other entries have none, so this asks
  const identity = bibIdentity, key = entry.key, { found, pdf } = await bibSourceOf(entry)
  if (identity !== bibIdentity) return
  if (found && srcMayAdd() && !srcLink(found)) return removeSource(found, pdf)
  if (!await ask(t('editor.deleteEntry') + ': ' + key, { noInput: true, danger: true, ok: t('common.delete') })) return
  if (identity !== bibIdentity) return
  const latest = parseBib(getT()).find(e => e.key === key)
  if (latest) { bibPending.delete(latest.key); replaceBib(latest.from, latest.to, '') }
}
function paintFileExtras() {
  const name = tplName || tabName(activeFile), ext = name.split('.').pop().toLowerCase()
  const language = tplName && ext === 'typ' ? standaloneTypst : fileLanguages[ext] || emptyFileLanguage
  if (languageComp.get(cm.state) !== language) cm.dispatch({ effects: languageComp.reconfigure(language) })
  paintBib(); syncFileToolbar(ext)
  fileStatus.hidden = !['json', 'yaml', 'yml', 'toml', 'xml', 'csl'].includes(ext) || !(docId || tplName)
  clearTimeout(validationTimer)
  if (fileStatus.hidden) return
  const source = getT(), identity = [docId, tplName, activeFile].join('/')
  validationTimer = setTimeout(() => {
    if (source !== getT() || identity !== [docId, tplName, activeFile].join('/')) return
    try {
      if (source.trim()) {
        if (ext === 'json') JSON.parse(source)
        if (ext === 'yaml' || ext === 'yml') CMV.parseYaml(source)
        if (ext === 'toml') CMV.parseToml(source)
        if (ext === 'xml' || ext === 'csl') { const doc = new DOMParser().parseFromString(source, 'application/xml'); const error = doc.querySelector('parsererror'); if (error) throw Error(error.textContent) }
      }
      fileStatus.textContent = t('editor.validData'); fileStatus.classList.remove('invalid')
    } catch (e) { fileStatus.textContent = t('editor.invalidData', { msg: e.message }); fileStatus.classList.add('invalid') }
  }, 250)
}
const bibTools = el('span', 'fmt fileTools'), bibSwitch = el('button'), bibNew = el('button'), bibLookup = el('button'), bibZoteroAdd = el('button'), bibMendeleyAdd = el('button'), bibSync = el('button'), bibZoteroMenu = el('button')
bibSwitch.onclick = () => { bibRaw = !bibRaw; bibModes.set(bibIdentity, bibRaw); bibSource = null; paintBib(); syncFileToolbar('bib') }
bibNew.onclick = () => bibAddEntry?.()
bibLookup.onclick = () => openCiteLookup()
bibZoteroAdd.onclick = () => { if (tplName) window.openZoteroBibImport?.(tplName) }
bibMendeleyAdd.onclick = () => { if (tplName) window.openZoteroBibImport?.(tplName, 'mendeley') }
bibZoteroAdd.hidden = bibMendeleyAdd.hidden = true
bibSync.onclick = () => { if (docProject && activeFile) window.syncZoteroFile?.(docProject, activeFile) }
bibZoteroMenu.onclick = e => { e.stopPropagation(); if (docProject && activeFile) window.showMenuAt(bibZoteroMenu, window.zoteroMenuItems?.(docProject, activeFile) || [], 'left') }
bibSync.hidden = bibZoteroMenu.hidden = true
bibTools.append(bibSwitch, bibNew, bibLookup, bibZoteroAdd, bibMendeleyAdd, bibSync, bibZoteroMenu); $('tools').insertBefore(bibTools, $('reviewGroup'))
const gridTools = el('span', 'fmt fileTools gridTools'), gridSwitch = el('button'), gridClear = el('button')
gridSwitch.onclick = () => { csvRaw = !csvRaw; csvSource = null; paintCsv(); if (!csvRaw) { csvWindow = ''; csvRender() } syncFileToolbar((tplName || tabName(activeFile)).split('.').pop()) }
gridClear.onmousedown = e => e.preventDefault()
gridClear.onclick = () => { if (!cm.state.facet(EditorView.editable)) return; csvClearSelection() }
gridTools.append(gridSwitch, gridClear); $('tools').insertBefore(gridTools, $('reviewGroup'))
let zoteroCutN = 0
const zoteroIcon = d => { // the plain glyph with a small red Z laid over its corner: Zotero asks third-party tools not to use its logo alone
  const id = 'zoteroCut' + ++zoteroCutN, z = 'M11,11h4l-4,4h4'
  return `<mask id="${id}"><rect width="16" height="16" fill="#fff"/><path d="${z}" stroke="#000" stroke-width="3.5"/></mask><g mask="url(#${id})">${d}</g><path class="zoteroMark" d="${z}"/>`
}
const mendeleyIcon = d => zoteroIcon(d).replaceAll('M11,11h4l-4,4h4', 'M10.500,15v-4l2.250,2.500l2.250,-2.500v4').replace('"zoteroMark"', '"mendeleyMark"')
const TOOL_ICONS = {
  source: '<path d="M5 4L1 8l4 4M11 4l4 4-4 4M9 2L7 14"/>',
  cells: '<rect x="2" y="2" width="12" height="12" rx="1"/><path d="M2 6h12M2 10h12M6 2v12M10 2v12"/>',
  entries: '<path d="M5 4h9M5 8h9M5 12h9M2 4h.1M2 8h.1M2 12h.1"/>',
  new: '<path d="M8 3v10M3 8h10"/>',
  lookup: CITE_LOOKUP_ICON,
  clear: '<path d="M6 3l7 7-3 3H6L2 9zM6 13h8"/>',
  get zotero() { return zoteroIcon('<path d="M8 3v10M3 8h10"/>') },
  get sync() { return zoteroIcon('<path class="zoteroSpin" d="M13 8a5 5 0 0 1-8.5 3.5M3 8a5 5 0 0 1 8.5-3.5M12 2.5v3h-3M4 13.5v-3h3"/>') },
  get zoteroMenu() { return zoteroIcon('<path d="M2.5 4h11M2.5 8h11M2.5 12h6"/>') },
  get mendeley() { return mendeleyIcon('<path d="M8 3v10M3 8h10"/>') },
  get mendeleySync() { return mendeleyIcon('<path class="zoteroSpin" d="M13 8a5 5 0 0 1-8.5 3.5M3 8a5 5 0 0 1 8.5-3.5M12 2.5v3h-3M4 13.5v-3h3"/>') },
  get mendeleyMenu() { return mendeleyIcon('<path d="M2.5 4h11M2.5 8h11M2.5 12h6"/>') }
}
function toolIcon(button, key, icon) {
  if (button.dataset.icon !== icon) { button.innerHTML = svgI(TOOL_ICONS[icon]); button.dataset.icon = icon }
  const label = t(key); button.title = label; button.setAttribute('aria-label', label)
}
function syncFileToolbar(ext) {
  const typst = ext === 'typ', bib = ext === 'bib', grid = ['csv', 'tsv'].includes(ext), editable = cm.state.facet(EditorView.editable)
  for (const group of $('tools').querySelectorAll('.fmt')) {
    if (group.classList.contains('fileTools')) { group.hidden = group.classList.contains('gridTools') ? !grid : !bib; continue }
    const formatting = group.querySelector('[data-fmt]')
    group.classList.toggle('type-hidden', !!formatting && !typst)
  }
  for (const id of ['insertMore', 'imgBtn', 'mediaBtn', 'tplBtn', 'symBtn', 'colWrap', 'citeLibrary']) $(id)?.classList.toggle('type-hidden', !typst)
  $('cNew').classList.toggle('type-hidden', !typst && (mainThreads === null || (bib && !bibRaw) || (grid && !csvRaw))) // any live text file takes comments, but they anchor to source lines: not from the table or entry view
  $('histBtn').classList.toggle('type-hidden', !docId || !!tplName)
  if (docId && !openedTrashed) $('histBtn').style.display = ''
  updateFileView()
  $('fmtDoc')?.classList.toggle('type-hidden', !['typ', 'json'].includes(ext))
  $('tools').dataset.format = ext
  toolIcon(gridSwitch, csvRaw ? 'editor.cells' : 'editor.source', csvRaw ? 'cells' : 'source')
  toolIcon(gridClear, 'editor.clearCell', 'clear'); gridClear.disabled = !editable; gridClear.hidden = csvRaw
  toolIcon(bibSwitch, bibRaw ? 'editor.entries' : 'editor.source', bibRaw ? 'entries' : 'source')
  const alone = bib && bibAlone() // sources are added in their panel; the text of the file only shows for a comment between them
  bibSwitch.hidden = alone && !bibRaw && !bibLostEntries(); bibNew.hidden = alone
  toolIcon(bibNew, 'editor.newEntry', 'new'); bibNew.disabled = !editable
  const projectBib = bib && !tplName && !!docProject && !!activeFile && !window.changeSession // Zotero writes go live, past a change package
  const zlink = projectBib ? window.projectZoteroLink?.(docProject, activeFile) : null
  bibZoteroAdd.hidden = !(bib && tplName)
  if (!bibZoteroAdd.hidden) {
    toolIcon(bibZoteroAdd, 'zotero.importCitation', 'zotero')
    bibZoteroAdd.disabled = !editable
  }
  bibMendeleyAdd.hidden = bibZoteroAdd.hidden || !mendeleyOn
  if (!bibMendeleyAdd.hidden) { toolIcon(bibMendeleyAdd, 'mendeley.importCitation', 'mendeley'); bibMendeleyAdd.disabled = !editable }
  toolIcon(bibLookup, 'cite.title', 'lookup'); bibLookup.disabled = !editable; bibLookup.hidden = alone || !tplName && !!window.projectZoteroLink?.(docProject, activeFile)
  bibSync.hidden = bibZoteroMenu.hidden = !zlink
  if (zlink) {
    const busy = !!window.isZoteroSyncing?.(docProject, activeFile)
    const from = bibFrom(zlink), icon = from === 'mendeley' ? 'mendeleySync' : 'sync'
    if (bibSync.dataset.icon !== icon) { bibSync.innerHTML = svgI(TOOL_ICONS[icon]); bibSync.dataset.icon = icon }
    const label = busy ? bibText(from, 'zotero.syncing') : t('zotero.syncNow') + ' · ' + (window.zoteroLinkTitle?.(zlink) || '')
    bibSync.title = label; bibSync.setAttribute('aria-label', label)
    bibSync.disabled = !editable || busy
    toolIcon(bibZoteroMenu, from === 'mendeley' ? 'mendeley.toolbarMenu' : 'zotero.toolbarMenu', from + 'Menu'); bibZoteroMenu.setAttribute('aria-haspopup', 'menu'); bibZoteroMenu.disabled = !editable
    bibSync.classList.toggle('spinning', busy)
    bibSync.classList.toggle('warn', !busy && !!zlink.last_error)
  } else {
    bibSync.classList.remove('spinning', 'warn')
  }
  const last = $('tools').querySelector('.fmt.last'); last.classList.toggle('type-hidden', ![...last.children].some(b => b.id !== 'fmtDoc' && !b.hidden && !b.classList.contains('type-hidden') && b.style.display !== 'none'))
}
window.paintFileExtras = paintFileExtras
window.syncZoteroToolbarState = () => syncFileToolbar((tplName || tabName(activeFile)).split('.').pop().toLowerCase())
window.bibFollowCursor = () => { // a click on an entry in the preview shows that source
  if (bibRaw || bibPanel.hidden) return
  const at = cm.state.selection.main.head, idx = parseBib(getT()).findIndex(e => e.from <= at && at <= e.to)
  if (idx < 0 || idx === bibSelected) return
  bibSelected = idx; bibSource = null; paintBib(); if (srcOn) paintSources()
}
window.refreshBibAfterSync = (selectKey = '', at = -1) => { // at: its place in the file, when the key stands there twice
  bibUsageAt = 0
  if (selectKey) {
    const entries = parseBib(getT()), idx = entries[at]?.key === selectKey ? at : entries.findIndex(e => e.key === selectKey)
    if (idx >= 0) bibSelected = idx
  }
  bibSource = null
  paintBib()
  window.syncZoteroToolbarState?.()
  if (srcOn) paintSources() // marks the row of the entry
}
const bibShown = () => bibAlone() && !bibRaw && /\.bib$/i.test(activeFile) ? activeFile + '|' + bibSelected : ''
new MutationObserver(() => { paintCsv(); paintFileExtras() }).observe($('tabs'), { childList: true })
new MutationObserver(() => { paintCsv(); paintFileExtras() }).observe($('title'), { childList: true })
new MutationObserver(() => { paintCsv(); paintFileExtras() }).observe(cm.contentDOM, { attributes: true, attributeFilter: ['contenteditable'] })
paintFileExtras()
