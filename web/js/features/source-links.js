// Links and citations inside a source's PDF: a click on [12] or "Kim et al. 2021" shows the paper it means, to open or to add it, and Back leads to where one was.
const SRC_REFS_HEAD = /^(?:\d+|[ivx]+)?(references?(andnotes|cited)?|bibliograph(y|ie)|workscited|literaturecited|literatur(verzeichnis)?|quellen(verzeichnis)?|références(bibliographiques)?|referencias(bibliográficas)?|bibliograf[ií]a|riferimentibibliografici|literatuur(lijst)?|bibliografie|literatura)$/iu
const SRC_REFS_END = /^(?:appendix|appendices|anhang|annexe|supplementa|supporting information)/i
const SRC_ID = /arxiv:\s?((?:\d{4}\.\d{4,5}|[a-z-]+(?:\.[A-Z]{2})?\/\d{7})(?:v\d+)?)|\b(10\.\d{4,9}\/[^\s"<>{}|\\^`]+)/gi
const srcEndTrim = s => s.replace(/[.,;:'\])]+$/, m => m[0] === ')' && s.includes('(') ? ')' : '')
function srcUrlId(url) { // the DOI or arXiv number behind an address, '' for any other page
  const m = /arxiv\.org\/(?:abs|pdf|html)\/((?:\d{4}\.\d{4,5}|[a-z-]+(?:\.[A-Z]{2})?\/\d{7}))/i.exec(url)
  if (m) return '10.48550/arXiv.' + m[1]
  const doi = /^https?:\/\/(?:dx\.)?doi\.org\/(10\..+)$/i.exec(url)
  try { return doi ? decodeURIComponent(doi[1]) : '' } catch (e) { return '' }
}

// --- The list of references at the end ---
function srcPageLines(p) { // { text, start, end, x, y, h } by lines; start and end count as in p.string
  const lines = []
  let line = null
  p.items.forEach((item, i) => {
    if (item.str.trim()) {
      line ||= { text: '', start: p.starts[i], x: item.transform[4], y: item.transform[5], h: Math.hypot(item.transform[2], item.transform[3]) }
      line.end = p.starts[i] + item.str.length
    }
    if (line) line.text += item.str
    if (item.hasEOL && line) { lines.push(line); line = null }
  })
  if (line) lines.push(line)
  return lines
}
function srcReadRefs(pages) { // [{ n, lines }] from the heading on -> [{ label, text, page, y, x, parts: [{ page, start, end }] }]
  const lines = pages.flatMap(({ n, lines }) => lines.filter(l => !/^\s*\d{1,5}\s*$/.test(l.text)).map(l => ({ ...l, n })))
  const stop = lines.findIndex((l, i) => i > 2 && SRC_REFS_END.test(l.text.trim()))
  if (stop > 0) lines.length = stop
  const first = lines[0]
  if (!first) return []
  const bracket = l => /^\s*\[([^\]\s]{1,16})\]/.exec(l.text)?.[1]
  let label = null
  if (lines.filter(bracket).length > 1 || bracket(first)) label = bracket
  else {
    let next = 1 // 1. 2. 3. in a row, not any line that starts with a number
    const starts = new Map()
    for (const l of lines) if (new RegExp(`^\\s*${next}(?:\\.|\\)|\\s)\\s*\\S`).test(l.text)) starts.set(l, String(next++))
    if (starts.size > 1 && starts.has(first)) label = l => starts.get(l)
  }
  if (!label) { // names and years: the first line of an entry stands further left, or below a gap
    const base = l => Math.min(...lines.filter(o => o.n === l.n && Math.abs(o.x - l.x) < 45).map(o => o.x)), left = lines.map(l => l.x - base(l) < 2)
    const gaps = lines.map((l, i) => i && lines[i - 1].n === l.n ? lines[i - 1].y - l.y : 0), usual = gaps.filter(g => g > 0).sort((a, b) => a - b)[Math.floor(gaps.filter(g => g > 0).length / 3)] || 0
    const hangs = left.filter(x => !x).length > lines.length / 6
    const starts = new Set(lines.filter((l, i) => !i || (hangs ? left[i] : gaps[i] > 1.25 * usual)))
    label = l => starts.has(l) ? '-' : ''
  }
  const refs = []
  let count = 0
  for (const l of lines) {
    const ref = refs.at(-1), like = Math.abs(l.h - first.h) < .08 * first.h
    if (refs.length > 2 && l.h > 1.12 * first.h && /^\s*[\p{L}\d]/u.test(l.text) && l.text.length < 80) break // the heading of an appendix
    let name = label(l)
    if (/^\d+$/.test(name)) { if (+name > count && +name < count + 4) count = +name; else name = '' } // a text after the list cites it too
    if (name && like) refs.push({ label: name === '-' ? '' : name, raw: l.text, page: l.n, x: l.x, y: l.y, h: l.h, parts: [{ page: l.n, start: l.start, end: l.end }] })
    else if (ref && ref.raw.length < 1500 && like) { // other sizes are headings and footers
      ref.raw += '\n' + l.text
      const part = ref.parts.at(-1)
      if (part.page === l.n && l.start >= part.end) part.end = l.end; else ref.parts.push({ page: l.n, start: l.start, end: l.end })
    }
  }
  return refs.map(({ raw, ...ref }) => ({ ...ref, text: srcQuoteClean(ref.label ? raw.replace(/^\s*(?:\[[^\]\s]{1,16}\]|\d{1,4}[.)]?)\s*/, '') : raw) })).filter(r => r.text.length > 10)
}
function sourceRefs(d) { // read once, from the end of the PDF
  return d.refsWork ||= (async () => {
    const pages = []
    let head = null
    for (let n = d.pages.length; n > Math.max(0, d.pages.length - 80); n--) {
      const p = d.pages[n - 1]
      await sourcePageText(d, p)
      if (d.closed) return []
      const lines = srcPageLines(p), at = lines.findLastIndex(l => l.text.length < 60 && SRC_REFS_HEAD.test(l.text.replace(/[\s.:]/g, '')))
      if (at >= 0) head = { n, at } // it may stand on top of every page of the list
      else if (head) break
      pages.unshift({ n, lines })
    }
    d.refs = head ? srcReadRefs(pages.filter(p => p.n >= head.n).map(p => p.n === head.n ? { n: p.n, lines: p.lines.slice(head.at + 1) } : p)) : []
    for (const p of d.pages) p.cites = null
    return d.refs
  })()
}
function srcRefAt(d, dest, printed = []) { // the entry of the list at which a link inside the PDF ends; printed: those its words may mean
  if (dest.top == null) return null
  const near = (d.refs || []).filter(r => r.page === dest.page + 1 && r.y < dest.top + 3 && dest.top - r.y < 4 * r.h && (!dest.left || Math.abs(r.x - dest.left) < 60))
  near.sort((a, b) => b.y - a.y)
  return near.find(r => printed.includes(r)) || near[0] || null // a link may tell only the height, and there are two columns
}

