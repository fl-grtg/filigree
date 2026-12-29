// Find (Ctrl+F) in the PDF on screen: the bar and the keys of the editor's own search (94-find.js), whose hits are { p: page, a, b } here, as offsets in p.string.
let srcFindN = 0 // the latest search wins
const srcFindDoc = () => !srcFile.hidden && srcDoc || null
const SRC_FIND_SPLIT = '(?:[-\\u2010\\u00ad][^\\S\\n]*\\n\\s*|\\u00ad)?' // a line end may split any word
function srcFindRegex(q) { // throws for a wrong regular expression
  const flags = 'gu' + (findCase ? '' : 'i')
  if (findRe) return new RegExp(q, flags)
  const char = c => /['’‘]/.test(c) ? "['’‘]" : /["“”„]/.test(c) ? '["“”„]' : /[-\u2010-\u2013]/.test(c) ? '[-\\u2010-\\u2013]\\s*' : c.replace(/[\\^$.*+?()[\]{}|/]/g, '\\$&')
  return new RegExp(q.trim().split(/\s+/).map(word => [...word].map(char).join(SRC_FIND_SPLIT)).join('\\s+'), flags)
}
function srcFindText(p) { // the page with its line ends, and where each letter stands in p.string
  if (p.find) return p.find
  const at = []
  p.items.forEach((item, i) => {
    for (let k = 0; k < item.str.length; k++) at.push(p.starts[i] + k)
    if (item.hasEOL) at.push(p.starts[i] + item.str.length)
  })
  at.push(p.string.length)
  return p.find = { text: p.lines, at }
}
function srcFindOn(p, re) {
  const { text, at } = srcFindText(p), hits = []
  for (const m of (findRe ? text.replace(/\n/g, ' ') : text).matchAll(re)) if (at[m.index + m[0].length] > at[m.index]) hits.push({ p: p.n, a: at[m.index], b: at[m.index + m[0].length] })
  return hits
}
function srcFindTop(d, hit) { // its height in the PDF
  const p = d.pages[hit.p - 1], item = p.items[Math.max(0, p.starts.findLastIndex(s => s <= hit.a))]
  return p.box.offsetTop + p.page.getViewport({ scale: p.scale }).convertToViewportPoint(item.transform[4], item.transform[5])[1]
}
async function markSourceFind(d, sel) { // sel: go to the first hit from where one reads
  const my = ++srcFindN, q = $('fQ').value, was = findHits[findI], kept = was?.p && was
  findHits = []; findI = -1; d.found = null
  let re = null
  try { re = q.trim() && srcFindRegex(q) } catch (e) { return paintFind(false, true) }
  if (!re || !d.pages.length) return paintFind(false) // it goes on when the pages are there
  const seen = kept && srcFindSeen(d), from = seen ? srcFindTop(d, kept) : d.panes.scrollTop, start = seen ? kept.p : sourcePageAt(d), all = new Map()
  const show = (go, done) => {
    const now = findHits[findI]
    findHits = [...all.keys()].sort((a, b) => a - b).flatMap(n => all.get(n))
    findI = now ? findHits.indexOf(now) : -1
    if (go && findI < 0) {
      findI = findHits.findIndex(h => h.p >= start && srcFindTop(d, h) >= from - 1)
      if (findI < 0 && done && findHits.length) findI = 0
    } else if (!go && !now && kept) findI = findHits.findIndex(h => h.p === kept.p && h.a === kept.a)
    paintFind(go && !now && findI >= 0)
    if (!done) $('fN').textContent += ' …'
  }
  let shown = Date.now()
  for (const p of [...d.pages.slice(start - 1), ...d.pages.slice(0, start - 1)]) { // from here on, so the next hit is there at once
    if (!p.items) {
      await sourcePageText(d, p).catch(() => {}) // a damaged page has nothing to find
      if (my !== srcFindN || d !== srcFindDoc()) return
    }
    all.set(p.n, p.items ? srcFindOn(p, re) : [])
    if (Date.now() - shown > 250) { shown = Date.now(); show(sel, false) }
  }
  show(sel, true)
}
const srcFindSeen = d => { const view = d.panes.getBoundingClientRect(), inks = srcInksOf(d, 'hit-now'); return !!inks.length && inks.every(r => r.top > view.top + uiPx(56) && r.bottom < view.bottom && r.left >= view.left && r.right <= view.right) } // not under the bar
async function goSourceFind(d) {
  const hit = findHits[findI], p = d.pages[hit.p - 1]
  if (srcFindSeen(d)) return
  goSourceText(d, p, hit.a)
  await renderSourcePage(d, p)
  if (!d.closed && findHits[findI] === hit && p.divs) showWholeMark(d, 'hit-now')
}
const srcFindMarks = (d, p) => !findOpen || d !== srcFindDoc() ? [] : findHits.flatMap((h, i) => h.p === p.n ? [{ id: i === findI ? 'hit-now' : 'hit', kind: 'is-hit', spots: [{ page: h.p, start: h.a, end: h.b, text: p.string.slice(h.a, h.b) }] }] : [])
