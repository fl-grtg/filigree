// --- Links: the address bar names what is open, so copying it is sharing the place; Back and Forward walk through the places ---
// /d/<document>/<names>, /p/<project>/<name>/<file path>, /m/<module>, /t/<trash entry>, /settings/<category>, else /. Names after an ID only help the reader.
// What is open next to it follows as ?source= (of a .bib file) &proposal= &comment= &panel= &show=. A link opens all of that; Back and Forward only change the place.
const LINK_KEY = 'typst_link' // the place asked for, kept while the sign-in leaves the page
let linkOn = false, linkHeld = 0, linkSteps = 0, linkQueued = false, linkBack = false // linkBack: a step in the history that only moves the address
let linkKey = '', linkAt = 0, linkPos = 0, linkNav = 0 // linkAt: history entry of the place on screen, linkPos: the entry the browser stands on
const LINK_SHOW = { __proto__: null, share: 'sharePop', history: 'histPop', inbox: 'inboxPop', export: 'exportPop', comments: 'commentsPop', check: 'checkPop' }
const LINK_PANELS = { __proto__: null, review: 'reviewon', sources: 'srcon', modules: 'modon', trash: 'trashon' }
const linkName = s => encodeURIComponent(String(s || '').trim().replace(/[\s\\/?#%]+/g, '-').replace(/^\.+$/, '') || '-')
const linkPath = path => path.split('/').map(encodeURIComponent).join('/').replace(/^%40source\//, '@source/')
const linkId = id => /^[\w-]+$/.test(id || '') ? id : '' // from the address into API paths: nothing that leads elsewhere
function parseLink(pathname, search = '') {
  let parts
  try { parts = pathname.slice(1).split('/').map(decodeURIComponent) } catch (e) { return {} }
  const [kind, id] = parts
  if (kind === 'settings') return { settings: SETTINGS_CATS.some(([cat]) => cat === id) ? id : 'account' }
  if (!id || (kind === 'd' || kind === 'p') && !linkId(id)) return {}
  if (kind === 'd') return { doc: id }
  if (kind === 'p') return { project: id, path: parts.slice(3).join('/'), source: new URLSearchParams(search).get('source') }
  if (kind === 'm') return { module: parts.slice(1).join('/') }
  if (kind === 't') return { trash: id }
  return {}
}
const settingsShown = () => $('setPop').style.display !== 'none'
function linkHere() { // key: the same place keeps its history entry when only its names change
  if (settingsShown()) return { key: 'settings', path: '/settings/' + settingsCategory }
  if (tplName) return { key: 'm:' + tplName, path: '/m/' + linkPath(tplName) }
  if (trashEntryId) return { key: 't:' + trashEntryId, path: '/t/' + encodeURIComponent(trashEntryId) }
  const title = projects.find(p => p.id === docProject)?.title
  if (docId && docProject && activeFile && !activeFile.startsWith('@proposal-doc/')) return { key: 'f:' + docProject + ':' + activeFile, path: `/p/${docProject}/${linkName(title)}/${linkPath(activeFile)}` }
  if (docId) return { key: 'd:' + docId, path: '/d/' + [docId, ...[title, ...docFolder.split('/'), docTitle].filter(Boolean).map(linkName)].join('/') }
  if (docProject) return { key: 'p:' + docProject, path: `/p/${docProject}/${linkName(title)}` }
  return { key: 'home', path: '/' }
}
function linkView() { // the current query with what is open next to the place
  const q = new URLSearchParams(location.search), side = $('side').dataset.mtab
  const thread = $('pop').style.display !== 'none' && String(popThreadId || '').replace(/^t:/, '')
  const now = settingsShown() ? {} : {
    source: !tplName && bibShown() && bibFace(activeFile)?.entry?.key,
    proposal: window.changeSession?.package?.id,
    comment: thread && threads.some(x => String(x.id) === thread) && thread,
    panel: mobileLayout.matches ? !document.body.classList.contains('noside') && LINK_PANELS[side] && side : Object.keys(LINK_PANELS).find(k => document.body.classList.contains(LINK_PANELS[k])),
    show: Object.keys(LINK_SHOW).find(k => $(LINK_SHOW[k]).style.display !== 'none')
  }
  for (const k of ['source', 'proposal', 'comment', 'panel', 'show']) now[k] ? q.set(k, now[k]) : q.delete(k)
  return q.size ? '?' + q : ''
}
async function openLinkView(q) { // after the place itself
  const epoch = openN, proposal = linkId(q.get('proposal')), comment = q.get('comment'), panel = q.get('panel'), show = q.get('show')
  if (proposal && docProject && !await openTopPackage({ project: docProject, id: proposal })) return
  if (proposal && q.get('source') && bibShown()) window.refreshBibAfterSync(q.get('source'), bibSelected) // the proposal shows its first change, and may be the only one to have this source
  if (comment && docId && (activeFile || await waitForDocumentText())) {
    const at = openN
    await loadComments(true)
    if (at !== openN) return
    const th = threads.find(x => String(x.id) === comment)
    if (th) await jumpThread(th)
    else toast(t('inbox.gone'))
  }
  if (epoch !== openN && !proposal) return // the user went on meanwhile
  if (LINK_PANELS[panel] && (docProject || panel === 'modules' || panel === 'trash')) window.setSide(false, false, panel)
  if (show === 'comments' && docId) { await loadComments(true); if (epoch !== openN) return } // its button shows once there are comments
  if (show === 'check' && docId) window.openSubmitCheck()
  else if (LINK_SHOW[show] && $(LINK_SHOW[show]).style.display === 'none') {
    const btn = $(POP_BTN[LINK_SHOW[show]])
    if (btn.style.display !== 'none' && (docId || show === 'inbox')) btn.click()
  }
}
function syncLink() { // called wherever the place may have changed; several calls in one step count once
  if (linkQueued) return
  linkQueued = true
  queueMicrotask(() => { linkQueued = false; writeLink() })
}
globalThis.syncLink = syncLink
function writeLink(replace = false) {
  if (!linkOn || linkHeld || linkBack || openingDoc) return
  const now = linkHere(), view = linkView(), same = now.key === linkKey
  if (same && location.pathname === now.path && location.search === view && history.state?.key === now.key) return
  if (linkKey === 'settings' && !same && !replace && history.state?.over) { linkBack = true; history.back(); return } // closed: back to the place below, never a second entry for it
  const push = linkKey && !same && !replace && linkKey !== 'settings'
  if (push) {
    linkPos = ++linkAt
    try { sessionStorage.removeItem(LINK_KEY) } catch (e) {} // the user went on: a link not reached earlier is history
  }
  const over = now.key === 'settings' && (push || (same || !linkKey) && !!history.state?.over)
  history[push ? 'pushState' : 'replaceState']({ key: now.key, at: linkAt, over }, '', now.path + view) // without the hash: a sign-in token must not be copied along
  linkKey = now.key
}
async function oneLink(run) { // steps on the way to a place are no places
  linkHeld++
  try { return await run() } finally { linkHeld--; syncLink() }
}
globalThis.oneLink = oneLink
async function linkFind(find) { return find() || (await sidebar().catch(() => {}), find()) } // shared or created a moment ago
async function linkMissing(url) { // a list that could not be refreshed says nothing: ask the server, other errors go to the caller
  try { await api('GET', url); return false } catch (e) { if (e.status === 404 || e.status === 403) return true; throw e }
}
function linkWatchStep() { // true once a newer step or a click has gone elsewhere: a late answer must not move the user
  const nav = linkNav, epoch = openN
  return () => nav !== linkNav || epoch !== openN
}
async function linkLeaveDraft() { // before the step's own opening: its question takes time, in which the user may go elsewhere
  const late = linkWatchStep()
  return (!window.suggestionDraft || await leaveSuggestionDraft()) && !late()
}
async function openLink(to, proposal = '') { // false: the user stays where they are (unsaved draft, open session, offline)
  const idle = !openingDoc && linkSteps < 2 // else an earlier step still loads: only opening again overtakes it
  let late = linkWatchStep()
  if (to.settings) {
    if (!settingsShown() || settingsCategory !== to.settings) {
      window.openSettingsCategory(to.settings)
      await new Promise(done => setTimeout(done)) // it opens in a timer of its own
    }
    return true
  }
  if (settingsShown()) hidePops()
  if (to.doc) {
    if (docId === to.doc && idle) return !activeFile || switchTab('')
    const gone = !await linkFind(() => [...lastOwn, ...lastShared, ...lastTrash].some(d => d.id === to.doc)) && await linkMissing('/api/docs/' + to.doc)
    if (late()) return false
    if (gone) return linkGone()
    await openDoc(to.doc)
    return docId === to.doc
  }
  if (to.project) {
    const p = await linkFind(() => projects.find(x => x.id === to.project))
    if (!p) return await linkMissing('/api/projects/' + to.project) && !late() && linkGone()
    if (late()) return false
    return openProjectLink(p, to, proposal, idle)
  }
  if (to.module) {
    if (tplName === to.module && idle) return true
    if (!await linkLeaveDraft()) return false
    const opened = openTpl(to.module)
    late = linkWatchStep() // opening counts as a move of its own
    await opened
    return tplName === to.module || !tplCached(to.module) && await linkMissing('/api/templates/' + encodeURIComponent(to.module)) && !late() && linkGone()
  }
  if (to.trash) {
    const entry = await linkFind(() => lastTrash.find(x => x.id === to.trash))
    if (!entry) return await linkMissing('/api/trash/' + encodeURIComponent(to.trash)) && !late() && linkGone()
    if (late()) return false
    if (trashEntryId !== entry.id || !idle) await openTrashEntry(entry)
    return trashEntryId === entry.id
  }
  if (!docId && !tplName && !docProject && !trashEntryId && idle) return true
  await goHome()
  return !docId && !tplName
}
async function openProjectLink(p, { path, source: entry }, proposal, idle) {
  const listed = () => docProject === p.id && tabItems().includes(path) || // a file that only the open proposal has
    projectEntries(projects.find(x => x.id === p.id) || p).files.some(f => f.path === path)
  if (path) {
    const source = path.startsWith('@source/')
    let found = source || listed() || proposal && await openTopPackage({ project: p.id, id: proposal }) && listed()
    if (!found) {
      const late = linkWatchStep()
      found = await linkFind(listed)
      if (late()) return false
    }
    if (found && fileHost(p)) {
      const host = fileHost(p), session = window.changeSession
      if (docId !== host || !idle) { // not idle: also for the file on screen, only opening again overtakes the one still loading
        if (!await linkLeaveDraft()) return false
        const opened = openDoc(host), late = linkWatchStep()
        await opened
        if (docId !== host || late() && !session) return false // in a session the opening itself starts later
      }
      const bib = /\.bib$/i.test(path)
      await openProjectEntryOnce(p, host, source || bib ? '' : path) // not the shared open: an overtaken one may still be running
      if (docProject !== p.id) return false
      if (source) {
        const late = linkWatchStep()
        if (await openSourceTab(path.slice(8))) return true
        if (late() || srcPdf(path)) return false // it is there, the user went elsewhere
      } else {
        if (bib && await openBibAt(path, bibPicked.get(path) || 0) && entry && activeFile === path) window.refreshBibAfterSync(entry, bibSelected) // a click on the file only shows the panel, its address names the open source
        return activeFile === path
      }
    }
    toast(t('docs.linkGone'))
  }
  if (!idle && !docId && docProject === p.id) { ++openN; openingDoc = false } // an empty project opens nothing that would overtake the one still loading
  await openProject(p)
  return docProject === p.id
}
async function linkGone() { // deleted, or not shared with this account: the same words for both
  toast(t('docs.linkGone'))
  await goHome()
  return !docId && !tplName
}
let linkAsked = location.pathname + location.search
try {
  if (/^\/([dpmt]|settings)\b|[?&](panel|show)=/.test(linkAsked)) sessionStorage.setItem(LINK_KEY, linkAsked)
  else linkAsked = sessionStorage.getItem(LINK_KEY) || linkAsked
} catch (e) {}
const linkWanted = parseLink(...linkAsked.split('?'))
let linkFound = null // the place of the first link, once it is open
globalThis.openBootLink = () => Object.keys(linkWanted).length && !linkWanted.settings ? linkFound = openLink(linkWanted, linkId(new URLSearchParams(linkAsked.split('?')[1]).get('proposal'))).catch(e => { toast(e.message); return false }) : null // settings open over the last document
globalThis.startLinks = async () => { // signed in and the first place is open: from now on the address follows
  if (linkOn || !user || phone) return
  if (linkWanted.settings) await openLink(linkWanted)
  else if (!Object.keys(linkWanted).length || await linkFound) await openLinkView(new URLSearchParams(linkAsked.split('?')[1])).catch(e => toast(e.message))
  if (await linkFound !== false) try { sessionStorage.removeItem(LINK_KEY) } catch (e) {} // not reached: a reload tries again while nothing else is open
  linkAt = linkPos = history.state?.at || 0
  linkOn = true
  writeLink()
}
const linkWatch = new MutationObserver(syncLink)
for (const id of [...Object.values(LINK_SHOW), 'pop']) linkWatch.observe($(id), { attributes: true, attributeFilter: ['style', 'data-thread'] })
linkWatch.observe(document.body, { attributes: true, attributeFilter: ['class'] })
linkWatch.observe($('side'), { attributes: true, attributeFilter: ['data-mtab'] })
function linkSettle() { // a refused step goes back to the entry of the place still on screen
  if (linkPos !== linkAt) { linkBack = true; history.go(linkAt - linkPos) } else writeLink(linkKey !== 'settings') // settings closed meanwhile take their entry along
}
addEventListener('popstate', async e => {
  if (!linkOn) return
  if (!e.state) { writeLink(true); return } // only the hash changed (see pvWinToEditor)
  const at = linkPos = e.state.at
  if (linkBack) { linkBack = false; linkAt = at; linkKey = e.state.key; writeLink(); return }
  if (document.querySelector('dialog[open]') || $('modal').style.display !== 'none' || window.Present?.isOn()) { // something waits for an answer first
    if (!linkSteps) linkSettle()
    return
  }
  const n = ++linkNav
  linkHeld++; linkSteps++
  const to = parseLink(location.pathname, location.search)
  let ok = false
  try { ok = await openLink(to) } catch (err) { toast(err.message) } finally { linkHeld--; linkSteps-- }
  if (ok && n === linkNav) { // the newest step decides, the last one to end tidies up
    linkAt = at
    if (to.settings) linkKey = 'settings'
  }
  if (!linkSteps) linkSettle()
})
