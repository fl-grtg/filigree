// Highlights, notes and comments on sources as a part of a proposal: they wait in the draft, go along with it, and become the project's when it is accepted.
const srcPackage = () => commentPackage() // the open proposal, 'draft' for one that is not sent yet, '' when everything goes live
let srcPdfPackage = '' // the proposal whose highlights the list has
const srcSentPackage = () => { const pkg = srcPackage(); return pkg === 'draft' ? '' : pkg }
const srcDraftStands = (mark, s) => mark.taken !== 2 || !!mark.note || sessionFiles(s).some(f => !f.binary && f.content && srcHolds({ text: f.content }, mark.quote)) // one made by quoting goes with its quote
const srcDrafts = (s = window.changeSession) => (s?.draftMarks || []).filter(m => srcDraftStands(m, s))
const srcDraftsOf = id => srcPackage() === 'draft' ? srcDrafts().filter(m => m.source_id === id) : []
const sessionMarkCount = s => s.package ? s.package.mark_count ?? s.package.marks?.length ?? 0 : srcDrafts(s).length
const sessionDraftMarks = s => srcDrafts(s).map(({ source_id, quote, spots, label, note, taken }) => ({ source_id, quote, spots, label, note, quoted: taken === 2 }))
function srcDraftsChanged() { sessionStash(true); paintSuggestionControls(); paintSessionSidebar() }

async function storeSourceMark(id, body, pkg = srcPackage()) { // the new highlight
  const s = window.changeSession
  if (pkg === 'draft') {
    if (!s || s.package) throw new Error(t('nav.stale'))
    const { quoted, ...rest } = body, mark = { note: '', ...rest, id: 'draft-mark-' + crypto.randomUUID(), source_id: id, username: user, created_at: new Date().toISOString(), taken: quoted ? 2 : 0, quoted: !!quoted, places: [], package_id: 'draft' }
    s.draftMarks.push(mark); srcDraftsChanged()
    return mark
  }
  const { package: meta, ...mark } = await api('POST', srcUrl(id, '/marks'), { ...body, ...pkg && { package_id: pkg } })
  if (s) syncPackageMeta(s, meta)
  return mark
}
async function saveSourceMark(id, mark, changes) {
  const s = window.changeSession
  if (mark.package_id === 'draft') {
    const own = s?.draftMarks?.find(m => m.id === mark.id)
    if (!own) throw new Error(t('nav.stale'))
    Object.assign(own, 'note' in changes && { note: changes.note }); srcDraftsChanged()
    return own
  }
  const { package: meta, ...now } = await api('PATCH', srcUrl(id, '/marks/' + mark.id), changes)
  if (s) syncPackageMeta(s, meta)
  return now
}
async function eraseSourceMark(id, mark) {
  const s = window.changeSession
  if (mark.package_id === 'draft') { if (s?.draftMarks) { s.draftMarks = s.draftMarks.filter(m => m.id !== mark.id); srcDraftsChanged() } return }
  const { package: meta } = await api('DELETE', srcUrl(id, '/marks/' + mark.id))
  if (s) syncPackageMeta(s, meta)
}
const srcMayDecide = mark => !!mark.package_id && mark.package_id !== 'draft' && !!window.changeSession?.package?.open && ['owner', 'editor'].includes(docRole)
let srcAccepting = '' // a second click on Accept waits for the first
async function acceptSourceMark(id, mark) {
  const s = window.changeSession
  if (srcAccepting === mark.id) return
  srcAccepting = mark.id
  try {
    const { package: meta, ...now } = await api('POST', srcUrl(id, `/marks/${mark.id}/accept`))
    closeSourceCard()
    srcMarksChanged(id, marks => marks.map(m => m.id === mark.id ? { ...now, places: m.places } : m))
    if (window.changeSession !== s || !s) return
    syncPackageMeta(s, meta)
    if (!meta.open) await endChangeSession(true)
    else paintSessionSidebar()
  } catch (e) { toast(srcPdfError(e)) }
  finally { srcAccepting = '' }
}

window.sourceProposal = () => { // a proposal was opened, left, or shows the original: the list and the PDF follow
  const s = window.changeSession, pkg = srcSentPackage()
  if (s && srcProject === docProject && (s.package?.marks?.length || s.package?.file_comments?.length) && !srcTexts.size) srcProjectEntries().then(entries => { srcEntries ||= entries; paintSessionSidebar() }).catch(() => {})
  if (srcPdfs ? pkg !== srcPdfPackage : pkg && s?.package?.marks?.length) return void loadSourcePdfs().then(() => { paintSources(); paintSessionSidebar() }).catch(() => {})
  if (!srcPdfs) return
  srcSift(); srcPdfRev++
  paintSourceMarks(); paintSources()
}
// Rows below the project, for what no changed file leads to.
window.sessionSourceRows = s => {
  const rows = [], all = s.package ? srcPdfs && srcPdfPackage === s.package.id ? srcPdfs.flatMap(p => p.marks.filter(m => m.package_id).map(m => ({ ...m, source_id: p.id }))) : s.package.marks || [] : srcDrafts(s)
  for (const id of new Set(all.map(m => m.source_id))) {
    const own = all.filter(m => m.source_id === id)
    rows.push({ key: '@source/' + id, name: srcTabName('@source/' + id), n: own.length, run: () => openSourceTab(id, { mark: own[0].id }) })
  }
  const entryName = name => rows.some(r => r.name === name) ? name + ' · ' + t('sources.details') : name // beside the row of its PDF
  const changed = new Set(sessionFiles(s).map(f => f.path)), seen = new Map()
  const talk = s.package ? s.package.file_comments || [] : (s.draftComments || []).filter(c => c.path && !c.parent_id && !c.replaces_id).map(c => ({ path: c.path, line: c.anchor }))
  for (const { path, line } of talk) {
    if (changed.has(path)) continue
    const bib = /\.bib$/i.test(path) && bibAlone(), text = bib ? s.files.get(sessionKey({ kind: 'file', path }))?.content ?? srcTexts.get(path)?.text ?? '' : ''
    const at = text ? parseBib(text).findIndex(e => bibLine(text, e.from) <= line && line <= bibLine(text, e.to)) : -1
    const entry = at < 0 ? null : citeEntriesOf(text, path, true).find(e => e.at === at), key = path + '|' + (entry ? at : ''), row = seen.get(key)
    if (row) { row.n++; continue }
    seen.set(key, { key, name: entry ? entryName(srcNameOf(entry)) : bib ? t('sources.title') : path, n: 1, run: () => bib ? openBibAt(path, Math.max(0, at)) : switchTab(path) })
  }
  return [...rows, ...seen.values()]
}
