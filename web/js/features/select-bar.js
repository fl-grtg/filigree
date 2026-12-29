// --- The bar at the text selected in the editor: copy, comment (the paper has the same one, js/features/paper-select.js) ---
const SEL_BAR_WAIT = 250 // a selection made with the keys has to rest first
const selBar = el('div', 'pvBar')
let selBarT = 0, selBarRaf = 0, selPressed = false
selBar.id = 'selBar'; selBar.hidden = true
selBar.setAttribute('role', 'toolbar'); selBar.setAttribute('aria-label', t('sources.selection')); selBar.dataset.i18nAria = 'sources.selection'
selBar.onpointerdown = selBar.onmousedown = e => { e.preventDefault(); e.stopPropagation() } // keeps the selection
for (const [id, icon, key, run] of [
  ['selCopy', ICO_DUP, 'common.copy', () => { const { from, to } = cm.state.selection.main; copyPlain(cm.state.sliceDoc(from, to)) }],
  ['selComment', ICO_COMMENT, 'comments.newAria', () => { selBarHide(); commentSelection() }],
]) {
  const button = el('button', 'ibtn'), label = el('span', null, t(key))
  button.type = 'button'; button.id = id; label.dataset.i18n = key
  button.innerHTML = icon
  button.append(label)
  button.onclick = run
  selBar.append(button)
}
$('cmWrap').append(selBar)

const selMayComment = () => { const b = $('cNew'); return !!docId && !tplName && b.style.display !== 'none' && !b.classList.contains('type-hidden') && !commentsReadOnly() }
function selBarHide() { clearTimeout(selBarT); selBar.hidden = true }
function selBarSoon(wait) { clearTimeout(selBarT); selBarT = setTimeout(() => { if (selPressed) return; selBar.hidden = false; selBarPlace() }, wait) }
function selBarUpdate(u) { // only for a selection someone makes, not for the fields of a snippet or a jump
  if (u.docChanged && !applying) return selBarHide()
  if (u.docChanged) return void (selBar.hidden || selBarPaint()) // a collaborator's edit
  if (u.selectionSet) {
    selBarHide()
    if (!u.state.selection.main.empty && u.transactions.some(tr => tr.isUserEvent('select'))) selBarSoon(SEL_BAR_WAIT)
  } else if (u.focusChanged && !u.view.hasFocus && document.hasFocus()) setTimeout(() => { if (!cm.hasFocus && !selBar.contains(document.activeElement)) selBarHide() }, 0)
}
function selBarPaint() { cancelAnimationFrame(selBarRaf); selBarRaf = requestAnimationFrame(selBarPlace) }
function selBarPlace() {
  if (selBar.hidden) return
  const { from, to, empty } = cm.state.selection.main
  if (empty || !cm.dom.getClientRects().length) return selBarHide()
  selBar.lastChild.hidden = !selMayComment()
  const host = $('cmWrap').getBoundingClientRect(), view = cm.scrollDOM.getBoundingClientRect(), gap = 8
  const a = cm.coordsAtPos(from, 1), b = cm.coordsAtPos(to, -1), w = selBar.offsetWidth, h = selBar.offsetHeight // null: that end is not drawn, so far outside
  const lo = ($('find').hidden ? view.top : $('find').getBoundingClientRect().bottom) + 2, hi = view.bottom - gap
  const away = a ? a.top > view.bottom : from > cm.viewport.to, past = b ? b.bottom < view.top : to < cm.viewport.from
  selBar.style.visibility = away || past ? 'hidden' : ''
  if (away || past) return // scrolled out of view: it comes back with the text
  const touch = document.documentElement.classList.contains('touch-input') // a phone's own menu sits above the text
  const above = a ? a.top - h - gap : -Infinity, below = b ? b.bottom + (touch ? 26 : gap) : Infinity
  const y = !touch && above >= lo ? above : below + h <= hi && below >= lo ? below : above >= lo ? Math.min(above, hi - h) : lo + gap
  const x = !a ? view.left + view.width / 2 : b && Math.abs(a.top - b.top) < 4 ? (a.left + b.right) / 2 : a.left + w / 2
  selBar.style.left = Math.max(gap, Math.min(x - w / 2 - host.left, host.width - w - gap)) + 'px'
  selBar.style.top = y - host.top + 'px'
}
$('cmWrap').addEventListener('pointerdown', e => { if (e.pointerType === 'mouse' && e.button === 0 && !selBar.contains(e.target)) { selPressed = true; selBarHide() } }, true)
for (const type of ['pointerup', 'pointercancel']) addEventListener(type, () => {
  if (!selPressed) return
  selPressed = false
  if (!cm.state.selection.main.empty) selBarSoon(0)
}, true)
cm.contentDOM.addEventListener('keydown', e => { if (e.key === 'Escape') selBarHide() })
cm.scrollDOM.addEventListener('scroll', selBarPaint, { passive: true })
new ResizeObserver(selBarPaint).observe($('cmWrap'))
