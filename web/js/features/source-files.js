// PDFs of the project's sources: which entry one belongs to, adding, fetching, removing and dropping them.
const srcSide = $('srcSide') // the panel, filled by sources.js
const srcFile = el('div', 'sourceFile')
srcFile.id = 'sourceFile'; srcFile.hidden = true
const srcBarBox = el('div') // its bar, in the place of the text's toolbar: the line of the suggestion mode stands below
srcBarBox.id = 'paperBar'; srcBarBox.hidden = true; $('tools').after(srcBarBox)
$('editWrap').append(srcFile)
let srcInto = {} // { project, path }: the .bib file chosen for new sources
let srcTitles = {} // key -> title in the .bib files
let srcPdfs = null, srcPdfProject = '', srcPdfMax = 50 * 1048576, srcPdfSeq = 0, srcPdfRev = 0, srcPdfSig = '' // rev counts every change
const srcBusy = new Set() // keys whose PDF is on its way
const srcUrl = (id = '', tail = '') => `/api/projects/${docProject}/source-pdfs${id ? '/' + id : ''}${tail}`
function isSourceTab(k) { return !!k && k.startsWith('@source/') }
const srcPdf = k => (srcPdfs || []).find(p => p.id === String(k).replace('@source/', ''))
const srcTabName = k => { const { id, key, title } = srcPdf(k) || {}, entry = id && srcEntries && srcEntryOf(srcEntries, id); return entry ? srcNameOf(entry) : srcTitles[key] || title || (key ? '@' + key : t('sources.paper')) }

const srcMarkOrder = (a, b) => a.spots[0].page - b.spots[0].page || a.spots[0].start - b.spots[0].start // as one reads
let srcPdfFlight = null
function loadSourcePdfs() { return srcPdfFlight = fetchSourcePdfs() }
async function fetchSourcePdfs() {
  if (!docProject || !srcProject) return
  const project = docProject, seq = ++srcPdfSeq
  const pkg = srcSentPackage(), r = await api('GET', srcUrl() + (pkg ? '?package_id=' + encodeURIComponent(pkg) : ''))
  if (project !== docProject) return
  if (seq !== srcPdfSeq) return srcPdfFlight // a newer load took over: whoever waits needs its list
  srcPdfProject = project; srcPdfPackage = pkg; srcPdfMax = r.max_bytes
  for (const p of r.sources) p.marks.sort(srcMarkOrder)
  const sig = project + JSON.stringify([r.sources, r.reading])
  srcLive.clear() // the server has read those that are not on screen
  if (sig === srcPdfSig && srcPdfs) { window.queueQuoted(); return }
  srcPdfSig = sig; srcPdfs = r.sources; srcReading = r.reading; srcPdfRev++
  srcSift()
  paintSourceMarks(); paintSourceState()
  tabSig = ''; paintTabs(false)
}
function forgetSourcePdfs() { closeSourceDoc(); srcPdfs = srcHits = null; srcReading = {}; srcTrail.length = 0; srcTitles = {}; srcLive.clear(); srcPdfProject = ''; ++srcPdfSeq; srcPdfFlight = null; srcBusy.clear() }
// Every document may bring its own .bib file, so one work may stand in several of them: they share one row, PDF and notes.
function srcGroups(entries) { // the entries of one work: same DOI or arXiv number, or same key and title. Never two of one file
  const groups = [], known = new Map()
  for (const e of entries) {
    const doi = zoteroNormDoi(e.doi), arxiv = citeArxiv(e), title = zoteroNorm(srcPlain(e.title))
    const names = [doi && 'doi:' + doi, arxiv && 'arxiv:' + arxiv, title && 'key:' + e.key + '|' + title].filter(Boolean)
    const fits = g => g && !g.some(x => x.path === e.path || doi && x.doi && zoteroNormDoi(x.doi) !== doi && !(arxiv && arxiv === citeArxiv(x)))
    let group = names.map(n => known.get(n)).find(fits)
    if (group) group.push(e); else groups.push(group = [e])
    for (const n of names) if (!known.has(n)) known.set(n, group)
  }
  return groups
}
function srcHere(entries) { // those the open document reads first
  const own = docId ? docBibPaths() : [], rank = e => own.includes(e.path) ? 0 : 1
  return [...entries].sort((a, b) => rank(a) - rank(b))
}
const srcSame = (a, b) => a.key === b.key && a.path === b.path
const srcSiblings = (entry, entries = srcEntries || []) => srcGroups(entries).find(g => g.some(e => srcSame(e, entry))) || [entry]
// By citation key; a PDF whose key is gone from the .bib files follows its DOI to the renamed entry.
function matchSourcePdfs(entries, pdfs) {
  const keys = new Set(entries.map(e => e.key)), used = new Set(), map = new Map()
  for (const p of pdfs) {
    const same = p.key ? entries.filter(e => e.key === p.key) : [] // several .bib files may use one key for different works
    const e = same.length < 2 ? same[0] : same.find(e => p.doi && zoteroNormDoi(e.doi) === zoteroNormDoi(p.doi)) || same.find(e => p.title && zoteroNorm(srcPlain(e.title)) === zoteroNorm(p.title)) || same[0]
    if (e) { map.set(e, p); used.add(p) }
  }
  for (const p of pdfs) {
    if (used.has(p) || keys.has(p.key) || !p.doi) continue
    const arxiv = citeArxiv({ doi: p.doi }), e = entries.find(e => !map.has(e) && (e.doi && zoteroNormDoi(e.doi) === zoteroNormDoi(p.doi) || arxiv && citeArxiv(e) === arxiv))
    if (e) { map.set(e, p); used.add(p) }
  }
  for (const group of srcGroups(entries)) {
    const p = group.map(e => map.get(e)).find(Boolean)
    if (p) for (const e of group) if (!map.has(e)) map.set(e, p)
  }
  return { map, rest: pdfs.filter(p => !used.has(p)) }
}
const srcEntryOf = (entries, id) => srcHere([...matchSourcePdfs(entries, srcPdfs || []).map].filter(([, p]) => p.id === id).map(([e]) => e))[0] || null
const srcFacts = e => ({ key: e.key, doi: zoteroNormDoi(e.doi) || (citeArxiv(e) ? '10.48550/arXiv.' + citeArxiv(e) : ''), title: srcPlain(e.title).slice(0, 500) })

