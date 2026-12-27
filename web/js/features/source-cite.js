// Sources and the text: citations and quotes written into the last open Typst text, and the way back from a citation to its page.
const srcMayAdd = () => !!docId && !docResReadonly && !window.changeSession && !window.suggestionDraft // a proposal does not touch the live .bib, as in the cite picker
const srcMayAttach = () => !!docId && !!srcProject && !docResReadonly
const srcMayCite = () => !!docId && docRole !== 'reviewer' && !openedTrashed && !window.suggestionDraft
const srcPlainKey = key => /^[A-Za-z0-9_:-]+(?:\.[A-Za-z0-9_:-]+)*$/.test(key)
const srcCiteText = (key, page = '') => srcPlainKey(key) ? '@' + key + (page && `[${page}]`) : `#cite(label(${JSON.stringify(key)})${page && `, supplement: [${page}]`})`

const SRC_PAGE_WORDS = { de: ['S.', 'S.'], pl: ['s.', 's.'], fr: ['p.', 'p.'] } // one page, several
function srcPageText(labels, lang) {
  const [one, many] = SRC_PAGE_WORDS[lang] || ['p.', 'pp.']
  const [a, b] = [labels[0], labels.at(-1)].map(typstCellText)
  return a === b ? `${one} ${a}` : `${many} ${a}–${b}`
}
const srcTextLang = text => /#set\s+text\s*\([^)]*\blang:\s*"([a-z]{2,3})"/.exec(text)?.[1] || /\blang:\s*"([a-z]{2,3})"/.exec(text)?.[1] || ''
function srcQuoteText(quote, key, labels, lang) { // short: "…" @key[p. 4]; long (over 40 words): a block quote
  const long = quote.split(/\s+/).length > 40
  const text = typstCellText(quote.replace(/‘‘|’’|''|["“”„‟«»]/g, '\u0001').replace(/'/g, '’')).replaceAll('\u0001', long ? '"' : "'") // Typst sets them for the language; single ones inside a quote in the text
  const cite = srcCiteText(key, srcPageText(labels, lang))
  return long ? `#quote(block: true, attribution: [${cite}])[${text}]` : `"${text}" ${cite}`
}

const SRC_CITE = /@([\w:.-]*[\w])(?:\[((?:[^[\]\\]|\\.|\[[^[\]]*\])*)\])?|#?cite\(\s*(?:<([^<>\s]+)>|label\("((?:[^"\\]|\\.)*)"\))\s*(?:,[^()]*?supplement:\s*(?:\[((?:[^[\]\\]|\\.)*)\]|"([^"]*)"))?[^()]*\)/g
const SRC_BLOCK = /#quote\(block: true, attribution: \[.*?\]\)\[.*\]/g // as srcQuoteText writes it
function srcOutside(all, at) { // never into a citation or a quoted block, for example where a page number was just corrected
  for (const pattern of [SRC_CITE, SRC_BLOCK]) for (const m of all.matchAll(pattern)) if (m.index < at && at < m.index + m[0].length) at = m.index + m[0].length
  return at
}
const srcTouched = new Set() // texts where a cursor was set
for (const type of ['pointerdown', 'keydown']) $('cm').addEventListener(type, () => srcTouched.add(docId + '|' + activeFile), true)
const srcTypOpen = () => /\.typ$/i.test(tabName(activeFile)) && !!docId
// At the last cursor of the last open Typst text. The .bib joins the bibliography of the document when it is not there yet.
async function srcInsert(text, bibPath, block = false) { // the inserted range, or null
  if (!lastFiles.some(f => f.path === bibPath)) { toast(t('sources.noEntry')); return null }
  if (srcLastText && !srcLastText.startsWith('@') && !lastFiles.some(f => f.path === srcLastText)) srcLastText = '' // deleted, or renamed by a co-author: the document takes it
  if (!srcTypOpen() && !await switchTab(srcLastText)) return null
  if (!srcTypOpen() || !cm.state.facet(EditorView.editable)) { toast(t('projects.readonly')); return null }
  const listed = mainBibliography(bibPath)
  if (!listed && !await ask(t('zotero.addBibliography', { path: refTo(bibPath, docFolder) }), { noInput: true, ok: t('zotero.insertAnyway') })) return null
  const all = cm.state.doc.toString()
  let at = cm.state.selection.main.to
  if (!at && !srcTouched.has(docId + '|' + activeFile)) at = all.slice(0, /\n*#bibliography\([^\n]*\n*$/.exec(all)?.index ?? all.length).trimEnd().length // no cursor was ever set: the end of the text, not above its title
  at = srcOutside(all, at)
  const before = all.slice(0, at), after = all.slice(at)
  const insert = block ? (!before || before.endsWith('\n\n') ? '' : before.endsWith('\n') ? '\n' : '\n\n') + text + (after.startsWith('\n\n') || !after.trim() ? '' : after.startsWith('\n') ? '\n' : '\n\n')
    : (/[\s([{]$/.test(before) || !before ? '' : ' ') + text + (!after || /^[\s.,;:!?)\]}]/.test(after) ? '' : ' ')
  cm.dispatch({ changes: { from: at, insert }, selection: { anchor: at + insert.trimEnd().length }, scrollIntoView: true, userEvent: 'input' })
  srcCitedAt = 0
  queueSources(1500) // counts the new citation once the text is saved
  return { from: at + insert.indexOf(text) }
}
async function srcCite(key, bibPath) {
  ({ key, path: bibPath } = await citeFromHere(key, bibPath))
  if (await srcInsert(srcCiteText(key), bibPath)) srcShowInserted()
}
function srcShowInserted() { // one ends up where the words now stand
  autoCloseDrawer()
  if (document.body.classList.contains('read')) setView(mobileLayout.matches ? 'editor' : 'split')
  cm.focus()
  requestAnimationFrame(() => cm.dispatch({ effects: EditorView.scrollIntoView(cm.state.selection.main.head, { y: 'center' }) })) // after the switch put the old place back
}
async function quoteSource(d, quote, pages, noted = null) { // quote: '' for a citation without its words; noted: marks the passage as quoted
  const doc = docId, from = activeFile, lang = srcTextLang(mainText())
  getSelection().removeAllRanges()
  try {
    const [entries] = await Promise.all([srcProjectEntries(true), loadSourcePdfs()]), found = srcEntryOf(entries, d.id) // as they are now: key and file may have changed since the paper was opened
    if (docId !== doc) return
    if (!found) return toast(t('sources.noEntry'))
    const entry = await citeFromHere(found.key, found.path)
    if (docId !== doc) return
    const labels = [pages[0], pages.at(-1)].map(n => d.labels[n - 1]), sure = pages.every(d.sure), text = quote ? srcQuoteText(quote, entry.key, labels, lang) : srcCiteText(entry.key, srcPageText(labels, lang))
    const done = await srcInsert(text, entry.path, text.startsWith('#quote'))
    if (!done) { if (isSourceTab(from) && activeFile !== from) await switchTab(from); return }
    noted?.()
    if (!sure) { // the PDF does not say its page numbers: the number waits selected
      const page = srcPageText(labels, lang), at = done.from + text.lastIndexOf(page) + page.search(/\s/) + 1
      cm.dispatch({ selection: { anchor: at, head: done.from + text.lastIndexOf(page) + page.length } })
    }
    srcShowInserted()
  } catch (e) { toast(e.message) }
}

// --- Ctrl+click on a citation ---
function srcCiteAt(line, col) { // { key, page } of the citation under a column
  for (const m of line.matchAll(SRC_CITE)) {
    if (col < m.index || col > m.index + m[0].length) continue
    const extra = m[2] || m[5] || m[6] || '', page = /(?:^|[^\p{L}])(?:pp?|S|s|Seiten?|pages?)\.?\s*(\d+|[ivxlc]+\b)/u.exec(extra) || /(\d+|\b[ivxlc]+\b)/i.exec(extra)
    return { key: m[1] || m[3] || m[4].replace(/\\(.)/g, '$1'), page: page ? page[1] : '' }
  }
  return null
}
function openCitedSource(pos) { // true when the click belongs to a citation whose source has a PDF
  if (!srcProject || !srcTypOpen()) return false
  const line = cm.state.doc.lineAt(pos), hit = srcCiteAt(line.text, pos - line.from)
  if (!hit) return false
  const open = async () => {
    const entry = srcHere((await srcProjectEntries()).filter(e => e.key === hit.key))[0] // another .bib file may use the key for another work
    if (entry) return openSource(entry, hit.page)
    if (srcPdfProject !== docProject) await loadSourcePdfs()
    const pdf = srcPdfs?.find(p => p.key === hit.key)
    return !!pdf && openSourceTab(pdf.id, { label: hit.page })
  }
  open().catch(() => false).then(ok => { if (!ok && window.navAvailable?.('definition')) projectTools('definition', '', pos) })
  return true
}

// --- A click in the preview ---
async function openSource(entry, page = '') { // its PDF, at the page a citation names; its details when it has none
  if (srcPdfProject !== docProject) await loadSourcePdfs()
  const pdf = entry.wrong ? null : (all => matchSourcePdfs(all, srcPdfs || []).map.get(all.find(e => srcSame(e, entry))))(await srcProjectEntries()) || srcPdfs?.find(p => p.key === entry.key)
  if (pdf) return openSourceTab(pdf.id, page ? { label: page } : null)
  await openSourceEntry(entry)
  return true
}
async function srcEntryIn(path, at, text = '') { // the entry at a place of a .bib file
  const idx = parseBib(text || cachedText(path)).findIndex(e => e.from <= at && at <= e.to)
  return (await srcProjectEntries()).find(e => e.path === path && e.at === idx) || null
}
async function openSourceIn(path, at) {
  const entry = await srcEntryIn(path, at)
  return entry ? openSource(entry) : showBibSources(path)
}
function srcDestEntry(dest) { // the .bib entry printed on the line where an internal link ends
  const { items, y } = pvDestText(dest) || {}
  if (!items) return null
  const M = smMap()
  for (const [ii, it] of items.entries()) {
    if (it.rot || !/\p{L}/u.test(it.s || '') || it.y < y || it.y - y > 2 * (it.h || 10)) continue
    const spot = smTokenAt(M, dest.page, ii, 0), place = spot && smResolve(M, spot.ti, 0)
    if (/\.bib$/i.test(place?.key || '')) return place
  }
  return null
}
async function openPaperCite(pi, fx, fy, dest = null) { // true when the point on the page (as parts of its width and height), or the link there, belongs to a citation
  if (!bibAlone() || window.Present?.isOn()) return false
  if (!dest) { // the brackets around a linked number belong to it
    const link = (pvLinks[pi] || []).find(l => { const lx = fx * l.vw, ly = fy * l.vh, h = l.y1 - l.y0; return l.dest && ly > l.y0 - 2 && ly < l.y1 + 2 && lx > l.x0 - h / 2 && lx < l.x1 + h / 2 })
    if (link) { dest = link.dest; fx = (link.x0 + link.x1) / 2 / link.vw; fy = (link.y0 + link.y1) / 2 / link.vh }
  }
  const M = smMap(), items = pvTexts[pi] || [], x = fx * (items[0]?.vw || 1), y = fy * (items[0]?.vh || 1), ii = items.findIndex(it => !it.rot && String(it.s || '').trim() && x >= it.x0 - 1 && x <= it.x0 + (it.w || 0) + 1 && Math.abs(y - it.y) <= (it.h || 10) / 2 + 2)
  const spot = ii < 0 ? null : smTokenAt(M, pi, ii, Math.min(items[ii].s.length - 1, Math.max(0, Math.floor((x - items[ii].x0) / (items[ii].w || 1) * items[ii].s.length)))), from = spot && smResolve(M, spot.ti, spot.k)
  let cite = null
  if (from && !/\.bib$/i.test(from.key || '')) {
    const text = M.srcs.find(s => (s.key || '') === (from.key || ''))?.text || '', start = smLineStart(text, from.at)
    cite = srcCiteAt(text.slice(start, smLineEnd(text, from.at)), from.at - start)
  }
  const target = dest && srcDestEntry(dest)
  if (!cite && !target) return false
  const entry = target && await srcEntryIn(target.key, target.at, M.srcs.find(s => s.key === target.key)?.text) || cite && srcHere((await srcProjectEntries()).filter(e => e.key === cite.key))[0]
  return !!entry && openSource(entry, cite?.key === entry.key ? cite.page : '')
}
