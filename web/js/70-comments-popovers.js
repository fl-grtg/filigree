// --- Inline comments: select -> card at line ---
const cols = ['#c2410c', '#059669', '#7c3aed', '#0369a1', '#be123c', '#a16207', '#0f766e', '#4338ca', '#b91c1c', '#15803d', '#9333ea', '#0e7490'] // AA on white + dark
const colOf = n => cols[[...n].reduce((a, c) => (a * 31 + c.charCodeAt(0)) >>> 0, 7) % cols.length]
const relPos = (p, yt = ytext) => Y.relativePositionToJSON(Y.createRelativePositionFromTypeIndex(yt, p)) // sticks to text, not to an index
function absPos(j, yd = ydoc) { // peer pos -> index (legacy clients send plain numbers)
  if (typeof j === 'number') return j
  if (!j || !yd) return null
  try { const a = Y.createAbsolutePositionFromRelativePosition(Y.createRelativePositionFromJSON(j), yd); return a ? a.index : null } catch (e) { return null }
}
function presRoom() { // whose carets the editor shows: the document's room, a live file tab's room, or none (other buffers)
  if (tplName || window.suggestionDraft || window.changeSession) return null
  if (!activeFile) return prov && ytext ? { prov, ytext, ydoc } : null
  return liveTab(activeFile) ? fileLive : null
}
let lastPres = ''
function pushPresence() { // u/sel always (online dot), active only on editor focus (cursor bar)
  if (!prov || !prov.awareness || !ytext) return
  const m = cm.state.selection.main, room = presRoom(), at = room && paperPresence() // at: a selection on the pages, or in a file the others may not have open
  const active = !!room && (at?.paper || cm.hasFocus) && (document.hasFocus() || !!window.pvWinDoc?.hasFocus())
  const st = r => {
    const key = r === fileLive ? fileLive.path : '', here = at?.paper ? at.key === key : room === r // other buffers: positions would point into another text
    const a = at?.paper ? at.from : m.anchor, h = at?.paper ? at.to : m.head
    return { u: { name: user, color: colOf(user || '?') }, sel: here ? { a: relPos(a, r.ytext), h: relPos(h, r.ytext) } : null, active: here && active, at: key || !active || !at?.key ? null : { key: at.key, from: at.from, to: at.to } }
  }
  const main = { prov, ytext, ydoc }, rooms = fileLive?.synced ? [main, fileLive] : [main]
  if (room && room !== fileLive) rooms[0] = room
  const states = rooms.map(st)
  const key = JSON.stringify(states) + (fileLive?.path || '')
  if (key === lastPres) return // no duplicate broadcasts per keystroke
  lastPres = key
  rooms.forEach((r, i) => r.prov.awareness.setLocalState({ ...(r.prov.awareness.getLocalState() || {}), ...states[i] })) // one update, not three
}
function renderPeers() { // bar only when editor active, dot for all online in doc (hover = name)
  paperLive()
  if (!prov || !prov.awareness) return
  const room = presRoom(), aw = (room || { prov }).prov.awareness // a live file tab lists who is in that file (people from other documents too)
  const rs = [], dots = $('peers')
  dots.replaceChildren()
  const mkDot = (n, c, me) => {
    const s = document.createElement('span'); s.className = 'dot'; s.setAttribute('role', 'listitem')
    s.title = me ? t('comments.peerSelf', { name: n }) : n; s.setAttribute('aria-label', me ? t('comments.peerSelf', { name: n }) : n)
    s.style.display = 'inline-flex'; s.style.alignItems = 'center'; s.style.justifyContent = 'center'
    s.style.fontSize = '.5625rem'; s.style.fontWeight = '700'; s.style.color = '#fff'
    paintAvatar(s, n, c)
    return s
  }
  dots.appendChild(mkDot(user || '?', colOf(user || '?'), true)) // own blob first
  for (const [id, st] of aw.getStates()) {
    if (id === aw.clientID) continue
    const c = (st.u && st.u.color) || '#ff5f57', n = (st.u && st.u.name) || '?'
    dots.appendChild(mkDot(n, c, false))
    if (!st.active || !st.sel || !room) continue // other text in the editor: no ghost carets
    const len = cm.state.doc.length, h = absPos(st.sel.h, room.ydoc)
    if (h == null) continue
    const p = Math.max(0, Math.min(len, h)), an = absPos(st.sel.a, room.ydoc)
    if (an != null && an !== h) { // peer selection: tinted range in their color
      const from = Math.max(0, Math.min(len, Math.min(an, h))), to = Math.max(0, Math.min(len, Math.max(an, h)))
      if (to > from) rs.push(Decoration.mark({ class: 'peerSel', attributes: { style: 'background-color:' + c + '2e' } }).range(from, to))
    }
    rs.push(Decoration.widget({ widget: new PeerCaret(c, n), side: 1 }).range(p))
  }
  cm.dispatch({ effects: setPeer.of(RangeSet.of(rs, true)) }) // true: CM sorts marks + widgets
  schedulePeerEdges()
}
// Off-screen collaborators: compact avatars at the editor edge while their caret is outside the viewport.
// Peers in view keep only their caret + label (no duplicate edge chip).
const EDGE_ICO = {
  top: '<svg width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M8 13V3"/><path d="M4 7l4-4 4 4"/></svg>',
  bottom: '<svg width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M8 3v10"/><path d="M4 9l4 4 4-4"/></svg>'
}
function edgeSide(p, rect) { // '' = same excerpt (caret visible), else the edge it sits beyond
  if (p < cm.viewport.from) return 'top' // outside the rendered range: only a clear distance counts
  if (p > cm.viewport.to) return 'bottom'
  const c = cm.coordsAtPos(p) // cheap only for the rendered range, not every peer in the room
  if (c) {
    if (c.top < rect.top - 2) return 'top'
    if (c.bottom > rect.bottom + 2) return 'bottom'
  }
  return ''
}
let edgeT = 0, edgeKey = ''
function edgeChip(box, id) { return [...box.querySelectorAll('button[data-peer]')].find(b => b.dataset.peer === String(id)) }
function clearEdge(box) { if (!box) return; for (const b of box.querySelectorAll('button[data-peer]')) b.remove(); box.style.display = 'none' }
function clearPeerEdges() { cancelAnimationFrame(edgeT); edgeT = 0; clearEdge($('peerTop')); clearEdge($('peerBottom')); edgeKey = '' }
function focusEdgeChip(id) { // keep keyboard focus on the same person across re-renders
  const btn = [...document.querySelectorAll('#peerTop button[data-peer], #peerBottom button[data-peer]')].find(b => b.dataset.peer === id)
  if (btn) { if (document.activeElement !== btn) btn.focus({ preventScroll: true }) }
  else cm.focus()
}
function renderPeerEdges() {
  edgeT = 0
  const boxes = { top: $('peerTop'), bottom: $('peerBottom') }
  const active = document.activeElement && document.activeElement.closest ? document.activeElement.closest('#peerTop button[data-peer], #peerBottom button[data-peer]') : null
  const keepFocus = active && active.dataset.peer
  const room = presRoom()
  if (!room || !docId || openedTrashed || $('cmWrap').hidden) { clearPeerEdges(); return }
  const len = cm.state.doc.length, lists = { top: [], bottom: [] }
  const rect = cm.scrollDOM.getBoundingClientRect() // one layout read per frame, not one per peer
  for (const [id, st] of room.prov.awareness.getStates()) {
    if (id === room.prov.awareness.clientID || !st.active || !st.sel) continue // same gate as the caret/label
    const h = absPos(st.sel.h, room.ydoc)
    if (h == null) continue
    const p = Math.max(0, Math.min(len, h)), side = edgeSide(p, rect)
    if (!side) continue
    lists[side].push({ id, p, n: (st.u && st.u.name) || '?', c: (st.u && st.u.color) || '#ff5f57' })
  }
  lists.top.sort((a, b) => b.p - a.p) // nearest to the viewport first
  lists.bottom.sort((a, b) => a.p - b.p)
  const key = ['top', 'bottom'].map(side => side + ':' + lists[side].map(x => x.id + ':' + x.p + ':' + x.n + ':' + x.c).join(',')).join('|')
  if (key === edgeKey) return // scroll inside the same excerpt: no DOM churn
  edgeKey = key
  for (const side of ['top', 'bottom']) {
    const box = boxes[side], list = lists[side]
    if (!list.length) { clearEdge(box); continue }
    box.setAttribute('aria-label', t(side === 'top' ? 'comments.peerEdgeAbove' : 'comments.peerEdgeBelow', { names: list.map(x => x.n).join(', ') }))
    if (!box.querySelector('.dir')) { const dir = el('span', 'dir'); dir.innerHTML = EDGE_ICO[side]; box.prepend(dir) }
    const ids = new Set()
    for (const x of list) {
      ids.add(String(x.id))
      let b = edgeChip(box, x.id)
      if (!b) { b = el('button'); b.type = 'button'; b.dataset.peer = String(x.id); b.appendChild(el('span', 'av')) }
      const title = t(side === 'top' ? 'comments.peerJumpAbove' : 'comments.peerJumpBelow', { name: x.n, line: cm.state.doc.lineAt(x.p).number })
      if (b.title !== title) { b.title = title; b.setAttribute('aria-label', title) }
      const sig = x.n + '|' + x.c
      if (b.dataset.sig !== sig) { b.dataset.sig = sig; paintAvatar(b.firstChild, x.n, x.c) }
      b.onclick = () => jumpPeer(x.id)
      box.appendChild(b) // keeps DOM order and reuses the button node
    }
    for (const b of box.querySelectorAll('button[data-peer]')) if (!ids.has(b.dataset.peer)) b.remove()
    box.style.display = 'flex'
  }
  if (keepFocus) focusEdgeChip(keepFocus) // position updates must never drop keyboard focus
}
function jumpPeer(id) { // edge chip: centre that peer, own selection stays put
  const room = presRoom(), st = room && room.prov.awareness.getStates().get(id), h = st && st.sel && absPos(st.sel.h, room.ydoc)
  if (h == null) return
  const p = Math.max(0, Math.min(cm.state.doc.length, h))
  cm.dispatch({ effects: EditorView.scrollIntoView(p, { y: 'center' }) })
  cm.focus()
}
function schedulePeerEdges() { if (!edgeT) edgeT = requestAnimationFrame(renderPeerEdges) } // scroll bursts: one paint per frame
cm.scrollDOM.addEventListener('scroll', schedulePeerEdges, { passive: true })
new ResizeObserver(schedulePeerEdges).observe(cm.scrollDOM)
new ResizeObserver(schedulePeerEdges).observe(cm.contentDOM) // editor font/split changes move the excerpt without a scroll event
cm.dom.addEventListener('focusin', () => queueMicrotask(pushPresence)) // focus moves during editor updates; awareness repaints dispatch, so wait until the update is done
cm.dom.addEventListener('focusout', () => queueMicrotask(() => { pushPresence(); renderPeers() }))
addEventListener('blur', pushPresence)
addEventListener('focus', () => { pushPresence(); renderPeers() })
document.addEventListener('visibilitychange', () => { pushPresence(); renderPeers() })
function ago(iso) {
  const m = Math.max(0, (Date.now() - new Date(iso)) / 60000)
  if (m < 1) return t('comments.agoNow')
  if (m < 60) return t('comments.agoMin', { n: m | 0 })
  if (m < 1440) return t('comments.agoHour', { n: m / 60 | 0 })
  const d = m / 1440 | 0; return d === 1 ? t('comments.agoDayOne') : t('comments.agoDays', { n: d })
}
const el = (tag, cls, text) => {
  const d = document.createElement(tag)
  if (cls) d.className = cls
  if (text !== undefined) d.textContent = text
  if (tag === 'input' || tag === 'textarea') {
    d.autocomplete = 'off'
    d.setAttribute('data-lpignore', 'true')
    d.setAttribute('data-1p-ignore', 'true')
    d.setAttribute('data-bwignore', 'true')
  }
  return d
}
// Keep focus in the editor. Touch scrolling must not pick the item under the finger.
function bindPick(node, pick) {
  let start = null
  node.onpointerdown = e => {
    start = null
    if (!e.isPrimary || e.button !== 0) return
    e.preventDefault()
    if (e.pointerType === 'touch') start = e
    else pick(e)
  }
  node.onpointerup = e => {
    if (!start || start.pointerId !== e.pointerId) return
    const down = start; start = null
    if (e.timeStamp - down.timeStamp <= 500 && Math.hypot(e.clientX - down.clientX, e.clientY - down.clientY) <= 8) pick(e)
  }
  node.onpointercancel = () => { start = null }
}
function kb(row, fn) { // rows via keyboard: Tab in, Enter/Space opens (minis via :focus-within)
  if (!row.hasAttribute('role')) row.setAttribute('role', 'button') // folders/rows: role even if caller forgot
  row.tabIndex = 0
  row.onkeydown = e => { if (e.target === row && !e.ctrlKey && !e.metaKey && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); fn() } }
  return row
}
let askRes = null // open modal: new ask resolves old with null (no hanging promise)
function modalInert(on) { // background not focusable while dialog open (no inert attr in old browsers: fallback aria-hidden)
  const a = $('app')
  if (!a) return
  if (on) { a.setAttribute('inert', ''); a.setAttribute('aria-hidden', 'true') }
  else { a.inert = mobileLayout.matches && $('setPop').style.display !== 'none'; a.removeAttribute('aria-hidden') }
}
function ask(head, o = {}) { // custom modal not prompt/confirm (string|null, no input: true/false, o.alt: extra button -> 'alt', o.noCancel: hide Cancel, o.closeX: X top right = Cancel)
  const { value = '', ph = '', ok = t('common.ok'), danger = false, noInput = false, body = null, stem = false, selectAll = false, mentions = false, noCancel = false, closeX = false } = o
  return new Promise(res => {
    if (askRes) askRes(null)
    askRes = res
    const prev = document.activeElement
    const ov = $('modal'); ov.style.display = 'flex'; modalInert(true)
    document.querySelectorAll('#mCard .mBody').forEach(n => n.remove()) // one structured body at a time
    document.querySelector('#mCard .mRow').style.display = '' // show again after askPick
    $('mYes').style.display = '' // show again after askPick (Cancel stays visible there)
    $('mHead').textContent = head
    document.querySelector('#mCard .mCloseX')?.remove() // a superseded ask never ran its done(): no leaked X from the previous dialog
    const inp = $('mInp'); inp.disabled = false; inp.style.display = (noInput || mentions) ? 'none' : ''
    inp.value = (noInput || mentions) ? '' : value; inp.placeholder = ph; inp.setAttribute('aria-label', ph || head)
    const richWrap = mentions ? el('div', 'mBody mMentionBody') : null
    if (mentions) inp.id = 'mInpNative'
    const rich = mentions ? commentField({ id: 'mInp', placeholder: ph, ariaLabel: ph || head, value, maxLength: o.maxLen || 2000 }) : null
    if (body) $('mCard').insertBefore(body, inp)
    if (richWrap) { richWrap.append(rich, rich._limitNote); $('mCard').insertBefore(richWrap, inp) }
    if (o.maxLen) inp.setAttribute('maxlength', o.maxLen); else inp.removeAttribute('maxlength')
    const yes = $('mYes'); yes.textContent = ok
    yes.disabled = false
    yes.style.background = danger ? 'var(--danger)' : ''; yes.style.color = danger ? '#fff' : ''
    const alt = o.alt ? el('button', 'mAlt', o.alt) : null
    if (alt) yes.before(alt)
    $('mNo').style.display = noCancel ? 'none' : ''
    const done = v => { ov.style.display = 'none'; modalInert(false); askRes = null; body?.remove(); richWrap?.remove(); if (mentions) inp.id = 'mInp'; alt?.remove(); xBtn?.remove(); $('mNo').style.display = ''; if (prev && document.contains(prev) && prev.classList && prev.classList.contains('mini')) prev.blur(); else if (prev && document.contains(prev)) prev?.focus?.(); res(v) }
    const xBtn = closeX ? el('button', 'mCloseX', '✕') : null
    if (xBtn) { xBtn.type = 'button'; xBtn.title = t('common.cancel'); xBtn.setAttribute('aria-label', xBtn.title); $('mCard').prepend(xBtn); xBtn.onclick = () => done(noInput ? false : null) } // first in tab order, like its top-right position
    $('mNo').onclick = () => done(noInput ? false : null)
    if (alt) alt.onclick = e => { e.stopPropagation(); done('alt') } // done() removes it: the outside-click closer would take it for a click elsewhere
    yes.onclick = () => { if (rich) { rich.commitMentions?.(); if (commentTooLong(rich)) { rich.focus(); return } } done(noInput ? true : rich ? rich.value : inp.value) }
    inp.onkeydown = e => { if (e.key === 'Enter') { e.preventDefault(); yes.onclick() } }
    if (rich) rich.onkeydown = e => { if (e.key === 'Enter') { e.preventDefault(); yes.onclick() } }
    if (noInput) yes.focus()
    else if (rich) {
      rich.focus()
      const sel = window.getSelection?.()
      if (sel) { const r = document.createRange(); r.selectNodeContents(rich); r.collapse(false); sel.removeAllRanges(); sel.addRange(r) }
    } else {
      inp.focus()
      if (selectAll) inp.select()
      else if (stem && value) inp.setSelectionRange(nameStemStart(value), nameStemEnd(value))
    }
  })
}
function askPick(head, opts) { // choice cards in modal (index|-1), opts: [title, desc]
  return new Promise(res => {
    if (askRes) askRes(null)
    const prev = document.activeElement
    const ov = $('modal'); ov.style.display = 'flex'; modalInert(true)
    const card = $('mCard')
    $('mHead').textContent = head
    document.querySelector('#mCard .mCloseX')?.remove() // a superseded ask(closeX) never ran its done(): no leaked X in pick mode either
    const top = document.createElement('div'); top.className = 'mTop' // title + Cancel on one row
    card.insertBefore(top, $('mHead')); top.appendChild($('mHead'))
    const cx = document.createElement('button'); cx.textContent = t('common.cancel'); cx.setAttribute('aria-label', t('common.cancel'))
    top.appendChild(cx)
    $('mInp').style.display = 'none'
    const row = document.querySelector('#mCard .mRow')
    row.style.display = 'none' // Cancel lives in the header row in pick mode
    $('mYes').style.display = 'none' // no OK in pick mode: cards decide
    const box = document.createElement('div')
    let closed = false
    const done = v => {
      if (closed) return; closed = true
      ov.style.display = 'none'; modalInert(false); card.insertBefore($('mHead'), top); top.remove()
      row.style.display = ''; $('mYes').style.display = ''; box.remove(); askRes = null; if (prev && document.contains(prev) && prev.classList && prev.classList.contains('mini')) prev.blur(); else if (prev && document.contains(prev)) prev?.focus?.(); res(v)
    }
    askRes = () => done(-1)
    opts.forEach((o, i) => {
      const b = document.createElement('button')
      b.className = 'pk'
      const tx = document.createElement('span'); tx.className = 'pkTx'
      tx.append(el('b', null, o[0]), el('span', null, o[1]))
      b.append(tx)
      b.onclick = () => done(i)
      box.appendChild(b)
    })
    $('mCard').appendChild(box)
    $('mNo').onclick = () => done(-1)
    cx.onclick = () => done(-1) // visible Cancel; mNo stays wired for Esc/outside-click
    setTimeout(() => box.querySelector('button')?.focus(), 30) // initial focus like ask(); Esc closes globally via mNo
  })
}
let pickPopClose = null
function closePickPop() { if (pickPopClose) pickPopClose(-1) }
addEventListener('drop', e => { window.__menuPopOrigin = { left: e.clientX, top: e.clientY, anchorLeft: e.clientX, at: Date.now() } }, true) // a question about what was dropped opens where it was dropped
function pickPop(head, opts, anchor = null, o = {}) { // compact menu-style anchored picker (index|-1|'back'), no fullscreen blur
  closePickPop()
  return new Promise(res => {
    const prev = document.activeElement
    const pop = el('div'); pop.id = 'pickPop'; pop.tabIndex = -1
    pop.setAttribute('role', 'menu'); pop.setAttribute('aria-label', head)
    const top = el('div', 'pkHead')
    if (o.back) {
      const bk = el('button', 'pkBack', '←'); bk.type = 'button'; bk.title = t('common.back'); bk.setAttribute('aria-label', bk.title)
      bk.onclick = () => done('back')
      top.appendChild(bk)
    }
    top.appendChild(el('b', null, head))
    const list = el('div', 'pkList')
    if (!opts.length) list.appendChild(el('div', 'pkEmpty', o.empty || t('docs.noHits')))
    opts.forEach((opt, i) => {
      const b = el('button', 'pkRow' + (opt[2] ? ' with-ico' : '')); b.type = 'button'; b.setAttribute('role', 'menuitem')
      if (opt[2]) {
        const ic = el('span', 'pkIco'); ic.innerHTML = opt[2]; ic.setAttribute('aria-hidden', 'true'); b.appendChild(ic)
        const tx = el('span', 'pkTxt'); tx.appendChild(el('b', null, opt[0]))
        if (opt[1]) tx.appendChild(el('span', null, opt[1]))
        b.appendChild(tx)
      } else {
        b.appendChild(el('b', null, opt[0]))
        if (opt[1]) b.appendChild(el('span', null, opt[1]))
      }
      if (opt[3]) b.title = opt[3]
      b.onclick = () => done(i)
      list.appendChild(b)
    })
    pop.append(top, list)
    document.body.appendChild(pop)
    const origin = o.pos || (window.__menuPopOrigin && Date.now() - window.__menuPopOrigin.at < 2000 ? window.__menuPopOrigin : null)
    window.__menuPopOrigin = null
    const ref = anchor && anchor.getClientRects?.().length ? anchor : null
    const w = pop.offsetWidth || 200, h = pop.offsetHeight || 160
    let left = Math.round((innerWidth - w) / 2), topY = Math.min(88, Math.max(12, Math.round((innerHeight - h) / 3)))
    if (origin) {
      let l = origin.left
      if (origin.anchorLeft != null && l + w > innerWidth - 8) l = origin.anchorLeft - w - 3
      left = Math.max(8, Math.min(l, innerWidth - w - 8))
      topY = Math.max(8, Math.min(origin.top, innerHeight - h - 8))
    } else if (ref) {
      const r = ref.getBoundingClientRect()
      left = Math.max(8, Math.min(r.left, innerWidth - w - 8))
      topY = r.bottom + 6 + h <= innerHeight - 8 ? r.bottom + 6 : Math.max(8, r.top - h - 6)
    }
    pop.style.left = left + 'px'; pop.style.top = topY + 'px'
    const onDown = e => { if (!pop.contains(e.target)) done(-1, !e.target.closest?.('#menu, #submenu, #railAv')) }
    const onKey = e => {
      if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); done(-1); return }
      const btns = [...list.querySelectorAll('button')]
      if (!btns.length) return
      const cur = btns.indexOf(document.activeElement)
      if (e.key === 'ArrowDown') { e.preventDefault(); btns[(cur + 1 + btns.length) % btns.length].focus() }
      else if (e.key === 'ArrowUp') { e.preventDefault(); btns[(cur < 0 ? btns.length - 1 : (cur - 1 + btns.length) % btns.length)].focus() }
    }
    const onBlur = () => done(-1)
    const onVis = () => { if (document.hidden) done(-1) }
    let closed = false
    const done = (v, dropMenu = false) => {
      if (closed) return; closed = true
      pickPopClose = null
      document.removeEventListener('pointerdown', onDown, true)
      document.removeEventListener('keydown', onKey, true)
      window.removeEventListener('blur', onBlur)
      document.removeEventListener('visibilitychange', onVis)
      pop.remove()
      if (((v !== -1 && v !== 'back' && !o.keepMenu) || dropMenu) && window.closeMenu) window.closeMenu(false)
      if (v === -1 && prev && document.contains(prev)) try { prev.focus() } catch (e) {}
      res(v)
    }
    pickPopClose = done
    document.addEventListener('pointerdown', onDown, true)
    document.addEventListener('keydown', onKey, true)
    window.addEventListener('blur', onBlur)
    document.addEventListener('visibilitychange', onVis)
    setTimeout(() => pop.focus({ preventScroll: true }), 10)
  })
}
let menuTapAt = 0
document.addEventListener('pointerdown', e => { if (e.target === $('modal') && $('menu') && !$('menu').hidden) menuTapAt = Date.now() }, true) // capture on document, registered before ui-layer's own capture closer: on touch the menu is already gone by click time, so remember it was open at pointerdown
document.addEventListener('pointercancel', () => { menuTapAt = 0; window.__menuTapAt = 0 }, true) // an interrupted tap never produces the click: do not let its timestamp swallow the next backdrop click
$('modal').onclick = e => { if (e.target !== $('modal')) return; const m = $('menu'); if (m && !m.hidden) { window.closeMenu?.(true); menuTapAt = 0; window.__menuTapAt = 0; return } if (Date.now() - Math.max(menuTapAt, window.__menuTapAt || 0) < 1000) { menuTapAt = 0; window.__menuTapAt = 0; return } $('mNo').click() } // click outside = cancel, unless a dropdown was open at pointerdown (own stamp or ui-layer's, which runs first as a classic script): that tap only closes the dropdown
$('menu').addEventListener('keydown', e => { if (e.key === 'Tab' && $('modal').style.display !== 'none') window.closeMenu?.(true) }) // picker menus live outside #modal: Tab closes them instead of escaping the trap underneath
$('modal').addEventListener('keydown', e => { // minimal focus trap: Tab cycles in card
  if (e.key !== 'Tab') return
  const f = [...$('mCard').querySelectorAll('a[href],button,input,select,textarea,[contenteditable="true"],[tabindex]:not([tabindex="-1"])')].filter(x => !x.disabled && x.getClientRects().length) // visible only: hidden mYes/mInp excluded; links included so Tab order around them stays natural
  if (!f.length) return
  const i = f.indexOf(document.activeElement)
  if (e.shiftKey && i <= 0) { e.preventDefault(); f[f.length - 1].focus() }
  else if (!e.shiftKey && (i < 0 || i === f.length - 1)) { e.preventDefault(); f[0].focus() }
})
// clean SVG icons (no emojis)
const svgI = d => `<svg width="15" height="15" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${d}</svg>`
const ICO_DUP = svgI('<rect x="5.5" y="5.5" width="8" height="8" rx="1.8"/><path d="M10.5 3.5v-.2A1.8 1.8 0 0 0 8.7 1.5H3.8a1.8 1.8 0 0 0-1.8 1.8v4.9a1.8 1.8 0 0 0 1.8 1.8h.2"/>')
const ICO_EDIT = svgI('<path d="M11.5 2.5l2 2L5 13l-2.5.5L3 11z"/>')
const closePath = '<path d="M4 4l8 8M12 4l-8 8"/>'
const ICO_X = svgI(closePath)
const ICO_TAB_CLOSE = svgI('<circle cx="8" cy="8" r="10" stroke="none"/>' + closePath)
const ICO_UNDO = svgI('<path d="M6 3.5L3 6.5l3 3"/><path d="M3.5 6.5h5.8a3.2 3.2 0 0 1 0 6.4H7"/>')
const ICO_RESET = svgI('<path d="M2.8 6.2a5.4 5.4 0 1 1 .3 4.1"/><path d="M2.8 2.8v3.5h3.5"/>')
const ICO_PLUS = svgI('<path d="M8 3v10M3 8h10"/>')
const ICO_CHECK = svgI('<path d="M3.5 8.5l3 3 6-7"/>')
const ICO_SEND = svgI('<path d="M8 13V3"/><path d="M4 7l4-4 4 4"/>')
const ICO_PREV = svgI('<path d="M10 3.5L5.5 8 10 12.5"/>')
const ICO_NEXT = svgI('<path d="M6 3.5L10.5 8 6 12.5"/>')
const icoBtn = (cls, svg) => { const b = el('button', cls); b.innerHTML = svg; return b }
const ICO_TRASH = '<svg width="15" height="15" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M2.5 4h11"/><path d="M6.5 4V2.5h3V4"/><path d="M4 4l.7 9.5h6.6L12 4"/><path d="M6.5 6.8v3.7M9.5 6.8v3.7"/></svg>'
const olShut = new Set() // collapsed outline headings in the active file
let olShutAt = '', olLastSig = '', olPaintT = 0
function queuePaintOutline() {
  clearTimeout(olPaintT)
  const big = typeof cm !== 'undefined' && cm?.state?.doc?.length > 2000
  if (!big) { paintOutline(); return }
  olPaintT = setTimeout(paintOutline, 180)
}
function paintOutline() { // collect = lines, click jumps to line; page badge from the PDF outline
  const box = $('ol')
  if (!box || screenHold?.outline) return // the next document is still loading: no empty outline in between
  const searching = searchOn()
  if (searching && !searchFilters.outline) { olLastSig = ''; box.replaceChildren(); return } // area filtered out
  if (!docId || tplName) { // modules have no source outline: still explain an empty search result
    olLastSig = ''
    box.replaceChildren()
    if (searching) box.appendChild(el('div', 'empty', t('docs.noHits')))
    return
  }
  const { root, heads: hs } = docHeadings(), seen = new Map() // raw blocks/comments never contribute headings
  const at = docId + '/' + root // a document stays folded as it is while its files are open
  if (at !== olShutAt) { olShut.clear(); olShutAt = at; olLastSig = '' }
  const rows = []
  let olAt = 0, cut = Infinity
  const sigParts = [at, activeFile, searching ? '1' : '0', [...olShut].sort().join(',')]
  for (let i = 0; i < hs.length; i++) {
    const h = hs[i], line = h.line
    const text = syncShow(h.title) || h.title.trim() // labels stay in the source, never in the sidebar
    const hit = pvOlMatch(h.title, olAt, true) // badges keep the last outline during a re-render (no flicker)
    if (hit >= 0) olAt = hit + 1
    const num = hit >= 0 && typeof pvOlPrefix === 'function' ? pvOlPrefix(pvOutline[hit].title, h.title) : null // Typst's own numbering, from the bookmark of the last render
    const shown = num ? num + ' ' + text : text
    const base = h.level + ':' + text, n = (seen.get(base) || 0) + 1
    seen.set(base, n)
    const key = n > 1 ? base + '#' + n : base
    if (searching) { if (!searchMatch(shown)) continue }
    else {
      if (h.level <= cut) cut = Infinity
      else continue
    }
    const hasKids = !searching && i + 1 < hs.length && hs[i + 1].level > h.level
    const shut = hasKids && olShut.has(key)
    if (shut) cut = h.level
    const page = hit >= 0 ? (typeof pvPageLabel === 'function' ? pvPageLabel(pvOutline[hit].page) : String(pvOutline[hit].page + 1)) : '' // printed label; '' stays badgeless (no number/numbering: none, or no bookmark at all like outlined: false)
    sigParts.push(`${h.path}:${line}:${h.level}:${hasKids ? 1 : 0}:${shut ? 1 : 0}:${page}:${shown}`)
    rows.push({ h, line, text: shown, key, hasKids, shut, page })
  }
  const sig = sigParts.join('\u0001')
  if (sig === olLastSig && box.hasChildNodes()) return // headings unchanged: skip full DOM rebuild on every keystroke
  olLastSig = sig
  box.replaceChildren()
  const frag = document.createDocumentFragment ? document.createDocumentFragment() : box
  for (const { h, line, text, key, hasKids, shut, page } of rows) {
    const d = document.createElement('div')
    d.className = 'doc ol-l' + Math.min(h.level, 3)
    d.setAttribute('role', 'button')
    if (hasKids) {
      const b = el('button', 'olFold')
      b.type = 'button'
      b.setAttribute('aria-expanded', String(!shut))
      b.setAttribute('aria-label', t('docs.expandCollapse'))
      b.onclick = e => { e.stopPropagation(); if (olShut.has(key)) olShut.delete(key); else olShut.add(key); olLastSig = ''; paintOutline() }
      d.appendChild(b)
    }
    d.appendChild(searchTextEl('t', text.slice(0, 60)))
    d.title = [h.path !== activeFile && (h.path || docTitle), t('docs.olLineTitle', { n: line })].filter(Boolean).join(' · ')
    if (page) { // real page from the last render: proves the heading made it onto paper
      d.appendChild(el('span', 'pg', String(page)))
      d.title += ' · ' + t('docs.olPage', { n: page })
    }
    d.setAttribute('aria-label', t('docs.olGoTo', { line, text: text.slice(0, 60) }))
    const goL = () => openHeading(h)
    d.onclick = goL
    kb(d, goL)
    frag.appendChild(d)
  }
  if (frag !== box) box.appendChild(frag)
  if (!box.hasChildNodes()) box.appendChild(el('div', 'empty', searching ? t('docs.noHits') : t('docs.olEmpty')))
  const split = $('wsSplit')
  if (split && !$('wsSide').style.getPropertyValue('--wsf')) split.setAttribute('aria-valuenow', box.querySelector('.empty') ? 75 : 50)
}
function wcFromDoc(doc) { // zero-allocation word count directly over CM doc chunks (no toString / split array)
  let count = 0, inWord = false
  const iter = doc.iter()
  while (!iter.next().done) {
    const s = iter.value
    for (let i = 0; i < s.length; i++) {
      const c = s.charCodeAt(i)
      const ws = c === 32 || (c >= 9 && c <= 13) || (c >= 160 && /\s/.test(s[i]))
      if (ws) inWord = false
      else if (!inWord) { inWord = true; count++ }
    }
  }
  return count ? String(count) : ''
}
function utf8BytesDoc(doc) { // zero-allocation UTF-8 byte count directly over CM doc chunks
  let bytes = 0
  const iter = doc.iter()
  while (!iter.next().done) {
    const s = iter.value
    for (let i = 0; i < s.length; i++) {
      const c = s.charCodeAt(i)
      if (c < 0x80) bytes += 1
      else if (c < 0x800) bytes += 2
      else if (s.codePointAt(i) > 0xffff) { bytes += 4; i++ }
      else bytes += 3
    }
  }
  return bytes
}
let posStatsKey = '', posStatsDoc = null, posStatsT = 0 // avoid re-encoding/re-parsing whole doc on pure cursor movement
function paintPosStats(doc, nm, ext, csv, bib, code, textish, rendered) {
  posStatsKey = `${nm}|${rendered}`; posStatsDoc = doc
  const w = $('words'); if (w) w.textContent = ext === 'typ' || ext === 'txt' ? wcFromDoc(doc) : ''
  const ls = $('lines'); if (ls) ls.textContent = code && !rendered ? String(doc.lines) : ''
  const src = csv || bib ? doc.toString() : ''
  const rs = $('rows'); if (rs) rs.textContent = csv ? (!src ? '0' : String(typeof parseCsv === 'function' ? parseCsv(src, ext === 'tsv' ? '\t' : ',').length : src.split('\n').filter(l => l.trim()).length)) : ''
  const en = $('entries'); if (en) en.textContent = bib && !bibShown() ? String((src.match(/^\s*@(?!comment|string|preamble)\w+\s*[{(]/gim) || []).length) : ''
  const fs = $('fsize'); if (fs && textish) fs.textContent = bibShown() ? '' : fmtSize(utf8BytesDoc(doc)) /* one source is on screen, not its file */ // live byte count without allocating encoded buffer
}
function updPos() { // cursor line/column into the hover card (no aria-live: no SR spam per keystroke)
  const p = $('pos')
  if (!p) return
  const doc = cm.state.doc
  let ln = 1, col = 1
  try { const l = doc.lineAt(cm.state.selection.main.head); ln = l.number; col = cm.state.selection.main.head - l.from + 1 } catch (e) {}
  const nm = activeFile || tplName || 'x.typ' // the main document behaves like .typ
  const ext = fileExt(nm), csv = ext === 'csv' || ext === 'tsv', bib = ext === 'bib'
  const code = /^(typ|txt|bib|json|yaml|yml|toml|xml|csl)$/.test(ext), textish = code || csv
  const rendered = !!$('cmWrap')?.hidden // structured/table/rendered view: the hidden source has no meaningful cursor or line count
  p.textContent = textish && !rendered ? t('docs.posLine', { ln, col }) : ''
  const key = `${nm}|${rendered}`
  if (key === posStatsKey && doc === posStatsDoc) return
  clearTimeout(posStatsT)
  if (doc.length <= 2000) { paintPosStats(doc, nm, ext, csv, bib, code, textish, rendered); return }
  posStatsT = setTimeout(() => { // medium/large docs: keep keystrokes instant, update word/byte counts during brief pause
    if (cm.state.doc === doc) paintPosStats(doc, nm, ext, csv, bib, code, textish, rendered)
  }, 150)
}
const lineOf = pos => getT().slice(0, pos).split('\n').length
function gutter() { // refresh markers: CM paints numbers itself (wrap-safe), only new marks need refresh
  window.paintBibNotes?.() // not there yet while the page starts
  let m = new Set()
  const suggestions = new Set()
  if (docId && !tplName && !activeFile) {
    for (const th of threads) {
      if (th.a == null || th.suggestion_status && th.suggestion_status !== 'pending') continue // detached (its text is gone): no marker on whatever line took its place
      const line = cm.state.doc.lineAt(threadEditorRange(th).from).number
      m.add(line)
      if (th.suggestion_status === 'pending') suggestions.add(line)
    }
    if (window.suggestionDraft) for (const range of draftRanges(window.suggestionDraft)) {
      const line = cm.state.doc.lineAt(range.a).number
      m.add(line); suggestions.add(line)
    }
  } // file tab/template: no main markers
  if (window.changeSession && !window.changeSession.original) {
    const f = window.changeSession.files.get(sessionKey(sessionCurrent()))
    if (f && getT() === (f.content || '')) for (const range of sessionChangeRanges(f)) {
      const line = cm.state.doc.lineAt(range.a).number
      m.add(line); suggestions.add(line)
    }
    if (f && getT() === (f.content || '')) for (const c of sessionConflictRanges(f)) {
      const line = cm.state.doc.lineAt(c.a).number
      m.add(line); suggestions.add(line)
    }
  }
  const style = [...suggestions].sort().join(',')
  let same = m.size === marks.size && style === markStyle
  if (same) for (const x of m) if (!marks.has(x)) { same = false; break }
  if (!same) {
    marks = m; markStyle = style
    const rs = []
    for (const line of m) {
      if (line < 1 || line > cm.state.doc.lines) continue
      rs.push(new ThreadDot(suggestions.has(line)).range(cm.state.doc.line(line).from))
    }
    cm.dispatch({ effects: setMarks.of(RangeSet.of(rs, true)) })
  }
}
let popFresh = false, popT = 0, popLayoutTries = 0, popThreadId = null, popHomeId = null, popUp = null // popHomeId/popUp: where the card opened; paging never moves it
const popDrafts = new Map()
function paintCardView() { // an open card suppresses hover previews (CSS hides .cm-tooltip-hover) and the signature help a held click already painted
  const open = $('pop').style.display !== 'none'
  $('cmWrap').classList.toggle('cardOpen', open)
  if (open) sigHelpHide()
}
function openPop(anchor, fresh, suggestion = null, focusId = null) {
  closePop(true)
  window.suggestionPopup = suggestion
  popAnchor = Math.max(1, Math.min(cm.state.doc.lines || 1, +anchor || 1)); popFresh = !!fresh
  popThreadId = popHomeId = focusId ? String(focusId) : null
  popUp = null
  popLayoutTries = 0
  popT = Date.now() // opening click must not close at once
  hidePops(true) // only one popover at a time, next to the list it was picked from
  const pp = $('pop'); pp.replaceChildren(); pp.classList.remove('errs'); pp.style.display = ''; pp.tabIndex = -1; pp.setAttribute('role', 'dialog'); pp.setAttribute('aria-labelledby', 'commentPopTitle'); paintCardView()
  $('cNew').setAttribute('aria-expanded', 'true'); if (!$('cNew').getAttribute('aria-controls')) $('cNew').setAttribute('aria-controls', 'pop')
  renderPop()
  movePop()
}
function closePop(force) { if (!force && $('pop').classList.contains('errs') && $('pop').style.display !== 'none') return // error list: only its x closes it
  if ($('pop').contains(document.activeElement)) try { cm.focus() } catch (e) {}; popAnchor = null; popThreadId = popHomeId = popUp = null; popDrafts.clear(); window.suggestionPopup = null; cm.contentDOM.style.paddingTop = ''; $('pop').style.display = 'none'; window.paintBibMarks?.(); const c = $('cNew'); if (c) c.setAttribute('aria-expanded', 'false'); const eb = $('eBadge'); if (eb) eb.setAttribute('aria-expanded', 'false'); paintCardView()
  if (window.changeSession?.moved) { window.changeSession.moved = false; sessionPackageMoved() } }
const popTriggers = id => document.querySelectorAll(`[aria-controls="${id}"]`)
// A list you work through (inbox, comments) stays open once a row was picked: answer, accept, resolve or delete there and pick the next one.
// It goes with its x, its button, Escape or another popover. A phone shows one sheet at a time.
const pinPop = id => { if (!mobileLayout.matches) $(id).dataset.pinned = '1' }
const popPinned = p => !!p.dataset.pinned && p.style.display !== 'none' && !mobileLayout.matches
function closeHeaderPops(inside = null, keep = false) { // inside: keep the popover holding this element (a row menu opened from it); keep: a pinned list stays (true = any, else its id)
  if (!inside && typeof cancelHistOpen === 'function') cancelHistOpen()
  for (const p of ['sharePop', 'tplPop', 'histPop', 'symPop', 'setPop', 'inboxPop', 'exportPop', 'commentsPop', 'checkPop']) { const b = $(p); if (b && b.style.display !== 'none' && !(inside && b.contains(inside)) && !(popPinned(b) && (keep === true || keep === p))) { b.style.display = 'none'; delete b.dataset.pinned; popTriggers(p).forEach(t => t.setAttribute('aria-expanded', 'false')); const btn = $(POP_BTN[p]); if (btn && b.contains(document.activeElement)) try { btn.focus() } catch (e) {} } }
}
function hidePops(keep = false) { // close all header popups (share/tpl/history/symbols/settings + export menu)
  if (window.closeMenu) window.closeMenu(false)
  closePickPop()
  closeHeaderPops(null, keep)
  if (typeof closeWatchBox === 'function') closeWatchBox()
}
window.closeFloatPanels = function (keep, inside) { // one floating panel at a time: menu, popover, comment card, watch menu
  if (keep !== 'watch' && typeof closeWatchBox === 'function') closeWatchBox()
  if (keep !== 'pop') closePop(true)
  if (keep !== 'menu' && window.closeMenu) window.closeMenu(false)
  closePickPop()
  for (const id in POP_BTN) if (inside && inside.id === POP_BTN[id]) delete $(id)?.dataset.pinned // its own button opens a menu in the same place
  closeHeaderPops(inside, true)
}
const POP_BTN = { sharePop: 'shareBtn', tplPop: 'insertMore', histPop: 'histBtn', symPop: 'insertMore', setPop: 'userMain', inboxPop: 'inboxBtn', exportPop: 'exportBtn', commentsPop: 'cBadge', checkPop: 'exportBtn' }
function showPop(id) { // toggle one popup, close rest (one helper not 5 blocks)
  const p = $(id), open = p.style.display === 'none'
  hidePops(); closePop(true) // only one popover at a time (header or comment card)
  p.style.display = open ? '' : 'none'
  const btn = $(POP_BTN[id])
  if (btn) btn.setAttribute('aria-controls', id) // trigger may have switched popovers (insertMore)
  popTriggers(id).forEach(t => t.setAttribute('aria-expanded', String(open)))
  if (open) {
    p.setAttribute('role', 'dialog')
    if (!p.getAttribute('aria-label')) p.setAttribute('aria-label', { sharePop: t('share.title'), tplPop: t('templates.title'), histPop: t('history.title'), symPop: t('symbols.title'), setPop: t('settings.title'), inboxPop: t('inbox.title'), exportPop: t('downloads.expTitle'), commentsPop: t('comments.listTitle'), checkPop: t('check.title') }[id] || id)
    anchorPop(p, id === 'setPop' ? $('who') : btn, id === 'commentsPop' ? -50 : ['histPop', 'sharePop', 'exportPop', 'checkPop'].includes(id) ? 'right' : 'left') // version history, share and export open leftwards from their buttons; commentsPop shifts slightly left of the badge
    const f = mobileLayout.matches ? p.querySelector('button') : p.querySelector('input,select,textarea') || p.querySelector('button')
    if (f) setTimeout(() => { if (!p.contains(document.activeElement)) try { f.focus() } catch (e) {} }, 30) // a button pressed in the meantime keeps the focus
  }
  return open
}
function anchorPop(p, btn, align = 'left') { // popover under its trigger: getBoundingClientRect, clamped (no framework)
  try {
    if (!btn || !p.offsetParent) return
    const r = btn.getBoundingClientRect(), pr = p.offsetParent.getBoundingClientRect()
    const w = p.offsetWidth || 300
    const raw = align === 'right' ? r.right - pr.left - w : typeof align === 'number' ? r.left - pr.left + align : r.left - pr.left
    const beside = $('editWrap').getBoundingClientRect().right - pr.left + 8 // the comment list leaves the text and its cards free where there is room
    const left = Math.max(8, Math.min(p.id === 'commentsPop' && beside + w + 8 <= pr.width ? Math.max(raw, beside) : raw, pr.width - w - 8))
    p.style.left = left + 'px'
    if (p.id !== 'setPop') p.style.maxHeight = 'min(70vh, calc(var(--visible-height, 100dvh) - 4rem))' // settings never scrolls: card grows with content
  } catch (e) {}
}
function connectedNode(node) { // a repaint (e.g. a thread marked done) swaps the mark nodes: find the one standing for the same thread or change
  if (node.isConnected) return node
  const key = ['data-comment-id', 'data-suggestion-id', 'data-suggestion-change', 'data-package-change'].find(k => node.hasAttribute?.(k))
  return key ? cm.dom.querySelector(`[${key}="${CSS.escape(node.getAttribute(key))}"]`) : null
}
function movePop() {
  const pop = $('pop')
  if (popAnchor == null || pop.classList.contains('errs')) return
  if (mobileLayout.matches) { pop.style.visibility = ''; pinThread(pop); return } // phone sheet follows the visible viewport, not the text
  const text = getT(), selection = cm.state.selection.main
  const thread = threads.find(th => String(th.id) === popHomeId) || threads.find(th => String(th.id) === popThreadId) // home deleted while paged away: stay at the shown comment
  const target = window.suggestionPopup || (popFresh && !selection.empty ? selection : thread && threadEditorRange(thread))
  const from = target?.from ?? posOfLine(text, popAnchor)
  const to = target?.to ?? from
  const r = $('editWrap').getBoundingClientRect(), editor = cm.scrollDOM.getBoundingClientRect()
  const first = cm.coordsAtPos(Math.min(from, text.length)), last = cm.coordsAtPos(Math.min(to, text.length))
  const nodes = window.suggestionPopup?.nodes || [window.bibNoteAt?.(from, to)].filter(Boolean)
  const boxes = nodes.map(connectedNode).filter(Boolean).map(node => node.getBoundingClientRect())
  if ($('cmWrap').hidden && boxes.length) {
    const anchor = boxes[0], above = Math.max(0, anchor.top - r.top - 8), below = Math.max(0, r.bottom - anchor.bottom - 8)
    const up = above > below, available = Math.max(above, below), height = Math.min(pop.scrollHeight, uiPx(360), available)
    pop.style.visibility = ''; pop.style.maxHeight = Math.max(uiPx(40), Math.min(uiPx(360), available)) + 'px'
    pop.style.top = Math.max(0, up ? anchor.top - r.top - height - 8 : anchor.bottom - r.top + 8) + 'px'
    pop.style.left = Math.max(8, Math.min(anchor.left - r.left, r.width - pop.offsetWidth - 8)) + 'px'
    return
  }
  const bounds = boxes.length ? { top: Math.min(...boxes.map(r => r.top)), bottom: Math.max(...boxes.map(r => r.bottom)) } : null
  const top = Math.min(first ? first.top : editor.top, bounds ? bounds.top : Infinity)
  const bottom = Math.max(last ? last.bottom : editor.bottom, bounds ? bounds.bottom : -Infinity)
  const above = Math.max(0, top - Math.max(r.top, editor.top) - 10)
  const below = Math.max(0, Math.min(r.bottom, editor.bottom) - bottom - 10)
  const wanted = Math.min(pop.scrollHeight, uiPx(360))
  const up = popUp != null && (popUp ? above : below) >= uiPx(90) ? popUp : above >= wanted || (below < wanted && above >= below)
  const available = up ? above : below
  if (available < uiPx(90)) {
    pop.style.visibility = 'hidden'
    if (++popLayoutTries > 3) return
    const padding = Math.min(uiPx(360), Math.max(uiPx(160), wanted)) + uiPx(24)
    if (cm.contentDOM.style.paddingTop !== padding + 'px') {
      cm.contentDOM.style.paddingTop = padding + 'px'
      cm.dispatch({ effects: EditorView.scrollIntoView(Math.min(from, text.length), { y: 'start', yMargin: padding }) })
      requestAnimationFrame(() => { pvSelfWrite(cm.scrollDOM); movePop() }) // placement, not a reader scroll
    } else if (!first || first.top < editor.top + uiPx(90)) {
      cm.scrollDOM.scrollTop = Math.max(0, cm.lineBlockAt(Math.min(from, text.length)).top - padding)
      pvSelfWrite(cm.scrollDOM) // popover placement is no reader scroll
      requestAnimationFrame(movePop)
    }
    return
  }
  popLayoutTries = 0
  popUp = up
  pop.style.visibility = ''
  pop.style.maxHeight = Math.min(uiPx(360), available) + 'px'
  pinThread(pop)
  const height = Math.min(pop.scrollHeight, available, uiPx(360))
  pop.style.top = (up ? top - r.top - height - 10 : bottom - r.top + 10) + 'px'
  if (nodes.length && !boxes.length && pop.style.left) return // its mark is gone: the card stays where it was opened
  const left = boxes.length ? boxes[0].left : first ? first.left : r.left + 56 // the card's first mark wins over the line start
  const lists = ['inboxPop', 'commentsPop', 'checkPop'].map($).filter(popPinned).map(p => p.getBoundingClientRect().left - r.left)
  const right = Math.min(r.width, ...lists.filter(x => x >= pop.offsetWidth + 16)) // the card stays clear of an open list
  pop.style.left = Math.max(8, Math.min(left - r.left, right - pop.offsetWidth - 8)) + 'px'
}
function pinThread(box) { // what everybody answers stays in view above the replies, as long as the replies keep room of their own
  const all = box.querySelectorAll(':scope > .th'), th = all.length === 1 ? all[0] : null, top = th?.querySelector(':scope > .rp') && th.querySelector(':scope > .thTop'), bar = box.querySelector(':scope > .bar')
  const barH = bar && !bar.classList.contains('corner') ? bar.offsetHeight : 0, reply = th?.querySelector(':scope > .rr')?.offsetHeight || 0
  box.style.setProperty('--bar-h', barH + 'px')
  box.classList.toggle('pinTop', !!top && barH + top.offsetHeight + reply <= box.clientHeight * .7)
  box.style.scrollPadding = `${barH + (box.classList.contains('pinTop') ? top.offsetHeight : 0) + 8}px 0 ${reply + 8}px`
  for (const list of [box, top && top.querySelector(':scope > .tx')]) if (list) { // a fade says that there is more to scroll to
    list.onscroll = () => {
      list.classList.toggle('moreAbove', list.scrollTop > 1)
      list.classList.toggle('moreBelow', list.scrollHeight - list.clientHeight - list.scrollTop > 1)
    }
    list.onscroll()
  }
}
function paintPopItems(items) {
  if (!items.length) return
  const pop = $('pop')
  const idx = Math.max(0, items.findIndex(it => it.id === popThreadId))
  popThreadId = items[idx].id
  if (items.length > 1) {
    const nav = el('span', 'popNav')
    const button = (step, icon, label) => {
      const b = icoBtn('ib', icon)
      b.title = label; b.setAttribute('aria-label', label)
      b.onclick = e => {
        e.stopPropagation()
        popThreadId = items[(idx + step + items.length) % items.length].id
        renderPop()
        pop.querySelectorAll('.popNav button')[step < 0 ? 0 : 1]?.focus()
      }
      return b
    }
    nav.append(button(-1, ICO_PREV, t('comments.previousThread')), el('span', 'popStep', `${idx + 1} / ${items.length}`), button(1, ICO_NEXT, t('comments.nextThread')))
    pop.querySelector('.barActs').prepend(nav)
  }
  pop.append(items[idx].render())
  quietBar(pop)
}
function quietBar(box, at = true) { // one lone thread needs no title row: its place moves next to the time, only the close button stays
  const bar = box.querySelector(':scope > .bar'), title = bar?.querySelector('.barTitle')
  if (!title || bar.querySelector('.popNav') || box.querySelectorAll(':scope > .th').length > 1) return
  const meta = box.querySelector(':scope > .th > .hd > .hdMeta, :scope > .th > .thTop > .hd > .hdMeta')
  if (!meta && !box.querySelector(':scope > .nw > .qt')) return
  bar.classList.add('corner')
  if (meta && at) (meta.querySelector('.tm') || meta.querySelector('.nm')).after(el('span', 'tm barAt', title.textContent))
}
function renderPop() {
  const pop = $('pop')
  for (const input of pop.querySelectorAll('[data-comment-draft]')) {
    if (input.value) popDrafts.set(input.id, input.value)
    else popDrafts.delete(input.id)
  }
  const shown = pop.dataset.thread, at = pop.scrollTop
  pop.replaceChildren()
  if (popAnchor != null) popAnchor = Math.max(1, Math.min(cm.state.doc.lines || 1, popAnchor)) // doc shrank while open: never address a dead line
  const bar = el('div', 'bar') // fixed header: X overlaps nothing
  const title = el('span', 'barTitle'); title.id = 'commentPopTitle'
  title.append(el('b', null, window.suggestionPopup?.label || window.bibNoteName?.() || t('comments.lineHead', { n: popAnchor })))
  const barActs = el('span', 'barActs')
  const x = icoBtn('ib', ICO_X); x.title = t('common.close'); x.setAttribute('aria-label', x.title); x.onclick = closePop
  bar.append(title, barActs); pop.appendChild(bar)
  requestAnimationFrame(movePop)
  if (window.suggestionPopup) { barActs.appendChild(x); if (window.suggestionPopup.session) sessionCard(window.suggestionPopup); else renderSuggestionBox(window.suggestionPopup); return }
  if (popThreadId && !threads.some(th => String(th.id) === popThreadId)) { closePop(true); return } // the shown comment is gone (deleted, decided): close instead of jumping to a neighbour
  const line = cm.state.doc.line(popAnchor)
  const list = threads.filter(th => {
    if (String(th.id) === popThreadId) return true
    if (th.a == null || th.b == null) return false // detached: reachable from the open-threads badge, not from a line it no longer marks
    const r = threadEditorRange(th)
    return r.to > r.from ? (r.from < line.to && r.to > line.from) : (r.from >= line.from && r.from <= line.to)
  })
  const roC = commentsReadOnly()
  if ((popFresh || !list.length) && !roC) {
    barActs.appendChild(x)
    pop.appendChild(newBox())
    quietBar(pop)
    document.getElementById('popNew')?.focus()
    return
  }
  barActs.appendChild(x)
  paintPopItems(list.map(th => ({ id: String(th.id), render: () => threadCard(th) })))
  pop.dataset.thread = popThreadId
  pop.scrollTop = shown === popThreadId ? at : 0 // somebody else's reply does not throw the reader back to the start
}
function visibleSelectionQuote(from, to) { // reflect proposed text in quotes: deleted draft spans stay out, live pending suggestions use their replacement
  const txt = getT()
  if (window.changeSession || window.suggestionDraft) return txt.slice(from, to).slice(0, 500)
  const pending = threads.filter(th => suggestionDrawn(th) && th.a != null)
    .map(th => ({ a: th.a, b: th.b, next: suggestionCore(th).next }))
    .filter(s => s.a >= from && s.b <= to)
    .sort((x, y) => x.a - y.a)
  if (!pending.length) return txt.slice(from, to).slice(0, 500)
  let out = '', cur = from
  for (const s of pending) {
    if (s.a < cur) continue
    out += txt.slice(cur, s.a) + s.next
    cur = s.b
  }
  return (out + txt.slice(cur, to)).slice(0, 500)
}
function newBox() {
  const doc = docId, epoch = openN, session = window.changeSession, suggestion = window.suggestionDraft
  const pkg = commentPackage(), draft = pkg ? session : null
  const selection = popFresh ? cm.state.selection.main : null
  const target = selection ? { from: selection.from, to: selection.to } : { from: cm.state.doc.line(popAnchor).from, to: cm.state.doc.line(popAnchor).from }
  const live = !pkg && (session || suggestion)
  const file = pkg ? null : window.sourceNotes?.(), own = file && window.sourceNoteRange(target, true)
  const from = own ? own.from : live ? editorToSource(target.from) : target.from
  const to = own ? own.to : live ? editorToSource(target.to, true) : target.to
  const source = file ? file.base || '' : live ? shadow : getT()
  const anchor = source.slice(0, from).split('\n').length
  const quote = selection ? visibleSelectionQuote(target.from, target.to) : ''
  const anchorQuote = source.slice(from, to).slice(0, 500)
  const anchorRange = !pkg && anchorQuote.trim() ? saveCommentRange(from, to) : null
  const box = el('div', 'nw'), row = el('div', 'rr')
  if (live && !session?.original && target.to > target.from && from === to) {
    box.append(el('p', 'commentAnchorNote', t('comments.commentAfterSending')))
    return box
  }
  if (quote && quote.trim()) box.appendChild(el('div', 'qt nwQt', '"' + (quote.length > 90 ? quote.slice(0, 90) + '…' : quote) + '"'))
  const inp = commentField({ id: 'popNew', placeholder: t('comments.newPh'), ariaLabel: t('comments.newAria'), maxLength: 2000 })
  const ok = icoBtn('ib', ICO_SEND); ok.title = t('comments.send'); ok.setAttribute('aria-label', ok.title)
  const post = async () => {
    inp.commitMentions?.()
    if (doc !== docId || epoch !== openN || session !== window.changeSession || suggestion !== window.suggestionDraft || pkg !== commentPackage() || !inp.value.trim() || commentTooLong(inp) || ok.disabled) return
    ok.disabled = true
    try {
      if (draft) { target.doc = doc; target.path = commentScope(); draft.commentRanges.set(target, target) }
      const body = { anchor, text: inp.value, quote, anchor_quote: anchorQuote.trim() ? anchorQuote : '', anchor_range: anchorRange, package_id: pkg, path: commentScope() }
      const result = draft ? await postReviewComment(draft, doc, body, target) : await api('POST', `/api/docs/${doc}/comments`, body)
      if (draft) { draft.commentRanges.delete(target); draft.commentRanges.set(result.id, target) }
      if (doc === docId && epoch === openN && pkg === commentPackage()) {
        if (inp.isConnected) closePop(true)
        await refresh('')
      }
    } catch (e) { if (draft) draft.commentRanges.delete(target); toast(e.message) } finally { ok.disabled = false }
  }
  ok.onclick = post; inp.onkeydown = e => { if (e.key === 'Enter') { e.preventDefault(); e.stopPropagation(); post() } else if (e.key === 'Escape') closePop() }
  row.append(inp, ok); box.append(row, inp._limitNote)
  return box
}
function agentLabel(name, owner) {
  return name ? t('settings.agentBy', { name, owner }) : owner
}
function commentAuthor(c) {
  return agentLabel(c.author, c.username) || '?'
}
const ICO_AGENT = '<svg class="agentIco" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 8V4H8"/><rect x="4" y="8" width="16" height="12" rx="2"/><path d="M2 14h2"/><path d="M20 14h2"/><path d="M15 13v2"/><path d="M9 13v2"/></svg>' // Lucide bot (ISC), 24-grid line style matching the key/link icons (Set A)
// Agent brand icons (nominative use only, sources in NOTICE): the keyword occurring first in the agent name wins, "pi" only as a standalone word.
// Neutral icons have a labelKey, brands a fixed label. Ids and keywords match AGENT_ICONS in backend/services/agents.py.
const lucideIcon = body => `<svg class="agentIconSvg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${body}</svg>`
const AGENT_ICONS = [
  { id: "key", labelKey: "settings.keyIconKey", keywords: ["key", "schlüssel", "schluessel", "clave", "clé", "chiave", "sleutel", "klucz"], svg: '<svg class="agentIconSvg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><path d="M2.586 17.414A2 2 0 0 0 2 18.828V21a1 1 0 0 0 1 1h3a1 1 0 0 0 1-1v-1a1 1 0 0 1 1-1h1a1 1 0 0 0 1-1v-1a1 1 0 0 1 1-1h.172a2 2 0 0 0 1.414-.586l.814-.814a6.5 6.5 0 1 0-4-4z"/><circle cx="16.5" cy="7.5" r=".5" fill="currentColor"/></svg>' },
  { id: "none", labelKey: "settings.keyIconRobot", keywords: ["agent", "agente", "harness", "robot", "roboter", "bot", "ai", "ki", "ia", "si"], svg: ICO_AGENT },
  { id: "link", labelKey: "settings.keyIconLink", keywords: ["webhook", "hook", "gancho", "crochet", "gancio", "haak", "haczyk", "haken"], svg: '<svg class="agentIconSvg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><path d="m11 6 1.5-1.5a5 5 0 0 1 8.415 3.51A5 5 0 0 1 19.5 11.5L18 13"/><path d="m13 18-1.5 1.5a5 5 0 0 1-8.415-3.51A5 5 0 0 1 4.5 12.5L6 11"/><path d="m9 15 6-6"/></svg>' },
  // Neutral icons without keywords: only picked by hand.
  { id: "book", labelKey: "settings.keyIconBook", keywords: [], svg: lucideIcon('<path d="M12 7v14"/><path d="M3 18a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h5a4 4 0 0 1 4 4 4 4 0 0 1 4-4h5a1 1 0 0 1 1 1v13a1 1 0 0 1-1 1h-6a3 3 0 0 0-3 3 3 3 0 0 0-3-3z"/>') },
  { id: "pen", labelKey: "settings.keyIconPen", keywords: [], svg: lucideIcon('<path d="M13 21h8"/><path d="M21.174 6.812a1 1 0 0 0-3.986-3.987L3.842 16.174a2 2 0 0 0-.5.83l-1.321 4.352a.5.5 0 0 0 .623.622l4.353-1.32a2 2 0 0 0 .83-.497z"/>') },
  { id: "file", labelKey: "settings.keyIconFile", keywords: [], svg: lucideIcon('<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/><path d="M14 2v4a2 2 0 0 0 2 2h4"/><path d="M10 9H8"/><path d="M16 13H8"/><path d="M16 17H8"/>') },
  { id: "search", labelKey: "settings.keyIconSearch", keywords: [], svg: lucideIcon('<path d="m21 21-4.34-4.34"/><circle cx="11" cy="11" r="8"/>') },
  { id: "quote", labelKey: "settings.keyIconQuote", keywords: [], svg: lucideIcon('<path d="M16 3a2 2 0 0 0-2 2v6a2 2 0 0 0 2 2 1 1 0 0 1 1 1v1a2 2 0 0 1-2 2 1 1 0 0 0-1 1v2a1 1 0 0 0 1 1 6 6 0 0 0 6-6V5a2 2 0 0 0-2-2z"/><path d="M5 3a2 2 0 0 0-2 2v6a2 2 0 0 0 2 2 1 1 0 0 1 1 1v1a2 2 0 0 1-2 2 1 1 0 0 0-1 1v2a1 1 0 0 0 1 1 6 6 0 0 0 6-6V5a2 2 0 0 0-2-2z"/>') },
  { id: "languages", labelKey: "settings.keyIconLanguages", keywords: [], svg: lucideIcon('<path d="m5 8 6 6"/><path d="m4 14 6-6 2-3"/><path d="M2 5h12"/><path d="M7 2h1"/><path d="m22 22-5-10-5 10"/><path d="M14 18h6"/>') },
  { id: "graduation", labelKey: "settings.keyIconGraduation", keywords: [], svg: lucideIcon('<path d="M21.42 10.922a1 1 0 0 0-.019-1.838L12.83 5.18a2 2 0 0 0-1.66 0L2.6 9.08a1 1 0 0 0 0 1.832l8.57 3.908a2 2 0 0 0 1.66 0z"/><path d="M22 10v6"/><path d="M6 12.5V16a6 3 0 0 0 12 0v-3.5"/>') },
  { id: "flask", labelKey: "settings.keyIconFlask", keywords: [], svg: lucideIcon('<path d="M14 2v6a2 2 0 0 0 .245.96l5.51 10.08A2 2 0 0 1 18 22H6a2 2 0 0 1-1.755-2.96l5.51-10.08A2 2 0 0 0 10 8V2"/><path d="M6.453 15h11.094"/><path d="M8.5 2h7"/>') },
  { id: "sigma", labelKey: "settings.keyIconSigma", keywords: [], svg: lucideIcon('<path d="M18 7V5a1 1 0 0 0-1-1H6.5a.5.5 0 0 0-.4.8l4.5 6a2 2 0 0 1 0 2.4l-4.5 6a.5.5 0 0 0 .4.8H17a1 1 0 0 0 1-1v-2"/>') },
  { id: "chart", labelKey: "settings.keyIconChart", keywords: [], svg: lucideIcon('<path d="M3 3v16a2 2 0 0 0 2 2h16"/><path d="M18 17V9"/><path d="M13 17V5"/><path d="M8 17v-3"/>') },
  { id: "code", labelKey: "settings.keyIconCode", keywords: [], svg: lucideIcon('<path d="m18 16 4-4-4-4"/><path d="m6 8-4 4 4 4"/><path d="m14.5 4-5 16"/>') },
  { id: "terminal", labelKey: "settings.keyIconTerminal", keywords: [], svg: lucideIcon('<path d="M12 19h8"/><path d="m4 17 6-6-6-6"/>') },
  { id: "globe", labelKey: "settings.keyIconGlobe", keywords: [], svg: lucideIcon('<circle cx="12" cy="12" r="10"/><path d="M12 2a14.5 14.5 0 0 0 0 20 14.5 14.5 0 0 0 0-20"/><path d="M2 12h20"/>') },
  { id: "lightbulb", labelKey: "settings.keyIconLightbulb", keywords: [], svg: lucideIcon('<path d="M15 14c.2-1 .7-1.7 1.5-2.5 1-.9 1.5-2.2 1.5-3.5A6 6 0 0 0 6 8c0 1 .2 2.2 1.5 3.5.7.7 1.3 1.5 1.5 2.5"/><path d="M9 18h6"/><path d="M10 22h4"/>') },
  { id: "star", labelKey: "settings.keyIconStar", keywords: [], svg: lucideIcon('<path d="M11.525 2.295a.53.53 0 0 1 .95 0l2.31 4.679a2.123 2.123 0 0 0 1.595 1.16l5.166.756a.53.53 0 0 1 .294.904l-3.736 3.638a2.123 2.123 0 0 0-.611 1.878l.882 5.14a.53.53 0 0 1-.771.56l-4.618-2.428a2.122 2.122 0 0 0-1.973 0L6.396 21.01a.53.53 0 0 1-.77-.56l.881-5.139a2.122 2.122 0 0 0-.611-1.879L2.16 9.795a.53.53 0 0 1 .294-.906l5.165-.755a2.122 2.122 0 0 0 1.597-1.16z"/>') },
  { id: "claude", label: "Claude", keywords: ["claude", "sonnet", "haiku", "opus", "fable", "mythos"], svg: "<svg class=\"agentIconSvg\" fill=\"currentColor\" aria-hidden=\"true\" focusable=\"false\" viewBox=\"0 0 24 24\" ><path d=\"m4.7144 15.9555 4.7174-2.6471.079-.2307-.079-.1275h-.2307l-.7893-.0486-2.6956-.0729-2.3375-.0971-2.2646-.1214-.5707-.1215-.5343-.7042.0546-.3522.4797-.3218.686.0608 1.5179.1032 2.2767.1578 1.6514.0972 2.4468.255h.3886l.0546-.1579-.1336-.0971-.1032-.0972L6.973 9.8356l-2.55-1.6879-1.3356-.9714-.7225-.4918-.3643-.4614-.1578-1.0078.6557-.7225.8803.0607.2246.0607.8925.686 1.9064 1.4754 2.4893 1.8336.3643.3035.1457-.1032.0182-.0728-.164-.2733-1.3539-2.4467-1.445-2.4893-.6435-1.032-.17-.6194c-.0607-.255-.1032-.4674-.1032-.7285L6.287.1335 6.6997 0l.9957.1336.419.3642.6192 1.4147 1.0018 2.2282 1.5543 3.0296.4553.8985.2429.8318.091.255h.1579v-.1457l.1275-1.706.2368-2.0947.2307-2.6957.0789-.7589.3764-.9107.7468-.4918.5828.2793.4797.686-.0668.4433-.2853 1.8517-.5586 2.9021-.3643 1.9429h.2125l.2429-.2429.9835-1.3053 1.6514-2.0643.7286-.8196.85-.9046.5464-.4311h1.0321l.759 1.1293-.34 1.1657-1.0625 1.3478-.8804 1.1414-1.2628 1.7-.7893 1.36.0729.1093.1882-.0183 2.8535-.607 1.5421-.2794 1.8396-.3157.8318.3886.091.3946-.3278.8075-1.967.4857-2.3072.4614-3.4364.8136-.0425.0304.0486.0607 1.5482.1457.6618.0364h1.621l3.0175.2247.7892.522.4736.6376-.079.4857-1.2142.6193-1.6393-.3886-3.825-.9107-1.3113-.3279h-.1822v.1093l1.0929 1.0686 2.0035 1.8092 2.5075 2.3314.1275.5768-.3218.4554-.34-.0486-2.2039-1.6575-.85-.7468-1.9246-1.621h-.1275v.17l.4432.6496 2.3436 3.5214.1214 1.0807-.17.3521-.6071.2125-.6679-.1214-1.3721-1.9246L14.38 17.959l-1.1414-1.9428-.1397.079-.674 7.2552-.3156.3703-.7286.2793-.6071-.4614-.3218-.7468.3218-1.4753.3886-1.9246.3157-1.53.2853-1.9004.17-.6314-.0121-.0425-.1397.0182-1.4328 1.9672-2.1796 2.9446-1.7243 1.8456-.4128.164-.7164-.3704.0667-.6618.4008-.5889 2.386-3.0357 1.4389-1.882.929-1.0868-.0062-.1579h-.0546l-6.3385 4.1164-1.1293.1457-.4857-.4554.0608-.7467.2307-.2429 1.9064-1.3114Z\" fill=\"#D97757\"/></svg>" },
  { id: "codex", label: "Codex", keywords: ["codex", "chatgpt", "gpt", "luna", "terra", "sol", "astra"], svg: "<svg class=\"agentIconSvg\" fill=\"currentColor\" aria-hidden=\"true\" focusable=\"false\" viewBox=\"0 0 24 24\" ><path d=\"M22.282 9.821a5.985 5.985 0 0 0-.516-4.91 6.046 6.046 0 0 0-6.51-2.9A6.065 6.065 0 0 0 4.981 4.18a5.985 5.985 0 0 0-3.998 2.9 6.046 6.046 0 0 0 .743 7.097 5.98 5.98 0 0 0 .51 4.911 6.051 6.051 0 0 0 6.515 2.9A5.985 5.985 0 0 0 13.26 24a6.056 6.056 0 0 0 5.772-4.206 5.99 5.99 0 0 0 3.997-2.9 6.056 6.056 0 0 0-.747-7.073zM13.26 22.43a4.476 4.476 0 0 1-2.876-1.04l.141-.081 4.779-2.758a.795.795 0 0 0 .392-.681v-6.737l2.02 1.168a.071.071 0 0 1 .038.052v5.583a4.504 4.504 0 0 1-4.494 4.494zM3.6 18.304a4.47 4.47 0 0 1-.535-3.014l.142.085 4.783 2.759a.771.771 0 0 0 .78 0l5.843-3.369v2.332a.08.08 0 0 1-.033.062L9.74 19.95a4.5 4.5 0 0 1-6.14-1.646zM2.34 7.896a4.485 4.485 0 0 1 2.366-1.973V11.6a.766.766 0 0 0 .388.676l5.815 3.355-2.02 1.168a.076.076 0 0 1-.071 0l-4.83-2.786A4.504 4.504 0 0 1 2.34 7.872zm16.597 3.855l-5.833-3.387L15.119 7.2a.076.076 0 0 1 .071 0l4.83 2.791a4.494 4.494 0 0 1-.676 8.105v-5.678a.79.79 0 0 0-.407-.667zm2.01-3.023l-.141-.085-4.774-2.782a.776.776 0 0 0-.785 0L9.409 9.23V6.897a.066.066 0 0 1 .028-.061l4.83-2.787a4.5 4.5 0 0 1 6.68 4.66zm-12.64 4.135l-2.02-1.164a.08.08 0 0 1-.038-.057V6.075a4.5 4.5 0 0 1 7.375-3.453l-.142.08L8.704 5.46a.795.795 0 0 0-.393.681zm1.097-2.365l2.602-1.5 2.607 1.5v2.999l-2.597 1.5-2.607-1.5z\" fill=\"currentColor\"/></svg>" },
  { id: "antigravity", label: "Antigravity", keywords: ["antigravity", "agy", "anti gravity", "anti-gravity", "neon", "hydrogen", "carbon", "argon", "helium", "gemini"], svg: "<svg class=\"agentIconSvg\" fill=\"currentColor\" aria-hidden=\"true\" focusable=\"false\" viewBox=\"0 0 180 180\"><path d=\"M144.248 149.062C151.748 154.688 162.998 150.938 152.685 140.625C121.748 110.625 128.31 28.125 89.8727 28.125C51.4352 28.125 57.9977 110.625 27.0602 140.625C15.8102 151.875 27.9977 154.688 35.4977 149.062C64.5602 129.375 62.6852 94.6875 89.8727 94.6875C117.06 94.6875 115.185 129.375 144.248 149.062Z\" fill=\"#3186FF\"/><g clip-path=\"url(#ag_o0qa3_c__AI__)\"><image x=\"20\" y=\"26\" width=\"140\" height=\"129\" preserveAspectRatio=\"none\" href=\"data:image/png;base64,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\"/></g><defs><clipPath id=\"ag_o0qa3_c__AI__\"><path d=\"M144.248 149.062C151.748 154.688 162.998 150.938 152.685 140.625C121.748 110.625 128.31 28.125 89.8727 28.125C51.4352 28.125 57.9977 110.625 27.0602 140.625C15.8102 151.875 27.9977 154.688 35.4977 149.062C64.5602 129.375 62.6852 94.6875 89.8727 94.6875C117.06 94.6875 115.185 129.375 144.248 149.062Z\"/></clipPath></defs></svg>" },
  { id: "muse-code", label: "Muse Code", keywords: ["muse", "meta", "spark", "ember", "wonder", "glimmer"], svg: "<svg class=\"agentIconSvg\" fill=\"currentColor\" aria-hidden=\"true\" focusable=\"false\" viewBox=\"0 0 287.56 191\" ><defs><linearGradient id=\"mg1__AI__\" gradientUnits=\"userSpaceOnUse\" x1=\"61\" y1=\"117\" x2=\"259\" y2=\"127\"><stop offset=\"0\" stop-color=\"#0064e1\"/><stop offset=\"0.4\" stop-color=\"#0064e1\"/><stop offset=\"0.83\" stop-color=\"#0073ee\"/><stop offset=\"1\" stop-color=\"#0082fb\"/></linearGradient><linearGradient id=\"mg2__AI__\" gradientUnits=\"userSpaceOnUse\" x1=\"45\" y1=\"139\" x2=\"45\" y2=\"66\"><stop offset=\"0\" stop-color=\"#0082fb\"/><stop offset=\"1\" stop-color=\"#0064e0\"/></linearGradient></defs><path d=\"m31.06,125.96c0,10.98 2.41,19.41 5.56,24.51 4.13,6.68 10.29,9.51 16.57,9.51 8.1,0 15.51-2.01 29.79-21.76 11.44-15.83 24.92-38.05 33.99-51.98l15.36-23.6c10.67-16.39 23.02-34.61 37.18-46.96 11.56-10.08 24.03-15.68 36.58-15.68 21.07,0 41.14,12.21 56.5,35.11 16.81,25.08 24.97,56.67 24.97,89.27 0,19.38-3.82,33.62-10.32,44.87-6.28,10.88-18.52,21.75-39.11,21.75l0-31.02c17.63,0 22.03-16.2 22.03-34.74 0-26.42-6.16-55.74-19.73-76.69-9.63-14.86-22.11-23.94-35.84-23.94-14.85,0-26.8,11.2-40.23,31.17-7.14,10.61-14.47,23.54-22.7,38.13l-9.06,16.05c-18.2,32.27-22.81,39.62-31.91,51.75-15.95,21.24-29.57,29.29-47.5,29.29-21.27,0-34.72-9.21-43.05-23.09-6.8-11.31-10.14-26.15-10.14-43.06z\" fill=\"#0081fb\"/><path d=\"m24.49,37.3c14.24-21.95 34.79-37.3 58.36-37.3 13.65,0 27.22,4.04 41.39,15.61 15.5,12.65 32.02,33.48 52.63,67.81l7.39,12.32c17.84,29.72 27.99,45.01 33.93,52.22 7.64,9.26 12.99,12.02 19.94,12.02 17.63,0 22.03-16.2 22.03-34.74l27.4-.86c0,19.38-3.82,33.62-10.32,44.87-6.28,10.88-18.52,21.75-39.11,21.75-12.8,0-24.14-2.78-36.68-14.61-9.64-9.08-20.91-25.21-29.58-39.71l-25.79-43.08c-12.94-21.62-24.81-37.74-31.68-45.04-7.39-7.85-16.89-17.33-32.05-17.33-12.27,0-22.69,8.61-31.41,21.78z\" fill=\"url(#mg1__AI__)\"/><path d=\"m82.35,31.23c-12.27,0-22.69,8.61-31.41,21.78-12.33,18.61-19.88,46.33-19.88,72.95 0,10.98 2.41,19.41 5.56,24.51l-26.48,17.44c-6.8-11.31-10.14-26.15-10.14-43.06 0-30.75 8.44-62.8 24.49-87.55 14.24-21.95 34.79-37.3 58.36-37.3z\" fill=\"url(#mg2__AI__)\"/></svg>" },
  { id: "grok-build", label: "Grok", keywords: ["grok", "cursor"], svg: "<svg class=\"agentIconSvg\" fill=\"currentColor\" aria-hidden=\"true\" focusable=\"false\" viewBox=\"0 0 24 24\" ><path d=\"M11.503.131 1.891 5.678a.84.84 0 0 0-.42.726v11.188c0 .3.162.575.42.724l9.609 5.55a1 1 0 0 0 .998 0l9.61-5.55a.84.84 0 0 0 .42-.724V6.404a.84.84 0 0 0-.42-.726L12.497.131a1.01 1.01 0 0 0-.996 0M2.657 6.338h18.55c.263 0 .43.287.297.515L12.23 22.918c-.062.107-.229.064-.229-.06V12.335a.59.59 0 0 0-.295-.51l-9.11-5.257c-.109-.063-.064-.23.061-.23\" fill=\"currentColor\"/></svg>" },
  { id: "mistral", label: "Mistral", keywords: ["mistral", "vibe", "le chat"], svg: "<svg class=\"agentIconSvg\" fill=\"currentColor\" aria-hidden=\"true\" focusable=\"false\" viewBox=\"0 0 28.2857 22\" ><rect x=\"6.28577\" y=\"3.14307\" width=\"3.14286\" height=\"3.14286\" fill=\"#FFAF01\"/><rect x=\"6.28577\" y=\"6.28564\" width=\"6.28571\" height=\"3.14286\" fill=\"#FF8204\"/><rect x=\"6.28577\" y=\"9.42871\" width=\"15.7143\" height=\"3.14286\" fill=\"#FA500F\"/><rect x=\"18.8572\" y=\"12.5713\" width=\"3.14286\" height=\"3.14286\" fill=\"#E51300\"/><rect x=\"12.5714\" y=\"12.5713\" width=\"3.14286\" height=\"3.14286\" fill=\"#E51300\"/><rect x=\"6.28577\" y=\"12.5713\" width=\"3.14286\" height=\"3.14286\" fill=\"#E51300\"/><rect x=\"15.7142\" y=\"15.7144\" width=\"9.42857\" height=\"3.14286\" fill=\"#C4001D\"/><rect x=\"3.14282\" y=\"15.7144\" width=\"9.42857\" height=\"3.14286\" fill=\"#C4001D\"/><rect x=\"15.7142\" y=\"6.28564\" width=\"6.28571\" height=\"3.14286\" fill=\"#FF8204\"/><rect x=\"18.8572\" y=\"3.14307\" width=\"3.14286\" height=\"3.14286\" fill=\"#FFAF01\"/></svg>" },
  { id: "deepseek", label: "DeepSeek", keywords: ["deepseek", "deep seek"], svg: "<svg class=\"agentIconSvg\" fill=\"currentColor\" aria-hidden=\"true\" focusable=\"false\" viewBox=\"0 0 24 24\" ><path d=\"M23.748 4.651c-.254-.124-.364.113-.512.233-.051.04-.094.09-.137.137-.372.397-.806.657-1.373.626-.829-.046-1.537.214-2.163.848-.133-.782-.575-1.248-1.247-1.548-.352-.155-.708-.311-.955-.65-.172-.24-.219-.509-.305-.774-.055-.16-.11-.323-.293-.35-.2-.031-.278.136-.356.276-.313.572-.434 1.202-.422 1.84.027 1.436.633 2.58 1.838 3.393.137.094.172.187.129.323-.082.28-.18.553-.266.833-.055.179-.137.218-.328.14a5.5 5.5 0 0 1-1.737-1.179c-.857-.828-1.631-1.743-2.597-2.46a12 12 0 0 0-.689-.47c-.985-.957.13-1.743.387-1.836.27-.098.094-.433-.778-.428-.872.003-1.67.295-2.687.685a3 3 0 0 1-.465.136 9.6 9.6 0 0 0-2.883-.101c-1.885.21-3.39 1.1-4.497 2.622C.082 8.776-.231 10.854.152 13.02c.403 2.284 1.568 4.175 3.36 5.653 1.857 1.533 3.997 2.284 6.438 2.14 1.482-.085 3.132-.284 4.994-1.86.47.234.962.328 1.78.398.629.058 1.235-.031 1.705-.129.735-.155.684-.836.418-.961-2.155-1.004-1.682-.595-2.112-.926 1.095-1.295 2.768-3.598 3.284-6.733.05-.346.115-.834.108-1.114-.004-.171.035-.238.23-.257a4.2 4.2 0 0 0 1.545-.475c1.397-.763 1.96-2.016 2.093-3.517.02-.23-.004-.467-.247-.588M11.58 18.168c-2.088-1.642-3.101-2.183-3.52-2.16-.39.024-.32.472-.234.763.09.288.207.487.371.74.114.167.192.416-.113.603-.673.416-1.842-.14-1.897-.168-1.361-.801-2.5-1.86-3.301-3.306-.775-1.393-1.225-2.888-1.299-4.482-.02-.385.094-.522.477-.592a4.7 4.7 0 0 1 1.53-.038c2.131.311 3.946 1.264 5.467 2.774.868.86 1.525 1.887 2.202 2.89.72 1.066 1.494 2.082 2.48 2.915.348.291.626.513.892.677-.802.09-2.14.109-3.055-.615zm1.001-6.44a.306.306 0 0 1 .415-.287.3.3 0 0 1 .113.074.3.3 0 0 1 .086.214c0 .17-.136.307-.308.307a.303.303 0 0 1-.306-.307m3.11 1.596c-.2.081-.4.151-.591.16a1.25 1.25 0 0 1-.798-.254c-.274-.23-.47-.358-.551-.758a1.7 1.7 0 0 1 .015-.588c.07-.327-.007-.537-.238-.727-.188-.156-.426-.199-.689-.199a.6.6 0 0 1-.254-.078.253.253 0 0 1-.114-.358 1 1 0 0 1 .192-.21c.356-.202.767-.136 1.146.016.352.144.618.408 1.001.782.392.451.462.576.685.915.176.264.336.536.446.848.066.194-.02.353-.25.45\" fill=\"#5786FE\"/></svg>" },
  { id: "opencode", label: "OpenCode", keywords: ["opencode", "open code", "open-code", "oc"], svg: "<svg class=\"agentIconSvg\" fill=\"currentColor\" aria-hidden=\"true\" focusable=\"false\" viewBox=\"0 0 32 40\"><path fill=\"currentColor\" fill-opacity=\".45\" d=\"M24 32H8V16H24V32Z\"/><path fill=\"currentColor\" d=\"M24 8H8V32H24V8ZM32 40H0V0H32V40Z\"/></svg>" },
  { id: "pi", label: "Pi", keywords: ["pi-agent", "pi agent", "pi"], svg: "<svg class=\"agentIconSvg\" fill=\"currentColor\" aria-hidden=\"true\" focusable=\"false\" viewBox=\"0 0 24 24\" ><path d=\"M0 0v24h6v-6h6v-6H6V6h6v6h6V0Zm18 12v12h6V12Z\" fill=\"currentColor\"/></svg>" },
  { id: "t3code", label: "T3Code", keywords: ["t3code", "t3-code", "t3"], svg: '<svg class="agentIconSvg" viewBox="0 0 64 64" aria-hidden="true" focusable="false"><image width="64" height="64" href="data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAEAAAABACAYAAACqaXHeAAABUGlDQ1BJQ0MgUHJvZmlsZQAAeJyVkL9LQlEcxT9Pi8BsiBoaGt4UDRbyDGppUIMoGsQK1Kbn8yeoXd57EUJb/4DQf1BBc1vSYGNDQxA1RW1NTQUtJTfue4Y2NHSW++FwOPfLgcCUKURtCKg3XDu9mtAz2Zw+8oKGhifTckQ8ldpQ/PP+1seDn72bU138T6FC0bGALyBqCdsFLQKk9l2h+ACYtDPZHGgtxWWfTxXnfb7wMlvpJGg3gG5VzAJor0AkP+CXB7he21P/Kqnrw8XG9qbqAaZZoYqDoIZJE50UsT/yC14+yS6CJjZVylRw0YkjvIYiOms0sJgngo5BFAND7dzb7763X6TvHT7DckdKedn31jtwvgihdt+bXYLxUbhuC9M2PSsIBEoleDuDsSxM3EJoxynFDP/6cAKGn6R8n4GRI+i2pPw8lrJ7AsFHuGp8AwOnYhNzEySbAAANtklEQVR42uVbXWyUVfr/nY93ZtqOnRlaB0spX0UWKlFZcBPcaKJ4A8RNNlDwwuqarHxEiFkT44UkxotN/G8MpnhBwj9xg1lxl7IlcqFBb8QLgTWURAhQVsq0BmFK6edMZ973Pec8ezHzvp0pnWlpq+vWk5y078ec8zzPeZ7f8/Gew1CmHT16VGzbtk1719euXVt07ty53/T19f16aGjoV5lMut623Xm2bd+nXDfoKlWltQpobWDIgDTBkIExBlprGFP8v9YaRhsoo2G0hi7oSmlorYru5btjjEkbY2xjzIgxpl8bfYMMdWqtO6SU/7p582ZPARsCgC7FIyt1v7m5mbe1tWkiCrS1tW29fv3684lEYv2tW7eivb29GBgcRDqVQjabheu6UGqMWK8R0d0jE0CggksCqPTzu64BMMbAGAPAwFjumnPu3R+UUp6WUv5t/vz5xy5duuTkhWAA0KQCICKWGxx09J///N3Vy5f/fOHChdUd58+jO5GA4ziFA7FxYzD8NG2cyMboYQAXUsKyArAsedGyrDfv3LlzooA2Kj0qEcv/5YcOHWrdtWsXLVmyhACofDeMMZpqLyDup+zGo1cIQeGqKorFYq0AeNlFyjPPiChw4MCBT7Zs2UJCCAVA/5cZmknXAFRFRQXFYrFPmpqaAhNorW/zgoj4gQMHTmzevJkAOAD+Vxkf351QKESRSOREXhNEkRCOHj0qAODgwYOtW7ZsIQDO//CqlxRCXhNaC7zDGPN/P/b3Tbt37yYppTuHVn58d8NVYaqtrd3kC4GIGBEF33777c7Fixcbz+bnIPMEQAshTHV1defy5cuDABhnjNGRI0d+f/ny5RXd3d2GMcYn9N9zo3GttXGVu+LOncHfAyDOGEMikXjp3Llzc5br8c11XDLGfQkAeGdn58Lvv/9+fXd3NwMwl1d/TAuUYkqp9fX19Qt5R0fH+mQyeZ/jOMYLAed4YwQYY8x9mUxmPe/r61vb29tbPkSce410LjFby4eHh1cMDAzgl9bIGABYIUez2QXpdPquGNnLrn7sZowBEf0o8xVmpuPNID/vAulksjXZbPYuAZichH6y9hPPx4gIxpga6bhO2HXdolybiLBmzRrE43EopX5UTTh79ixGRkawbt061NTUzMp8jDE4joPTp0/DcZxyr4axZ8+e/urqavJSXSEEAaC2tjb6sVs6naYVK1YQAPrss89mdexEIkF5viYK6w1jjMLhcL90XbcqbytFYs9ms34JSwgxuwBEBMYYhoaGfDvNZDKzMp839vDwMMrENB6vVVIrFZgILMbKTpOrWylCpkLsVMa617nvAVMCUpd50ZtgOjY52W88rBnvdWbLGwSDwUnfEUJAGmOAEqullEJ/f39JlSQihMNhhEKhIvVzXddXwYmYISIIIXz355nc0NAQBgcHJzUBxhgymQzq6upQVVVVNLdSCpxztLe3I51Og3NeUhuEEGAvtLxA/zj6D9i2XfTwweUPIhKNQCk1IQHaaDQua8SRI0cQDAZBRD4RRISDBw/i0KFDsCyrJAGMc3ReuYLR0VHU19ejoqICWmswNtGaMAAEKSXS6TS2P7cdf/m/vxRpj0frhx9+iB07dvgaNpE5MsZQW1sLaWhi4v793b8nVaHR9GhOGFoXTSKEQG9vLy5cuDBllb1x48aU3127di32vbnPZ84DTyLCyZMn8eqrr5Zl3hOAEBzS6IkF4KlmqWfGGFRWVoKIxgRAlCtMA5BSgnMOIUS5iMzXjslAl3MOpRRWrVqFTz/9FNFoFLZt++MbY3CuowM7duyYVPXHxhSlNWCyH3sSzwnAFLhY5j83xoAxNiVE9sYqx3w8Hkd7eztqa2uRSqVgWRZc14XWGolEAi//8Y9IJpOTCr0IBKfy4mSEa62m7Pqm402ICJWVlTh27BhWrlyJ/v5+WJYFpVQOqAcGsHv3bnR2dk6Z+Sl5gakKwAOfQgHMhjA85hljOHz4MJ544gkkk0kEAkEopeC6LoaGhvDaa6/h66+/RiAQmCz0HYcBIocBNMMkZrwAxvv4mQhACIH9+/dj69at+OGHG7CsAFzX8QXf3t6Ozz//HADgOI6PI1OZXwgBro2ecRbnqWJhn6kAPBBbuXIldu/alfcSuSTHdV0YY+C6LrZv346Ojg4cOvT/ePrpp30sKQfivgA4B58pBhgiuK5b1NUMxyxsUkoMj4z4X6C9ORzH8b3MvHnzsG1bM9ra2nD48GHU1dXBGDOpEPhsgKDRBq6rcpU2Ko7yZitxMsYUqTcYy33gy19nszaGh4cBABs3bsSyZcvQ0tKCRCJR1h1yLsA9dzZ9E9C51XHHVkcpNSNgHa8BwWAQUkq/C85BRLBtG47jQOsxk7t16xYaGhqwf/9+P06ZKL7wA6GZaADLY4DrOkXAY1nWjCus3li3b9/Ge++9B8e2AcYgpUQkEkFDQwMaGxsRDAb9gMhT+zt37uDhhx/Gc889hw8++KCka+R8hgJAPgz2KkoeAAUCgRmbgPf7np4evPXWW3fnsYEAHnnkEbzxxhtoampCKpUCz2sGYwypVAqbN2/GRx99BNu2J/RMXAhwL4iZiRfwQMl1nNxfpTCbgZAQoqhzzuE4Dr755hvs2rULg4ODkFLmTSJHy+joKBYsWIClS5eWTM9zXkDNDAO01r5rclwXjutAue60xpyoFuDlGoXdAzXLstDX14cvvvgC0WgUmUwGrptbBNu2IaXEA/PnlxQA5xxSzYIGeNGXh9jTiQMKc4apJDLe3EIIDAwM+FrhmaFHi7SskvOx2YgDPAxw8uqfMwF3Wja/Zs0aH8z8SG1s91cR8ZxzcM6htcajjz6KdDpdTENeE1KpkZKRIWdsFgKhvAkUduVOXQM8Buvq6tDe3o6PP/4YTz31VFGaOz5T9FbXdV08++yzeOaZZ9DV1QUypsA1GoyMjKA70VNaAJ4XmBEG5E3AWzWdJ2yqY3qqv2fPHiilEI1G0draimvXruHUqS9x5sxZdHV1YWBgwPc2lZWVaGxsxPbt2/HiCy/g0qVLRV7AGINYLIYrV67g5q2bJXOTmbtBDwRtJ7cztAADppIVeiq8cOFCbN26Fd9++y2GhoaQTCZRW1uD559vwR/+8BJGR0cxPDyMbDYLzjmi0Sji8Ti01jhz9izS6XQu+jQEsBw2hEIhHD9+vGieu0tybJYE4Nr5okjOJKaqAZ5d7927F6lUCslkEqFQCLZto6fneyQS3bAsCxUVFaioqICVB7Te3l50dXUhk8lASukXYgEGrRWWLl2KU6dO4auvvirJfA4DcrmAA4bATLyAbReYgNb5UHhy5rXWqK2txZNPPolkMgkiQiqVzoNcDvhs20Y2m0V/f39Ruu1hh4f8xhhIIbBk6VJcvnwZ7777btm0PJdIcUcaY9IMLFBUz7qH5gUd3kRKKWQyGUyWZnsR28DAAF5++WW8+OKLWLVqFTKZDAYGBpBOp3NZJVHBnuBcAJ4DxdyWBsYYAoEAampqEI1G8eWXX+L9999HJpMpJwASQjAhRFoaY+zpfojgnMOyLCxevNhXZ6UUamtr/W8Fk5fTNC5evIjXX38da9aswYYNG/DQQw9h8eLFMIbgODZs2/ZrAJ4GWJaFYDCIUCgEIoNr17pw4MABnD17tmxRxrvPOYeU0pbGmNR04/Tu7m7s27fvrhK0lBI9PT1Trsx46H3+/HmcP38eVVVVWLZsGZYvX46GRQ2oralFOByGZVl+/b+vrw+3b/fh+vUuXLhwAV1dXUW4Mtm8+cwyhYULF5wJBALevtr/6j4+zjlxzss+975ej++MsbK/LXwPgL7//vtp27ZtZ6RR5od85YSmk6iUqrp4wDSdTRJe5Oepa2FoO/7jrffOPdY1KBQKIRgM/iCNwdXpYoBnw7Pdyn0juJd3yrVwOIzKysqrXJM+xzx4/eU0FolEUF1dfY4HAoHTjLERlttGPue3yhERSSl5NBodWfjgwtMAgEgkclJK6Z20mKsbpT0AVAsWLDAtLS0nGWO5YySWZf3VsgK/GBNobGxk8Xj8r0QEDoBFo9HjliWvCiF4/szN3DP6nLcw8XicNzQ0XN2wYcNxAIwD4N99950dCAT+VBGqYHNRAJ6rFEKYdevWsUWLFv1p06ZNdnNzMy88XIhYJNZaUVHhnxeaK3aft33n8cd/S6+88korADQ3N4vxJX4BgEcikROhUGhOCKFgf6Dz2GOP0c6dO08QEc8zzyb6zsGampoCkVjsk7wmqJ9DiDyDVdecc/X4bx+nnTt3fnLx4sXcsTkqHfN4D3gsFmutqqryYm//4OTPjckJDmv6Byfj8Tht3LiR9u7d20pEvPBwaLmjrv4R05qamt+5rvtn5bqrHdeF0gog/KyPzkopeTweR2NjI5YsWXKxvr7+zXfeeeeEt0E6L6TJD0/nDxjqpqamQDKZ3KqUel4ptd4YE9XGgAp2ZvnHoGnyDZMTRd135yIMOTrZ+LtgnPnlciklLMtCKBRCOBxGJBJBLBYbjMfjpx944IG/tbS0HFu9erXT3Nws2trapnZ4evzXo8Kj53V1dYts2/4NEf2aiH5liOpBNI+I7iOiIIAqAIHxn7I8gktdezX+wv8552CcgTNetItUCOEIIdJSSltKOWJZVn8oFLpRWVnZWV1d3dHY2PivnTt3+sfn88yXzNj+A87rrsd5U2CzAAAAAElFTkSuQmCC"/></svg>' },
  { id: "orca", label: "Orca", keywords: ["orca"], svg: "<svg class=\"agentIconSvg\" fill=\"currentColor\" aria-hidden=\"true\" focusable=\"false\" viewBox=\"0 0 318.60232 202.66667\"><g transform=\"translate(-6.6666669,-70.666669)\"><path d=\"m 177.81311,248.33334 c 23.82304,-41.29793 40.54045,-66.84626 49.51207,-75.66667 6.81685,-6.70196 10.07373,-8.7374 20.07265,-12.54475 34.57822,-13.16655 61.04674,-26.78733 72.37222,-37.24295 9.62924,-8.88966 9.34286,-9.01142 -23.43671,-9.964 -35.71756,-1.03796 -43.72989,0.42119 -62.17546,11.323 -16.72118,9.88265 -34.20103,30.11225 -42.74704,49.47157 -2.57353,5.82985 -14.81294,44.3056 -27.96399,87.90747 -2.86036,9.48343 -3.02466,11.71633 -0.86213,11.71633 0.44382,0 7.29659,-11.25 15.22839,-25 z m -65.14644,-8.32267 C 120,239.3326 130.5,237.50979 136,235.95998 c 5.5,-1.5498 12.25,-3.13783 15,-3.52895 2.75,-0.39111 5,-0.95485 5,-1.25275 0,-0.29789 2.15135,-7.58487 4.78078,-16.19328 8.49209,-27.80201 12.21334,-40.41629 21.13747,-71.65166 4.81891,-16.86667 11.23502,-39.185 14.25802,-49.596301 5.12803,-17.66103 5.74763,-23.07037 2.64253,-23.07037 -1.84887,0 -4.07048,6.908293 -16.72243,52.000001 -21.78975,77.65896 -20.80806,74.74393 -26.84794,79.72251 -7.5925,6.25838 -25.03916,14.82524 -36.10856,17.73044 -17.0947,4.48656 -33.410599,3.86724 -53.116765,-2.01622 -18.569242,-5.54403 -23.142662,-5.80284 -33.639754,-1.9037 -5.875424,2.18242 -9.864152,5.04363 -16.716684,11.99127 -4.95,5.0187 -9.0000001,10.02884 -9.0000001,11.13364 0,1.75174 5.9276921,2.00299 46.3333351,1.96383 25.483334,-0.0247 52.333338,-0.59969 59.666668,-1.27777 z M 252.69513,104.63708 c 12.18267,-3.48651 15.77304,-7.895503 9.63821,-11.835773 -10.19296,-6.546726 -36.19849,-1.77301 -41.19436,7.561863 -1.2556,2.3461 -0.98698,3.2037 1.68353,5.375 2.69471,2.19098 4.59991,2.47691 12.53928,1.88189 5.14899,-0.3859 12.94899,-1.72824 17.33334,-2.98298 z\" fill=\"currentColor\"/></g></svg>" },
]
const AGENT_ICON_IDS = new Set(AGENT_ICONS.map(a => a.id))
const AGENT_ICON_BOUNDARY = new Set(['pi', 'ai', 'ki', 'ia', 'si', 'bot', 'key', 'schlüssel', 'schluessel', 'clave', 'clé', 'chiave', 'sleutel', 'klucz'])
function agentIconForName(name) { // mirror of agents.icon_for_name in the backend
  const low = String(name || '').toLowerCase(); let best = null
  AGENT_ICONS.forEach((icon, order) => {
    for (const kw of icon.keywords) {
      let pos = -1
      if (AGENT_ICON_BOUNDARY.has(kw)) { // standalone word only: "happy", "api" and "turkey" must not match
        for (let i = low.indexOf(kw); i >= 0; i = low.indexOf(kw, i + 1)) {
          const before = low[i - 1] || '', after = low[i + kw.length] || ''
          if (!/[a-z0-9]/.test(before) && !/[a-z0-9]/.test(after)) { pos = i; break }
        }
      } else pos = low.indexOf(kw)
      if (pos >= 0 && (!best || pos < best.pos || (pos === best.pos && (kw.length > best.len || (kw.length === best.len && order < best.order)))))
        best = { pos, len: kw.length, order, id: icon.id }
    }
  })
  return best?.id || 'key'
}
let agentIconSeq = 0
function agentIconSvg(id) {
  const icon = AGENT_ICONS.find(a => a.id === id)
  return icon ? icon.svg.replaceAll('__AI__', String(++agentIconSeq)) : ICO_AGENT
}
// An icon just picked in this tab wins at once, everywhere: the comment and
// member caches still hold the old id until their next fetch, and repainting
// must not wait for the 5 s poll (or any fetch) to catch up.
const agentIconPicked = new Map() // `${owner}\0${name}` (name lowercased) -> icon id
const agentIconPickKey = (owner, name) => `${owner || ''}\0${String(name || '').toLowerCase()}`
function agentIconEffective(icon, name, owner) {
  return agentIconPicked.get(agentIconPickKey(owner, name)) || (AGENT_ICON_IDS.has(icon) ? icon : agentIconForName(name))
}
function agentIconHtml(icon, name, owner) { return agentIconSvg(agentIconEffective(icon, name, owner)) } // picked/stored id incl. 'none' (robot) wins, ''/unknown = derive from the name
function agentIconLabel(id) {
  const icon = AGENT_ICONS.find(a => a.id === id)
  return icon?.labelKey ? t(icon.labelKey) : icon?.label || ''
}
function repaintAgentIcons(owner, name, icon) {
  const key = agentIconPickKey(owner, name)
  document.querySelectorAll('.agentAv[data-icon-name]').forEach(av => {
    if (agentIconPickKey(av.dataset.iconOwner, av.dataset.iconName) !== key) return
    paintAuthorAvatar(av, av.dataset.iconOwner, av.dataset.iconName, icon)
  })
}
function pickAgentIcon(owner, name, icon) {
  const id = AGENT_ICON_IDS.has(icon) ? icon : agentIconForName(name)
  agentIconPicked.set(agentIconPickKey(owner, name), id)
  repaintAgentIcons(owner, name, id) // same frame, no fetch in between
}
function forgetAgentIconPick(owner, name, fallbackIcon) {
  agentIconPicked.delete(agentIconPickKey(owner, name))
  repaintAgentIcons(owner, name, fallbackIcon || '')
}
function refreshAgentIcons() { // after a pick: pull the cached lists now, not on the next poll
  loadComments(true).catch(() => {})
  loadProjectComments()
  loadMembers()
}
function paintAuthorAvatar(av, username, agentName, icon) {
  av.setAttribute('aria-hidden', 'true')
  if (agentName) {
    av.classList.add('agentAv')
    if (av.dataset) { av.dataset.iconOwner = username || ''; av.dataset.iconName = agentName }
    av.style.background = ''
    av.innerHTML = agentIconHtml(icon, agentName, username)
    return
  }
  av.classList.remove?.('agentAv')
  if (av.dataset) { delete av.dataset.iconOwner; delete av.dataset.iconName }
  const who = username || '?'
  av.textContent = who.slice(0, 1).toUpperCase()
  av.style.background = colOf(who)
  if (username) paintAvatar(av, username, colOf(username))
}
function commentTooLong(inp) {
  const max = Number(inp?.dataset?.maxLength) || 0
  const len = max ? inp.value.length : 0
  const over = max > 0 && len > max
  inp?.classList?.toggle?.('overLimit', over)
  inp?.setAttribute?.('aria-invalid', over ? 'true' : 'false')
  const note = inp?._limitNote
  if (note) { note.textContent = over ? `${len} / ${max}` : ''; note.hidden = !over }
  return over
}
function commentField({ id, placeholder, ariaLabel, draft = false, value = '', maxLength = 2000 }) {
  const inp = el('div', 'commentInput')
  inp.id = id
  inp.contentEditable = 'true'
  inp.setAttribute('role', 'textbox')
  inp.setAttribute('aria-multiline', 'false')
  inp.setAttribute('aria-label', ariaLabel)
  inp.dataset.placeholder = placeholder
  inp.dataset.commentInput = ''
  inp.dataset.maxLength = String(maxLength)
  if (draft) inp.dataset.commentDraft = ''
  inp.spellcheck = true
  const note = el('div', 'commentLimit')
  note.hidden = true
  inp._limitNote = note
  wireMentions(inp)
  inp.addEventListener?.('input', () => commentTooLong(inp))
  inp.value = value
  commentTooLong(inp)
  return inp
}
function editInPlace(body, value, save) { // the words turn into a field where they stand; Enter saves, Escape leaves them as they were
  if (!body?.isConnected) return
  const inp = commentField({ id: 'commentEdit', placeholder: t('comments.editHead'), ariaLabel: t('comments.editHead'), value })
  const box = el('div', 'commentEdit'), acts = el('div', 'sugActs'), ok = el('button', 'sugAccept', t('common.save')), no = el('button', 'sugReject', t('common.cancel'))
  const close = () => { box.replaceWith(body); if (popAnchor != null) movePop() }
  ok.onclick = async () => {
    inp.commitMentions?.()
    const next = inp.value.trim()
    if (!next || commentTooLong(inp)) return
    const old = [...body.childNodes]
    if (next !== value) { body.replaceChildren(); appendMentionNodes(body, next, false) }
    close() // before the answer: an open field would keep the card from being painted again
    if (next === value) return
    try { await save(next) } catch (e) { toast(e.message); body.replaceChildren(...old); editInPlace(body, value, save); const again = document.getElementById('commentEdit'); if (again) again.value = next }
  }
  no.onclick = close
  box.onclick = e => e.stopPropagation() // the button is gone by then, which would count as a click beside the card
  inp.onkeydown = e => {
    if (e.key === 'Enter') { e.preventDefault(); e.stopPropagation(); ok.onclick() }
    else if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); close() }
  }
  acts.append(ok, no); box.append(inp, inp._limitNote, acts)
  document.getElementById('commentEdit')?.closest('.commentEdit').querySelector('.sugReject').click() // one at a time
  body.replaceWith(box)
  if (popAnchor != null) movePop()
  inp.focus(); getSelection().selectAllChildren(inp); getSelection().collapseToEnd()
  const reveal = () => { if (!box.closest('.pinTop > .th > .thTop')) box.scrollIntoView({ block: 'nearest' }) } // with Save and Cancel, between the parts that stay in view
  inp.addEventListener('input', reveal) // it grows with the text
  reveal()
}
function commentProposal() { // the session that collects comment changes: a draft, or the author's own open proposal
  const s = window.changeSession
  return s && !s.original && (!s.package || s.package.author === user && s.package.open) ? s : null
}
function commentsReadOnly() { // a completed proposal is a record
  const s = window.changeSession
  return openedTrashed || !!s?.package && !s.original && !s.package.open
}
function syncPackageMeta(s, meta) {
  if (!meta || !s.package) return
  if (meta.revision === s.package.revision + 1) s.package.revision = meta.revision // only our own bump: anything else needs a reopen
  s.package.comment_changes = meta.comment_changes; s.package.mark_count = meta.mark_count; s.package.open = meta.open
  sessionStash(); paintSuggestionControls()
}
function proposeCommentChange(s, doc, item, change) { // change: { text } | { resolved } | { deleted: true }; one change per comment, like the server
  if (s.package) {
    return api('POST', `/api/docs/${doc}/comments`, { anchor: 1, text: change.text || '', resolved: change.resolved, deleted: !!change.deleted, replaces_id: item.id, package_id: s.package.id, path: commentScope(), base: (item._live || item).text })
      .then(res => syncPackageMeta(s, res.package))
  }
  const live = item._live || { text: item.text, resolved: !!item.resolved }
  const prev = s.draftComments.find(c => c.replaces_id === item.id)
  const next = { text: '', resolve: null, deleted: !!change.deleted, base: prev?.base ?? live.text }
  if (!next.deleted) {
    next.text = change.text?.trim() || prev?.text || ''
    next.resolve = change.resolved === undefined ? prev?.resolve ?? null : change.resolved === live.resolved ? null : change.resolved
    if (next.text === next.base) next.text = ''
  }
  s.draftComments = s.draftComments.filter(c => c !== prev)
  if (next.deleted || next.text || next.resolve != null) {
    s.draftComments.push({ ...next, id: 'draft-comment-' + crypto.randomUUID(), package_id: 'draft', replaces_id: item.id, doc_id: doc, path: commentScope(), username: user, created_at: new Date().toISOString(), replies: [] })
  }
  sessionStash(); paintSuggestionControls()
  return Promise.resolve()
}
function saveCommentChange(s, doc, item, text) {
  if (item.package_id === 'draft') {
    if (!s) return Promise.resolve()
    if (text == null) { s.draftComments = s.draftComments.filter(x => x.id !== item.id && x.parent_id !== item.id); s.commentRanges.delete(item.id) }
    else { const draft = s.draftComments.find(x => x.id === item.id); if (draft) draft.text = text.trim() }
    sessionStash(); paintSuggestionControls()
    return Promise.resolve()
  }
  if (s && !item.package_id) return proposeCommentChange(s, doc, item, text == null ? { deleted: true } : { text })
  return text == null ? api('DELETE', `/api/docs/${doc}/comments/${item.id}`) : api('POST', `/api/docs/${doc}/comments/${item.id}/edit`, { text })
}
function saveCommentResolve(s, doc, th) {
  if (!s || th.package_id) return api('POST', `/api/docs/${doc}/comments/${th.id}/resolve`, { resolved: !th.resolved })
  return proposeCommentChange(s, doc, th, { resolved: !th.resolved }) // back to the live state withdraws that part
}
function withdrawCommentChange(s, doc, id) {
  if (s.package) return api('DELETE', `/api/docs/${doc}/comments/${id}`).then(res => syncPackageMeta(s, res.package))
  s.draftComments = s.draftComments.filter(c => c.id !== id)
  sessionStash(); paintSuggestionControls()
  return Promise.resolve()
}
function keepButton(session, doc, item, done, part) { // part: revert only that, in the author's own proposal
  const b = icoBtn('ib', ICO_RESET); b.title = t(item._proposedDelete ? 'comments.keep' : 'comments.withdraw') // back to the live version; reopen keeps the undo arrow; b.setAttribute('aria-label', b.title)
  b.onclick = () => (part && session === commentProposal() ? proposeCommentChange(session, doc, item, part) : withdrawCommentChange(session, doc, item._changeId))
    .then(done).catch(e => toast(e.message))
  return b
}
function threadCard(th) {
  const doc = docId, epoch = openN
  const session = window.changeSession && !window.changeSession.original ? window.changeSession : null
  const proposal = commentProposal() // null: actions on live comments apply live
  const fresh = () => { if (doc === docId && epoch === openN) return refresh(''); return Promise.resolve() }
  const current = () => doc === docId && epoch === openN && proposal === commentProposal()
  const d = el('div', 'th')
  const hd = el('div', 'hd')
  const author = commentAuthor(th)
  const av = el('span', 'av')
  paintAuthorAvatar(av, th.username, th.author, th.icon)
  const meta = el('span', 'hdMeta')
  const nm = el('b', 'nm', author)
  if (th.author) nm.classList.add('agentName')
  meta.append(nm, el('span', 'tm', ago(th.created_at)))
  const acts = el('span', 'acts')
  hd.append(av, meta, acts)
  const roC = commentsReadOnly()
  const mayWithdraw = item => !!session && (docRole === 'owner' || item._changeUser === user) // a proposed change belongs to whoever proposed it
  const mayAct = item => !roC && item.package_id !== 'draft'
  // a reviewer acts live: on the comment under the proposal's overlay, never on the overlay itself
  const live = item => proposal || !item._live ? item : { ...item, text: item._live.text, resolved: item._live.resolved ? 1 : 0, _proposedEdit: false, _proposedDelete: false, _proposedResolve: false }
  const own = live(th)
  if (mayAct(own) && !own.suggestion_status && !own._proposedDelete && (own._proposedResolve ? mayWithdraw(own) : docRole === 'owner' || own.username === user)) {
    const fin = icoBtn('ib', own.resolved ? ICO_UNDO : ICO_CHECK); fin.title = own.resolved ? t('comments.reopen') : t('comments.done'); fin.setAttribute('aria-label', fin.title)
    fin.onclick = () => current() && saveCommentResolve(proposal, doc, own).then(fresh).catch(e => toast(e.message))
    acts.appendChild(fin)
  }
  if (!roC && !session && th.suggestion_status && th.suggestion_status !== 'pending' && ['owner', 'editor'].includes(docRole)) {
    const undo = icoBtn('ib', ICO_UNDO); undo.title = t('comments.undo'); undo.setAttribute('aria-label', undo.title)
    undo.onclick = () => decideSuggestion(th, 'reopen', doc, epoch)
    acts.appendChild(undo)
  }
  if (own.username === user && (mayAct(own) || own.package_id === 'draft' && !roC) && !own._proposedDelete) { // only author edits (owner deletes)
    const ed = icoBtn('ib', ICO_EDIT); ed.title = t('comments.edit'); ed.setAttribute('aria-label', ed.title)
    ed.onclick = () => {
      let body = d.querySelector(':scope > .thTop > .tx, :scope > .thTop > .suggestionCard > .tx')
      if (!body) d.querySelector('.suggestionCard')?.insertBefore(body = richText(''), d.querySelector('.sugActs'))
      if (body) editInPlace(body, own.text, v => current() && saveCommentChange(proposal, doc, own, v).then(fresh))
    }
    acts.appendChild(ed)
  }
  if (!roC && th._proposedEdit && mayWithdraw(th)) acts.appendChild(keepButton(session, doc, th, fresh, { text: th._live.text }))
  if (!roC && !proposal && th._proposedResolve && !th._proposedEdit && !th._proposedDelete && mayWithdraw(th)) acts.appendChild(keepButton(session, doc, th, fresh))
  const pendingSug = th.suggestion_status === 'pending'
  const canDecide = pendingSug && ['owner', 'editor'].includes(docRole) // Accept and Reject are on its card
  const canDel = (mayAct(own) || own.package_id === 'draft' && !roC) && !canDecide && (docRole === 'owner' || own.username === user)
  if (!roC && th._proposedDelete && mayWithdraw(th)) acts.appendChild(keepButton(session, doc, th, fresh))
  else if (canDel && !own._proposedDelete) {
    const del = icoBtn('ib', ICO_TRASH); del.classList.add('danger'); del.title = pendingSug ? t('comments.withdraw') : t('comments.delThread'); del.setAttribute('aria-label', del.title)
    del.onclick = () => pendingSug ? decideSuggestion(th, 'reject', doc, epoch) : current() && saveCommentChange(proposal, doc, own, null).then(fresh).catch(e => toast(e.message))
    acts.appendChild(del)
  }
  const top = el('div', 'thTop')
  d.appendChild(top); top.appendChild(hd)
  if (th.suggestion_status) top.appendChild(suggestionCard(th, fresh, doc, epoch))
  else {
    const done = th._proposedResolve && !!th.resolved, reopen = th._proposedResolve && !th.resolved // an edit and a done state of one comment share one tag
    const proposed = th._proposedDelete ? 'comments.proposedDelete'
      : th._proposedEdit ? (done ? 'comments.proposedEditAndDone' : reopen ? 'comments.proposedEditAndReopen' : 'comments.proposedEdit')
        : done ? 'comments.proposedDone' : reopen && 'comments.proposedReopen'
    const tag = el('span', 'thTag', t(proposed || (th.resolved ? 'comments.resolved' : 'comments.newAria')))
    if (th.resolved || proposed) tag.classList.add('resolvedTag')
    meta.appendChild(tag)
    const range = th.quote && th.a != null && th.b > th.a ? threadEditorRange(th) : null // quoteless: anchored to a line, nothing to quote
    const quote = range && range.to > range.from ? cm.state.doc.sliceString(range.from, range.to) : th.quote
    if (quote) { // quoted passage first so comment + replies read as one continuous thread
      const q = el('button', 'qt', '"' + (quote.length > 80 ? quote.slice(0, 80) + '…' : quote) + '"')
      if (th.a == null) q.classList.add('is-detached')
      q.title = t(th.a == null ? 'comments.detached' : 'comments.jumpPos')
      q.onclick = () => jumpThread(th)
      top.appendChild(q)
      if (th.a == null) top.appendChild(el('small', 'commentAnchorNote', t('comments.detached')))
    }
    if (th.text) {
      const body = richText(th.text)
      if (th._proposedDelete) body.classList.add('commentRemoved')
      top.appendChild(body)
    }
  }
  th.replies.forEach(r => {
    const rd = el('div', 'rp'), rh = el('div', 'hd')
    const rAuthor = commentAuthor(r)
    const rav = el('span', 'av')
    paintAuthorAvatar(rav, r.username, r.author, r.icon)
    const rMeta = el('span', 'hdMeta')
    const rn = el('b', 'nm', rAuthor)
    if (r.author) rn.classList.add('agentName')
    rMeta.append(rn, el('span', 'tm', ago(r.created_at)))
    const rActs = el('span', 'acts')
    if (r._proposedDelete || r._proposedEdit) rMeta.appendChild(el('span', 'thTag resolvedTag', t(r._proposedDelete ? 'comments.proposedDelete' : 'comments.proposedEdit')))
    const rOwn = live(r)
    if ((mayAct(rOwn) || r.package_id === 'draft' && !roC) && r.username === user && !rOwn._proposedDelete) {
      const red = icoBtn('ib', ICO_EDIT); red.title = t('comments.edit'); red.setAttribute('aria-label', red.title)
      red.onclick = () => editInPlace(rd.querySelector('.tx'), rOwn.text, v => current() && saveCommentChange(proposal, doc, rOwn, v).then(fresh))
      rActs.appendChild(red)
    }
    if (!roC && r._proposedEdit && mayWithdraw(r)) rActs.appendChild(keepButton(session, doc, r, fresh))
    if (!roC && r._proposedDelete && mayWithdraw(r)) rActs.appendChild(keepButton(session, doc, r, fresh))
    else if ((mayAct(rOwn) || r.package_id === 'draft' && !roC) && !rOwn._proposedDelete && (docRole === 'owner' || r.username === user)) {
      const rdel = icoBtn('ib', ICO_TRASH); rdel.classList.add('danger'); rdel.title = t('common.delete'); rdel.setAttribute('aria-label', rdel.title)
      rdel.onclick = () => current() && saveCommentChange(proposal, doc, rOwn, null).then(fresh).catch(e => toast(e.message))
      rActs.appendChild(rdel)
    }
    rh.append(rav, rMeta, rActs)
    const body = richText(r.text)
    if (r._proposedDelete) body.classList.add('commentRemoved')
    rd.append(rh, body); d.appendChild(rd)
  })
  if (!roC) {
    const row = el('div', 'rr')
    const inp = commentField({ id: 'r_' + th.id, placeholder: t('comments.replyPh'), ariaLabel: t('comments.replyAria'), draft: true, value: popDrafts.get('r_' + th.id) || '' })
    const ok = icoBtn('ib', ICO_SEND); ok.title = t('comments.send'); ok.setAttribute('aria-label', ok.title)
    const send = () => { inp.commitMentions?.(); if (!current() || !inp.value.trim() || commentTooLong(inp) || ok.disabled) return; ok.disabled = true
      const text = inp.value; inp.value = ''; commentTooLong(inp) // clear first: else loadComments keeps it as draft and skips renderPop
      const body = { anchor: th.anchor, text, parent_id: th.id }
      ;(session ? postReviewComment(session, doc, body) : api('POST', `/api/docs/${doc}/comments`, body))
        .then(async () => {
          if (doc !== docId || epoch !== openN) return
          const box = d.closest('#pop, #pvCard')
          await refresh('r_' + th.id)
          requestAnimationFrame(() => { if (box) box.scrollTop = box.scrollHeight }) // the new reply is the last one
        }).catch(e => { inp.value = text; toast(e.message) }).finally(() => ok.disabled = false) }
    ok.onclick = send; inp.onkeydown = e => { if (e.key === 'Enter') { e.preventDefault(); e.stopPropagation(); send() } else if (e.key === 'Escape') closePop() }
    row.append(inp, ok)
    d.append(row, inp._limitNote)
  }
  return d
}
function invalidateCommentCache() { lastC = '' } // clears the poll dedupe key: the next loadComments re-derives ranges even though the comment list itself is unchanged (e.g. after a package accept)
function repaintCommentRanges() { // self-healing: threads beat the first sync text and the list never changes again - without this pass the marks stay missing while the badge counts them
  if ((activeFile && mainThreads === null) || !synced || !ytext || !threads.length || !threads.some(x => x.a == null)) return
  initRanges(); reanchor(); gutter(); refreshHl() // same pass as the fresh-list branch below; dedupe only skips rendering, never the range derivation
}
function proposalComments(live, items) {
  const tops = live.map(th => ({ ...th, replies: (th.replies || []).map(r => ({ ...r })) }))
  const byId = new Map(tops.flatMap(th => [[th.id, th], ...th.replies.map(r => [r.id, r])]))
  for (const item of items) if (item.replaces_id && byId.has(item.replaces_id)) {
    const target = byId.get(item.replaces_id)
    Object.assign(target, { _live: { text: target.text, resolved: !!target.resolved }, _changeId: item.id, _changeUser: item.username })
    if (item.deleted) target._proposedDelete = true
    if (item.text) Object.assign(target, { text: item.text, _proposedEdit: true })
    if (item.resolve != null && !!item.resolve !== !!target.resolved) Object.assign(target, { resolved: item.resolve ? 1 : 0, _proposedResolve: true })
  }
  const fresh = items.filter(item => !item.parent_id && !item.replaces_id).map(item => ({ ...item, replies: [...(item.replies || [])] }))
  for (const th of fresh) byId.set(th.id, th)
  for (const item of items) if (item.parent_id && !item.replaces_id) byId.get(item.parent_id)?.replies.push(item)
  return [...tops, ...fresh]
}
function commentPackage() {
  const s = window.changeSession
  return s && !s.original ? s.package?.id || 'draft' : ''
}
const commentScope = () => mainThreads !== null ? activeFile : '' // the project file whose comments are on screen, '' for the document's
let commentsSeq = 0, commentsShown = 0 // live events, polls and own refreshes overlap: an older answer never wins
async function loadComments(force) {
  const doc = docId, epoch = openN, seq = ++commentsSeq
  if (!doc) return
  const session = window.changeSession, pkg = commentPackage()
  const scoped = threads.filter(th => !th.package_id || th.package_id === pkg)
  if (scoped.length !== threads.length) { threads = scoped; paintBadge() }
  const url = `/api/docs/${doc}/comments`, scope = commentScope(), asked = scope ? 'path=' + encodeURIComponent(scope) : ''
  const liveRequest = api('GET', asked ? url + '?' + asked : url)
  const [live, proposed] = await Promise.all([
    pkg === 'draft' ? liveRequest.catch(() => ({ comments: scoped.filter(th => !th.package_id) })) : liveRequest,
    pkg === 'draft' ? (session.draftComments || []).filter(th => (th.path || '') === scope && (scope || th.doc_id === doc))
      : pkg ? api('GET', `${url}?package_id=${encodeURIComponent(pkg)}${asked && '&' + asked}`).then(data => [...data.comments, ...(data.changes || [])]) : [],
  ])
  if (doc !== docId || epoch !== openN || session !== window.changeSession || pkg !== commentPackage() || scope !== commentScope()) return
  const paintPop = () => {
    const draft = [...$('pop').querySelectorAll('input,textarea,[data-comment-input]')].some(i => i.value.trim())
    if (popAnchor != null && !draft && (force || !$('pop').contains(document.activeElement))) renderPop()
  }
  if (seq < commentsShown) { if (force) paintPop(); return }
  commentsShown = seq
  const combined = proposalComments(live.comments, proposed)
  const s = (pkg ? pkg + ':' : '') + JSON.stringify(combined)
  if (s === lastC) { repaintCommentRanges(); if (force) paintPop(); return } // poll: nothing new, keep inputs untouched - but re-derive ranges the first sync skipped; an own action still repaints the card a parallel live event left stale
  const prevById = new Map(threads.map(th => [th.id, th]))
  lastC = s; threads = combined
  for (const th of threads) {
    const docLen = (!th.package_id && window.sourceNotes?.() ? window.sourceNotes().base || '' : !th.package_id && ((activeFile && !scope) || window.suggestionDraft || session) ? shadow : getT()).length
    th.anchor = Math.max(1, +th.anchor || 1) // heal legacy anchor 0 -> 1
    const prev = prevById.get(th.id)
    if (prev && !th.suggestion_status && th.quote === prev.quote && th.anchor_quote === prev.anchor_quote) {
      if (prev._deleted) { th._deleted = true; th.a = th.b = null }
      else if (prev.a != null && prev.b != null && prev.b >= prev.a && prev.b <= docLen) { th.a = prev.a; th.b = prev.b }
    }
  }
  if (!activeFile || scope) { initRanges(); reanchor(); gutter(); refreshHl() } // file tab: do not touch main anchors
  paintBadge()
  paintPop()
}
function fadeEdges(list, scroll = 0) { // a list scrolling inside its popover fades out where more follows
  const paint = () => {
    list.classList.toggle('moreAbove', list.scrollTop > 1)
    list.classList.toggle('moreBelow', list.scrollHeight - list.clientHeight - list.scrollTop > 1)
  }
  list.classList.add('scrollFade')
  list.scrollTop = scroll
  list.onscroll = paint
  new ResizeObserver(paint).observe(list) // the popover gets its height only after the first paint
}
let cListFilter = 'open'
function paintBadge() { // show badge whenever the document has comments (open or resolved)
  const b = $('cBadge'), visible = threads.filter(x => !x._deleted), open = visible.filter(x => !x.resolved)
  if (!docId || !visible.length) {
    b.style.display = 'none'; b.setAttribute('aria-expanded', 'false')
    if ($('commentsPop')) $('commentsPop').style.display = 'none'
    return
  }
  b.style.display = ''
  b.classList.toggle('done', !open.length)
  const cn = open.length, cnt = cn > 99 ? '99+' : String(cn)
  b.innerHTML = '<svg width="20" height="18" viewBox="0 0 22 20" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5.75 3h10.5a3 3 0 0 1 3 3v5.5a3 3 0 0 1-3 3H10l-4 3v-3h-.25a3 3 0 0 1-3-3V6a3 3 0 0 1 3-3z"/>' + (cn ? `<text x="11" y="8.3"${cn > 99 ? ' class="cWide"' : ''}>${cnt}</text>` : '') + '</svg>'
  b.title = open.length ? t('comments.openBadge', { n: open.length }) : t('comments.resolvedBadge', { n: visible.length }) // the count meaning stays in the tooltip
  const cp = $('commentsPop')
  if (cp && cp.style.display !== 'none' && !cp.contains(document.activeElement)) renderCommentsList()
}
function renderCommentsList() {
  const p = $('commentsPop')
  if (!p) return
  const scroll = p.querySelector('.cList')?.scrollTop
  p.replaceChildren()
  const visible = threads.filter(x => !x._deleted)
  const top = el('div', 'sTop')
  const close = icoBtn(null, ICO_X); close.title = t('common.close'); close.setAttribute('aria-label', close.title)
  close.onclick = e => { e.stopPropagation(); hidePops() }
  const openN = visible.filter(x => !x.resolved).length
  const status = el('button', 'reviewStatus'); status.type = 'button'
  status.setAttribute('aria-haspopup', 'menu'); status.setAttribute('aria-expanded', 'false')
  threadStatusMenu(status, cListFilter, openN, visible.length, key => { cListFilter = key; renderCommentsList(); p.querySelector('.reviewStatus').focus() })
  top.append(el('b', null, t('comments.listTitle')), status, close); p.appendChild(top)
  const shown = visible
    .filter(x => cListFilter === 'all' || (cListFilter === 'open' ? !x.resolved : !!x.resolved))
    .sort((a, b) => (a.anchor - b.anchor) || String(a.created_at || '').localeCompare(String(b.created_at || '')))
  if (!shown.length) { p.appendChild(el('div', 'histEmpty', t('comments.emptyFilter'))); return }
  const list = el('div', 'cList')
  for (const th of shown) list.append(commentRow(th, () => { pinPop('commentsPop'); hidePops(true); jumpThread(th) }))
  p.appendChild(list)
  fadeEdges(list, scroll)
  highlightReviewThread()
}
$('cBadge').onclick = e => {
  e.stopPropagation()
  if (showPop('commentsPop')) {
    if (cListFilter === 'open' && !threads.some(x => !x.resolved)) cListFilter = 'all'
    renderCommentsList()
  }
}
$('eBadge').onclick = showErrList
function reanchor() { // keep live ranges on edits; deleted quotes never resurrect onto unrelated text
  if (!threads.length || !docId || !ytext || (activeFile && mainThreads === null) || window.suggestionDraft || window.changeSession) return // file tab: anchors belong to main
  const t = getT()
  let moved = !!initRanges() // capture whether first sync just derived ranges so highlights always paint after reload
  for (const th of threads) {
    const before = th.a + '|' + th.b
    const quote = th.anchor_quote ?? th.quote
    if (th.suggestion_status === 'pending') continue // placed by initRanges, moved by mapThreads
    if (quote) {
      if (th.a != null && th.b != null && th.b > th.a) { // live mapped range: keep it across edits instead of exploding to the whole line
        const line = t.slice(0, Math.min(th.a, t.length)).split('\n').length
        if (line !== th.anchor) { th.anchor = line; moved = true; dirtyAnchor(th) }
      } else if (!th.anchor_range || !resolveCommentRange(th.anchor_range)) {
        const i = exactQuotePos(t, quote, th.anchor)
        if (i >= 0) {
          th.a = i; th.b = Math.min(t.length, i + quote.length); th._deleted = false
          const line = t.slice(0, i).split('\n').length
          if (line !== th.anchor) { th.anchor = line; moved = true; dirtyAnchor(th) }
        } else {
          th.a = th.b = null
        }
      }
    } else { // quoteless comment: anchored to its line
      th.a = th.b = null
      if (t && th.anchor <= t.split('\n').length) {
        const a = posOfLine(t, th.anchor)
        th.a = a; th.b = a + t.slice(a).split('\n')[0].length
      }
    }
    if (th.a + '|' + th.b !== before) moved = true // first real sync after empty load, or unmarking: paint at once
  }
  if (moved) { // refresh icon at once, not only on save
    gutter(); refreshHl()
    if (popAnchor != null) movePop()
  }
}
async function jumpThread(t) {
  const id = docId, epoch = openN
  const where = t.path || ''
  if (activeFile !== where) await switchTab(where) // jump lives in main, not in file tab (a module comment: in its file)
  if (id !== docId || epoch !== openN || activeFile !== where) return
  const doc = getT()
  let { from: a, to: b } = threadEditorRange(t)
  if (b < a) b = a
  b = Math.min(doc.length, b)
  if (window.bibShowAt && bibShown() && !bibShowAt(a, b)) bibSwitch.click() // between the sources: only the text has this line
  cm.dispatch({ selection: { anchor: a }, // only the caret, like a click on the mark: selected words would be typed over once the card closes
    effects: EditorView.scrollIntoView(b, { y: 'center' }) })
  cm.focus()
  openThreadCard(cm.state.doc.lineAt(a).number, t)
  $('pop').focus({ preventScroll: true })
}
function openThreadCard(line, th) { // a proposal session shows a line's changes and threads in one card
  const s = window.changeSession
  if (window.openBibNote && th.a != null && bibShown() && !bibCm) return openBibNote(th)
  if (s && !s.original && th.a != null) openSessionLine(line, 't:' + th.id)
  else openPop(line, false, null, th.id)
}
async function refresh(focusId) {
  const doc = docId, epoch = openN
  await loadComments(true)
  if (doc !== docId || epoch !== openN) return
  if (popAnchor != null && focusId) document.getElementById(focusId)?.focus()
}
function updCNewTip() {
  const m = cm.state.selection.main
  const tip = m && !m.empty ? t('comments.tipYes') : t('comments.tipNo')
  $('cNew').title = tip; $('cNew').setAttribute('aria-label', tip)
}
$('cNew').onclick = () => {
  if (paperSel && paperMayComment()) paperComment() // text selected on the paper
  else commentSelection()
}
function commentSelection() { // on the text selected in the editor, else on the cursor's line
  if (!docId || (activeFile && mainThreads === null) || commentsReadOnly()) return
  const m = cm.state.selection.main // anchor at selection start so multi-line comments sit on their opening line
  openPop(lineOf(m.from), true)
}

const ICO_MORE = svgI('<circle cx="3" cy="8" r=".7"/><circle cx="8" cy="8" r=".7"/><circle cx="13" cy="8" r=".7"/>')

addEventListener('resize', () => { popLayoutTries = 0; if (popAnchor != null) movePop() })
new ResizeObserver(() => { popLayoutTries = 0; if (popAnchor != null) requestAnimationFrame(movePop) }).observe($('editWrap'))
