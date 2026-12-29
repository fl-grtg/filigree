// --- Formatting toolbar (UI layer over the editor; acts on the main selection only) ---
function fmtWrap(a, b = a) {
  const st = cm.state, doc = st.doc, { from, to } = st.selection.main
  const before = doc.sliceString(Math.max(0, from - a.length), from), after = doc.sliceString(to, Math.min(doc.length, to + b.length))
  if (before === a && after === b && (from !== to || a !== b || doc.sliceString(0, from - a.length).split(a).length % 2 === 1)) { // already wrapped: unwrap (collapsed caret only for an own empty pair: even marker count left of it; a closer|opener boundary of two spans must wrap instead, unwrapping would fuse them)
    cm.dispatch({ changes: [{ from: from - a.length, to: from }, { from: to, to: to + b.length }], selection: { anchor: from - a.length, head: to - a.length }, userEvent: 'input' })
    return
  }
  cm.dispatch({
    changes: [{ from, insert: a }, { from: to, insert: b }],
    selection: from === to ? { anchor: from + a.length } : { anchor: from + a.length, head: to + a.length }, userEvent: 'input',
  })
}
function fmtLines(prefixRe, makePrefix) { // per-line prefix: heading / lists
  const st = cm.state, doc = st.doc, { from, to } = st.selection.main
  const first = doc.lineAt(from).number
  let last = doc.lineAt(to).number
  if (to > from && doc.line(last).from === to) last-- // selection ends at start of next line: not included
  const lines = []
  for (let n = first; n <= last; n++) lines.push(doc.line(n))
  const next = makePrefix(lines)
  const oldLens = lines.map(l => { const m = prefixRe.exec(l.text); return m ? m[0].length : 0 })
  const deltas = oldLens.map(old => next.length - old)
  const total = deltas.reduce((a, b) => a + b, 0)
  const prevBeforeLast = deltas.slice(0, -1).reduce((a, b) => a + b, 0)
  const firstStart = lines[0].from, lastStart = lines[lines.length - 1].from
  const anchor = from <= firstStart + oldLens[0] ? firstStart + next.length : from + deltas[0]
  const headPos = to <= lastStart + oldLens[oldLens.length - 1]
    ? lastStart + prevBeforeLast + next.length
    : to + total
  cm.dispatch({
    changes: lines.map((l, i) => ({ from: l.from, to: l.from + oldLens[i], insert: next })),
    selection: to === from ? { anchor } : { anchor, head: headPos },
    userEvent: 'input',
  })
}
// The strong, emph, ... around the whole selection: { from, to, open, close }, the last two are the lengths of its markers.
const FMT_NODES = { Strong: 'bold', Emph: 'italic', Equation: 'math', Raw: 'code' }
function fmtSpans(state) {
  const { from, to } = state.selection.main, out = {}
  for (let n = CMV.syntaxTree(state).resolveInner(from, 1); n; n = n.parent) {
    let kind = FMT_NODES[n.name], start = n.from, open = 1
    if (n.name === 'FuncCall' && n.prevSibling?.name === 'Hash') {
      const head = state.sliceDoc(n.from, n.from + 10), args = n.lastChild
      if (head === 'underline[' && args?.firstChild?.name === 'ContentBlock' && args.lastChild.from === args.from) { kind = 'underline'; start--; open = 11 }
    }
    if (!kind || out[kind] || n.to - start <= open || state.sliceDoc(start, start + 1) !== state.sliceDoc(n.to - 1, n.to) && kind !== 'underline') continue // not closed yet
    if (kind === 'code' && n.firstChild.to - n.firstChild.from !== 1) continue // a block of code
    if (from === start && to === n.to || from >= start + open && to <= n.to - 1) out[kind] = { from: start, to: n.to, open, close: 1 }
  }
  return out
}
function fmtUnwrap({ from, to, open, close }) {
  cm.dispatch({ changes: [{ from, to: from + open }, { from: to - close, to }], userEvent: 'input' })
}
function fmtActive(state) { // which buttons describe the text at the cursor
  const on = Object.keys(fmtSpans(state)), line = state.doc.lineAt(state.selection.main.from).text
  if (/^=+ /.test(line)) on.push('heading')
  if (/^- /.test(line)) on.push('bullets')
  if (/^\+ /.test(line)) on.push('numbers')
  return on
}
function fmtApply(kind) {
  if (!/\.typ$/i.test(tplName || tabName(activeFile))) return
  if (!cm.state.facet(EditorView.editable)) return
  const span = /^(bold|italic|underline|math|code)$/.test(kind) && fmtSpans(cm.state)[kind]
  if (span) fmtUnwrap(span)
  else if (kind === 'bold') fmtWrap('*')
  else if (kind === 'italic') fmtWrap('_')
  else if (kind === 'underline') fmtWrap('#underline[', ']')
  else if (kind === 'math') fmtWrap('$')
  else if (kind === 'code') fmtWrap('`')
  else if (kind === 'heading') fmtLines(/^=+ /, ls => { const m = /^(=+) /.exec(ls[0].text), lvl = m ? m[1].length : 0; return lvl >= 3 ? '' : '='.repeat(lvl + 1) + ' ' })
  else if (kind === 'bullets') fmtLines(/^[-+] /, ls => ls.every(l => /^- /.test(l.text)) ? '' : '- ')
  else if (kind === 'numbers') fmtLines(/^[-+] /, ls => ls.every(l => /^\+ /.test(l.text)) ? '' : '+ ')
  else if (kind === 'link') {
    const { from, to } = cm.state.selection.main
    const label = from === to ? 'link' : cm.state.doc.sliceString(from, to), pre = '#link("'
    cm.dispatch({ changes: { from, to, insert: pre + 'https://' + '")[' + label + ']' }, selection: { anchor: from + pre.length, head: from + pre.length + 8 }, userEvent: 'input' })
  }
  cm.focus()
}
document.querySelectorAll('[data-fmt]').forEach(b => {
  b.addEventListener('pointerdown', e => e.preventDefault()) // keep the editor selection on touch and mouse
  b.addEventListener('mousedown', e => e.preventDefault())
  b.onclick = () => fmtApply(b.dataset.fmt)
})
for (const [id, command] of [['undoBtn', undo], ['redoBtn', redo]]) {
  const b = $(id)
  b.addEventListener('pointerdown', e => e.preventDefault())
  b.addEventListener('mousedown', e => e.preventDefault())
  b.onclick = () => { command(cm); cm.focus() }
}
const fmtBtns = [...document.querySelectorAll('[data-fmt]')]
let fmtLastState = ''
function fmtSync() {
  const on = cm.contentDOM.getAttribute('contenteditable') === 'true'
  const uDis = !on || !undoDepth(cm.state), rDis = !on || !redoDepth(cm.state)
  const active = fmtBtns.length && /\.typ$/i.test(tplName || tabName(activeFile)) ? fmtActive(cm.state) : []
  const key = [on, uDis, rDis, active].join('|')
  if (key === fmtLastState) return
  fmtLastState = key
  for (const b of fmtBtns) {
    const lit = active.includes(b.dataset.fmt)
    b.disabled = !on
    b.classList.toggle('on', lit)
    if (b.dataset.fmt !== 'link') b.setAttribute('aria-pressed', String(lit))
  }
  $('undoBtn').disabled = uDis
  $('redoBtn').disabled = rDis
}
new MutationObserver(fmtSync).observe(cm.contentDOM, { attributes: true, attributeFilter: ['contenteditable'] })
fmtSync()
