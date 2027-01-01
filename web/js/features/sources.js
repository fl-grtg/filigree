// Sources panel: the entries of the project's .bib files. The .bib files stay the only list.
const srcList = $('srcList'), srcQuery = $('srcQ')
const srcTexts = new Map() // path -> { version, text }
const srcGroupNames = ['state', 'used', 'content', 'tags', 'files', 'people'], srcPicks = Object.fromEntries(srcGroupNames.map(g => [g, new Set()])), srcOptions = Object.fromEntries(srcGroupNames.map(g => [g, []])), srcCounts = Object.fromEntries(srcGroupNames.map(g => [g, new Map()]))
const srcOpen = new Set(), srcShut = new Set() // sources unfolded by hand, and folded ones among those a search or filter unfolds
let srcAsked = '', srcWanted = '' // that search and filter; the .bib file to show once the list is there
const srcComing = new Map() // paper id -> paper just added in the search, until its entry is in the list
let srcRecent = [] // keys added while the panel is open: they stay on top
let srcEntries = null, srcCited = {}, srcCitedAt = 0, srcTimer = 0, srcSeq = 0, srcSig = '', srcMatches = { map: new Map(), rest: [] }

async function srcProjectEntries(fresh = false) { // of every .bib file as it is now; an open one counts with its unsaved text
  if (!docId || !docProject) return []
  await loadProjectFiles(fresh)
  const paths = lastFiles.filter(f => /\.bib$/i.test(f.path))
  const texts = await Promise.all(paths.map(async f => {
    if (f.path === activeFile) return getT()
    const s = window.changeSession, staged = s?.files.get(sessionKey({ kind: 'file', path: f.path }))
    if (staged) return (s.original ? staged.base : staged.content) || ''
    const held = srcTexts.get(f.path)
    if (held && held.version === f.version && held.project === docProject) return held.text
    const project = docProject, { text, version } = await fileRead(f.path)
    srcTexts.set(f.path, { project, version, text }) // of these bytes: the file may be newer than the list, and an undo brings an old version back
    return text
  }))
  const entries = texts.flatMap((text, i) => citeEntriesOf(text, paths[i].path, true)), titles = Object.fromEntries(entries.map(e => [e.key, srcPlain(e.title)]))
  if (JSON.stringify(titles) !== JSON.stringify(srcTitles)) { srcTitles = titles; tabSig = ''; paintTabs(false) }
  return entries
}

function syncSources(project, on) { // from syncWs(): the member's open project, and whether the panel is on screen
  if (project !== srcProject) srcLastText = ''
  if (docId && !tplName && /\.typ$/i.test(tabName(activeFile))) srcLastText = activeFile
  if (project !== srcProject) {
    forgetSourcePdfs()
    srcProject = project
    srcSide.hidden = !project
    srcEntries = null; srcCited = {}; srcCitedAt = 0; srcSig = ''
    srcTexts.clear()
    srcOpen.clear(); srcShut.clear(); for (const set of Object.values(srcPicks)) set.clear()
    srcComing.clear(); srcRecent = []; srcFindState = {}
    srcQuery.value = ''
    $('srcAdd').hidden = true // until the list tells what one may do here
    $('srcMenu').hidePopover()
  }
  const shown = on && !srcOn
  if (shown) srcRecent = []
  srcOn = on
  if (project && !on && srcDoc) { clearTimeout(srcTimer); srcTimer = setTimeout(() => loadSourcePdfs().catch(() => {}), 1500) } // only the paper is on screen: notes of others still appear
  if (!on || !project) return
  paintSources() // the paper on screen is marked in the list
  queueSources(shown ? 0 : 400)
}
function srcFollow() { // what changes in the open .bib file shows in the list and the tabs at once
  if (!srcEntries || !bibAlone() || !/\.bib$/i.test(activeFile)) return
  const at = srcEntries.findIndex(e => e.path === activeFile), rest = srcEntries.filter(e => e.path !== activeFile)
  rest.splice(at < 0 ? rest.length : at, 0, ...citeEntriesOf(getT(), activeFile, true)); srcEntries = rest
  srcTitles = Object.fromEntries(rest.map(e => [e.key, srcPlain(e.title)]))
  tabSig = ''; paintTabs(false); paintSources()
}
function queueSources(wait = 400) { clearTimeout(srcTimer); srcTimer = setTimeout(loadSources, wait) }

async function loadSources() {
  if (!srcOn || !srcProject || !docId) return
  const project = srcProject, seq = ++srcSeq
  try {
    let usage = null
    if (Date.now() - srcCitedAt > 10000) {
      srcCitedAt = Date.now()
      usage = api('GET', `/api/projects/${project}/bib-usage`).then(r => { if (project === srcProject) { srcCited = r.usage || {}; paintSources() } }, () => {})
    }
    const [entries] = await Promise.all([srcProjectEntries(), loadSourcePdfs(), srcEntries ? null : usage]) // the first list is grouped right from the start
    if (seq !== srcSeq || project !== srcProject) return
    srcEntries = entries
    if (srcWanted) { srcPicks.files.clear(); srcPicks.files.add(srcWanted); srcWanted = '' }
    paintSources(); paintSourceState()
  } catch (e) { if (seq === srcSeq) { console.warn('sources', e); if (!srcEntries) srcList.replaceChildren(el('div', 'histEmpty', e.message)) } }
}

