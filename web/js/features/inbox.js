// --- Inbox (bell, top right): mentions, proposals, change notices; click goes to the place ---
let inboxItems = [], inboxUnread = 0, inboxAt = '' // inboxAt: the entry opened last
let inboxAsked = 0, inboxGot = 0
async function loadInbox() {
  loadWatch().catch(() => {})
  const n = ++inboxAsked, d = await api('GET', '/api/notifications')
  if (n < inboxGot) return // overtaken by a later request: an older answer must not hide a new entry
  inboxGot = n
  inboxItems = d.items; inboxUnread = d.unread
  paintInboxBadge()
  if (welcomeOn()) paintWelcome()
  if ($('inboxPop').style.display !== 'none') renderInbox()
}
function paintInboxBadge() {
  const b = $('inboxBtn'), n = $('inboxN')
  n.hidden = !inboxUnread
  n.textContent = inboxUnread > 99 ? '99+' : String(inboxUnread)
  const label = t('inbox.title') + (inboxUnread ? ' (' + inboxUnread + ')' : '')
  b.title = label; b.setAttribute('aria-label', label)
}
const ICO_COMMENT = '<svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2.5 3h11v7h-5.5L4.5 13v-3H2.5z"/></svg>'
const inboxVerdict = it => it.type === 'reviewed' ? /^(accepted|discarded): ([^]*)$/.exec(it.text) : null
const verdictLabel = v => t(v[1] === 'accepted' ? 'comments.suggestionaccepted' : 'comments.suggestionrejected')
function inboxText(it) { // the whole event as one sentence: tooltip and screen readers
  const v = { actor: it.actor, project: it.project_title || '', title: it.text }, verdict = inboxVerdict(it)
  return it.type === 'mention' ? t('inbox.mention', v)
    : it.type === 'comment' ? t('inbox.comment', v)
    : it.type === 'share' ? t(it.text === 'owner' ? 'inbox.owner' : 'inbox.share', v)
    : it.type === 'joined' ? t('inbox.joined', v)
    : it.type === 'proposal' ? t('inbox.proposal', v)
    : it.type === 'changes' ? t('inbox.changes', v)
    : verdict ? [verdictLabel(verdict), it.actor, it.project_title, verdict[2]].filter(Boolean).join(' · ') : it.text
}
function inboxHead(it) { // what it is about leads: the comment or the proposal's title
  if (it.type === 'mention' || it.type === 'comment') return plainMentionText(it.text) || inboxText(it)
  if (it.type === 'proposal') return it.text || inboxText(it)
  return inboxVerdict(it)?.[2] || inboxText(it)
}
function inboxSub(it) { // one quiet line: who and where, unless the headline says it already
  if (it.type === 'changes') return t('inbox.changesSub')
  if (it.type === 'share' || it.type === 'joined') return ({ editor: t('common.roleEditor'), reviewer: t('common.roleReviewer') })[it.text] || ''
  const verdict = inboxVerdict(it)
  return [verdict && verdictLabel(verdict), it.agent || it.username, it.project_title].filter(Boolean).join(' · ')
}
const ICO_CHANGED = svgI('<circle cx="8" cy="8" r="5.5"/><path d="M8 5.5V8l1.8 1.2"/>')
function inboxKindIcon(it) {
  if (it.type === 'mention') return '<b>@</b>'
  if (it.type === 'comment') return ICO_COMMENT
  if (it.type === 'proposal') return ICO_EDIT
  return { accepted: ICO_CHECK, discarded: ICO_X }[inboxVerdict(it)?.[1]] || ''
}
function renderInbox() {
  const p = $('inboxPop'), scroll = p.querySelector('.inList')?.scrollTop; p.replaceChildren()
  const top = el('div', 'sTop'), all = el('button', null, t('inbox.readAll')), clear = el('button', null, t('inbox.clearAll'))
  const close = icoBtn(null, ICO_X); close.title = t('common.close'); close.setAttribute('aria-label', close.title)
  close.onclick = e => { e.stopPropagation(); hidePops() }
  all.disabled = !inboxUnread
  clear.disabled = !inboxItems.length
  all.onclick = async () => { try { await api('POST', '/api/notifications/read-all'); await loadInbox() } catch (e) { toast(e.message) } }
  clear.onclick = async () => { try { clear.disabled = true; await api('DELETE', '/api/notifications'); await loadInbox() } catch (e) { clear.disabled = false; toast(e.message) } }
  top.append(el('b', null, t('inbox.title')), all, clear, close); p.appendChild(top)
  if (!inboxItems.length) { p.appendChild(el('div', 'histEmpty', t('inbox.empty'))); return }
  const list = el('div', 'inList'); p.appendChild(list)
  let lastDay = ''
  inboxItems.forEach(it => {
    const day = dayLabel(it.created_at)
    if (day !== lastDay) { list.appendChild(el('div', 'inDay', day)); lastDay = day }
    const row = el('div', 'inItem' + (it.is_read ? '' : ' unread') + (it.id === inboxAt && popPinned(p) ? ' selected' : '')), full = inboxText(it)
    const av = el('span', 'av')
    if (it.agent || it.username) paintAuthorAvatar(av, it.username, it.agent, it.icon)
    else { av.innerHTML = ICO_CHANGED; av.classList.add('plain'); av.setAttribute('aria-hidden', 'true') }
    const tx = el('span', 'tx'), ln = el('span', 'ln'), sub = inboxSub(it), kind = inboxKindIcon(it)
    if (plainMentionText(it.text) && (it.type === 'mention' || it.type === 'comment')) appendMentionNodes(ln, it.text, false)
    else ln.textContent = inboxHead(it)
    tx.append(ln)
    if (sub) {
      const line = el('span', 'sub')
      if (kind) { const k = el('span', 'kind'); k.innerHTML = kind; k.setAttribute('aria-hidden', 'true'); line.append(k) }
      line.append(el('span', null, sub))
      tx.append(line)
    }
    const at = new Date(it.created_at)
    row.title = full + '\n' + at.toLocaleString(document.documentElement.lang || undefined)
    row.setAttribute('aria-label', full)
    // The heading above names the day, so older rows show the time of day instead of repeating it.
    const time = day === t('common.today') ? ago(it.created_at) : at.toLocaleTimeString(document.documentElement.lang || undefined, { hour: '2-digit', minute: '2-digit' })
    const dismiss = icoBtn('inDismiss', ICO_X); dismiss.type = 'button'
    dismiss.title = t('inbox.dismiss'); dismiss.setAttribute('aria-label', dismiss.title)
    dismiss.onclick = async e => {
      e.stopPropagation(); dismiss.disabled = true
      try { await api('DELETE', `/api/notifications/${it.id}`); await loadInbox() } catch (err) { dismiss.disabled = false; toast(err.message) }
    }
    row.append(av, tx, el('span', 'tm', time), dismiss)
    const open = () => {
      inboxAt = it.id; pinPop('inboxPop')
      for (const other of list.children) other.classList.toggle('selected', other === row)
      goInbox(it).catch(e => toast(e.message))
    }
    row.onclick = open; kb(row, open)
    list.appendChild(row)
  })
  fadeEdges(list, scroll)
}
$('inboxBtn').onclick = e => { e.stopPropagation(); if (showPop('inboxPop')) { renderInbox(); loadInbox().catch(() => {}) } }
async function inboxLeaveSession() { return !window.changeSession || await endChangeSession() }
async function goInbox(it) {
  hidePops(true)
  const read = () => { if (!it.is_read) api('POST', `/api/notifications/${it.id}/read`).then(loadInbox).catch(() => {}) } // only once the user got there: a declined leave keeps it unread
  if (it.type === 'proposal') {
    if (await openTopPackage({ project: it.project_id, id: it.ref })) read()
    return
  }
  if (it.type === 'mention' || it.type === 'comment') {
    const s = window.changeSession, pkg = it.package_id || ''
    if (s && s.package?.id !== pkg && !await inboxLeaveSession()) return
    if (it.doc_id !== docId) { await openDoc(it.doc_id); if (docId !== it.doc_id) return }
    if (activeFile !== (it.path || '') && !await (!pkg && bibShut(it.path || '') ? openBibAt(it.path, 0) : switchTab(it.path || ''))) return // a module comment opens its file
    if (!it.path && !await waitForDocumentText()) return
    if (pkg && window.changeSession?.package?.id !== pkg) {
      const proposal = await api('GET', `/api/projects/${it.project_id}/proposals/${pkg}`).catch(e => { if (e.status === 404) return null; throw e })
      if (!proposal) { toast(t('inbox.gone')); return }
      if (it.doc_id !== docId || !await startChangeSession(proposal, it.project_id)) return
    }
    if (pkg && window.changeSession?.original) {
      window.changeSession.original = false
      await sessionActivate()
    }
    read()
    await loadComments(true)
    if (it.doc_id !== docId || activeFile !== (it.path || '') || pkg !== commentPackage()) return
    const th = threads.find(x => x.id === it.ref) || threads.find(x => (x.replies || []).some(r => r.id === it.ref))
    if (!th) { toast(t('inbox.gone')); return }
    // A source-anchored card needs a visible editor to measure its position.
    if (/\.[ct]sv$/i.test(activeFile) && !csvRaw) gridSwitch.click()
    if (/\.bib$/i.test(activeFile) && !bibRaw && !bibAlone()) bibSwitch.click()
    await jumpThread(th)
    return
  }
  if (it.type === 'changes') { if (await openProjectChanges(it.project_id, it.project_title)) read(); return }
  if (it.type === 'share' || it.type === 'joined') {
    if (it.doc_id) { if (await inboxLeaveSession()) { await openDoc(it.doc_id); if (docId === it.doc_id) read() } return }
    let row = [...(lastOwn || []), ...(lastShared || [])].find(x => x.project_id === it.project_id)
    if (!row) { await sidebar(); row = [...(lastOwn || []), ...(lastShared || [])].find(x => x.project_id === it.project_id) }
    if (!row) { toast(t('projects.openLinkedDoc')); return }
    if (await inboxLeaveSession()) { await openDoc(row.id); if (docProject === it.project_id) read() }
    return
  }
  if (it.type === 'reviewed' && docProject !== it.project_id) { // verdict on your proposal: the package is usually gone, the project is where it landed
    const row = [...(lastOwn || []), ...(lastShared || [])].find(x => x.project_id === it.project_id)
    if (!row) { toast(t('projects.openLinkedDoc')); return }
    if (!await inboxLeaveSession()) return
    await openDoc(row.id)
    if (docProject !== it.project_id) return // declined leaving a draft: stays unread
  }
  read()
}
async function openProjectChanges(pid, name = '') { // everything that changed since the user last looked
  if (docProject !== pid) { // show the project behind the dialog
    const row = [...(lastOwn || []), ...(lastShared || [])].find(x => x.project_id === pid)
    if (row && window.changeSession && !await endChangeSession()) return false // stayed in the session: no dialog, nothing marked seen
    if (row) { await openDoc(row.id); if (docProject !== pid) return false } // declined leaving a draft
  }
  const url = `/api/projects/${pid}/snapshots`
  const w = await api('GET', `/api/projects/${pid}/watch`)
  if (!w.base) { toast(t('inbox.noBase')); return }
  const list = (await api('GET', url)).snapshots
  return await openChanges({ url, sid: w.base, list,
    onClose: () => api('POST', `/api/projects/${pid}/watch/seen`).then(loadInbox).catch(() => {}) }) !== false
}
// --- watch level per project: bell on the project row, small check-mark menu (like GitHub "Watch") ---
let watchLevels = {} // project id -> 'mentions' | 'proposals' | 'all' (missing = default)
const WATCH_DEFAULT = 'proposals'
const ICO_BELL = svgI('<path d="M8 2.2a4 4 0 0 0-4 4c0 3-1.5 4.3-1.5 4.3h11S12 9.2 12 6.2a4 4 0 0 0-4-4z"/><path d="M6.5 13a1.5 1.5 0 0 0 3 0"/>')
const ICO_BELL_ALL = svgI('<path d="M8 2.2a4 4 0 0 0-4 4c0 3-1.5 4.3-1.5 4.3h11S12 9.2 12 6.2a4 4 0 0 0-4-4z" fill="currentColor"/><path d="M6.5 13a1.5 1.5 0 0 0 3 0"/>')
const ICO_BELL_OFF = svgI('<path d="M8 2.2a4 4 0 0 0-4 4c0 3-1.5 4.3-1.5 4.3h11S12 9.2 12 6.2a4 4 0 0 0-4-4z"/><path d="M6.5 13a1.5 1.5 0 0 0 3 0"/><path d="M2 2l12 12"/>')
const watchIcon = l => l === 'all' ? ICO_BELL_ALL : l === 'mentions' ? ICO_BELL_OFF : ICO_BELL
const watchLabel = l => l === 'all' ? t('inbox.lvlAll') : l === 'mentions' ? t('inbox.lvlMentions') : t('inbox.lvlProposals')
const watchSub = l => l === 'all' ? t('inbox.lvlAllSub') : l === 'mentions' ? t('inbox.lvlMentionsSub') : t('inbox.lvlProposalsSub')
async function loadWatch() {
  const d = await api('GET', '/api/watch')
  const next = Object.fromEntries(d.projects.filter(w => w.level !== WATCH_DEFAULT).map(w => [w.project_id, w.level])) // defaults are implicit: no repaint when nothing differs
  if (JSON.stringify(next) === JSON.stringify(watchLevels)) return // no repaint on every inbox event
  watchLevels = next
  if (!document.querySelector('aside input.renameInput')) { paintOwn(); paintShared(lastShared) }
}
function closeWatchBox(restoreFocus = false) {
  const box = document.getElementById('watchBox')
  if (!box) return
  box._watchCleanup?.() // document listeners must not outlive the menu
  box.remove()
  const btn = box._watchBtn
  if (btn && btn.isConnected) {
    // Focus first: row actions are visibility:hidden unless hovered or focused,
    // so after clearing menu-open only the new focus keeps the button visible.
    if (restoreFocus) { try { btn.focus({ preventScroll: true }) } catch (e) {} }
    btn.setAttribute('aria-expanded', 'false')
    if (!restoreFocus) btn.blur()
    btn.closest('aside .doc, aside .fhd, aside h3')?.classList.remove('menu-open')
  }
}
window.closeWatchBox = closeWatchBox // classic ui-layer closes it too: its document listeners must go with it
function openWatchBox(p, btn) {
  const was = document.getElementById('watchBox'); const same = was && was.dataset.project === p.id
  if (same) { closeWatchBox(true); return } // second click closes, keyboard focus stays on the bell
  closeWatchBox()
  if (window.closeFloatPanels) window.closeFloatPanels('watch')
  const box = el('div'); box.id = 'watchBox'; box.dataset.project = p.id; box.setAttribute('role', 'menu')
  box._watchBtn = btn
  box.setAttribute('aria-label', t('inbox.watchMenu'))
  const curLevel = () => watchLevels[p.id] || WATCH_DEFAULT // live: the box stays open across changes
  ;['mentions', 'proposals', 'all'].forEach(l => {
    const row = el('button', 'wItem'); row.type = 'button'; row.setAttribute('role', 'menuitemradio'); row.dataset.level = l; row.setAttribute('aria-checked', String(l === curLevel()))
    row.title = watchSub(l) // explanation on hover only
    row.append(el('i', 'ck', l === curLevel() ? '✓' : ''), el('span', 'ln', watchLabel(l)))
    row.onclick = async e => {
      e.stopPropagation()
      if (l === curLevel()) return
      try {
        await api('PUT', `/api/projects/${p.id}/watch`, { level: l })
        if (l === WATCH_DEFAULT) delete watchLevels[p.id]; else watchLevels[p.id] = l
        box.querySelectorAll('.wItem').forEach(item => { const on = item.dataset.level === l; item.setAttribute('aria-checked', String(on)); item.querySelector('.ck').textContent = on ? '✓' : '' })
        const live = btn && btn.isConnected ? btn : [...document.querySelectorAll('[data-project-id]')].find(g => g.dataset.projectId === p.id)?.querySelector('button[data-watch-btn]')
        if (live) { live.innerHTML = watchIcon(l); live.title = t('inbox.watchBtn', { level: watchLabel(l) }); live.setAttribute('aria-label', live.title); live.setAttribute('aria-expanded', 'true') }
      } catch (err) { toast(err.message) }
    }
    box.appendChild(row)
  })
  document.body.appendChild(box)
  // The phone drawer puts the bell inside the row menu instead of on the row.
  const r = btn.isConnected ? btn.getBoundingClientRect() : $('side').getBoundingClientRect(), w = box.offsetWidth
  box.style.top = Math.min(r.bottom + 4, innerHeight - box.offsetHeight - 8) + 'px'
  box.style.left = Math.max(8, Math.min(r.left, innerWidth - w - 8)) + 'px'
  btn.setAttribute('aria-expanded', 'true')
  btn.closest('aside .doc, aside .fhd, aside h3')?.classList.add('menu-open')
  const off = e => {
    const bell = e.target.closest && e.target.closest('[data-watch-btn]')
    if (bell && bell.dataset && 'watchBtn' in bell.dataset) return // the bell's click toggles; pointerdown must not pre-close
    if (!box.contains(e.target)) closeWatchBox()
  }
  const esc = e => { if (e.key === 'Escape') { e.stopPropagation(); closeWatchBox(true) } }
  box._watchCleanup = () => {
    document.removeEventListener('pointerdown', off, true)
    document.removeEventListener('keydown', esc, true)
    box._watchCleanup = null
  }
  document.addEventListener('pointerdown', off, true)
  document.addEventListener('keydown', esc, true)
  box.querySelector('.wItem').focus()
}
