// Highlights and notes in a source's PDF. One is anchored to the text of its page, never to coordinates; its place in the list is under its source.
let srcCard = null // the card on screen: { d, id } of a highlight, or { d, picked } for a new note
const srcCardBox = el('div')
srcCardBox.id = 'srcCard'; srcCardBox.hidden = true; srcCardBox.tabIndex = -1
srcCardBox.setAttribute('role', 'dialog')
srcCardBox.addEventListener('scroll', srcRefFade, { passive: true })
new ResizeObserver(srcRefFade).observe(srcCardBox)
const srcMarksOf = d => srcPdf(d.id)?.marks || []
const srcMarkKind = mark => (mark.quoted ? 'is-quoted' : mark.note ? 'is-note' : 'is-mark') + (mark.package_id ? ' is-proposed' : '') // a quote with a note stays a quote

// --- Is a quote still in the text? What is on screen is read here, all other texts by the server ---
const srcLetters = text => text.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, '')
const srcLive = new Map() // document id or path -> its text as last seen here
function srcHolds(held, quote) { // as _holds in sources.py
  const wanted = srcLetters(quote), size = 24
  held.letters ??= srcLetters(held.text)
  if (wanted.length <= size) return !!wanted && (held.parts ??= new Set(held.text.split(/["“”„‟«»]/).map(srcLetters))).has(wanted)
  for (let i = 0; i < wanted.length - size; i += 8) if (held.letters.includes(wanted.slice(i, i + size))) return true
  return held.letters.includes(wanted.slice(-size))
}
function srcReadLive() {
  if (!docId || docProject !== srcProject || window.changeSession || window.suggestionDraft) return
  const read = (place, text) => { if (srcLive.get(place)?.text !== text) srcLive.set(place, { text }) }
  read(docId, mainText())
  if (activeFile && srcTypOpen()) read(activeFile, getT())
}
function srcSift() { // sets which highlights are quotes now; one made by quoting goes with its quote. True when that changed something
  const before = JSON.stringify((srcPdfs || []).map(p => (p.marks || []).map(m => m.id + m.was)))
  srcReadLive()
  for (const pdf of srcPdfs || []) {
    pdf.all ||= pdf.marks
    for (const m of pdf.all) m.was = m.quoted = m.taken > 0 && (!!m.package_id || m.places.some(place => !srcLive.has(place)) || [...srcLive.values()].some(held => srcHolds(held, m.quote)))
    pdf.marks = [...pdf.all.filter(m => (m.quoted || m.note || m.taken !== 2) && (!m.package_id || m.package_id === srcPackage())), ...srcDraftsOf(pdf.id)].sort(srcMarkOrder)
  }
  return before !== JSON.stringify((srcPdfs || []).map(p => p.marks.map(m => m.id + m.was)))
}
let srcSiftAt = 0
window.queueQuoted = () => { // after a change of the text
  if (!srcPdfs?.some(p => p.all?.some(m => m.taken)) && !window.changeSession?.draftMarks?.some(m => m.taken)) return
  clearTimeout(srcSiftAt)
  srcSiftAt = setTimeout(() => { if (srcSift()) { srcPdfRev++; paintSourceMarks(); paintSources() } }, 250)
}

function srcLocate(string, spot) { // where the text stands now: a replaced PDF may have shifted it
  if (string.slice(spot.start, spot.end) === spot.text) return [spot.start, spot.end]
  let best = -1
  for (let at = string.indexOf(spot.text); at >= 0; at = string.indexOf(spot.text, at + 1)) if (best < 0 || Math.abs(at - spot.start) < Math.abs(best - spot.start)) best = at
  if (best >= 0) return [best, best + spot.text.length]
  const letters = /[^\s\u00ad\u2010\u2011-]/ // an agent's copy of the text has other spaces and line ends
  const at = [...string].length === string.length ? [...string].flatMap((ch, i) => letters.test(ch) ? [i] : []) : [], bare = at.map(i => string[i]).join('')
  const wanted = [...spot.text].filter(ch => letters.test(ch)).join(''), from = wanted.length > 3 ? bare.indexOf(wanted) : -1
  return from < 0 ? null : [at[from], at[from + wanted.length - 1] + 1]
}

// --- On the page ---
function paintSourceMarks() { // after any change of the list
  const d = srcDoc
  if (!d) return
  for (const p of d.pages) if (p.divs) paintPageMarks(d, p)
  if (srcCard?.id && !srcCardTyped()) paintSourceCard()
}
const srcUpright = item => Math.abs(item.transform[1]) > Math.abs(item.transform[0])
function srcTextRects(p, i, range, page, view) { // boxes of a stretch of one text piece, on the screen
  const { transform } = p.items[i], upright = srcUpright(p.items[i])
  return [...range.getClientRects()].map(r => {
    if (!upright) return { left: r.left, right: r.right, top: r.top, bottom: r.bottom }
    const [a, b] = [.9, -.3].map(part => page.left + view.convertToViewportPoint(transform[4] + part * transform[2], transform[5])[0] / view.width * page.width) // the boxes of turned text lie beside its letters: from its own line instead
    return { upright, left: Math.min(a, b), right: Math.max(a, b), top: r.top, bottom: r.bottom }
  })
}
function srcLines(rects, joined = false) { // one even box per line instead of one per text piece; joined: without gaps or overlaps between the lines
  const lines = []
  for (const r of rects) {
    if (r.upright) { lines.push({ ...r, wide: 0 }); continue }
    const mid = (r.top + r.bottom) / 2, reach = 1.5 * (r.bottom - r.top), width = r.right - r.left
    const line = lines.slice(-3).findLast(l => !l.upright && (mid > l.top && mid < l.bottom || (l.top + l.bottom) / 2 > r.top && (l.top + l.bottom) / 2 < r.bottom) && r.left < l.right + reach && r.right > l.left - reach)
    if (!line) { lines.push({ ...r, wide: width }); continue }
    if (width > line.wide) { line.wide = width; line.top = r.top; line.bottom = r.bottom } // its longest piece sets the height, not a raised number
    line.left = Math.min(line.left, r.left); line.right = Math.max(line.right, r.right)
  }
  if (joined) lines.forEach((b, i) => {
    const a = lines[i - 1]
    if (!a || a.upright || b.upright || b.top <= a.top || b.left >= a.right || b.right <= a.left || b.top - a.bottom > .6 * (a.bottom - a.top)) return
    a.bottom = b.top = (a.bottom + b.top) / 2
  })
  return lines
}
function srcInkBox(r, page) {
  const ink = el('i', r.upright ? 'upright' : '')
  ink.style.cssText = `left:${(r.left - page.left) / page.width * 100}%;top:${(r.top - page.top) / page.height * 100}%;width:${(r.right - r.left) / page.width * 100}%;height:${(r.bottom - r.top) / page.height * 100}%`
  return ink
}
function paintPageMarks(d, p) {
  if (!p.ink) return
  const page = p.box.getBoundingClientRect(), range = document.createRange(), boxes = document.createDocumentFragment() // measured first, added at once: 300 highlights would lay out the page 300 times
  const view = p.page.getViewport({ scale: 1 })
  p.ink.replaceChildren()
  const marks = [...srcMarksOf(d), ...srcCard?.d === d && srcCard.picked ? [{ id: 'new', note: '…', spots: srcCard.picked.spots }] : [], ...d.found ? [d.found] : [], ...srcFindMarks(d, p)]
  for (const mark of marks) for (const spot of mark.spots) {
    if (spot.page !== p.n) continue
    const at = srcLocate(p.string, spot)
    if (!at) continue
    const box = el('div', 'srcMark ' + (mark.kind || (mark.found ? 'is-found' : srcMarkKind(mark))))
    box.dataset.mark = mark.id
    box.classList.toggle('now', mark.id === 'hit-now')
    box.classList.toggle('hot', mark.id === (srcCard?.id || 'new'))
    const rects = []
    p.divs.forEach((div, i) => {
      const node = div.firstChild, from = Math.max(0, at[0] - p.starts[i]), to = Math.min(p.items[i].str.length, at[1] - p.starts[i])
      if (!node || to <= from || !p.items[i].str.slice(from, to).trim()) return
      range.setStart(node, from); range.setEnd(node, to)
      rects.push(...srcTextRects(p, i, range, page, view))
    })
    box.append(...srcLines(rects).map(r => srcInkBox(r, page)))
    boxes.append(box)
  }
  p.ink.append(boxes)
  if (srcCard?.d === d) placeSourceCard() // its passage may only now be drawn
}
function sourceMarkAt(d, x, y) { // the shortest one there: a long highlight must not hide one inside it
  const hits = new Set([...d.panes.querySelectorAll('.srcMark i')].filter(ink => { const r = ink.getBoundingClientRect(); return x >= r.left && x <= r.right && y >= r.top && y <= r.bottom }).map(ink => ink.parentNode.dataset.mark))
  return srcMarksOf(d).filter(m => hits.has(m.id)).sort((a, b) => a.quote.length - b.quote.length)[0] || null
}
function mountSourceMarks(d) {
  d.panes.addEventListener('click', e => {
    if (!getSelection().isCollapsed) return
    forgetSourceWords(d)
    const link = srcLinkAt(d, e), mark = !link?.whole && link ? null : sourceMarkAt(d, e.clientX, e.clientY)
    if (mark) { showWholeMark(d, mark.id); openSourceCard({ d, id: mark.id }) } else if (link) followSourceLink(d, link)
  })
  d.panes.addEventListener('mousemove', e => {
    if (e.buttons) return
    const link = srcLinkAt(d, e), mark = !link?.whole && link ? null : sourceMarkAt(d, e.clientX, e.clientY)
    srcMarkOver(d, mark); d.panes.classList.toggle('onLink', !!link && !mark)
  })
  d.panes.addEventListener('mouseleave', () => srcMarkOver(d, null))
}
// The highlight under the resting mouse, like a comment in the text; a click opens its card.
const srcTip = el('div', 'pvTip'); srcTip.hidden = true
let srcTipTimer = 0
function srcTipHide() { clearTimeout(srcTipTimer); srcTip.hidden = true; delete srcTip.dataset.mark }
function srcMarkOver(d, mark) {
  d.panes.classList.toggle('onMark', !!mark)
  for (const box of d.panes.querySelectorAll('.srcMark')) box.classList.toggle('over', box.dataset.mark === mark?.id)
  if (srcTip.dataset.mark === mark?.id) return
  srcTipHide()
  if (!mark || srcCard || !mark.note && mark.username === user) return
  srcTip.dataset.mark = mark.id
  srcTipTimer = setTimeout(() => {
    const inks = srcInksOf(d, mark.id)
    if (srcCard || d.closed || !inks.length || !getSelection().isCollapsed) return
    srcTip.replaceChildren(commentPreview([{ username: mark.username, created_at: mark.created_at, text: mark.note }]))
    srcFile.append(srcTip)
    srcTip.hidden = false
    srcPlaceAt(srcTip, d, inks, 6, true)
  }, 300)
}
const srcInksOf = (d, id) => [...d.panes.querySelectorAll(`.srcMark[data-mark="${CSS.escape(id)}"] i`)].map(i => Object.assign(i.getBoundingClientRect(), { upright: i.className === 'upright' }))
function srcPlaceAt(box, d, inks, gap, above) { // under the last line of the passage or over its first one, where that line starts; beside text that runs up the page
  const host = srcFile.getBoundingClientRect(), view = d.panes.getBoundingClientRect(), w = box.offsetWidth, h = box.offsetHeight, mid = r => (r.top + r.bottom) / 2
  const top = Math.min(...inks.map(r => r.top)), bottom = Math.max(...inks.map(r => r.bottom)), over = top - view.top - 2 * gap, below = view.bottom - bottom - 2 * gap
  let x, y
  if (inks[0].upright) {
    x = Math.max(...inks.map(r => r.right)) + gap; y = Math.max(top, view.top + gap)
    if (x + w + gap > host.right) x = Math.min(...inks.map(r => r.left)) - w - gap
  } else {
    const under = above ? over < h : below >= h || below >= over
    const line = inks.reduce((a, b) => (under ? mid(b) > mid(a) : mid(b) < mid(a)) ? b : a)
    x = Math.min(...inks.filter(r => r.top < mid(line) && r.bottom > mid(line)).map(r => r.left)); y = under ? bottom + gap : top - h - gap
  }
  box.style.left = Math.max(gap, Math.min(x - host.left, host.width - w - gap)) + 'px'
  box.style.top = Math.max(view.top + gap, Math.min(y, view.bottom - h - gap)) - host.top + 'px'
}
async function srcSpotPage(d, spot) { // where its text is in the PDF of now: on its page, else on the nearest one, else null
  for (const p of [...d.pages].sort((a, b) => Math.abs(a.n - spot.page) - Math.abs(b.n - spot.page))) {
    await sourcePageText(d, p)
    if (srcLocate(p.string, spot)) return p
  }
  return null
}
function goSourceText(d, p, at) { // the line of this letter of the page
  const item = p.items[Math.max(0, p.starts.findLastIndex(s => s <= at))]
  goSourcePage(d, p.n, p.page.getViewport({ scale: p.scale }).convertToViewportPoint(item.transform[4], item.transform[5])[1] || 1)
}
async function goSourceMark(d, mark, edit = false) {
  const spot = mark.spots[0], p = await srcSpotPage(d, spot)
  if (d.closed) return
  if (!p) { goSourcePage(d, spot.page); return toast(t('sources.markGone')) }
  goSourceText(d, p, srcLocate(p.string, spot)[0])
  await renderSourcePage(d, p)
  if (d.closed) return
  showWholeMark(d, mark.id)
  openSourceCard({ d, id: mark.id, edit })
}
function showWholeMark(d, id) { // as little as needed; the start of one that is taller than the view
  const inks = srcInksOf(d, id), view = d.panes.getBoundingClientRect(), gap = uiPx(12)
  if (!inks.length) return
  const top = Math.min(...inks.map(r => r.top)) - gap - view.top, over = Math.max(...inks.map(r => r.bottom)) + gap - view.bottom
  const left = Math.min(...inks.map(r => r.left)) - gap - view.left, beyond = Math.max(...inks.map(r => r.right)) + gap - view.left - d.panes.clientWidth
  if (top < 0 || over > 0) d.panes.scrollTop += top < 0 ? top : Math.min(top, over)
  if (left < 0 || beyond > 0) d.panes.scrollLeft += left < 0 ? left : Math.min(left, beyond)
}

// --- Changes ---
function srcMarksChanged(id, change) { // shown at once; the server's list follows
  const pdf = srcPdf(id)
  if (!pdf) return
  pdf.all = change(pdf.all).sort(srcMarkOrder)
  srcSift()
  srcPdfRev++; srcPdfSig = ''
  paintSourceMarks(); paintSources()
}
async function addSourceMark(d, picked, extra = {}) {
  getSelection().removeAllRanges()
  try {
    const mark = await storeSourceMark(d.id, { quote: picked.quote, spots: picked.spots, label: String(d.labels[picked.spots[0].page - 1]).slice(0, 20), ...extra })
    srcOpen.add(d.id)
    srcMarksChanged(d.id, marks => mark.package_id === 'draft' ? marks : [...marks.filter(m => m.id !== mark.id), mark])
    return mark
  } catch (e) { toast(srcPdfError(e)); return null }
}
async function changeSourceMark(id, mark, changes) {
  try {
    const now = await saveSourceMark(id, mark, changes)
    srcMarksChanged(id, marks => marks.map(m => m.id === mark.id ? { ...now, places: m.places } : m))
    return true
  } catch (e) { toast(srcPdfError(e)); return false }
}
async function dropSourceMark(id, mark) {
  try {
    await eraseSourceMark(id, mark)
    if (srcCard?.id === mark.id) closeSourceCard()
    srcMarksChanged(id, marks => marks.filter(m => m.id !== mark.id))
    return true
  } catch (e) { toast(srcPdfError(e)) }
}
async function deleteSourceMark(id, mark) { // an own one comes back with Undo; nobody can write the one of somebody else again, so that asks
  const own = mark.username === user, project = docProject
  if (!own && !await ask(t(mark.note ? 'sources.deleteNoteAsk' : 'sources.deleteMarkAsk'), { noInput: true, ok: t('common.delete'), danger: true })) return
  if (!own) return dropSourceMark(id, mark)
  if (srcDoc?.id === id && !srcFile.hidden) srcDoc.panes.focus({ preventScroll: true })
  const { quote, spots, label, note, quoted, package_id: pkg = '' } = mark
  const work = dropSourceMark(id, mark).then(done => done || Promise.reject(new Error('kept'))) // it has said why
  await srcUndoable(project, { title: t(note ? 'sources.noteDeleted' : 'sources.markDeleted') }, work, () => storeSourceMark(id, { quote, spots, label, note, quoted }, pkg).then(() => { if (pkg) window.sourceProposal() })).catch(() => {})
}
async function citeSourceMark(id, mark, words) { // words: the quote itself, else only its page
  if (srcDoc?.id !== id && !await openSourceTab(id)) return
  const d = srcDoc
  while (!d.closed && !d.pages.length && !d.failed) await new Promise(done => setTimeout(done, 50))
  if (d.closed || d.failed) return
  const pages = await Promise.all([mark.spots[0], mark.spots.at(-1)].map(spot => srcSpotPage(d, spot)))
  if (!pages.every(Boolean)) return toast(t('sources.markGone'))
  closeSourceCard()
  await quoteSource(d, words ? mark.quote : '', pages.map(p => p.n), () => { if (words && !mark.taken) changeSourceMark(id, mark, { quoted: true }) })
}
const srcMayDrop = mark => mark.username === user || srcMayDecide(mark) || projects.find(p => p.id === docProject)?.role === 'owner'
function sourceMarkItems(id, mark) {
  const items = []
  if (srcMayCite()) items.push({ label: t('sources.quoteWords'), icon: SRC_QUOTE_ICON, run: () => citeSourceMark(id, mark, true) }, { label: t('sources.citePage'), icon: navIcons.citations, run: () => citeSourceMark(id, mark, false) })
  if (mark.username === user) items.push({ label: t(mark.note ? 'sources.editNote' : 'sources.addNote'), icon: ICO_EDIT, run: () => openSourceTab(id, { mark: mark.id, edit: true }) })
  if (srcMayDecide(mark)) items.push({ label: t('packages.acceptMark'), icon: ICO_CHECK, run: () => acceptSourceMark(id, mark) })
  if (srcMayDrop(mark)) items.push({ sep: true }, { label: t('common.delete'), icon: ICO_TRASH, danger: true, run: () => deleteSourceMark(id, mark) })
  return items
}

// --- The card at a highlight, as at a comment ---
const srcCardTyped = () => { const text = srcCardBox.querySelector('textarea'); return !!text && text.value.trim() !== text.defaultValue.trim() }
function openSourceCard(card) {
  if (srcCardTyped()) return srcCardBox.querySelector('textarea').focus() // only sending or closing the card ends it
  srcCard = card
  hideSourceBar(); srcTipHide()
  srcCardBox.hidden = false
  paintSourceMarks()
  paintSourceCard(); showSourceMarkRow()
  srcCard.wait = !!srcCardBox.style.visibility // for its place
  if (!srcCard.wait) focusSourceCard()
}
function focusSourceCard() {
  srcCard.wait = false
  ;(srcCardBox.querySelector('textarea.asked') || srcCardBox).focus({ preventScroll: true })
}
function closeSourceCard() {
  if (!srcCard) return
  srcCard = null
  srcCardBox.hidden = true; srcCardBox.replaceChildren()
  paintSourceMarks(); showSourceMarkRow()
}
const noteSource = (d, picked) => { getSelection().removeAllRanges(); openSourceCard({ d, picked, edit: true }) }
function paintSourceCard() {
  if (srcCard.refs) return paintRefCard()
  const { d, id, picked, edit } = srcCard, mark = id && srcMarksOf(d).find(m => m.id === id)
  if (id && !mark) return closeSourceCard()
  const bar = el('div', 'bar'), acts = el('span', 'barActs'), body = el('div', 'th'), x = icoBtn('ib', ICO_X)
  const spots = (mark || picked).spots, page = mark?.label || d.labels[spots[0].page - 1]
  const title = t(!mark ? 'sources.note' : mark.quoted ? 'sources.quoteOne' : mark.note ? 'sources.note' : 'sources.markOne') + ' · ' + t('sources.pageShort', { n: page })
  srcCardBox.setAttribute('aria-label', title)
  x.title = t('common.close'); x.setAttribute('aria-label', x.title); x.onclick = () => { closeSourceCard(); d.panes.focus({ preventScroll: true }) }
  acts.append(x); bar.append(el('b', 'barTitle', title), acts)
  const quote = el('div', 'qt srcQt ' + (mark ? srcMarkKind(mark) : 'is-note'), mark?.quote || picked.quote)
  if (mark) {
    const head = el('div', 'hd'), av = el('span', 'av'), meta = el('span', 'hdMeta'), tools = el('span', 'acts')
    const tool = (icon, key, run) => { const b = icoBtn('ib', icon); b.title = t(key); b.setAttribute('aria-label', b.title); b.onclick = run; tools.append(b); return b }
    paintAuthorAvatar(av, mark.username)
    meta.append(el('b', 'nm', mark.username), el('span', 'tm', ago(mark.created_at)))
    if (srcMayCite()) tool(SRC_QUOTE_ICON, 'sources.quoteWords', () => citeSourceMark(d.id, mark, true))
    if (mark.username === user && mark.note && !edit) tool(ICO_EDIT, 'sources.editNote', () => { srcCard.edit = true; paintSourceCard() })
    if (srcMayDrop(mark)) tool(ICO_TRASH, 'common.delete', () => deleteSourceMark(d.id, mark)).classList.add('danger')
    head.append(av, meta, tools); body.append(head)
  } else body.className = 'nw'
  if (mark?.quoted && mark.note) return showSourceCard(bar, body, quote, edit && mark.username === user ? sourceNoteField(d, mark, picked, edit) : el('div', 'tx srcNoteText', mark.note))
  if (mark?.note && !edit) body.append(el('div', 'tx srcNoteText', mark.note))
  if (mark?.note && edit && mark.username === user) return showSourceCard(bar, body, sourceNoteField(d, mark, picked, edit), quote) // the field stands where the text was
  if (!mark || mark.username === user && !mark.note) return showSourceCard(bar, body, quote, sourceNoteField(d, mark, picked, edit))
  showSourceCard(bar, body, quote)
}
function showSourceCard(bar, body, ...rest) {
  body.append(...rest)
  const { d, id } = srcCard, mark = id && srcMarksOf(d).find(m => m.id === id)
  if (mark && srcMayDecide(mark)) { // as at every other change of a proposal
    const acts = el('div', 'sugActs'), accept = el('button', 'sugAccept', t('comments.accept'))
    accept.onclick = () => acceptSourceMark(d.id, mark)
    acts.append(accept); body.append(acts)
  }
  srcCardBox.replaceChildren(bar, body)
  quietBar(srcCardBox)
  placeSourceCard()
  const text = srcCardBox.querySelector('textarea')
  if (text) { text.oninput(); if (srcCard.edit) text.focus({ preventScroll: true }) }
}
function sourceNoteField(d, mark, picked, edit) {
  const row = el('div', 'rr'), text = el('textarea', 'commentInput' + (edit ? ' asked' : '')), ok = icoBtn('ib', ICO_SEND)
  text.rows = 1; text.maxLength = 5000; text.placeholder = t(mark ? 'sources.addNote' : 'sources.notePh'); text.setAttribute('aria-label', text.placeholder)
  text.defaultValue = mark?.note || ''
  ok.title = t('common.save'); ok.setAttribute('aria-label', ok.title)
  text.oninput = () => { text.style.height = 'auto'; text.style.height = text.scrollHeight + 'px'; ok.disabled = !text.value.trim() && !mark?.note; placeSourceCard() }
  ok.onclick = async () => {
    const note = text.value.trim()
    if (ok.disabled || !note && !mark) return
    ok.disabled = true
    const saved = mark ? await changeSourceMark(d.id, mark, { note }) : await addSourceMark(d, picked, { note })
    if (!saved) { ok.disabled = false; return }
    if (text.isConnected) closeSourceCard()
  }
  text.onkeydown = e => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); ok.onclick() } }
  row.append(text, ok)
  return row
}
function placeSourceCard() {
  if (!srcCard || srcCardBox.hidden) return
  if (mobileLayout.matches) { srcCardBox.style.cssText = ''; return } // a sheet, placed by the stylesheet
  const inks = srcCard.refs ? srcRefRects(srcCard) : srcInksOf(srcCard.d, srcCard.id || 'new')
  if (!inks.length) { srcCardBox.style.visibility = 'hidden'; return }
  const view = srcCard.d.panes.getBoundingClientRect(), gap = 8, top = Math.min(...inks.map(r => r.top)), bottom = Math.max(...inks.map(r => r.bottom))
  srcCardBox.style.visibility = bottom < view.top || top > view.bottom ? 'hidden' : '' // scrolled away with its passage
  srcCardBox.style.maxHeight = Math.max(uiPx(160), Math.min(uiPx(420), view.height - 2 * gap)) + 'px'
  srcPlaceAt(srcCardBox, srcCard.d, inks, gap, false)
  if (srcCard.wait && !srcCardBox.style.visibility) focusSourceCard()
}
srcCardBox.addEventListener('keydown', e => { if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); if (srcCardTyped()) return; const d = srcCard?.d; closeSourceCard(); d?.panes.focus({ preventScroll: true }) } })
document.addEventListener('pointerdown', e => { // a press elsewhere closes the card, unless it holds text nobody has saved yet
  if (srcCard && !srcCardTyped() && !srcCardBox.contains(e.target) && !e.target.closest('#modal,#toast,#menu,#submenu')) closeSourceCard()
}, true)
