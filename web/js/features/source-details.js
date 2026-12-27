// The details of a source: they read like an entry of a bibliography, and every piece of it is edited where it stands.
const BIB_KIND = {
  article: 'sources.kindArticle', book: 'sources.kindBook', mvbook: 'sources.kindBook', inbook: 'sources.kindChapter', bookinbook: 'sources.kindChapter',
  incollection: 'sources.kindEssay', inproceedings: 'sources.kindTalk', conference: 'sources.kindTalk', proceedings: 'sources.kindProceedings', mvproceedings: 'sources.kindProceedings',
  collection: 'sources.kindCollection', mvcollection: 'sources.kindCollection', thesis: 'sources.kindThesis', report: 'sources.kindReport', techreport: 'sources.kindReport',
  online: 'sources.kindWeb', electronic: 'sources.kindWeb', www: 'sources.kindWeb', manual: 'sources.kindManual', software: 'sources.kindSoftware',
  dataset: 'sources.kindData', patent: 'sources.kindPatent', periodical: 'sources.kindIssue', unpublished: 'sources.kindDraft', misc: 'sources.kindOther'
}
const BIB_KINDS = ['article', 'book', 'inbook', 'incollection', 'inproceedings', 'thesis', 'report', 'online', 'dataset', 'software', 'misc'] // offered; the others are written as BibTeX
const BIB_WHERE = ['journaltitle', 'booktitle', 'series', 'volume', 'number', 'issue', 'edition', 'version', 'publisher', 'institution', 'organization', 'howpublished', 'location', 'year', 'chapter', 'pages'] // the line below the names, in this order
const BIB_NAMED = new Set(['series', 'volume', 'number', 'issue', 'edition', 'version', 'chapter', 'pages']) // a bare number says nothing
const BIB_REST = ['editor', 'venue', 'type', 'holder', 'volumes', 'pagetotal', 'isbn', 'issn', 'urldate', 'entryset', 'note']
let bibLate = false // someone else changed the file while a piece was being edited
const bibHeld = () => { const a = document.activeElement; return a?.classList.contains('bibPiece') && bibPanel.contains(a) ? a : null }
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
  const piece = (cls, label, raw, show, save, wrong = () => '') => {
    const node = el('span', 'bibPiece ' + cls); let was = raw
    node.textContent = show(raw); node.dataset.empty = label
    if (!editable || !save) return node
    node.contentEditable = 'plaintext-only'
    if (node.contentEditable !== 'plaintext-only') node.contentEditable = 'true'
    node.spellcheck = false; node.setAttribute('role', 'textbox'); node.setAttribute('aria-label', label); node.dataset.gramm = 'false'
    const typed = () => node.textContent.replace(/\s+/g, ' ').trim()
    const flag = message => { said.textContent = message; node.classList.toggle('wrong', !!message); node.setAttribute('aria-invalid', String(!!message)) }
    node.onfocus = () => {
      if (node.classList.contains('wrong') || node.textContent === was) return
      node.textContent = was
      requestAnimationFrame(() => { if (bibHeld() === node) { const s = getSelection(); s.selectAllChildren(node); s.collapseToEnd() } })
    }
    node.oninput = () => { if (!node.textContent) node.replaceChildren(); flag(wrong(typed())) }
    node.onkeydown = e => {
      if (e.isComposing) return
      if (e.key === 'Enter') { e.preventDefault(); node.blur() }
      else if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); node.textContent = was; flag(''); node.blur() }
    }
    node.onblur = () => {
      if (!node.isConnected) return
      const next = typed(), bad = next === was ? '' : wrong(next)
      flag(bad)
      if (bad) return
      if (next !== was) {
        bibEditing = true
        try { save(next) } finally { bibEditing = false }
        was = next; if (!bibLate) bibSource = getT()
        paintTabs(); paintBibBar()
      }
      node.textContent = show(was)
      if (!was && node.dataset.field) bibPending.get(entry.key)?.delete(nameOf(node.dataset.field))
      if (node.closest('.bibBlanks') ? was : !was && node.closest('.bibWhere, .bibRest')) bibLate = true // it belongs to the other group now
      if (bibLate) setTimeout(() => { if (!bibHeld()) again() }, 200) // after the click that ended it
    }
    return node
  }
  const nameOf = name => bibResolveName(entry, name), rawOf = name => bibField(entry, nameOf(name))?.value || ''
  const has = name => !!rawOf(name) || [...pending].some(p => bibAliasKey(p) === bibAliasKey(name))
  const fieldPiece = (name, cls = '') => {
    const real = nameOf(name), found = bibField(entry, real), people = /^(author|editor)$/.test(name)
    const raw = found?.value || '' // one edits what the file says
    const show = people ? value => value && bibNames(bibPeople(value)) : name === 'pages' ? value => srcPlain(value).replace(/\s*--+\s*/g, '–') : /date$|^year$/.test(name) ? bibDay : srcPlain
    const save = value => {
      const e = now(), twins = name === 'title' ? srcTwins(entry) : [] // before the title changes: it tells which entries are one work
      if (e) saveField(real)(e, BIB_VERBATIM.test(name) ? value : bibTexSafe(value))
      bibPending.get(entry.key)?.delete(real)
      if (name === 'title') titleTwins(twins, value)
    }
    const node = piece(cls, labels.get(real) || real, raw, show, found && !found.simple ? null : save, bibBraces)
    node.dataset.field = name
    if (found && !found.simple) node.title = t('editor.complexValue')
    return node
  }
  const usual = new Set(editable ? bibCoreFields(entry).map(bibAliasKey) : []), known = new Set([...BIB_WHERE, ...BIB_REST, 'doi', 'url']), shows = name => has(name) || usual.has(name) // what a work of this kind usually has stands there as a blank to fill in
  const part = (tag, name, named, cls) => { // with its label where the text alone would say too little
    const box = el(tag, 'bibPart')
    if (named) box.append(el('span', 'bibName', labels.get(nameOf(name)) || name))
    box.append(fieldPiece(name, cls)); box.classList.toggle('named', !!named); box.classList.toggle('bibUsual', usual.has(name))
    return box
  }
  const kind = el('button', 'bibKind', bibKindName(entry.type)); kind.type = 'button'; kind.disabled = !editable; kind.title = t('editor.entryType')
  kind.insertAdjacentHTML('beforeend', svgI('<path d="M5 6.500l3 3 3-3"/>'))
  kind.onclick = e => {
    e.stopPropagation()
    window.showMenuAt(kind, BIB_KINDS.map(type => ({ label: bibKindName(type), checked: type === entry.type.toLowerCase(), run: () => {
      const latest = now()
      if (latest && type !== latest.type.toLowerCase()) { replaceBib(latest.typeFrom, latest.typeTo, type); again() }
    } })), 'left')
  }
  const title = el('h2', 'bibTitle'), names = el('p', 'bibNames'), where = el('p', 'bibWhere'), rest = el('div', 'bibRest'), foot = el('div', 'bibFoot')
  title.append(fieldPiece('title')); names.append(fieldPiece('author'))
  where.append(...BIB_WHERE.filter(has).map(name => part('span', name, BIB_NAMED.has(name), /^(journal|book)title$/.test(name) ? 'bibIn' : '')))
  const doi = zoteroNormDoi(srcPlain(rawOf('doi')))
  for (const name of ['doi', 'url']) {
    if (!has(name) || name === 'url' && doi && srcPlain(rawOf('url')).toLowerCase().includes(doi)) continue // the same address twice
    const line = part('p', name), href = name === 'doi' ? doi && 'https://doi.org/' + doi : srcPlain(rawOf(name))
    if (/^https?:\/\//i.test(href)) {
      const go = el('a', 'bibOpen'); go.href = href; go.target = '_blank'; go.rel = 'noopener noreferrer'; go.title = href; go.setAttribute('aria-label', href)
      go.innerHTML = svgI('<path d="M6 4.500h5.500V10M11.500 4.500l-7 7"/>')
      line.append(go)
    }
    rest.append(line)
  }
  rest.append(...BIB_REST.filter(has).map(name => part('p', name, true)))
  const blanks = el('div', 'bibBlanks')
  blanks.append(...[...BIB_WHERE, 'doi', 'url', ...BIB_REST].filter(name => usual.has(name) && !has(name)).map(name => part('span', name, BIB_NAMED.has(name) || BIB_REST.includes(name), /^(journal|book)title$/.test(name) ? 'bibIn' : '')))
  const twin = parseBib(getT()).some((x, i) => i !== bibSelected && x.key === entry.key), key = el('span', 'bibPart bibKey')
  key.append('@', piece('', t('editor.entryKey'), entry.key, x => x, value => {
    const latest = now()
    if (twin) { if (latest) replaceBib(latest.keyFrom, latest.keyTo, value); return setTimeout(again) }
    rekeySource(entry.key, value).then(again, e => { again(); const line = bibPanel.querySelector('.bibSheet .bibWrong'); if (line) line.textContent = bibKeyWrong(e, entry.key) }) // every citation follows
  }, value => !/^[\w:.-]+$/.test(value) ? t('editor.entryKeyInvalid') : parseBib(getT()).some((x, i) => i !== bibSelected && x.key === value) ? t('common.nameExists') : ''))
  const cited = el('button', 'bibCited'); cited.type = 'button'; cited.dataset.key = entry.key; cited.onclick = () => projectTools('citations', entry.key)
  const add = el('button', 'bibMore'); add.type = 'button'; add.append(t('sources.moreFields')); add.title = t('editor.addField'); add.hidden = !editable
  add.onclick = e => {
    e.stopPropagation()
    const offer = [...new Set(BIB_MORE_FIELDS.map(bibAliasKey))].filter(name => known.has(name) && !shows(name))
    window.showMenuAt(add, offer.map(name => ({ label: labels.get(name), run: () => {
      pending.add(name); bibPending.set(entry.key, pending); again()
      bibPanel.querySelector(`.bibPiece[data-field="${name}"]`)?.focus()
    } })), 'left')
  }
  const file = el('button', 'bibFile', activeFile), others = srcBibs().filter(p => p !== activeFile)
  file.type = 'button'; file.disabled = !editable || !others.length; file.title = file.disabled ? activeFile : t('sources.moveFile')
  file.onclick = e => { e.stopPropagation(); const mine = srcEntries?.find(x => x.path === activeFile && x.key === entry.key) || { ...entry, path: activeFile }; window.showMenuAt(file, [activeFile, ...others].map(path => ({ label: path, checked: path === activeFile, run: () => path !== activeFile && moveSource(mine, path) })), 'left') }
  foot.append(key, file, cited)
  sheet.classList.toggle('edits', editable)
  sheet.onmousedown = e => { // the ground around a text belongs to it
    const field = e.target.closest('.bibPart, .bibTitle, .bibNames'), node = field?.querySelector('.bibPiece[contenteditable]')
    if (!node || e.target === node || node.contains(e.target) || e.target.closest('a')) return
    e.preventDefault(); node.focus(); const s = getSelection(); s.selectAllChildren(node); s.collapseToEnd()
  }
  blanks.append(add)
  sheet.append(kind, title, names, where, rest, blanks, foot, said); host.append(sheet)
  paintBibCited()
}
function paintBibCited() {
  const node = bibPanel.querySelector('.bibCited'), n = node && bibUsage.get(node.dataset.key) || 0
  if (!node) return
  node.textContent = n ? t('sources.citedTimes', { n }) : t('sources.notCited'); node.disabled = !n || !window.navAvailable('citations')
}