function srcPdfError(e) {
  const code = e.detail?.code
  return code === 'no_pdf' ? t('sources.noFreePdf') : code === 'not_pdf' ? t('sources.notPdf') : code === 'pdf_failed' ? t('sources.pdfSlow')
    : code === 'too_large' ? t('sources.pdfTooLarge', { mb: Math.round(srcPdfMax / 1048576) }) : code === 'key_taken' ? t('sources.keyTaken', { key: e.detail.key }) : e.status === 413 ? t('sources.noSpace') : citeLookupError(e)
}
const srcKeyTaken = key => !!key && !!srcPdfs?.some(p => p.key === key) // asked for an entry without a PDF: another .bib file uses the key too
async function srcWithBusy(key, work, failed = e => toast(srcPdfError(e))) {
  if (srcBusy.has(key)) return null
  srcBusy.add(key); paintSources(true)
  try { const saved = await work(); await loadSourcePdfs(); return saved } catch (e) { failed(e); return null } finally { srcBusy.delete(key); paintSources(true) }
}
async function uploadSourcePdf(file, facts, entry = null) { // facts.source_id: the PDF to replace, which may still have an older key
  const old = facts.source_id || entry && [...matchSourcePdfs(await srcProjectEntries(), srcPdfs || []).map].find(([e]) => e.key === entry.key && e.path === entry.path)?.[1].id
  if (file.size > srcPdfMax) return toast(t('sources.pdfTooLarge', { mb: Math.round(srcPdfMax / 1048576) }))
  if (!old && srcKeyTaken(facts.key)) return toast(t('sources.keyTaken', { key: facts.key }))
  if (!facts.source_id && old && !await ask(t('sources.replaceAsk', { key: facts.key }), { noInput: true, ok: t('sources.replace') })) return
  const saved = await srcWithBusy(facts.key, async () => {
    const r = await fetch(srcUrl() + '?' + new URLSearchParams({ ...facts, source_id: old || '' }), { method: 'PUT', body: file, headers: { 'Content-Type': 'application/pdf' } })
    const j = await r.json().catch(() => null)
    if (!r.ok) throw Object.assign(new Error(j?.detail?.message || j?.detail || r.statusText), { status: r.status, detail: j?.detail })
    return j
  })
  if (saved) await openSourceTab(saved.id)
  return saved?.id
}
async function fetchSourcePdf(q, facts) {
  toast(t('sources.fetching'), null, null, 2500)
  const saved = await srcWithBusy(facts.key, () => api('POST', srcUrl('fetch'), { q, ...facts }))
  if (saved) await openSourceTab(saved.id)
  return saved
}
async function addFoundSource(paper) { // the entry, and its free PDF when there is one. The list shows it from the first moment
  srcComing.set(paper.id, paper); srcQuery.value = ''; paintSources(true)
  srcList.scrollTop = 0
  try {
    const project = docProject, res = await citeAdd(paper.id)
    if (project !== docProject) return
    showNewSources([res.key])
    if (!res.added) toast(res.message, null, null, 3500)
    const pdf = fetchFoundPdf(paper, res.key).catch(e => { toast(e.message) })
    clearTimeout(srcTimer)
    await loadSources()
    return { key: res.key, pdf }
  } finally { srcComing.delete(paper.id); paintSources(true) }
}
const showNewSources = keys => { srcRecent = [...keys, ...srcRecent.filter(k => !keys.includes(k))]; srcCitedAt = 0; clearTimeout(srcTimer) } // on top of the list
async function writeOwnSource(title, key) { // one no catalogue knows: the title is there, the rest gets filled in
  const res = await citeAdd('', title, key)
  showNewSources([res.key]); loadSources()
  const entry = (await srcProjectEntries(true)).find(e => e.key === res.key && e.path === res.bib_path)
  if (!entry) return
  await openSourceEntry(entry)
}
async function pasteSources(text) { // BibTeX from anywhere: what the project has already is not added twice
  const res = await api('POST', `/api/projects/${docProject}/cite`, { bibtex: text, bib_path: defaultCiteBibPath() })
  if (res.added) { filesDirty = true; await loadProjectFiles(true); sidebarFresh().catch(() => {}) }
  showNewSources(res.keys); loadSources()
  if (!res.added) toast(t('sources.pastedNone'), null, null, 3500)
  return res
}
async function dropBib(file) {
  const text = await file.text()
  if (!text.trim()) return
  try { await pasteSources(text) } catch (e) {
    if (e.detail?.code !== 'bib_macros') throw e // it shortens names with @string: only the whole file can keep them
    await uploadProjectFiles(projects.find(p => p.id === docProject), [file]); queueSources(0)
  }
}
async function fetchFoundPdf(paper, key) {
  if (!srcMayAttach()) return
  if (srcPdfProject !== docProject) await loadSourcePdfs()
  if (srcKeyTaken(key)) return
  const facts = { key, doi: zoteroNormDoi(paper.doi), title: paper.title.slice(0, 500) }
  const none = e => toast(e.detail?.code === 'no_pdf' ? t('sources.addedNoPdf') : srcPdfError(e), null, null, 3500)
  return srcWithBusy(key, () => api('POST', srcUrl('fetch'), { q: paper.id, ...facts }), none)
}
// Removing needs no question: a source goes to the trash, and Ctrl+Z or the button in the message brings it back at once.
const srcGone = [] // the last removals: { project, back: brings it back, note: the message with the button }
async function srcUndoable(project, text, work, restore) { // counts from the first moment: Ctrl+Z may be faster than the server. False: already taken back
  const gone = { project, back: () => work.then(restore, () => {}) }
  srcGone.push(gone)
  try { await work } catch (e) { if (srcGone.includes(gone)) srcGone.splice(srcGone.indexOf(gone), 1); throw e }
  if (!srcGone.includes(gone)) return false
  gone.note = toast({ duration: 8000, ...text, action: { label: t('sources.undo'), onClick: () => undoSourceRemoval(gone) } })
  return true
}
let srcNaming = Promise.resolve() // new names on their way to the .bib files: a removal waits, or an undo would bring back the old name
async function removeSource(entry, pdf, away = null) { // the entry and its PDF with all notes, or only one of them. away: { goal, name } of the project that gets it
  const project = docProject, twins = entry ? srcSiblings(entry, srcEntries || await srcProjectEntries()).filter(e => !srcSame(e, entry)) : []
  if (twins.length) pdf = null // another .bib file still has the source
  const cited = entry && srcCited[entry.key] && !twins.some(e => e.key === entry.key), name = entry ? srcNameOf(entry) : srcTabName(pdf.id), stays = !entry && !!srcEntryOf(srcEntries || [], pdf.id)
  if (srcOn) srcList.focus({ preventScroll: true }) // the row goes; Ctrl+Z belongs to the list now
  try {
    const text = { title: away ? t('sources.movedTo', { file: away.name }) : t(entry ? 'sources.removed' : 'sources.pdfRemoved'), description: cited ? t('sources.stillCited', { key: entry.key }) : stays ? t('sources.pdfOnly', { name }) : name }
    const work = away ? flushTab().then(ok => { if (!ok) throw new Error(t('nav.stale')); return api('POST', `/api/projects/${project}/source-pdfs/moves`, { path: entry.path, key: entry.key, ...away.goal }) }) : srcNaming.then(() => api('POST', `/api/projects/${project}/source-pdfs/remove`, { path: entry?.path || '', key: entry?.key || '', source_id: pdf?.id || '', name: name.slice(0, 500) }))
    if (!await srcUndoable(project, text, work, async ({ trash_id: id, undo_id: there }) => { await api('POST', `/api/trash/${id}/restore`); if (there) await api('POST', `/api/projects/${there.project_id}/source-pdfs/remove`, { ...there, project_id: undefined }) })) return
    if (entry) srcEntries = srcEntries?.filter(e => e.key !== entry.key || e.path !== entry.path) || null
    if (pdf && srcPdfs) { srcPdfs = srcPdfs.filter(p => p.id !== pdf.id); srcPdfSig = ''; srcPdfRev++ } // an undo brings back the very list from before
    paintSources(true)
    if (pdf) await closeTab('@source/' + pdf.id) // closing the last tab leaves the project
  } catch (e) { toast(srcPdfError(e)) }
  await srcAfterTrash(project)
}
async function srcAfterTrash(project) {
  sidebarFresh().catch(() => {})
  if (docProject !== project) return
  paintSources(true)
  filesDirty = true
  try { await loadSourcePdfs() } catch (e) { toast(e.message) }
  queueSources(0)
}
async function undoSourceRemoval(gone) {
  const at = srcGone.indexOf(gone)
  if (at < 0) return
  srcGone.splice(at, 1)
  gone.note?.close()
  try { await gone.back() } catch (e) { toast(srcPdfError(e)) }
  await srcAfterTrash(gone.project)
}
addEventListener('keydown', e => { // before the editor's own undo, but never in a text field
  if (!(e.ctrlKey || e.metaKey) || e.shiftKey || e.altKey || e.key.toLowerCase() !== 'z' || srcGone.at(-1)?.project !== docProject) return
  if (!srcOn && !srcFile.contains(e.target) || /^(INPUT|SELECT|TEXTAREA)$/.test(e.target.tagName) || e.target.isContentEditable || e.target.closest?.('.zoteroOverlay')) return
  e.preventDefault(); e.stopImmediatePropagation()
  undoSourceRemoval(srcGone.at(-1))
}, true)
function pickSourcePdf(facts = null, picked = () => {}) { // null: ask which source each file belongs to
  const inp = el('input')
  inp.type = 'file'; inp.accept = 'application/pdf,.pdf'; inp.multiple = !facts
  inp.onchange = async () => { picked(); if (facts) { if (inp.files[0]) uploadSourcePdf(inp.files[0], facts) } else for (const file of inp.files) await placeSourcePdf(file) }
  inp.click()
}
async function openSourceTab(id, jump = null) {
  if (srcPdfProject !== docProject || !srcPdf(id)) await loadSourcePdfs()
  if (!srcPdf(id)) return false
  if (jump) srcJump = { id, ...jump }
  autoCloseDrawer()
  if (document.body.classList.contains('read')) setView(mobileLayout.matches ? 'editor' : 'split')
  const key = '@source/' + id, same = activeFile === key
  if (!await switchTab(key)) return false
  if (same) paintSourceFile(key)
  srcDoc?.panes.focus({ preventScroll: true })
  return true
}

