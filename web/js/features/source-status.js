// How far one is with a source (only for oneself), its tags (the keywords in the .bib file), and the search in the text of all PDFs.
let srcReading = {} // key -> state
const SRC_STATES = {
  todo: ['sources.stateTodo', svgI('<circle cx="8" cy="8" r="5.2"/>')],
  reading: ['sources.stateReading', svgI('<circle cx="8" cy="8" r="5.2"/><path d="M8 2.800a5.200 5.200 0 0 1 0 10.400z" fill="currentColor" stroke="none"/>')],
  done: ['sources.stateDone', svgI('<circle cx="8" cy="8" r="5.2"/><path d="M5.700 8.200l1.600 1.600 3-3.400"/>')],
  skip: ['sources.stateSkip', svgI('<circle cx="8" cy="8" r="5.2"/><path d="M5.700 8h4.600"/>')],
}
const srcStateOf = entries => entries.map(e => srcReading[e.key]).find(Boolean) || ''
const srcTagsOf = entries => [...new Set(entries.flatMap(e => srcPlain(e.keywords).split(/[,;]/)).map(tag => tag.trim()).filter(Boolean))]
async function setSrcState(entries, state) { // shown at once
  const keys = [...new Set(entries.map(e => e.key))], before = srcReading, project = docProject
  srcReading = { ...before }
  for (const key of keys) if (state) srcReading[key] = state; else delete srcReading[key]
  paintSources(); paintSourceState()
  try { for (const key of keys) await api('PUT', srcUrl('reading'), { key, state }) } catch (e) {
    if (project !== docProject) return
    srcReading = before; paintSources(); paintSourceState(); toast(e.message)
  }
}
const srcStateItems = entries => {
  const now = srcStateOf(entries)
  return Object.entries(SRC_STATES).map(([state, [name, icon]]) => ({ label: t(name), icon, checked: now === state, run: () => setSrcState(entries, now === state ? '' : state) }))
}
function paintSourceState() { // the buttons in the bar of the PDF
  const d = srcDoc, entry = d && !d.path && (srcEntries ? srcEntryOf(srcEntries, d.id) : d.entry)
  if (!d?.state) return
  d.state.hidden = !entry; d.tags.hidden = !entry || !srcTagItems(srcSiblings(entry)).length
  if (!entry) return
  const state = srcStateOf(srcSiblings(entry)), label = t('sources.status') + (state ? ': ' + t(SRC_STATES[state][0]) : '')
  d.state.innerHTML = SRC_STATES[state || 'todo'][1]; d.state.dataset.state = state
  d.state.title = label; d.state.setAttribute('aria-label', label)
  const tags = srcTagsOf(srcSiblings(entry))
  d.tags.title = t('sources.tags') + (tags.length ? ': ' + tags.join(', ') : ''); d.tags.setAttribute('aria-label', d.tags.title); d.tags.classList.toggle('has', !!tags.length)
  d.tags.onclick = e => { e.stopPropagation(); window.showMenuAt(d.tags, srcTagItems(srcSiblings(entry)), 'right') }
  d.state.onclick = e => { e.stopPropagation(); window.showMenuAt(d.state, srcStateItems(srcSiblings(entry)), 'right') }
}

