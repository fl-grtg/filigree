// --- Live module files: a text file tab joins that file's own Yjs room, so everybody in the project types into the same module at once ---
const FILE_LIVE_WAIT = 5000 // ms until a tab falls back to the plain file (offline, no access)
function fileRoomName(project, path) { // born: a file created again at this path is another room, also between the tabs of this browser
  const born = lastFiles.find(f => f.path === path)?.born
  return 'file/' + project + '/' + path.split('/').map(encodeURIComponent).join('/') + (born == null ? '' : '?born=' + encodeURIComponent(born))
}
function canFileLive(path) { return TEXT_EXT.test(path) && !!docProject && !openedTrashed && !window.changeSession && !path.startsWith('@') }
function liveTab(path) { return !!fileLive && fileLive.synced && fileLive.path === path && activeFile === path && !window.changeSession }
function closeFileLive() {
  const f = fileLive
  if (!f) return
  fileLive = null
  stashFileLive(f)
  leaveFileComments()
  dropFileLive(f)
  renderPeers()
}
async function fileRecreated(f) { // the file was deleted and created again: its tab opens the new one. The old text stays in the editor until then, typing goes on into the draft
  f.prov.disconnect(); f.gone = true
  if (fileLive !== f || docId !== f.doc || activeFile !== f.path || window.changeSession || window.suggestionDraft) return
  await switchTab(f.path)
}
const DEAD_SOCKET_MS = 40000 // y-websocket notices a silent connection after 30 s: what was typed since may not have arrived
function goneSaved(f) { return f.gone && !f.dirty && !f.lostFull && f.typedAt < f.lostAt - DEAD_SOCKET_MS } // the server had it all: it went to the trash with the file, no draft
function dropFileLive(f) { f.prov.destroy(); f.ydoc.destroy() }
function stashFileLive(f) { return !f?.edited || goneSaved(f) || !roomUnsent(f.prov, f.ytext, f.path) || stashRoom(fileStashKey(f.doc, f.path), f.ydoc, f.ytext) } // the room dies with the tab, the draft waits for the restore offer
function fileCommentsOk() { const p = typeof projects !== 'undefined' && projects.find(x => x.id === docProject); return !!p && p.role !== 'guest' } // module comments are for project members
function enterFileComments() { // the module's comments take over the editor; the document's wait in mainThreads
  if (mainThreads === null) mainThreads = threads
  threads = []; lastC = ''
  closePop(true); gutter(); refreshHl(); paintBadge()
  loadComments(true).catch(e => console.warn('comments failed', e))
}
function leaveFileComments() {
  if (mainThreads === null) return
  threads = mainThreads; mainThreads = null; lastC = ''
  closePop(true)
  loadComments().catch(() => {}) // the document's comments may have moved on meanwhile
}
function withMainThreads(fn) { // run fn on the document's comments while a module tab holds its own
  if (mainThreads === null) return fn()
  const file = threads
  threads = mainThreads; mainThreads = null
  try { return fn() } finally { mainThreads = threads; threads = file }
}
function openFileLive(path) { // resolves with the synced room, null when it is not reachable; the switch that asked commits it as fileLive or drops it
  const yd = new Y.Doc(), yt = yd.getText('typst')
  const pp = new WebsocketProvider(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/ws`, fileRoomName(docProject, path), yd, {})
  watchStorage(pp)
  const f = { path, project: docProject, doc: docId, ydoc: yd, ytext: yt, prov: pp, shadow: '', synced: false }
  yt.observe((e, tx) => { if (tx.origin !== pp) { f.edited = true; f.typedAt = Date.now() } if (tx.origin !== 'local') fileRemote(f, e) })
  pp.awareness.on('change', () => { if (fileLive === f) renderPeers() })
  return new Promise(resolve => {
    const done = ok => {
      clearTimeout(timer)
      if (!ok) dropFileLive(f)
      resolve(ok ? f : null)
    }
    const timer = setTimeout(() => done(false), FILE_LIVE_WAIT)
    pp.on('synced', s => {
      if (s === true && !f.synced) { f.synced = true; f.shadow = yt.toString(); done(true) }
      else if (s === true && f.dirty && roomFits(yt, path)) { f.dirty = false; if (liveTab(f.path) && docId === f.doc) $('save').textContent = t('docs.saved') } // back online: the offline edits went out with the resync
    })
    pp.on('connection-close', e => {
      if (pp.synced) { f.lostAt = Date.now(); f.lostFull = pp.storageFull } // a reconnect forgets the full storage
      if (!f.synced && (e?.code === 4403 || e?.code === 4410)) done(false)
      else if (f.synced && e?.code === 4410) fileRecreated(f).catch(err => toast(err.message))
    })
  })
}
function fileLocal(changes, oldLen) { // own typing in the live tab -> its room
  const f = fileLive
  yPush(f.ydoc, f.ytext, f.shadow, changes, oldLen)
  f.shadow = getT()
  const fits = roomFits(f.ytext, f.path)
  if (!f.prov.wsconnected || !fits) { f.dirty = true; $('save').textContent = t(fits ? 'docs.offlineRetry' : 'docs.maxKb') } // only in this tab's Y.Doc until the room is back, or for good when too large
}
function fileRemote(f, ev) { // a co-author's typing -> the editor (only while this tab shows that file)
  const v = f.ytext.toString()
  if (!f.synced || v === f.shadow) return
  const old = f.shadow
  f.shadow = v
  if (fileLive !== f || activeFile !== f.path || docId !== f.doc || window.changeSession || window.suggestionDraft) return
  editorTake(v, old, ev && ev.delta)
  if (mainThreads !== null && threads.length) { // relative positions in the room follow the peer's edit
    for (const th of threads) if (th.anchor_range) th.a = th.b = null
    reanchor(); refreshHl()
  }
  tabLive(); gutter(); paintOutline()
}