// --- What stands under the mouse ---
function srcCites(d, p) { // [{ from, to, refs | id | url }] printed on the page, in p.string
  if (p.cites) return p.cites
  const cites = [], text = p.lines, at = i => i - (text.slice(0, i).match(/\n/g)?.length || 0), add = (m, more) => cites.push({ from: at(m.index), to: at(m.index + m[0].length), ...more })
  const numbered = d.refs?.some(r => /^\d+$/.test(r.label)), byLabel = new Map((d.refs || []).filter(r => r.label).map(r => [r.label, r]))
  if (byLabel.size) for (const m of text.matchAll(/\[([^\][]{1,80})\]/g)) {
    const names = m[1].split(/\s*[,;]\s*/).flatMap(s => { const range = numbered && /^(\d+)\s*[-–—]\s*(\d+)$/.exec(s.trim()); return range && range[2] - range[1] < 40 ? Array.from({ length: Math.max(0, range[2] - range[1] + 1) }, (_, i) => String(+range[1] + i)) : [s.trim()] })
    const refs = names.map(n => byLabel.get(n)).filter(Boolean)
    if (refs.length) add(m, { refs })
  } else if (d.refs?.length) for (const m of text.matchAll(/(\p{Lu}[\p{L}'’-]+)(?:,?\s+et\s+al\.?|(?:,\s+\p{Lu}[\p{L}'’-]+)*,?\s+(?:and|&|und|et|y|e|en|i)\s+\p{Lu}[\p{L}'’-]+)?,?\s*\(?((?:1[89]|20)\d{2}[a-z]?)\b\)?/gu)) {
    const own = d.refs.filter(r => r.text.slice(0, m[1].length + 25).includes(m[1]) && new RegExp('\\b' + m[2] + '(?![a-z\\d])').test(r.text))
    if (own.length && own.length < 4) add(m, { refs: own })
  }
  for (const m of text.matchAll(/https?:\/\/(?:[^\s"<>{}|\\^`]|(?<=[-/_=&?%#~+])\n)+/g)) { m[0] = srcEndTrim(m[0]); const url = m[0].replace(/\n/g, ''), id = srcUrlId(url); add(m, id ? { id } : { url }) }
  for (const m of text.matchAll(SRC_ID)) { const id = m[1] ? '10.48550/arXiv.' + m[1].replace(/v\d+$/, '') : srcEndTrim(m[2]); if (!m[1]) m[0] = id; add(m, { id }) }
  return p.cites = cites
}
function srcLinkAt(d, e) { // { p, boxes or from and to, refs | id | url | dest, whole }; whole: an entry of the list
  const box = e.target.closest?.('.srcPage'), p = box && d.pages[box.dataset.page - 1]
  if (!p?.divs) return null
  const page = p.box.getBoundingClientRect(), fx = (e.clientX - page.left) / page.width, fy = (e.clientY - page.top) / page.height, reach = e.pointerType === 'touch' ? 6 / page.width : 0
  const frac = l => ({ left: l.x0 / l.vw, right: l.x1 / l.vw, top: l.y0 / l.vh, bottom: l.y1 / l.vh })
  const link = (p.links || []).find(l => { const b = frac(l); return fx >= b.left - reach && fx <= b.right + reach && fy >= b.top - reach && fy <= b.bottom + reach })
  const i = p.divs.indexOf(e.target), spot = i < 0 ? null : document.caretPositionFromPoint?.(e.clientX, e.clientY) || document.caretRangeFromPoint?.(e.clientX, e.clientY)
  const pos = spot && (spot.offsetNode || spot.startContainer) === e.target.firstChild ? p.starts[i] + (spot.offset ?? spot.startOffset) : -1, cite = pos < 0 ? null : srcCites(d, p).find(c => pos >= c.from && pos <= c.to)
  if (link) {
    const hit = { p, boxes: [frac(link)] }, ref = link.dest && srcRefAt(d, link.dest, cite?.refs)
    return ref ? { ...hit, refs: [ref] } : link.dest ? { ...hit, dest: link.dest } : srcUrlId(link.url) ? { ...hit, id: srcUrlId(link.url) } : { ...hit, url: link.url }
  }
  if (pos < 0) return null
  if (cite) return { p, ...cite }
  const ref = d.refs?.find(r => r.parts.some(part => part.page === p.n && pos >= part.start && pos <= part.end)), part = ref?.parts.find(x => x.page === p.n)
  return ref ? { p, from: part.start, to: part.end, refs: [ref], whole: true } : null
}
function srcTextBoxes(p, from, to) { // as parts of the page, so they fit at every zoom
  const page = p.box.getBoundingClientRect(), range = document.createRange(), view = p.page.getViewport({ scale: 1 }), rects = []
  p.divs.forEach((div, i) => {
    const node = div.firstChild, a = Math.max(0, from - p.starts[i]), b = Math.min(p.items[i].str.length, to - p.starts[i])
    if (!node || b <= a) return
    range.setStart(node, a); range.setEnd(node, b)
    rects.push(...srcTextRects(p, i, range, page, view))
  })
  return srcLines(rects).map(r => ({ left: (r.left - page.left) / page.width, right: (r.right - page.left) / page.width, top: (r.top - page.top) / page.height, bottom: (r.bottom - page.top) / page.height }))
}
function srcRefRects({ p, boxes }) { // on the screen
  const page = p.box.getBoundingClientRect()
  return boxes.map(b => ({ left: page.left + b.left * page.width, right: page.left + b.right * page.width, top: page.top + b.top * page.height, bottom: page.top + b.bottom * page.height }))
}
function followSourceLink(d, link) {
  const { p, boxes, url, dest } = link
  if (url) return void open(url, '_blank', 'noopener,noreferrer')
  if (dest) { // a figure, a section or a footnote
    const target = d.pages[dest.page]
    if (!target) return
    if (!d.refs) return void sourceRefs(d).then(() => { const ref = !d.closed && srcRefAt(d, dest); if (!d.closed) followSourceLink(d, ref ? { p, boxes, refs: [ref] } : link) }).catch(() => {}) // the list is still being read
    keepSourceSpot()
    return goSourcePlace(d, target, dest.top)
  }
  const refs = link.refs || [d.refs?.find(r => r.text.replace(/\s/g, '').toLowerCase().includes(link.id.replace(/^10\.48550\/arxiv\./i, '').toLowerCase())) || { label: '', text: link.id, id: link.id }]
  for (const ref of refs) ref.work = ref.failed = null // the project may have it by now
  openSourceCard({ d, p, boxes: boxes || srcTextBoxes(p, link.from, link.to), refs, at: 0, inList: link.whole || !link.refs })
}
function goSourcePlace(d, p, top) { // top: height in the PDF, or null for the start of the page
  if (top == null) return goSourcePage(d, p.n)
  sourcePageText(d, p).then(() => { if (!d.closed) goSourcePage(d, p.n, Math.max(1, p.page.getViewport({ scale: p.scale }).convertToViewportPoint(0, top)[1])) }, () => {})
}

// --- The card of a citation: the paper behind it ---
async function srcResolve(ref) { // sets ref.entry (in the project), or else ref.paper; asks the catalogues once
  const entries = await srcProjectEntries(), id = ref.id || srcIdOfText(ref.text)
  if (srcPdfProject !== docProject) await loadSourcePdfs()
  const own = e => { ref.entry = e; ref.pdf = matchSourcePdfs(entries, srcPdfs || []).map.get(e) || null }
  ref.entry = null
  const near = srcGuess(entries, id, ref.text)
  if (near) return own(near)
  if (ref.paper === undefined) Object.assign(ref, await api('POST', '/api/papers/reference', { text: (ref.text + (ref.id && !ref.text.includes(ref.id) ? ' ' + ref.id : '')).slice(0, 3000) }))
  const known = ref.paper && paperEntry(entries, ref.paper)
  if (known) own(known)
}
function srcRefFade() { // the text runs out under the title and over the buttons while there is more of it
  srcCardBox.classList.toggle('moreAbove', srcCardBox.scrollTop > 1)
  srcCardBox.classList.toggle('moreBelow', srcCardBox.scrollTop + srcCardBox.clientHeight < srcCardBox.scrollHeight - 1)
}
function paintRefCard() {
  const card = srcCard, { d, refs, at } = card, ref = refs[at], { entry, paper, failed } = ref
  const bar = el('div', 'bar'), acts = el('span', 'barActs'), body = el('div', 'th srcRef'), x = icoBtn('ib', ICO_X), name = t('sources.reference') + (ref.label ? ` [${ref.label}]` : '')
  srcCardBox.setAttribute('aria-label', name)
  if (refs.length > 1) {
    const nav = el('span', 'popNav'), step = (by, icon, key) => { const b = icoBtn('ib', icon); b.title = t(key); b.setAttribute('aria-label', b.title); b.disabled = !refs[at + by]; b.onclick = () => { card.at += by; paintRefCard() }; return b }
    nav.append(step(-1, ICO_PREV, 'sources.prevRef'), el('span', 'popStep', `${at + 1} / ${refs.length}`), step(1, ICO_NEXT, 'sources.nextRef'))
    acts.append(nav)
  }
  if (ref.page && !card.inList) {
    const show = icoBtn('ib', ICO_TO_LIST)
    show.title = t('sources.showRef'); show.setAttribute('aria-label', show.title)
    show.onclick = () => {
      closeSourceCard(); keepSourceSpot()
      d.found = { id: 'found', found: true, spots: ref.parts.map(part => ({ ...part, text: d.pages[part.page - 1].string.slice(part.start, part.end) })) }
      goSourceText(d, d.pages[ref.page - 1], ref.parts[0].start); paintSourceMarks(); d.panes.focus({ preventScroll: true })
    }
    acts.append(show)
  }
  x.title = t('common.close'); x.setAttribute('aria-label', x.title); x.onclick = () => { closeSourceCard(); d.panes.focus({ preventScroll: true }) }
  acts.append(x); bar.append(el('b', 'barTitle', name), acts)

  const facts = entry ? { title: srcNameOf(entry), doi: srcFacts(entry).doi, meta: [srcPeople(entry), (/\d{4}/.exec(entry.year) || [''])[0]].filter(Boolean).join(' ') }
    : paper ? { title: paper.title, doi: paper.doi, meta: [paperBy(paper), paper.cited > 1 && t('sources.citedBy', { n: paperNumber(paper.cited) }), paper.container].filter(Boolean).join(' · ') } : null
  if (facts) {
    const title = el('div', 'paperTitle')
    title.append(el('span', null, facts.title))
    if (entry) { const has = el('span', 'paperHas'); has.innerHTML = ICO_CHECK; has.append(t('sources.inProject')); title.append(has) }
    body.append(title)
    if (facts.meta) body.append(el('div', 'srcRefMeta', facts.meta))
    if (facts.doi) { const link = el('a', 'srcRefMeta', facts.doi); link.href = 'https://doi.org/' + encodeURI(facts.doi); link.target = '_blank'; link.rel = 'noopener noreferrer'; body.append(link) }
    if (paper?.abstract) {
      const text = el('p', 'paperAbstract', paper.abstract), more = el('button', 'paperClear', t('sources.more'))
      more.type = 'button'; more.onclick = () => { const all = text.classList.toggle('all'); more.textContent = t(all ? 'sources.less' : 'sources.more'); if (!all) srcCardBox.scrollTop = 0; placeSourceCard(); srcRefFade() }
      body.append(text, more)
      requestAnimationFrame(() => { if (text.scrollHeight <= text.clientHeight + 1) { more.remove(); placeSourceCard() } })
    }
  } else {
    body.append(el('div', 'srcRefText', ref.text))
    const line = el('div', 'srcRefMeta')
    if (failed || paper === null) line.append(failed ? citeLookupError(failed) : t('sources.unknownRef')); else line.append(el('span', 'spin'), t('sources.searching'))
    body.append(line)
  }
  body.append(srcRefActions(card, ref))
  srcCardBox.replaceChildren(bar, body)
  placeSourceCard(); srcRefFade()
  if (!ref.work) { // the first look at this one
    ref.work = srcResolve(ref).catch(e => { ref.failed = e }).then(() => {
      if (srcCard !== card || refs[card.at] !== ref) return
      const held = srcCardBox.contains(document.activeElement)
      paintRefCard()
      if (held) srcCardBox.focus({ preventScroll: true })
    })
  }
}
const ICO_TO_LIST = svgI('<path d="M6.500 4h7M6.500 8h7M6.500 12h7M2.800 4h.01M2.800 8h.01M2.800 12h.01"/>')
function srcRefActions(card, ref) {
  const { entry, paper, pdf } = ref, acts = el('div', 'sugActs'), here = () => srcCard === card
  const button = (key, run, main) => {
    const b = el('button', main ? 'sugAccept' : 'btn', t(key))
    b.type = 'button'; b.onclick = async () => {
      for (const other of acts.children) other.disabled = true
      try { await run() } catch (e) { toast(srcPdfError(e)) } finally { for (const other of acts.children) other.disabled = false }
    }
    acts.append(b)
  }
  const read = async id => { if (!here()) return; closeSourceCard(); keepSourceSpot(); if (!await openSourceTab(id)) srcTrail.pop(); paintSourceBack() } // not when one has gone on meanwhile
  const add = async open => {
    const added = await addFoundSource(paper)
    if (!added) return
    if (!srcOn) srcEntries = await srcProjectEntries(true)
    if (!open) setSrcState([{ key: added.key }], 'todo')
    const saved = await added.pdf
    ref.noPdf = !saved
    ref.entry = null; await srcResolve(ref)
    if (open && saved) return read(saved.id)
    if (here()) paintRefCard()
  }
  if (entry) {
    if (pdf) button('sources.openPdf', () => read(pdf.id), true)
    else {
      if (srcMayAttach() && !srcKeyTaken(entry.key)) {
        const facts = srcFacts(entry)
        if (ref.noPdf || !facts.doi) button('sources.uploadPdf', () => pickSourcePdf(facts, closeSourceCard), true) // asked a moment ago: there is none
        else button('sources.getFree', async () => {
          const saved = await srcWithBusy(facts.key, () => api('POST', srcUrl('fetch'), { q: facts.doi, ...facts }))
          if (saved) return read(saved.id)
          ref.noPdf = true
          if (here()) paintRefCard()
        }, true)
      }
      button('sources.showEntry', () => { closeSourceCard(); return openSourceEntry(entry) })
    }
    if (!srcStateOf(srcSiblings(entry))) button('sources.readLater', async () => { await setSrcState(srcSiblings(entry), 'todo'); if (here()) paintRefCard() })
  } else if (paper) {
    if (srcMayAdd()) { button(paper.free_pdf ? 'sources.addRead' : 'sources.addSource', () => add(true), true); button('sources.readLater', () => add(false)) }
    else if (srcMayPropose()) button('sources.addSource', async () => { closeSourceCard(); if (await openBibAt(srcBibs()[0], 0)) { if (bibRaw) bibSwitch.click(); openCiteLookup(paper.id) } }, true)
  } else if (paper === null || ref.failed) {
    if (ref.failed) button('common.retry', () => { ref.failed = ref.work = null; paintRefCard() })
    if (srcMayAdd()) button('sources.findWeb', () => { closeSourceCard(); openPaperSearch(ref.title || ref.text.slice(0, 200)) }, true)
  }
  return acts
}

// --- Back to where one was, also across several papers ---
const srcTrail = [] // { key: the tab, id, name, place }
function sourceView(d) { // the exact spot: the page at the top, and how far it is scrolled
  const p = d.pages.findLast(p => p.box.offsetTop <= d.panes.scrollTop) || d.pages[0]
  return { n: p.n, part: (d.panes.scrollTop - p.box.offsetTop) / p.box.offsetHeight }
}
function placeSourceView(d, { n, part }) { const p = d.pages[n - 1]; if (p) { d.panes.scrollTop = p.box.offsetTop + part * p.box.offsetHeight; paintSourcePager(d, true) } }
function keepSourceSpot() { // before a jump
  const d = srcDoc
  if (!d?.pages.length) return
  srcTrail.push({ key: activeFile, id: d.id, name: d.path ? tabName(d.path) : srcTabName(activeFile), place: sourceView(d) })
  if (srcTrail.length > 50) srcTrail.shift()
  paintSourceBack()
}
function paintSourceBack() {
  const d = srcDoc, last = srcTrail.at(-1)
  if (!d) return
  d.back.hidden = !last
  if (last) { d.back.title = t('sources.back', { name: last.name }); d.back.setAttribute('aria-label', d.back.title) }
}
async function goSourceBack() {
  const last = srcTrail.pop()
  paintSourceBack()
  if (!last) return
  closeSourceCard()
  if (isSourceTab(last.key)) { if (!await openSourceTab(last.id, { place: last.place })) return goSourceBack(); return paintSourceBack() } // gone meanwhile: one further
  srcJump = { id: last.id, place: last.place }
  const same = activeFile === last.key
  if (await switchTab(last.key) && same) paintSourceFile(last.key)
  paintSourceBack()
}
srcFile.addEventListener('keydown', e => { if (e.altKey && !e.ctrlKey && !e.metaKey && e.key === 'ArrowLeft' && srcTrail.length) { e.preventDefault(); goSourceBack().catch(e => toast(e.message)) } })