async function setSrcTags(entries, tags) { // as any other field: at once, or as a part of the proposal
  const value = tags.join(', ').replace(/[&%$#_]/g, '\\$&'), project = docProject
  try {
    if (window.changeSession) {
      await openSourceEntry(entries[0])
      const e = activeFile === entries[0].path && parseBib(getT())[entries[0].at], f = e && bibField(e, 'keywords')
      if (!e || e.invalid || e.key !== entries[0].key || f && !f.simple) return
      if (f) return value ? replaceBib(f.from, f.to, '{' + value + '}') : replaceBib(f.statementFrom, f.statementTo, '')
      return value && addBibField(e, 'keywords', '{' + value + '}')
    }
    if (!await flushTab()) throw new Error(t('nav.stale'))
    for (const e of entries) { e.keywords = value; await api('PUT', srcUrl('fields'), { path: e.path, key: e.key, names: ['keywords'], value }) }
    if (project !== docProject) return
    filesDirty = true; paintSources(true); paintSourceState(); queueSources(0)
  } catch (e) { toast(e.message); queueSources(0) }
}
function srcTagItems(all) {
  const entries = all.filter(e => !srcLocked(e) && !e.wrong)
  if (!entries.length || !srcMayAdd() && !srcMayPropose()) return []
  const own = srcTagsOf(all), known = [...new Set([...srcTagsOf(srcEntries || []), ...own])].sort((a, b) => a.localeCompare(b))
  const put = tags => setSrcTags(window.changeSession ? entries.slice(0, 1) : entries, tags)
  return [...known.length ? [{ scroll: known.map(tag => ({ label: tag, checked: own.includes(tag), run: () => put(own.includes(tag) ? own.filter(x => x !== tag) : [...own, tag]) })) }, { sep: true }] : [],
    { label: t('sources.newTag') + ' …', icon: ICO_PLUS, run: async () => {
      const tag = (await ask(t('sources.newTag'), { maxLen: 60 }))?.replace(/[{}\\,;]/g, ' ').replace(/\s+/g, ' ').trim()
      if (tag && !own.includes(tag)) put([...own, tag])
    } }]
}

// --- In the text of all PDFs ---
let srcHits = null, srcHitsAt = 0 // { q, hits: { source id: { count, pages } }, pending }
const srcHitsOf = pdf => pdf && srcHits?.q === srcQuery.value.trim() ? srcHits.hits[pdf.id] : null
function searchPdfs(wait = 300) { // the list shows what it knows at once; these come a moment later
  clearTimeout(srcHitsAt)
  const q = srcQuery.value.trim(), project = docProject
  if (q.length < 3 || !srcPdfs?.length) { srcHits = null; return }
  srcHitsAt = setTimeout(async () => {
    const found = await api('GET', srcUrl('search') + '?q=' + encodeURIComponent(q)).catch(() => null)
    if (project !== docProject || q !== srcQuery.value.trim()) return
    srcHits = found && { q, ...found }
    paintSources()
    if (found?.pending && srcOn) searchPdfs(1500) // some are still being read
  }, wait)
}
function srcHitRow(id, hit) {
  const row = el('div', 'srcSubRow srcHitRow'), text = el('span', 'srcMarkText'), from = hit.before.length > 28 ? hit.before.indexOf(' ', hit.before.length - 28) + 1 : 0
  row.dataset.mark = 'hit|' + id + '|' + hit.page
  text.append((from ? '…' : '') + hit.before.slice(from), el('mark', null, hit.match), hit.after)
  row.append(text, el('small', null, t('sources.pageShort', { n: hit.label })))
  row.title = hit.before + hit.match + hit.after
  const go = () => openSourceTab(id, { page: hit.page, find: hit.match }).catch(e => toast(e.message))
  row.onclick = e => { e.stopPropagation(); window.closeMenu?.(); go() }; kb(row, go)
  return row
}
async function goSourceWords(d, n, words) { // the page, with these words marked until the next click
  if (!findOpen) $('fQ').value = words // Ctrl+F goes on from here
  goSourcePage(d, n)
  const p = d.pages[n - 1]
  if (!p) return
  await sourcePageText(d, p)
  const at = srcLocate(p.string.toLowerCase(), { start: 0, end: 0, text: words.toLowerCase() })
  if (d.closed || !at) return
  d.found = { id: 'found', found: true, spots: [{ page: n, start: at[0], end: at[1], text: p.string.slice(...at) }] }
  goSourceText(d, p, at[0])
  await renderSourcePage(d, p)
  if (d.closed) return
  if (p.divs) paintPageMarks(d, p)
  showWholeMark(d, 'found')
}
function forgetSourceWords(d) { if (d.found) { d.found = null; paintSourceMarks() } }
