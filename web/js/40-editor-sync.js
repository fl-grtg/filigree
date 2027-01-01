// --- Editor <-> Y.Text: exact change sets both ways (no whole-doc replace: cursor, selection and undo survive) ---
function diffSpan(old, v) { // common prefix/suffix: fallback when editor and Y drifted apart
  let a = 0; while (a < Math.min(old.length, v.length) && old[a] === v[a]) a++
  let b = 0; while (b < Math.min(old.length - a, v.length - a) && old[old.length - 1 - b] === v[v.length - 1 - b]) b++
  // Splitting a UTF-16 pair makes Yjs replace its retained half with U+FFFD.
  if (a && (old.codePointAt(a - 1) > 0xffff || v.codePointAt(a - 1) > 0xffff)) a--
  if (b && (old.codePointAt(old.length - b - 1) > 0xffff || v.codePointAt(v.length - b - 1) > 0xffff)) b--
  return { a, b }
}
const diffMap = (old, v) => { // position mapper for the diff fallback
  const { a, b } = diffSpan(old, v), d = v.length - old.length
  return (p, end) => p <= a ? p : p >= old.length - b ? p + d : end ? v.length - b : a
}
function commonWords(a, b) { // pairs of equal words, in order (Myers); texts too far apart are aligned piece by piece, so the work stays bounded
  const LIMIT = 512, pairs = []
  let i = 0, j = 0
  while (i < a.length && j < b.length) {
    const n = a.length - i, m = b.length - j, trace = [], far = new Int32Array(2 * LIMIT + 3), mid = LIMIT + 1
    let d = 0, x = 0, y = 0, best
    search: for (; ; d++) {
      trace.push(far.slice(mid - d - 1, mid + d + 2)) // what the round before reached: enough to walk back
      best = -1
      for (let k = -d; k <= d; k += 2) {
        let p = k === -d || (k !== d && far[mid + k - 1] < far[mid + k + 1]) ? far[mid + k + 1] : far[mid + k - 1] + 1
        while (p < n && p - k < m && a[i + p].text === b[j + p - k].text) p++
        far[mid + k] = p
        if (p <= n && p - k <= m && 2 * p - k > best) { best = 2 * p - k; x = p; y = p - k }
        if (p === n && p - k === m) break search
      }
      if (d === LIMIT) break
    }
    const found = [], nextI = i + x, nextJ = j + y
    for (; d >= 0; d--) {
      const before = trace[d], at = k => before[k + d + 1], k = x - y
      const down = k === -d || (k !== d && at(k - 1) < at(k + 1)), start = d ? (down ? at(k + 1) : at(k - 1) + 1) : 0
      while (x > start) { x--; y--; found.push([a[i + x], b[j + y]]) }
      if (down) y--; else x--
    }
    for (const pair of found.reverse()) pairs.push(pair)
    i = nextI; j = nextJ
  }
  return pairs
}
function textChanges(old, v) { // a rewritten text as small changes: what stays is never deleted, so peers' typing and comment anchors in it survive
  const { a, b } = diffSpan(old, v), oldEnd = old.length - b, newEnd = v.length - b, changes = []
  const words = (s, from, to) => Array.from(s.slice(from, to).matchAll(/[\p{L}\p{N}_]+|\n|\S/gu), m => ({ text: m[0], at: from + m.index }))
  let x = a, y = a
  const until = (p, q) => { // between two words that stayed
    const was = old.slice(x, p), now = v.slice(y, q)
    if (was === now) return
    const s = diffSpan(was, now)
    changes.push({ from: x + s.a, to: p - s.b, insert: now.slice(s.a, now.length - s.b) })
  }
  for (const [o, n] of commonWords(words(old, a, oldEnd), words(v, a, newEnd))) { until(o.at, n.at); x = o.at + o.text.length; y = n.at + n.text.length }
  until(oldEnd, newEnd)
  return changes
}
const deltaMap = delta => (p, end) => { // position mapper from a Y delta (start sticks right, end sticks left: inserts before/after stay out)
  let o = 0, n = 0
  for (const d of delta) {
    if (d.retain) { if (p < o + d.retain) return n + (p - o); o += d.retain; n += d.retain }
    else if (d.delete) { if (p < o + d.delete) return n; o += d.delete }
    else if (d.insert != null) { if (p === o && end) return n; n += typeof d.insert === 'string' ? d.insert.length : 1 }
  }
  return n + (p - o)
}
function setYText(v, yd = ydoc, yt = ytext) { // replace Y content with minimal edit (never delete+reinsert everything: keeps peers' work outside the span)
  const old = yt.toString(), { a, b } = diffSpan(old, v)
  if (a + b === old.length && a + b === v.length) return
  yd.transact(() => {
    if (a + b < old.length) yt.delete(a, old.length - a - b)
    if (a + b < v.length) yt.insert(a, v.slice(a, v.length - b))
  }, 'local')
}
function pushLocal(changes, oldLen) {
  if (window.suggestionDraft || window.changeSession || window.sessionEnding) return
  shadow = yPush(ydoc, ytext, shadow, changes, oldLen)
}
function yPush(yd, yt, base, changes, oldLen) { // editor changes -> Y text; base: the text editor and Y shared before this edit
  const now = getT()
  if (changes && yt.length === oldLen && base.length === oldLen && yt.toString() === base) {
    let split = false
    changes.iterChanges((a, b) => {
      if (base.codePointAt(a - 1) > 0xffff || base.codePointAt(b - 1) > 0xffff) split = true
    })
    if (split) { setYText(now, yd, yt); return now }
    yd.transact(() => {
      const delta = [] // one pass over the text: with a search for every edit, a large reformat or its undo freezes the tab
      let at = 0
      changes.iterChanges((from, to, _fb, _tb, ins) => {
        if (from > at) delta.push({ retain: from - at })
        if (to > from) delta.push({ delete: to - from })
        if (ins.length) delta.push({ insert: ins.toString() })
        at = to
      })
      yt.applyDelta(delta)
    }, 'local') // own edits: skip pullRemote via observer (see openDoc)
    if (yt.toString() === now) return now
  }
  setYText(now, yd, yt) // drift: diff fallback
  return now
}
function editorTake(v, old, delta) { // a peer's text into the editor: exact delta when editor and Y agree, else a minimal replace
  applying = true
  try {
    if (delta && getT() !== v && cm.state.doc.length === old.length) { // an accepted proposal may already display the echoed text: keep its selection and scroll
      const changes = []; let pos = 0
      for (const d of delta) {
        if (d.retain) pos += d.retain
        else if (d.delete) { changes.push({ from: pos, to: pos + d.delete }); pos += d.delete }
        else if (typeof d.insert === 'string') changes.push({ from: pos, insert: d.insert })
      }
      cm.dispatch({ changes, annotations: NO_HIST })
    }
    if (getT() !== v) { // drift fallback: minimal replace, selection mapped by hand
      const sel = cm.state.selection.main, cur = getT(), { a, b } = diffSpan(cur, v), m = diffMap(cur, v)
      cm.dispatch({ changes: { from: a, to: cur.length - b, insert: v.slice(a, v.length - b) }, annotations: NO_HIST,
        selection: { anchor: Math.min(m(sel.anchor, false), v.length), head: Math.min(m(sel.head, true), v.length) } })
    }
  } finally { applying = false }
}
function pullRemote(ev) {
  const v = ytext.toString()
  synced = true // server text arrived: saves now write real content
  if (v === shadow) return
  const old = shadow, delta = ev && ev.delta
  queueContentRefresh() // a peer's edit changes the counts too
  const map = delta ? deltaMap(delta) : diffMap(old, v)
  const ranges = fn => {
    if (!delta) {
      const { a, b } = diffSpan(old, v)
      fn(a, old.length - b, a, v.length - b)
      return
    }
    let a = 0, b = 0, from = 0, to = 0
    for (const d of delta) {
      if (d.retain) {
        fn(from, a, to, b)
        from = a += d.retain
        to = b += d.retain
      } else if (d.delete) a += d.delete
      else if (typeof d.insert === 'string') b += d.insert.length
    }
    fn(from, a, to, b)
  }
  shadow = v
  if (window.suggestionDraft || window.changeSession) {
    if (window.changeSession) sessionRemote(old, v, delta)
    withMainThreads(() => { if (threads.length) mapThreads(map, false, old.length, ranges) }) // a main-room delta only moves the document's comments
    refreshHl(); queueRender()
    return
  }
  if (activeFile) { // file tab open: buffer main only, editor shows file
    withMainThreads(() => { if (threads.length) mapThreads(map, false, old.length, ranges) })
    queueRender()
    return
  }
  editorTake(v, old, delta)
  if (threads.length) mapThreads(map, true, old.length, ranges)
  reanchor()
  paintOutline()
  scrollApplyEditor() // first sync of an opened doc: restore its saved editor spot
  queueRender()
}