const SRC_ACCENTS = { '"': '\u0308', "'": '\u0301', '`': '\u0300', '^': '\u0302', '~': '\u0303', '=': '\u0304', '.': '\u0307', c: '\u0327', v: '\u030c', H: '\u030b', r: '\u030a', k: '\u0328', u: '\u0306' }
const srcPlain = raw => String(raw || '').replace(/\\(?:(["'`^~=.])\s*|([cvHrku])(?:\s+|(?=\{)))\{?\\?([A-Za-z])\}?/g, (all, mark, name, letter) => letter + SRC_ACCENTS[mark || name]) // a BibTeX value as people read it
  .replace(/\\ss\b\s?/g, 'ß').replace(/\\([&%$#_])/g, '$1').replace(/[{}]/g, '').replace(/\s+/g, ' ').trim().normalize('NFC')
const srcPeople = e => { // Kim & Park, Kim et al.
  const names = zoteroSplitTop(e.author, ' and ').map(p => zoteroOuterBraced(p) ? p : p.includes(',') ? zoteroSplitTop(p, ',')[0] : p.split(/\s+/).at(-1)).map(srcPlain)
  return names.length > 2 || /^others$/i.test(names[1]) ? t('sources.etAl', { name: names[0] }) : names.join(' & ')
}
const srcWords = e => srcPlain([e.key, e.title, e.year, e.author, e.keywords].join(' ')).toLowerCase()

function showBibSources(path) { // the panel, with only this file when there are several
  srcWanted = path; filesDirty = true
  window.setSide(false, false, 'sources'); queueSources(0)
}
async function openSourceEntry(entry) { // its details
  if (bibShown() && bibShown() !== entry.path + '|' + entry.at) closePop(true) // the card belongs to the source one leaves
  if (!await openBibAt(entry.path, entry.at) || activeFile !== entry.path) return
  if (bibHeld() && bibShown() === entry.path + '|' + entry.at && bibFace(activeFile)?.entry?.key === entry.key) return autoCloseDrawer() // one already writes in it
  bibQuery = ''; bibRaw = false; bibModes.delete(bibIdentity)
  window.refreshBibAfterSync?.(entry.key, entry.at)
  autoCloseDrawer()
}

// --- The list: one row per source, its highlights and notes unfold below ---
const srcMarkWords = m => (m.quote + ' ' + m.note).toLowerCase()
const srcNameOf = entry => srcPlain(entry.title) || '@' + entry.key
const srcLink = entry => window.projectZoteroLink?.(docProject, entry.path) || null // its file is a Zotero collection: sources come and go there
const srcLocked = entry => { const link = srcLink(entry); return !!link && link.direction !== 'both' } // each sync writes that file anew
const srcWrong = entry => entry?.wrong ? t(BIB_WRONG[entry.wrong.kind], entry.wrong) : ''
const srcRank = item => { const at = item.entry ? srcRecent.indexOf(item.entry.key) : -1; return at < 0 ? srcRecent.length : at }
function srcItems() {
  const rows = srcGroups(srcEntries).flatMap(group => { // each PDF keeps a row, also when two entries of one work have their own
    const byPdf = new Map()
    for (const e of srcHere(group)) { const id = srcMatches.map.get(e)?.id || ''; byPdf.set(id, [...byPdf.get(id) || [], e]) }
    return [...byPdf.values()]
  })
  return [...rows.map(all => {
    const entry = all[0], pdf = srcMatches.map.get(entry), name = srcNameOf(entry)
    return { entry, files: all.map(e => e.path), shown: all.map(e => e.path + '|' + e.at), pdf, id: pdf?.id || entry.path + '|' + entry.key, name, about: [srcPeople(entry), (/\d{4}/.exec(entry.year) || [''])[0]].filter(Boolean).join(' '), words: all.map(srcWords).join(' ') + ' ' + name.toLowerCase(), cited: all.some(e => srcCited[e.key]), year: entry.year, state: srcStateOf(all), tags: srcTagsOf(all) }
  }), ...srcMatches.rest.map(pdf => ({ files: [], pdf, id: pdf.id, name: pdf.title || (pdf.key ? '@' + pdf.key : t('sources.paper')), about: t('sources.looseOne'), words: (pdf.title + ' ' + pdf.key).toLowerCase(), cited: false, year: '', state: '', tags: [] }))]
    .sort((a, b) => srcRank(a) - srcRank(b) || a.name.localeCompare(b.name) || a.year.localeCompare(b.year))
}
const ICO_GET = svgI('<path d="M8 2.5v7.5M4.8 7L8 10.2 11.2 7M3 13.2h10"/>'), ICO_NO_PDF = svgI('<path d="M9 2H4.500a1 1 0 0 0-1 1v10a1 1 0 0 0 1 1h7a1 1 0 0 0 1-1V5.500zM9 2v3.500h3.500M6 9.800h4"/>'), ICO_PUT = svgI('<path d="M8 10.5V3M4.8 6L8 2.8 11.2 6M3 13.2h10"/>')
const SRC_GET_ICON = svgI('<path d="M9 1.8H4.6a1.1 1.1 0 0 0-1.1 1.1v10.2a1.1 1.1 0 0 0 1.1 1.1h6.8a1.1 1.1 0 0 0 1.1-1.1V5.3z"/><path d="M8 7.2v4M6 9.2h4"/>')
const ICO_TWICE = svgI('<path d="M6 6h7v7H6zM3.500 10H3V3h7v.500"/>')
const ICO_COPY_TO = svgI('<path d="M8.500 3H3v10h10V8.500M10 3h3v3M13 3L7.500 8.500"/>')
const ICO_TO_FILE = svgI('<path d="M2.500 8h8M7.500 5l3 3-3 3M13.500 3v10"/>')
const ICO_FILE_PDF = svgI('<path d="M9 2H4.500a1 1 0 0 0-1 1v10a1 1 0 0 0 1 1h7a1 1 0 0 0 1-1V5.500zM9 2v3.500h3.500"/>')
const ICO_TAG = svgI('<path d="M2.500 7.200V2.500h4.700l6.300 6.300-4.700 4.700z"/><path d="M5.300 5.300v.01"/>')
const ICO_WARN = svgI('<path d="M8 2.600L14 13H2zM8 6.500v3M8 11.200v.1"/>')
const SRC_CONTENT = { notes: m => !!m.note, marks: m => !m.note }
function srcFilter(items, words) { // what the search and the filter leave, with the counts of the menu
  const { state, used, content, tags, files, people } = srcPicks, add = (counts, key) => counts.set(key, (counts.get(key) || 0) + 1)
  for (const counts of Object.values(srcCounts)) counts.clear()
  const kinds = [...content].filter(k => SRC_CONTENT[k])
  const has = (item, marks, key) => key === 'pdf' ? !!item.pdf : key === 'noPdf' ? !item.pdf : marks.some(SRC_CONTENT[key])
  return items.flatMap(item => {
    const all = item.pdf?.marks || [], own = words.every(w => item.words.includes(w))
    const found = own ? all : all.filter(m => { const text = srcMarkWords(m) + ' ' + item.words; return words.every(w => text.includes(w)) })
    const hits = srcHitsOf(item.pdf)
    if (!own && !found.length && !hits) return []
    const theirs = people.size ? found.filter(m => people.has(m.username)) : found
    const use = item.cited ? 'cited' : 'new', holds = marks => !content.size || [...content].some(k => has(item, marks, k))
    const fits = { state: !state.size || state.has(item.state), used: !used.size || used.has(use), content: holds(theirs), tags: !tags.size || item.tags.some(tag => tags.has(tag)), files: !files.size || item.files.some(f => files.has(f)), people: !people.size || theirs.length > 0 }
    const but = (...names) => srcGroupNames.every(g => fits[g] || names.includes(g)) // what one would see with other choices in this group
    if (but('state') && item.state) add(srcCounts.state, item.state)
    if (but('used')) add(srcCounts.used, use)
    if (but('content')) for (const { key } of srcOptions.content) if (has(item, theirs, key)) add(srcCounts.content, key)
    if (but('tags')) for (const tag of item.tags) add(srcCounts.tags, tag)
    if (but('files')) for (const file of item.files) add(srcCounts.files, file)
    if (but('people', 'content') && holds(found)) for (const name of new Set(found.map(m => m.username))) add(srcCounts.people, name)
    if (!but()) return []
    const marks = kinds.length && !content.has('pdf') ? theirs.filter(m => kinds.some(k => SRC_CONTENT[k](m))) : theirs
    return [{ ...item, marks, hits, unfold: words.length && !own || people.size || kinds.length }]
  })
}
const srcFilters = panelFilter('src', {
  find: 'sources.findOptions', none: 'sources.noOptions', labels: { state: 'sources.status', tags: 'sources.tags', used: 'sources.used', content: 'sources.content', files: 'comments.files', people: 'sources.people' },
  options: srcOptions, selected: srcPicks, counts: srcCounts, changed: () => paintSources(),
  face: (group, { key, label }) => {
    if (group === 'state') { const icon = el('span', 'srcState'); icon.innerHTML = SRC_STATES[key][1]; return [icon, el('span', 'reviewName', label)] }
    if (group !== 'people') return [el('span', 'reviewName', label)]
    const av = el('span', 'reviewAv')
    paintAuthorAvatar(av, key)
    return [av, el('span', 'reviewName', label)]
  },
})

function srcButton(icon, label, run, extra = '') {
  const b = icoBtn('srcAct' + extra, icon)
  b.title = label; b.setAttribute('aria-label', label)
  b.onclick = e => { e.stopPropagation(); run(b) }
  return b
}
function srcSpinner() {
  const icon = el('span', 'srcIcon')
  icon.append(el('span', 'spin'))
  return icon
}
function srcComingRow(paper) { // added a moment ago: on its way into the .bib file
  const row = el('div', 'srcRow'), top = el('div', 'srcTop'), name = el('b')
  row.setAttribute('aria-busy', 'true'); row.title = paper.title
  name.textContent = paper.title; top.append(name)
  if (paper.free_pdf) top.append(el('small', null, t('sources.pdfComing')))
  row.append(srcSpinner(), top)
  return row
}
function srcRow(item) { // a click opens the PDF, or else the entry, and unfolds its notes; the arrow only folds
  const { entry, pdf, marks, hits } = item, row = el('div', 'srcRow'), top = el('div', 'srcTop'), acts = el('div', 'srcActs')
  if (entry) { row.dataset.key = entry.key; row.dataset.path = entry.path }
  row.dataset.item = item.id
  const link = entry && srcLink(entry), wrong = srcWrong(entry) || (bibDraft(entry) ? t('sources.draftKept') : '')
  row.title = [wrong, item.name, item.about, entry && '@' + entry.key, item.state && t(SRC_STATES[item.state][0]), item.tags.join(', '), srcOptions.files.length && item.files.join(', '), link && window.zoteroLinkTitle(link)].filter(Boolean).join('\n')
  const read = () => openSourceTab(pdf.id).catch(e => toast(e.message)), kids = () => [...marks.map(m => srcMarkRow(pdf.id, m)), ...(hits?.pages || []).map(hit => srcHitRow(pdf.id, hit))], folds = marks.length > 0 || !!hits, open = folds && (item.unfold ? !srcShut.has(item.id) : srcOpen.has(item.id))
  if (entry && srcBusy.has(entry.key)) row.append(srcSpinner())
  else if (wrong) {
    const sign = srcButton(ICO_WARN, wrong + ' ' + t('sources.repair'), () => openSourceEntry(entry), ' srcWarn')
    sign.classList.add('srcIcon'); row.append(sign)
  }
  else if (pdf) {
    const icon = srcButton('<span class="ti" data-kind="pdf" aria-hidden="true"></span>', t('sources.openPdf'), read, ' srcPdf')
    icon.classList.add('srcIcon'); row.append(icon)
  } else {
    const ways = srcMayAttach() ? srcPdfWays(entry).filter(i => !i.disabled) : [], icon = ways.length ? srcButton(navIcons.citations + SRC_GET_ICON, t('sources.addPdf'), b => ways.length > 1 ? window.showMenuAt(b, ways) : ways[0].run(), ' srcGet') : el('span')
    icon.classList.add('srcIcon'); row.append(icon)
    if (!ways.length) icon.innerHTML = navIcons.citations
  }
  top.append(el('b', null, item.name))
  if (link) {
    const mark = el('span', 'srcZ' + (link.last_error ? ' bad' : ''), bibFrom(link) === 'mendeley' ? 'M' : 'Z')
    mark.title = window.zoteroLinkTitle(link); top.append(mark)
  }
  if (item.state) {
    const sign = el('span', 'srcState')
    sign.dataset.state = item.state; sign.innerHTML = SRC_STATES[item.state][1]
    row.dataset.state = item.state; top.append(sign)
  }
  if (entry && srcBusy.has(entry.key)) top.append(el('small', null, t('sources.pdfComing')))
  else if (hits || marks.length) top.append(el('small', null, hits ? hits.count : marks.length))
  row.append(top)
  row.classList.toggle('on', !!pdf && activeFile === '@source/' + pdf.id || !!bibShown() && (item.shown || []).includes(bibShown()))
  const more = srcButton(ICO_MORE, t('sources.actions'), b => window.showMenuAt(b, srcMenuItems(entry, pdf, row), 'left'))
  if (entry && srcMayCite() && !(entry.wrong && entry.wrong.kind !== 'double')) acts.append(srcButton(SRC_QUOTE_ICON, t('sources.cite'), () => srcCite(entry.key, entry.path).catch(e => toast(e.message)), ' srcCite'))
  acts.append(more)
  row.append(acts)
  if (folds) {
    const arrow = el('span', 'srcFold')
    arrow.innerHTML = ICO_NEXT
    row.classList.add('folds'); row.setAttribute('aria-expanded', String(open))
    arrow.onclick = e => { e.stopPropagation(); fold() }
    row.append(arrow)
  }
  row.oncontextmenu = e => { e.preventDefault(); more.click() }
  const go = () => {
    if (!row.classList.contains('on')) { if (pdf) read(); else openSourceEntry(entry) } // the paper comes first; its notes unfold with it
    else if (!folds) return
    if (folds && !(row.getAttribute('aria-expanded') === 'true' && !row.classList.contains('on'))) fold()
  }
  const fold = () => {
    const set = item.unfold ? srcShut : srcOpen
    if (!set.delete(item.id)) set.add(item.id)
    const on = row.getAttribute('aria-expanded') !== 'true' // here and not by a new list: the arrow turns
    row.setAttribute('aria-expanded', String(on))
    if (on) return row.after(...kids())
    while (row.nextElementSibling?.classList.contains('srcSubRow')) row.nextElementSibling.remove()
  }
  row.onclick = e => { e.stopPropagation(); window.closeMenu?.(); go() }; kb(row, go)
  return [row, ...open ? kids() : []]
}
const SRC_KIND_ICONS = { 'is-note': ICO_COMMENT, 'is-mark': SRC_MARK_ICON, 'is-quoted': SRC_QUOTE_ICON }
function srcMarkRow(id, mark) {
  const kind = srcMarkKind(mark), row = el('div', 'srcSubRow srcMarkRow ' + kind), acts = el('div', 'srcActs'), meta = el('small', null, t('sources.pageShort', { n: mark.label }))
  row.dataset.mark = mark.id
  row.classList.toggle('on', srcCard?.id === mark.id)
  row.innerHTML = SRC_KIND_ICONS[kind]
  if (srcOptions.people.length > 1 || mark.username !== user) {
    const av = el('span', 'reviewAv')
    paintAuthorAvatar(av, mark.username)
    meta.append(av)
  }
  row.append(el('span', 'srcMarkText', !mark.quoted && mark.note || mark.quote), meta)
  row.title = [mark.note, mark.quote, [t('sources.pageShort', { n: mark.label }), mark.username, mark.quoted && t('sources.cited')].filter(Boolean).join(' · ')].filter(Boolean).join('\n')
  if (srcMayCite()) acts.append(srcButton(SRC_QUOTE_ICON, t('sources.quoteWords'), () => citeSourceMark(id, mark, true).catch(e => toast(e.message)), ' srcCite'))
  const items = sourceMarkItems(id, mark)
  if (items.length) {
    const more = srcButton(ICO_MORE, t('sources.markActions'), b => window.showMenuAt(b, items, 'left'))
    acts.append(more)
    row.oncontextmenu = e => { e.preventDefault(); more.click() }
  }
  row.append(acts)
  const go = () => openSourceTab(id, { mark: mark.id }).catch(e => toast(e.message))
  row.onclick = e => { e.stopPropagation(); window.closeMenu?.(); go() }; kb(row, go)
  return row
}
function showSourceMarkRow() { // the one whose card is open
  for (const row of srcList.querySelectorAll('.srcMarkRow')) row.classList.toggle('on', srcCard?.id === row.dataset.mark)
}
function srcPdfWays(entry) { // how a source without a PDF gets one
  const facts = srcFacts(entry), taken = srcKeyTaken(entry.key)
  return [{ label: t('sources.getFree'), icon: ICO_GET, disabled: !facts.doi || taken, run: () => fetchSourcePdf(facts.doi, facts) }, { label: t('sources.uploadPdf') + ' …', icon: ICO_PUT, disabled: taken, run: () => pickSourcePdf(facts) }]
}
function srcMenuItems(entry, pdf, row = null) { // one menu for the row (row), the tab and the bar of the paper. What concerns only the PDF stands under its own name
  const items = [], all = entry ? srcSiblings(entry) : [], plain = list => list.map(({ icon, ...item }) => item)
  if (srcMayAttach() && !(entry && all.every(e => srcLocked(e) || e.wrong))) items.push({ label: t('sources.rename'), icon: ICO_EDIT, run: () => renameSource(entry, pdf) })
  if (entry && (!row || document.documentElement.classList.contains('touch-input'))) items.push({ label: t('sources.cite'), quote: true, icon: SRC_QUOTE_ICON, disabled: !srcMayCite(), run: () => srcCite(entry.key, entry.path).catch(e => toast(e.message)) }) // a row has a button for it
  items.push(...all.map(e => ({ label: all.length > 1 ? t('sources.showEntryIn', { file: e.path }) : t('sources.showEntry'), icon: navIcons.citations, shows: e.path, run: () => openSourceEntry(e) })))
  if (entry && srcProject) {
    const tags = srcTagItems(all)
    items.push({ label: t('sources.status'), icon: SRC_STATES[srcStateOf(all) || 'todo'][1], submenu: plain(srcStateItems(all)) })
    if (tags.length) items.push({ label: t('sources.tags'), icon: ICO_TAG, submenu: plain(tags) })
  }
  const mine = srcMayAdd() ? all.filter(e => !srcLink(e)) : []
  if (all.length && !entry.wrong) {
    const from = all[0], near = srcMayAdd() ? srcBibs().filter(p => !all.some(e => e.path === p)) : [], away = window.changeSession ? [] : projects.filter(p => p.id !== docProject && projectEditable(p))
    const goals = run => { // the other .bib files here, then the other projects; one with several .bib files asks which
      const list = [...near.map(to => ({ label: to, run: () => run({ to }) })), ...near.length && away.length ? [{ sep: true }] : [], ...away.map(p => {
        const bibs = (p.files || []).filter(f => /\.bib$/i.test(f.path) && !bibLinkOf(f)).map(f => f.path), go = to => run({ to_project: p.id, to }, p.title)
        return bibs.length > 1 ? { label: p.title, submenu: [{ scroll: bibs.map(to => ({ label: to, run: () => go(to) })) }] } : { label: p.title, run: () => go('') }
      })]
      return list.length ? [{ scroll: list }] : []
    }
    if (mine.length) items.push({ ...sidebarMenuItem('duplicate', () => copySource(mine[0], {}), { what: 'file' }), title: '', icon: ICO_TWICE })
    if (goals().length) items.push({ ...sidebarMenuItem('copy', null, { what: 'file' }), title: '', icon: ICO_COPY_TO, submenu: goals((goal, name) => copySource(from, goal, name)) })
    if (goals().length && all.length === 1 && mine.length && !bibDraft(entry)) items.push({ ...sidebarMenuItem('move', null, { what: 'file' }), title: '', icon: ICO_TO_FILE, submenu: goals((goal, name) => name ? removeSource(entry, pdf, { goal, name }) : moveSource(entry, goal.to)) })
  }
  const paper = []
  if (pdf) paper.push({ label: t('sources.download'), icon: ICO_GET, run: () => downloadSourcePdf(pdf.id) })
  if (srcMayAttach()) paper.push(...!pdf ? srcPdfWays(entry) : [
    { label: t('sources.replace') + ' …', icon: ICO_PUT, run: () => pickSourcePdf({ ...entry ? srcFacts(entry) : { key: pdf.key, doi: pdf.doi, title: pdf.title }, source_id: pdf.id }) },
    !entry && { label: t('sources.moveTo'), icon: ICO_LINK, run: async () => { const entries = await srcProjectEntries(); chooseSource(entries, e => assignSourcePdf(pdf, e, entries), !entry && srcMayAdd() ? { title: pdf.title } : null) } },
    { label: t('sources.removePdf'), icon: ICO_NO_PDF, run: () => removeSource(null, pdf) }].filter(Boolean))
  if (window.changeSession && entry && bibShown() && entry.path === activeFile && !srcLocked(entry)) items.push({ label: t('sources.remove'), icon: ICO_TRASH, danger: true, run: () => deleteBibEntry(entry) })
  if (paper.length) items.push(...entry ? [{ label: pdf ? 'PDF' : t('sources.addPdf'), icon: pdf ? ICO_FILE_PDF : ICO_PUT, submenu: plain(paper) }] : [{ sep: true }, ...paper]) // a PDF without an entry has nothing else
  if (mine.length) items.push({ sep: true }, ...mine.map(e => ({ label: all.length > 1 ? t('sources.removeFrom', { file: e.path }) : t('sources.remove'), icon: ICO_TRASH, danger: true, run: () => removeSource(e, pdf) })))
  return items
}
const srcMayPropose = () => { // a source as part of a proposal, from every tab: the PDF one reads cannot be edited itself
  const s = window.changeSession
  return !!s && !s.original && !s.busy && s.package?.files?.length !== 0 && (!s.package || s.package.author === user || ['owner', 'editor'].includes(docRole)) && !!srcBibs().length
}
const srcBibs = () => lastFiles.map(f => f.path).filter(zoteroCiteTarget) // the .bib files one may write a source into
async function moveSource(entry, to) { // into another .bib file; its PDF, notes and citations stay
  const project = docProject, shown = activeFile === entry.path && bibFace(activeFile)?.entry?.key === entry.key
  try {
    if (!await flushTab()) throw new Error(t('nav.stale'))
    await api('POST', srcUrl('moves'), { path: entry.path, key: entry.key, to })
    if (project !== docProject) return
    filesDirty = true
    const own = docBibPaths(), entries = await srcProjectEntries(true), now = entries.find(e => e.path === to && e.key === entry.key)
    srcEntries = entries.filter(e => !(e.path === entry.path && e.key === entry.key)); paintSources(true)
    if (shown && now) await openSourceEntry(now)
    if (srcCited[entry.key] && own.includes(entry.path) && !own.includes(to)) toast({ title: t('sources.moveUnread', { file: to }), duration: 8000, action: { label: t('sources.undo'), onClick: () => now && moveSource(now, entry.path) } })
    queueSources(1000)
  } catch (e) { toast(e.detail?.code === 'key_used' ? t('sources.keyThere', { key: entry.key, file: to }) : e.message) }
}
async function setSourceFiles(entries, files) { // the .bib files one work stands in, at least one
  const { key } = entries[0], before = entries.map(e => e.path), more = files.filter(p => !before.includes(p)), gone = entries.filter(e => !files.includes(e.path)), own = docBibPaths()
  const taken = more.find(p => srcEntries?.some(e => e.path === p && e.key?.toLowerCase() === key.toLowerCase()))
  if (taken) return toast(t('sources.keyThere', { key, file: taken }))
  if (more.length && files.filter(p => own.includes(p)).length > 1) return toast(t('sources.readBoth', { key }), null, null, 8000)
  if (more.length === 1 && entries.length === 1 && gone.length) return moveSource(entries[0], more[0])
  const project = docProject
  try {
    if (!await flushTab()) throw new Error(t('nav.stale'))
    for (const to of more) await api('POST', srcUrl('copies'), { path: entries[0].path, key, to })
    if (project !== docProject) return
    filesDirty = true
    srcEntries = await srcProjectEntries(true); paintSources(true)
    const stays = srcEntries.find(e => e.path === files[0] && e.key === (entries.find(x => x.path === files[0])?.key || key))
    if (stays && gone.some(e => e.path === activeFile)) await openSourceEntry(stays)
    for (const e of gone) await removeSource(e, null)
    paintBibFiles(); queueSources(0)
    if (srcCited[key] && before.some(p => own.includes(p)) && !files.some(p => own.includes(p))) toast({ title: t('sources.moveUnread', { file: files.join(', ') }), duration: 8000, action: { label: t('sources.undo'), onClick: () => stays && setSourceFiles(srcSiblings(stays), before) } })
  } catch (e) { toast(e.message); queueSources(0) }
}
async function copySource(entry, goal, name = '') { // its PDF and one's own notes come along
  const project = docProject
  try {
    if (!await flushTab()) throw new Error(t('nav.stale'))
    const res = await api('POST', srcUrl('copies'), { path: entry.path, key: entry.key, ...goal })
    if (name) return toast(t(res.added ? 'sources.copiedTo' : 'sources.copyThere', { file: name }), null, null, 3500)
    if (project !== docProject) return
    filesDirty = true
    await srcProjectEntries(true); await loadSourcePdfs(); await loadSources()
    const made = srcEntries?.find(e => e.path === res.path && e.key === res.key)
    if (made && !goal.to) await renameSource(made, srcPdfs?.find(p => p.key === made.key)) // two of one name would be hard to tell apart
  } catch (e) { toast(e.message) }
}
const srcTwins = entry => srcEntries && !tplName ? srcSiblings({ ...entry, path: activeFile }).filter(e => !srcSame(e, { key: entry.key, path: activeFile }) && !srcLocked(e) && !e.wrong) : [] // the same work in the other .bib files
async function titleTwins(twins, title) { // one work has one title: with two it would fall apart into two sources
  if (window.changeSession) return // these are written at once
  const plain = srcPlain(title), project = docProject
  try {
    for (const e of twins) if (plain && srcPlain(e.title) !== plain) { await api('PUT', `/api/projects/${project}/source-pdfs/names`, { path: e.path, key: e.key, name: plain }); e.title = plain }
  } catch (e) { toast(e.message) }
  if (twins.length && project === docProject) { filesDirty = true; queueSources(0) }
}
let srcTwinWork = Promise.resolve() // one after the other
function fieldTwins(twins, name, value) { // the same change in the other .bib files that have the source. name: '' for its type
  if (window.changeSession || !twins.length) return
  const project = docProject, names = name ? [name, ...(BIB_FIELD_ALIASES[bibAliasKey(name)] || []).filter(n => n !== name.toLowerCase())] : []
  srcTwinWork = srcTwinWork.then(async () => {
    for (const e of twins) await api('PUT', `/api/projects/${project}/source-pdfs/fields`, { path: e.path, key: e.key, ...name ? { names, value } : { type: value } })
    if (project === docProject) { filesDirty = true; queueSources(0) }
  }).catch(e => toast(e.message))
}
async function renameSource(entry, pdf, head = null) { // in its row, or in the top bar (head); this is the title in the .bib file
  try {
    entry ||= srcEntryOf(await srcProjectEntries(), pdf.id)
    if (window.changeSession && entry) { await openSourceEntry(entry); bibPanel.querySelector('.bibTitle .bibPiece')?.focus(); return } // part of the proposal, so not from the list
    const rowOf = () => { const ids = [pdf?.id, ...entry ? srcSiblings(entry).map(e => e.path + '|' + e.key) : []]; return [...srcList.querySelectorAll('.srcRow')].find(r => ids.includes(r.dataset.item)) }
    if (!srcOn && !head) window.setSide(false, false, 'sources')
    if (!srcEntries && !head) { clearTimeout(srcTimer); await loadSources() }
    if (!head && !rowOf()) { srcQuery.value = ''; for (const set of Object.values(srcPicks)) set.clear(); paintSources(true) }
    const row = head || rowOf(), name = entry ? srcNameOf(entry) : pdf.title || t('sources.paper')
    if (!row) return
    if (!head) row.scrollIntoView({ block: 'nearest' })
    const typed = await sidebarInlineRename(row, head ? $('title') : row.querySelector('.srcTop b'), name, { label: t('sources.rename'), maxLen: 500 })
    if (typed && typed !== name) {
      if (entry) {
        const all = srcSiblings(entry).filter(e => !srcLocked(e) && !e.wrong), here = all.find(e => e.path === activeFile && !!bibShown()), own = here && parseBib(getT())[here.at], field = own?.key === here?.key && own && !own.invalid && bibField(own, 'title')
        for (const e of all) { e.title = typed.replace(/[{}\\]/g, ' '); srcTitles[e.key] = typed } // at once: saving takes a moment
        tabSig = ''; paintTabs(false); paintSources(true)
        if (field?.simple && cm.state.facet(EditorView.editable)) { replaceBib(field.from, field.to, '{' + typed.replace(/[{}\\]/g, ' ').replace(/[&%$#_]/g, '\\$&') + '}'); all.splice(all.indexOf(here), 1) }
        const url = srcUrl('names'), save = srcNaming.then(async () => { for (const e of all) await api('PUT', url, { path: e.path, key: e.key, name: typed }) })
        srcNaming = save.catch(() => {})
        await save
        queueSources(1000) // an open .bib gets the change a moment later
      } else await api('PATCH', srcUrl(pdf.id), { key: pdf.key, doi: pdf.doi, title: typed })
      await loadSourcePdfs()
    }
  } catch (e) { toast(e.message); queueSources(0) }
  paintSources(true)
  srcList.querySelector('.srcRow:focus')?.scrollIntoView({ block: 'nearest' }) // its new name may sort it elsewhere
}

function paintSources(now = false) {
  if (!srcEntries || !srcOn || srcList.querySelector('.renameInput')) return // renameSource() paints when it is done
  paintBibFiles()
  const q = srcQuery.value.trim(), words = q.toLowerCase().split(/\s+/).filter(Boolean)
  $('srcQClear').hidden = !srcQuery.value
  $('srcAdd').hidden = !srcMayAdd() && !srcMayAttach() && !srcMayPropose()
  const files = [...new Set(srcEntries.map(e => e.path))]
  const sig = JSON.stringify([q, srcEntries, srcEntries.map(e => !!bibDraft(e)), srcCited, srcPdfRev, srcReading, srcHits, docProject, [...srcBusy], langCur, srcMayAttach(), srcMayCite(), srcMayAdd(), Object.values(srcPicks).map(s => [...s]), isSourceTab(activeFile) && activeFile, bibShown(), files.map(f => srcLink({ path: f }))])
  if (sig === srcSig && !now) return
  srcSig = sig
  srcMatches = matchSourcePdfs(srcEntries, srcPdfs || [])
  srcOptions.state = Object.entries(SRC_STATES).map(([key, [label]]) => ({ key, label: t(label) }))
  srcOptions.tags = srcTagsOf(srcEntries).sort((a, b) => a.localeCompare(b)).map(key => ({ key, label: key }))
  for (const tag of srcPicks.tags) if (!srcOptions.tags.some(o => o.key === tag)) srcPicks.tags.delete(tag)
  srcOptions.used = [['cited', 'sources.cited'], ['new', 'sources.notCited']].map(([key, label]) => ({ key, label: t(label) }))
  srcOptions.content = [['notes', 'sources.withNotes'], ['marks', 'sources.withMarks'], ['pdf', 'sources.withPdf'], ['noPdf', 'sources.withoutPdf']].map(([key, label]) => ({ key, label: t(label) }))
  srcOptions.files = files.length > 1 ? files.map(key => ({ key, label: key })) : []
  for (const file of srcPicks.files) if (!srcOptions.files.some(o => o.key === file)) srcPicks.files.delete(file)
  srcOptions.people = [...new Set((srcPdfs || []).flatMap(p => p.marks.map(m => m.username)))].sort((a, b) => a.localeCompare(b)).map(key => ({ key, label: key }))
  for (const name of srcPicks.people) if (!srcOptions.people.some(o => o.key === name)) srcPicks.people.delete(name)
  const asked = JSON.stringify([q, Object.values(srcPicks).map(s => [...s])])
  if (asked !== srcAsked) { srcAsked = asked; srcShut.clear() }
  const all = srcItems(), hits = srcFilter(all, words)
  $('srcShown').textContent = !all.length ? '' : hits.length < all.length ? t('sources.shown', { n: hits.length, all: all.length }) : t('sources.all', { n: all.length })
  if (srcHits?.pending && srcHits.q === q) $('srcShown').textContent = t('sources.readingPdfs', { n: srcHits.pending })
  srcFilters.render(); srcFilters.update()

  const held = document.activeElement, at = srcList.contains(held) ? held.closest('[data-item],[data-mark]') : null, top = srcList.scrollTop
  const coming = [...srcComing.values()].filter(paper => !paperEntry(srcEntries, paper)).reverse()
  srcList.replaceChildren(...coming.map(srcComingRow), ...hits.slice(0, 300).flatMap(srcRow))
  if (hits.length > 300) srcList.append(el('div', 'histEmpty', t('sources.tooMany', { n: hits.length - 300 })))
  if (!hits.length && !coming.length) {
    const none = el('div', 'histEmpty', t(all.length ? 'sources.noMatch' : 'sources.empty')), go = el('button', 'btn', t('sources.findWeb'))
    go.type = 'button'; go.onclick = () => openPaperSearch(q)
    if (srcMayAdd()) none.append(go)
    srcList.append(none)
  }
  srcList.scrollTop = top
  if (at) srcList.querySelector(at.dataset.mark ? `[data-mark="${CSS.escape(at.dataset.mark)}"]` : `[data-item="${CSS.escape(at.dataset.item)}"]`)?.focus({ preventScroll: true })
}
// --- The paper search: what is added lands on top of the list at once ---
let srcFindState = {} // { q, papers, page, … and the filters }, of the search on screen; a new one starts empty
function openPaperSearch(q = '') {
  srcFindState = { q }
  const state = srcFindState, body = el('div', 'mBody')
  const dlg = openZoteroModal(t('sources.addSource'), body), project = docProject
  dlg.overlay.classList.add('paperFind')
  if (srcMayAdd() && srcBibs().length > 1) { // which .bib file takes it
    const into = el('button', 'paperInto'), name = () => { into.textContent = defaultCiteBibPath(); into.insertAdjacentHTML('beforeend', svgI('<path d="M5 6.500l3 3 3-3"/>')) }
    into.type = 'button'; name(); { const [before, after] = t('sources.intoFile').split('{file}'), line = el('span', 'paperTo'); line.append(before.trim(), into, after.trim()); dlg.overlay.querySelector('.mTop b').after(line) }
    into.onclick = e => { e.stopPropagation(); const now = defaultCiteBibPath(); window.showMenuAt(into, srcBibs().map(path => ({ label: path, checked: path === now, run: () => { srcInto = { project, path }; name() } })), 'left') }
  }
  const current = () => { if (docProject === project) return true; dlg.close(); return false }
  const pane = mountPaperFind(body, { state, entries: () => srcProjectEntries(), canAdd: srcMayAdd, upload: srcMayAttach() ? files => { if (files) { dlg.close(); dropSourceFiles(files) } else pickSourcePdf(null, dlg.close) } : null,
    connect: srcMayAdd() ? () => { dlg.close(); window.openZoteroImport?.(projects.find(p => p.id === project)) } : null,
    connectMendeley: srcMayAdd() && mendeleyOn ? () => { dlg.close(); window.openZoteroImport?.(projects.find(p => p.id === project), '', null, 'mendeley') } : null,
    paste: async text => { if (current()) { await pasteSources(text); dlg.close() } },
    zotero: async item => { if (!current()) return; const res = await addZoteroSource(item); showNewSources([res.key]); toast(res.message, null, null, 3500); await loadSources() },
    own: async (title, key) => { if (!current()) return; await writeOwnSource(title, key); dlg.close(); bibPanel.querySelector('.bibPiece[data-field="author"]')?.focus() },
    coming: paper => srcComing.has(paper.id), add: paper => {
    if (docProject !== project) { dlg.close(); return Promise.resolve() }
    if (state.papers.length === 1) dlg.close() // asked for this one, by its DOI
    return addFoundSource(paper)
  } })
  pane.focus()
  if (q && !state.papers) pane.start()
}

srcQuery.oninput = () => { searchPdfs(); paintSources() }
$('srcQClear').onclick = () => { srcQuery.value = ''; searchPdfs(); paintSources(); srcQuery.focus() }
$('srcSearch').onsubmit = e => e.preventDefault()
$('srcAdd').onclick = e => {
  e.stopPropagation()
  if (srcMayAdd()) return openPaperSearch()
  if (!srcMayPropose()) return pickSourcePdf()
  const into = async add => { if (!srcBibs().includes(activeFile) && !await openBibAt(srcBibs()[0], 0)) return; if (bibRaw) bibSwitch.click(); add() }
  window.showMenuAt($('srcAdd'), [{ label: t('cite.title') + ' …', run: () => into(openCiteLookup) }, { label: t('editor.newEntry'), run: () => into(() => bibAddEntry?.()) }, ...srcMayAttach() ? [{ label: t('sources.uploadPdf') + ' …', run: () => pickSourcePdf() }] : []], 'right')
}
