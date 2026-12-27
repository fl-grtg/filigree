// The details of a source: a table with one row for each field, edited where it stands.
const BIB_KIND = {
  article: 'sources.kindArticle', book: 'sources.kindBook', mvbook: 'sources.kindBook', inbook: 'sources.kindChapter', bookinbook: 'sources.kindChapter',
  incollection: 'sources.kindEssay', inproceedings: 'sources.kindTalk', conference: 'sources.kindTalk', proceedings: 'sources.kindProceedings', mvproceedings: 'sources.kindProceedings',
  collection: 'sources.kindCollection', mvcollection: 'sources.kindCollection', thesis: 'sources.kindThesis', report: 'sources.kindReport', techreport: 'sources.kindReport',
  online: 'sources.kindWeb', electronic: 'sources.kindWeb', www: 'sources.kindWeb', manual: 'sources.kindManual', software: 'sources.kindSoftware',
  dataset: 'sources.kindData', patent: 'sources.kindPatent', periodical: 'sources.kindIssue', unpublished: 'sources.kindDraft', misc: 'sources.kindOther'
}
const BIB_KINDS = ['article', 'book', 'inbook', 'incollection', 'inproceedings', 'thesis', 'report', 'online', 'dataset', 'software', 'misc'] // offered; the others are written as BibTeX
const BIB_WHERE = ['journaltitle', 'booktitle', 'series', 'volume', 'number', 'issue', 'edition', 'version', 'publisher', 'institution', 'organization', 'howpublished', 'location', 'year', 'chapter', 'pages'] // in this order
const BIB_REST = ['editor', 'venue', 'type', 'holder', 'volumes', 'pagetotal', 'isbn', 'issn', 'entryset', 'note']
const BIB_ONLINE = ['doi', 'url', 'urldate']
let bibDown = false // the pointer marks text: what it reads stays until it is up
bibPanel.addEventListener('pointerdown', () => { bibDown = true }, true)
for (const end of ['pointerup', 'pointercancel']) addEventListener(end, () => setTimeout(() => { bibDown = false }), true)
let bibLate = false // someone else changed the file while a piece was being edited
const bibHeld = () => { const a = document.activeElement; return a?.classList.contains('bibPiece') && bibPanel.contains(a) ? a : null }
const bibNaming = () => !!bibPanel.querySelector('.bibOwnName') // a field of one's own gets its name
const bibKindName = type => { const lower = type.toLowerCase(), key = BIB_KIND[lower] || BIB_TYPE_DESC_KEYS[lower]; return key ? t(key) : type }
function bibPeople(raw) { // the names of a field, each as written and as people read it
  const all = zoteroSplitTop(raw, ' and ').map(s => s.trim()).filter(Boolean), more = /^others$/i.test(all.at(-1) || '')
  return { more, list: (more ? all.slice(0, -1) : all).map(raw => {
    const parts = zoteroSplitTop(raw, ',').map(srcPlain)
    return { raw, text: zoteroOuterBraced(raw) ? srcPlain(raw) : parts.length > 2 ? [parts[2], parts[0], parts[1]].join(' ') : parts.reverse().join(' ').trim() }
  }) }
}
function bibNames({ list, more }) { // Ann Hill, Bo Moor and Kim Lee
  const names = list.map(n => n.text)
  return more ? t('sources.etAl', { name: names.join(', ') }) : new Intl.ListFormat(langCur, { type: 'conjunction' }).format(names)
}
function bibDay(raw) { // 2024-05-01 as people write it
  const m = /^(\d{4})-(\d\d)(?:-(\d\d))?$/.exec(raw), day = m && new Date(+m[1], m[2] - 1, +(m[3] || 1))
  return day && !isNaN(day) ? day.toLocaleDateString(langCur, { year: 'numeric', month: 'long', ...m[3] && { day: 'numeric' } }) : srcPlain(raw)
}
const bibKeyWrong = (e, key) => e.detail?.code === 'key_used' ? t('sources.keyUsed') : e.detail?.code === 'key_twice' ? t('sources.keyTwice', { key }) : e.message // why the key stays as it was
function bibCaret(read, at, raw, people) { // where the cursor stands once the text shows as it is written
  if (people) return bibPersons(raw, read).find(p => p.end >= at)?.to ?? raw.length
  const letters = text => (text.match(/[\p{L}\p{N}]/gu) || []).length, n = letters(read.slice(0, at))
  if (at >= read.length) return raw.length
  let i = 0
  while (i < raw.length && letters(raw.slice(0, i)) < n) i++
  return i
}
function bibBraces(value) {
  let depth = 0
  for (let i = 0; i < value.length; i++) {
    if (value[i] === '\\') { i++; continue }
    if (value[i] === '{') depth++
    if (value[i] === '}' && --depth < 0) break
  }
  return depth ? t('editor.fieldBracesInvalid') : ''
}
function bibSheet(host, entry, editable, labels, saveField) {
  const sheet = el('div', 'bibSheet'), said = el('p', 'bibWrong'), pending = bibPending.get(entry.key) || new Set(), at = bibSelected, home = bibIdentity
  const now = () => { const e = home === bibIdentity && at === bibSelected && parseBib(getT())[at]; return e && !e.invalid && e.key === entry.key ? e : null }
  said.setAttribute('role', 'status')
  const again = () => { bibSource = null; paintBib() }
  // One piece of text. `show` is how it reads, `raw` how it is written: that is what one edits
  const piece = (cls, label, raw, show, save, wrong = () => '', people = false) => {
    const node = el('span', 'bibPiece ' + cls); let was = raw
    node.textContent = show(raw); node.dataset.empty = node.dataset.hint = label; node.bibShow = show
    if (!editable || !save) return node
    node.contentEditable = 'plaintext-only'
    if (node.contentEditable !== 'plaintext-only') node.contentEditable = 'true'
    node.spellcheck = false; node.setAttribute('role', 'textbox'); node.setAttribute('aria-label', label); node.dataset.gramm = 'false'
    const typed = () => node.textContent.replace(/\s+/g, ' ').trim()
    const flag = message => { said.textContent = message; node.classList.toggle('wrong', !!message); node.setAttribute('aria-invalid', String(!!message)) }
    node.onfocus = () => {
      bibTouched = node
      if (node.classList.contains('wrong') || node.textContent === was) return
      node.bibReading = true // one is in it, and it still shows how it reads
      if (bibDown) return addEventListener('pointerup', () => setTimeout(() => { if (node.bibReading && getSelection().isCollapsed) write(true) }), { once: true })
      write()
    }
    const write = (now = false) => { // from here on it shows what the file says
      node.bibReading = false
      if (bibHeld() !== node) return
      const s = getSelection(), read = node.textContent, at = bibDown || now ? bibCaret(read, s.anchorNode === node.firstChild ? s.anchorOffset : read.length, was, people) : was.length
      node.textContent = was; paintBibMarks()
      const end = () => { if (bibHeld() === node && node.firstChild) getSelection().collapse(node.firstChild, Math.min(at, was.length)) }
      end(); if (!now) requestAnimationFrame(end)
    }
    node.onbeforeinput = e => { // the marked words are the same ones in what the file says
      if (!node.bibReading) return
      e.preventDefault()
      const said = getSelection().toString(), all = said.length >= node.textContent.length, name = people && bibPeople(was).list.find(p => p.text === said)?.raw
      const part = all ? was : was.includes(said) ? said : name, text = e.data ?? e.dataTransfer?.getData('text/plain')
      write(true)
      if (said) {
        if (!part) return
        const at = was.indexOf(part), words = node.firstChild
        getSelection().setBaseAndExtent(words, at, words, at + part.length)
      }
      if (text) document.execCommand('insertText', false, text); else if (/^delete/.test(e.inputType)) document.execCommand('delete')
    }
    node.oninput = () => { if (node.bibReading) return write(); if (!node.textContent) node.replaceChildren(); flag(wrong(typed())); if (popAnchor != null) closePop(true); /* the card would cover the next fields */ paintBibMarks() }
    node.onkeydown = e => {
      if (e.isComposing) return
      if (e.key === 'Enter') { e.preventDefault(); node.blur() }
      else if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); node.textContent = was; flag(''); node.blur() }
    }
    node.onblur = () => {
      if (!node.isConnected) return
      if (node.bibReading) { node.bibReading = false; return }
      const next = typed(), bad = next === was ? '' : wrong(next)
      flag(bad)
      if (bad) return
      if (next !== was) {
        bibEditing = true
        try { save(next) } finally { bibEditing = false }
        was = next; if (!bibLate) bibSource = getT()
        paintTabs(); paintBibBar()
      }
      node.textContent = show(was); paintBibMarks()
      if (!was && node.dataset.field) bibPending.get(entry.key)?.delete(nameOf(node.dataset.field))
      if (!was && node.closest('.bibRest') && node.dataset.field !== 'author' && !usual.has(node.dataset.field)) bibLate = true // its row goes
      if (bibLate) setTimeout(() => { if (!bibHeld() && !bibNaming()) again() }, 200) // after the click that ended it
    }
    return node
  }
  const nameOf = name => bibResolveName(entry, name), rawOf = name => bibField(entry, nameOf(name))?.value || ''
  const before = bibBefore(entry) // in a proposal: also what it takes away
  const has = name => !!rawOf(name) || !!before?.fields.some(f => bibAliasKey(f.name) === bibAliasKey(name)) || [...pending].some(p => bibAliasKey(p) === bibAliasKey(name))
  const fieldPiece = (name, cls = '') => {
    const real = nameOf(name), found = bibField(entry, real), people = /^(author|editor)$/.test(name)
    const raw = found?.value || '' // one edits what the file says
    const show = people ? value => value && bibNames(bibPeople(value)) : name === 'pages' ? value => srcPlain(value).replace(/\s*--+\s*/g, '–') : /date$|^year$/.test(name) ? bibDay : srcPlain
    const save = value => {
      const e = now(), twins = srcTwins(entry), text = BIB_VERBATIM.test(name) ? value : bibTexSafe(value) // before it changes: title and DOI tell which entries are one work
      if (e) saveField(real)(e, text)
      bibPending.get(entry.key)?.delete(real)
      if (name === 'title') titleTwins(twins, value); else fieldTwins(twins, real, text)
    }
    const node = piece(cls, labels.get(real) || real, raw, show, found && !found.simple ? null : save, bibBraces, people)
    node.dataset.field = name
    if (name !== 'title') node.dataset.hint = t('sources.fieldEmpty') // its name stands beside it
    if (found && !found.simple) node.title = t('editor.complexValue')
    return node
  }
  const usual = new Set(editable ? bibCoreFields(entry).map(bibAliasKey) : []), known = new Set([...BIB_WHERE, ...BIB_REST, ...BIB_ONLINE]), shows = name => has(name) || usual.has(name) // what a work of this kind usually has stands there as a blank to fill in
  const part = (name, cls) => {
    const box = el('p', 'bibPart')
    box.append(el('span', 'bibName', labels.get(nameOf(name)) || name), fieldPiece(name, cls))
    return box
  }
  const kind = el('button', 'bibKind', bibKindName(entry.type)); kind.type = 'button'; kind.disabled = !editable && !(before && before.type !== entry.type); kind.title = t('editor.entryType')
  kind.insertAdjacentHTML('beforeend', svgI('<path d="M5 6.500l3 3 3-3"/>'))
  kind.onclick = e => {
    e.stopPropagation()
    const changed = kind.classList.contains('bib-proposed')
    if (changed && !editable) return openBibChange(kind)
    window.showMenuAt(kind, BIB_KINDS.map(type => ({ label: bibKindName(type), checked: type === entry.type.toLowerCase(), run: () => {
      const latest = now()
      if (latest && type !== latest.type.toLowerCase()) { const twins = srcTwins(entry); replaceBib(latest.typeFrom, latest.typeTo, type); again(); fieldTwins(twins, '', type) }
    } })).concat(changed ? [{ sep: true }, { label: t('comments.suggestionpending') + ' …', run: () => openBibChange(kind) }] : []), 'left')
  }
  const title = el('h2', 'bibTitle'), names = el('p', 'bibPart bibNames'), rest = el('div', 'bibRest'), foot = el('div', 'bibFoot')
  title.append(fieldPiece('title')); names.append(el('span', 'bibName', labels.get('author')), fieldPiece('author'))
  const row = (label, button) => { const box = el('div', 'bibRow'); box.append(el('span', 'bibName', label), button); box.onclick = e => { if (!button.contains(e.target)) { e.stopPropagation(); button.click() } }; return box }
  const online = []
  const doi = zoteroNormDoi(srcPlain(rawOf('doi')))
  for (const name of BIB_ONLINE) {
    if (!shows(name) || name === 'url' && doi && srcPlain(rawOf('url')).toLowerCase().includes(doi)) continue // the same address twice
    const line = part(name), href = name === 'urldate' ? '' : name === 'doi' ? doi && 'https://doi.org/' + doi : srcPlain(rawOf(name))
    if (/^https?:\/\//i.test(href)) {
      const go = el('a', 'bibOpen'); go.href = href; go.target = '_blank'; go.rel = 'noopener noreferrer'; go.title = href; go.setAttribute('aria-label', href)
      go.innerHTML = svgI('<path d="M6 4.500h5.500V10M11.500 4.500l-7 7"/>')
      line.append(go)
    }
    online.push(line)
  }
  const extra = [...new Set([...entry.fields.map(f => f.name), ...pending, ...bibChangedExtra(entry, before, known)])].filter(name => !['title', 'author', ...known].some(k => bibAliasKey(k) === bibAliasKey(name)))
  const twin = parseBib(getT()).some((x, i) => i !== bibSelected && x.key === entry.key), key = el('p', 'bibPart bibKey'), keyBox = el('span')
  key.append(el('span', 'bibName', t('editor.entryKey')), keyBox)
  keyBox.append('@', piece('', t('editor.entryKey'), entry.key, x => x, value => {
    const latest = now()
    if (twin || window.changeSession) { if (latest) replaceBib(latest.keyFrom, latest.keyTo, value); return setTimeout(again) }
    rekeySource(entry.key, value).then(again, e => { again(); const line = bibPanel.querySelector('.bibSheet .bibWrong'); if (line) line.textContent = bibKeyWrong(e, entry.key) }) // every citation follows
  }, value => !/^[\w:.-]+$/.test(value) ? t('editor.entryKeyInvalid') : parseBib(getT()).some((x, i) => i !== bibSelected && x.key === value) ? t('common.nameExists') : ''))
  const cited = el('button', 'bibCited'); cited.type = 'button'; cited.dataset.key = entry.key; cited.onclick = () => projectTools('citations', entry.key)
  const add = el('button', 'bibMore'); add.type = 'button'; add.append(t('sources.moreFields')); add.title = t('editor.addField'); add.hidden = !editable
  add.onclick = e => {
    e.stopPropagation()
    const offer = [...new Set(BIB_MORE_FIELDS.map(bibAliasKey))].filter(name => known.has(name) && !shows(name))
    window.showMenuAt(add, [...offer.map(name => ({ label: labels.get(name), run: () => addField(name) })), ...offer.length ? [{ sep: true }] : [], { label: t('sources.ownField'), run: () => requestAnimationFrame(askField) }], 'left')
  }
  const addField = name => {
    if (!has(name) && !usual.has(name)) { pending.add(name); bibPending.set(entry.key, pending); again() }
    bibPanel.querySelector(`.bibPiece[data-field="${CSS.escape(name)}"]`)?.focus()
  }
  const askField = () => { // the name of a field of one's own; its value comes next
    const inp = el('input', 'bibOwnName'); let done = false
    inp.maxLength = 64; inp.placeholder = t('sources.fieldName'); inp.setAttribute('aria-label', inp.placeholder); inp.spellcheck = false
    const close = () => { done = true; inp.remove(); add.hidden = false; said.textContent = ''; if (bibLate) setTimeout(() => { if (!bibHeld()) again() }, 200) }
    const take = () => {
      const typed = inp.value.trim(), lower = typed.toLowerCase(), name = [...labels].find(([key, label]) => key === lower || label.toLowerCase() === lower)?.[0] || typed.replace(/\s+/g, '-')
      if (!typed) return close()
      if (!/^[A-Za-z][\w-]*$/.test(name)) { said.textContent = t('editor.fieldNameInvalid'); return }
      const alias = bibAliasKey(name), real = ['title', 'author', ...known].includes(alias) ? alias : bibField(entry, name)?.name || name
      close(); addField(real)
    }
    inp.oninput = () => { said.textContent = '' }
    inp.onkeydown = e => {
      if (e.isComposing) return
      if (e.key === 'Enter') { e.preventDefault(); take() } else if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); close(); add.focus() }
    }
    inp.onblur = () => { if (!done && inp.isConnected && !inp.value.trim()) close() }
    add.hidden = true; add.after(inp); inp.focus()
  }
  const file = el('button', 'bibFile'); file.type = 'button'; file.dataset.key = entry.key; file.dataset.path = activeFile
  file.onclick = e => { e.stopPropagation(); openBibFiles(file) }
  rest.append(row(t('editor.entryType'), kind), key, row(t('sources.file'), file), names,
    ...[...BIB_WHERE, ...BIB_REST].filter(shows).map(name => part(name, /^(journal|book)title$/.test(name) ? 'bibIn' : '')), ...online, ...extra.map(name => part(name)))
  foot.append(add, cited)
  sheet.classList.toggle('edits', editable)
  sheet.onmousedown = e => { // the ground around a text belongs to it
    const field = e.target.closest('.bibPart, .bibTitle'), node = field?.querySelector('.bibPiece[contenteditable]')
    if (!node || e.target === node || node.contains(e.target) || e.target.closest('a, button')) return
    e.preventDefault(); node.focus(); const s = getSelection(); s.selectAllChildren(node); s.collapseToEnd()
  }
  sheet.append(title, rest, foot, said); host.append(sheet)
  paintBibFiles(editable)
  paintBibCited()
  paintBibNotes()
}
function paintBibCited() {
  const node = bibPanel.querySelector('.bibCited'), n = node && bibUsage.get(node.dataset.key) || 0
  if (!node) return
  node.textContent = n ? t('sources.citedTimes', { n }) : t('sources.notCited'); node.disabled = !n || !window.navAvailable('citations')
}
// A source may stand in several .bib files, as every document reads its own. At least one keeps it.
const bibFilesOf = button => { const mine = srcEntries?.find(e => e.path === button.dataset.path && e.key === button.dataset.key); return mine ? srcSiblings(mine) : [{ path: button.dataset.path, key: button.dataset.key }] }
function paintBibFiles(editable = bibEditable) {
  const button = bibPanel.querySelector('.bibFile')
  if (!button) return
  const paths = bibFilesOf(button).map(e => e.path).sort((a, b) => a.localeCompare(b)), text = paths.join(', ')
  button.disabled = !editable || !!window.changeSession || !srcMayAdd() || !srcBibs().includes(button.dataset.path) || srcBibs().length < 2
  button.title = button.disabled ? text : t('sources.chooseFiles')
  if (button.textContent !== text) { button.textContent = text; button.insertAdjacentHTML('beforeend', svgI('<path d="M5 6.500l3 3 3-3"/>')) }
}
function openBibFiles(button) { // it takes effect once the menu closes, so changing from one file to another is a move
  const entries = bibFilesOf(button), before = entries.map(e => e.path), on = new Set(before), menu = el('aside', 'panelMenu bibFiles'), box = el('div', 'panelOptions')
  const free = srcBibs(), paths = [...new Set([...before, ...free])].sort((a, b) => a.localeCompare(b)), project = docProject
  const rows = paths.map(path => { const b = filterOption(el('span', 'reviewName', path)); b.title = path; b.onclick = () => { if (!on.delete(path)) on.add(path); paint() }; box.append(b); return [path, b] })
  const paint = () => { for (const [path, b] of rows) { b.setAttribute('aria-pressed', String(on.has(path))); b.disabled = !free.includes(path) || on.size === 1 && on.has(path) } }
  menu.popover = 'auto'; menu.setAttribute('role', 'dialog'); menu.setAttribute('aria-label', t('sources.chooseFiles')); menu.append(box); document.body.append(menu); paint()
  menu.ontoggle = e => {
    if (e.newState === 'open') return
    menu.remove(); button.setAttribute('aria-expanded', 'false')
    if (project === docProject && (on.size !== before.length || before.some(p => !on.has(p)))) setSourceFiles(entries, [...on])
  }
  menu.showPopover(); button.setAttribute('aria-expanded', 'true')
  const r = button.getBoundingClientRect(), under = r.bottom + 5 + menu.offsetHeight <= innerHeight - 8
  menu.style.left = Math.max(8, Math.min(r.left, innerWidth - menu.offsetWidth - 8)) + 'px'; menu.style.top = Math.max(8, under ? r.bottom + 5 : r.top - menu.offsetHeight - 5) + 'px'
  rows.find(([, b]) => !b.disabled)?.[1].focus({ preventScroll: true })
}