// --- Which source is this PDF? ---
function srcIdOfText(text) { // the first DOI or arXiv number printed on the first pages
  const flat = text.replace(/\s+/g, ' '), arxiv = /arXiv:\s?(\d{4}\.\d{4,5}|[a-z-]+(?:\.[A-Z]{2})?\/\d{7})/i.exec(flat)
  if (arxiv) return '10.48550/arXiv.' + arxiv[1]
  const doi = /\b10\.\d{4,9}\/[^\s"<>{}|\\^`]+/.exec(flat)
  return doi ? doi[0].replace(/[.,;:'\])]+$/, m => m[0] === ')' && doi[0].includes('(') ? ')' : '') : ''
}
function srcGuess(entries, doi, text) {
  const wanted = zoteroNormDoi(doi), arxiv = citeArxiv({ doi })
  const page = zoteroNorm(text.slice(0, 6000))
  return entries.find(e => wanted && zoteroNormDoi(e.doi) === wanted || arxiv && citeArxiv(e) === arxiv) ||
    entries.filter(e => zoteroNorm(srcPlain(e.title)).length > 14 && page.includes(zoteroNorm(srcPlain(e.title)))).sort((a, b) => b.title.length - a.title.length)[0] || null
}
async function readPdfStart(file) {
  const task = openPdf({ data: new Uint8Array(await file.arrayBuffer()) })
  try {
    const pdf = await task.promise, info = (await pdf.getMetadata().catch(() => null))?.info || {}
    let text = ''
    for (let n = 1; n <= Math.min(2, pdf.numPages); n++) text += (await (await pdf.getPage(n)).getTextContent()).items.map(i => (i.str || '') + (i.hasEOL ? '\n' : '')).join('') + '\n'
    const meta = Object.values(info).filter(v => typeof v === 'string').join('\n')
    return { text, doi: srcIdOfText(meta) || srcIdOfText(text), title: String(info.Title || '').trim() }
  } finally { task.destroy() }
}
function srcPdfTitle(title, file) { // writing programs leave a file name or their own name there
  const real = /\p{L}{3}/u.test(title) && !/^(untitled|microsoft (word|powerpoint)\b.*|.*\.(docx?|rtf|odt|tex|dvi|pdf|indd|qxd|pptx?))$/i.test(title)
  return (real ? title : file.replace(/\.pdf$/i, '').replace(/_+/g, ' ')).replace(/\s+/g, ' ').trim().slice(0, 500)
}
async function newSourceEntry(entries, title, doi = '') { // writes it into the .bib file; the catalogues fill it in when they know the DOI
  if (entries.some(e => doi && zoteroNormDoi(e.doi) === zoteroNormDoi(doi))) doi = '' // that is another source, and this PDF only names it
  const res = await citeAdd(doi, title)
  srcRecent = [res.key, ...srcRecent.filter(k => k !== res.key)]
  queueSources(0)
  toast(res.message, null, null, 4000)
  return (await srcProjectEntries()).find(e => e.key === res.key && e.path === res.bib_path) || { key: res.key, path: res.bib_path, title, doi }
}
async function placeSourcePdf(file) { // on no source in particular: it joins the one it names, else it becomes a new one
  if (file.size > srcPdfMax) return toast(t('sources.pdfTooLarge', { mb: Math.round(srcPdfMax / 1048576) }))
  if (!(await file.slice(0, 1024).text()).includes('%PDF-')) return toast(t('sources.notPdf')) // before a new entry is written for it
  const [seen, entries] = await Promise.all([readPdfStart(file).catch(() => ({ text: '', doi: '', title: '' })), srcProjectEntries()])
  if (srcPdfProject !== docProject) await loadSourcePdfs()
  const guess = srcGuess(entries, seen.doi, seen.text), title = srcPdfTitle(seen.title, file.name)
  const old = guess && matchSourcePdfs(entries, srcPdfs || []).map.get(guess), choice = old ? await pickPop(t('sources.hasPdf') + ' ' + srcNameOf(guess), [[t('sources.replace'), ''], [t('sources.newSource'), title]]) : 0
  if (choice == null || choice < 0) return
  if (guess && !choice) {
    const id = await uploadSourcePdf(file, { ...srcFacts(guess), source_id: old?.id }, guess), pdf = id && srcPdf(id)
    if (pdf) toast({ title: t('sources.pdfJoined', { name: srcNameOf(guess) }), duration: 6000, action: { label: t('sources.moveTo'), onClick: () => chooseSource(entries, e => assignSourcePdf(pdf, e, entries), srcMayAdd() ? { title } : null) } })
    return id
  }
  if (srcMayAdd()) try {
    const made = await newSourceEntry(entries, title, seen.doi)
    return await uploadSourcePdf(file, srcFacts(made), made)
  } catch (e) { return toast(citeLookupError(e)) }
  if (await uploadSourcePdf(file, { key: '', doi: seen.doi, title })) toast(t('sources.pdfLoose', { name: title }), null, null, 4000) // in a proposal the .bib files stay as they are
}
async function dropSourceFiles(files, entry = null) {
  const bibs = files.filter(f => /\.bib$/i.test(f.name))
  if (bibs.length) {
    if (!srcMayAdd()) return toast(t('projects.readonly'))
    for (const file of bibs) try { await dropBib(file) } catch (e) { toast(bibPasteError(e)) }
    files = files.filter(f => !bibs.includes(f)); entry = null
    if (!files.length) return
  }
  const pdfs = files.filter(f => /\.pdf$/i.test(f.name) || f.type === 'application/pdf')
  if (!pdfs.length) return toast(t('sources.notPdf'))
  if (entry && pdfs.length === 1) return uploadSourcePdf(pdfs[0], srcFacts(entry), entry)
  for (const file of pdfs) await placeSourcePdf(file)
}
const bibPasteError = e => e.detail?.code === 'bib_invalid' ? t('sources.pasteBad', { msg: e.detail.message }) : citeLookupError(e)
function chooseSource(entries, run, fresh = null) { // fresh: { title } of a PDF that may also be a new source: run('new')
  const works = srcGroups(entries).map(g => srcHere(g)[0]), many = new Set(entries.map(e => e.path)).size > 1
  const items = works.map(e => ({ label: srcNameOf(e), group: t('sources.inProject'), detail: '@' + e.key + (many ? ' · ' + e.path : ''), icon: navIcons.citations, run: () => run(e) }))
  const own = fresh && { label: t('sources.newSource'), detail: fresh.title, icon: ICO_PLUS, run: () => run('new') }
  return navPick(t('sources.choose'), q => { const found = navMatches(items, q.toLowerCase(), true); return !own ? found : q ? [...found, own] : [own, ...found] })
}
{
  const carries = e => e.dataTransfer?.types?.includes('Files')
  const over = e => {
    if (!carries(e)) return
    e.preventDefault(); e.stopPropagation()
    const ok = srcMayAttach(), row = ok && e.target.closest?.('.srcRow[data-key]')
    e.dataTransfer.dropEffect = ok ? 'copy' : 'none'
    for (const r of srcSide.querySelectorAll('.srcRow.drop')) r.classList.toggle('drop', r === row)
    if (row) row.classList.add('drop')
    srcSide.classList.toggle('dropping', ok && !row)
  }
  const clear = () => { srcSide.classList.remove('dropping'); for (const r of srcSide.querySelectorAll('.srcRow.drop')) r.classList.remove('drop') }
  srcSide.addEventListener('dragenter', over, true)
  srcSide.addEventListener('dragover', over, true)
  srcSide.addEventListener('dragleave', e => { if (!srcSide.contains(e.relatedTarget)) clear() })
  srcSide.addEventListener('drop', async e => {
    if (!carries(e)) return
    e.preventDefault(); e.stopPropagation()
    const row = e.target.closest?.('.srcRow[data-key]'), entry = row && srcEntries?.find(x => x.key === row.dataset.key && x.path === row.dataset.path), files = [...e.dataTransfer.files]
    clear()
    if (!srcMayAttach()) return toast(t('projects.readonly'))
    await dropSourceFiles(files, entry)
  }, true)
}
