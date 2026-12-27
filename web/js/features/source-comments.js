// Comments on a source. Each stands at a line of the .bib file and shows at the part of the details that line holds.
const BIB_BOXES = ['.bibPart', '.bibTitle', '.bibNames'].join()
const bibNoteMay = () => mainThreads !== null && !commentsReadOnly()
// While one suggests changes, the comments on the open project file are those of the project and those of the proposal.
let bibNotesOf = '' // the file whose comments the session shows
const sourceNotes = () => window.changeSession && mainThreads !== null ? window.changeSession.files.get(sessionKey(sessionCurrent())) || null : null
function sessionNotes() { // called with each tab a session shows
  const path = window.changeSession && activeFile && TEXT_EXT.test(activeFile) && fileCommentsOk() ? activeFile : ''
  if (!path) { if (bibNotesOf) leaveFileComments() } else if (path !== bibNotesOf || mainThreads === null) enterFileComments(); else loadComments().catch(() => {})
  bibNotesOf = path
  $('cNew').style.display = (!activeFile || mainThreads !== null) && !openedTrashed ? '' : 'none' // the tab before may have been one without comments
}
function sourceNoteRange(range, back = false) { // between the text of the file and that of the proposal
  const file = sourceNotes()
  if (!file?.delta || window.changeSession.original) return range
  const map = back ? file.delta.invertedDesc : file.delta, at = (pos, side) => map.mapPos(Math.max(0, Math.min(pos, map.length)), side)
  const from = at(range.from, 1)
  return { from, to: Math.max(from, at(range.to, -1)) }
}
Object.assign(window, { sourceNotes, sourceNoteRange, sessionNotes, leaveSourceNotes() { if (bibNotesOf) { bibNotesOf = ''; leaveFileComments() } } })
const bibFieldAt = (entry, from, to) => entry.fields.find(f => f.from <= to && from <= f.to) || null
function bibNodeOf(entry, field) { // where the details show it
  const pieces = [...bibPanel.querySelectorAll('.bibSheet .bibPiece')], key = bibPanel.querySelector('.bibKey .bibPiece')
  return (field ? pieces.find(p => p.dataset.field && bibAliasKey(p.dataset.field) === bibAliasKey(field.name)) : key) || bibPanel.querySelector('.bibTitle .bibPiece') || bibPanel.querySelector('.bibCm')
}
function bibNoteAt(from, to) { // null unless the details of the source at this place are on screen
  if (!bibShown() || bibPanel.hidden) return null
  const entry = parseBib(getT())[bibSelected]
  return entry && from <= entry.to && to >= entry.from ? bibCm?.lineAt(from) || bibNodeOf(entry, bibFieldAt(entry, from, to)) : null
}
function bibNoteName() { // what the card is about, instead of a line number nobody sees
  const th = threads.find(x => String(x.id) === popThreadId), s = cm.state.selection.main, range = th ? threadEditorRange(th) : s
  const node = bibNoteAt(range.from, range.to), entry = node && parseBib(getT())[bibSelected]
  const name = node && bibFieldAt(entry, range.from, range.to)?.name
  return node?.dataset.empty || bibLabels.get(name) || name || ''
}
function bibShowAt(from, to) { // the source a comment belongs to; false: the place lies outside of all of them
  const at = parseBib(getT()).findIndex(e => from < e.to && to >= e.from)
  if (at < 0) return false
  if (at !== bibSelected) { bibSelected = at; bibPicked.set(activeFile, at); bibSource = null; paintBib(); paintTabs(); if (srcOn) paintSources() }
  return true
}
function paintBibNotes() { // after any change of the comments or the details
  if (bibPanel.hidden || !bibShown()) return
  paintBibBar(); paintBibMarks()
}
function bibWhole(entry, node) { // the place in the file that a piece shows, without its brackets
  const name = node?.dataset.field, field = name && entry.fields.find(f => bibAliasKey(f.name) === bibAliasKey(name))
  if (!field) return name ? null : { from: entry.keyFrom ?? entry.from, to: entry.keyTo ?? entry.from }
  const edge = /^[{"]/.test(getT()[field.from]) ? 1 : 0
  return { from: field.from + edge, to: field.to - edge }
}
const bibIsPeople = node => /^(author|editor)$/.test(node.dataset.field)
function bibPersons(raw, text) { // each name's place in the file and in what one reads
  let a = 0, b = 0
  return bibPeople(raw).list.flatMap(p => {
    const from = raw.indexOf(p.raw, a), at = text.indexOf(p.text, b)
    if (from < 0 || at < 0) return []
    a = from + p.raw.length; b = at + p.text.length
    return [{ from, to: a, at, end: b }]
  })
}
function bibReads(entry, node, from, to) { // the words of a piece that stand at this place: offsets in what it shows, all of it when they read differently
  const all = bibWhole(entry, node), text = node.textContent, whole = { from: 0, to: text.length }
  if (!all) return whole
  const raw = getT().slice(all.from, all.to), a = Math.max(from, all.from) - all.from, b = Math.min(to, all.to) - all.from
  if (a >= b || !a && b === raw.length) return whole
  if (raw === text) return { from: a, to: b }
  const some = bibIsPeople(node) ? bibPersons(raw, text).filter(p => p.from < b && p.to > a) : []
  if (some.length) return { from: some[0].at, to: some.at(-1).end }
  const part = raw.slice(a, b)
  for (const reads of [part, srcPlain(part)]) { const at = reads ? text.indexOf(reads) : -1; if (at >= 0) return { from: at, to: at + reads.length } }
  return whole
}
function bibPlace(entry, node, mark) { // and back: where the file has the words one marked
  const all = bibWhole(entry, node)
  if (!all || !mark) return all
  const raw = getT().slice(all.from, all.to)
  if (bibIsPeople(node) && (mark.from === mark.to || raw !== mark.text)) { // whole names: those marked, or the one the cursor is in
    const now = raw === mark.text, some = bibPersons(raw, now ? bibNames(bibPeople(raw)) : mark.text).filter(p => now ? p.from <= mark.to && p.to >= mark.from : mark.from === mark.to ? p.at <= mark.to && p.end >= mark.from : p.at < mark.to && p.end > mark.from)
    return some.length ? { from: all.from + some[0].from, to: all.from + some.at(-1).to } : all
  }
  let { from, to } = mark // without the blanks and brackets at its ends
  while (from < to && /[\s{}]/.test(mark.text[from])) from++
  while (to > from && /[\s{}]/.test(mark.text[to - 1])) to--
  if (from === to) return all
  const said = mark.text.slice(from, to)
  if (raw === mark.text) return { from: all.from + from, to: all.from + to }
  const at = raw.indexOf(said)
  return at < 0 ? all : { from: all.from + at, to: all.from + at + said.length }
}
// Where two texts differ: { a, b } in the old one, { from, to } in the new one. Compared by words, then without the letters that stayed.
function bibHunks(old, now) {
  if (old === now) return []
  const words = text => text.match(/[\p{L}\p{N}]+|\s+|[^\p{L}\p{N}\s]/gu) || [], a = words(old), b = words(now), n = b.length + 1, out = []
  if (a.length * b.length > 1e6) { const s = diffSpan(old, now); return [{ a: s.a, b: old.length - s.b, from: s.a, to: now.length - s.b }] }
  const same = new Uint16Array((a.length + 1) * n)
  for (let i = a.length - 1; i >= 0; i--) for (let j = b.length - 1; j >= 0; j--) same[i * n + j] = a[i] === b[j] ? same[(i + 1) * n + j + 1] + 1 : Math.max(same[(i + 1) * n + j], same[i * n + j + 1])
  let i = 0, j = 0, x = 0, y = 0
  while (i < a.length || j < b.length) {
    if (i < a.length && j < b.length && a[i] === b[j]) { x += a[i++].length; y += b[j++].length; continue }
    const last = out.at(-1), hunk = last && last.b < x && !old.slice(last.b, x).trim() ? last : { a: x, from: y } // over a blank between two changed words
    while ((i < a.length || j < b.length) && !(i < a.length && j < b.length && a[i] === b[j])) {
      if (j < b.length && (i === a.length || same[i * n + j + 1] >= same[(i + 1) * n + j])) y += b[j++].length; else x += a[i++].length
    }
    hunk.b = x; hunk.to = y
    if (hunk !== last) out.push(hunk)
  }
  return out.map(h => { const s = diffSpan(old.slice(h.a, h.b), now.slice(h.from, h.to)); return { a: h.a + s.a, b: h.b - s.b, from: h.from + s.a, to: h.to - s.b } })
}
function bibDiff(old, now) { // the places to mark in the new text; what is only gone marks the word beside it
  return bibHunks(old, now).flatMap(({ from, to }) => {
    if (from < to) return [{ from, to }]
    const words = [...now.matchAll(/[\p{L}\p{N}]+/gu)].map(m => ({ from: m.index, to: m.index + m[0].length })), near = words.find(w => w.to >= from) || words.at(-1)
    return near ? [near] : []
  })
}
const bibNamesOf = raw => bibPeople(raw).list.map(p => p.text)
function bibTurnedNames(old, now) { // people are compared as people: a new one moves the 'and', which is no change of the others
  const was = bibNamesOf(old), is = bibNamesOf(now)
  return { was, is, gone: was.filter(n => !is.includes(n)), come: is.filter(n => !was.includes(n)) }
}
function bibDiffNames(old, now, text) {
  const { was, is, gone, come } = bibTurnedNames(old, now), all = bibPersons(now, text), of = i => ({ from: all[i].at, to: all[i].end })
  if (all.length !== is.length || !is.length) return bibDiff(bibNames(bibPeople(old)), text)
  if (gone.length === 1 && come.length === 1) { const { from } = of(is.indexOf(come[0])); return bibDiff(gone[0], come[0]).map(r => ({ from: from + r.from, to: from + r.to })) }
  if (come.length) return come.map(name => of(is.indexOf(name)))
  if (gone.length) return [of(Math.min(was.indexOf(gone[0]), is.length - 1))]
  return is.flatMap((name, i) => name === was[i] ? [] : [of(i)])
}
function bibTurned(name, old, now) { // what went and what came, without what stayed
  if (/^(author|editor)$/.test(name)) {
    const { gone, come } = bibTurnedNames(old, now)
    if (gone.length === 1 && come.length === 1) return bibTurned('', gone[0], come[0])
    if (gone.length || come.length) return [gone.join(', '), come.join(', ')]
  }
  if (name[0] === '$' || !now || !old) return [old, now]
  const hunks = bibHunks(old, now), said = (text, a, b) => hunks.map(h => text.slice(h[a], h[b]).trim()).filter(Boolean).join(' … '), out = [said(old, 'a', 'b'), said(now, 'from', 'to')]
  return out.some(Boolean) ? out : [old, now]
}
let bibSpots = [] // what one can hover and click: { range or box, th or node }
const bibParts = () => { const kind = bibPanel.querySelector('.bibSheet .bibKind'); return [...bibPanel.querySelectorAll('.bibSheet .bibPiece'), ...kind ? [kind] : []] }
const bibBoxOf = node => node.closest(BIB_BOXES) || node
const bibNameOf = node => node.matches('.bibKind') ? '$type' : node.dataset.field || '$key'
function paintBibMarks() { // the words that carry a comment or that a proposal changes, as in the text; also while one types
  const entry = bibShown() && !bibPanel.hidden && parseBib(getT())[bibSelected]
  bibSpots = []
  if (!entry) return bibTipHide()
  queueMicrotask(bibOverAgain)
  const open = threads.filter(th => !th.resolved && !th._deleted && th.a != null).map(th => ({ ...threadEditorRange(th), th })), now = cm.state.selection.main
  if (popFresh && popAnchor != null && !now.empty) open.push({ from: now.from, to: now.to, th: null }) // the one being written
  const here = open.filter(r => r.from < entry.to && r.to > entry.from), file = bibProposalFile(), old = bibBefore(entry)
  if (bibCm) return bibCm.notes(here, file ? old ? (file.base || '').slice(old.from, old.to) : '' : null)
  const notes = [], changes = []
  const spot = (list, node, at, about) => {
    const words = node.firstChild
    if (words?.nodeType !== 3) return
    const range = new Range()
    range.setStart(words, Math.min(at.from, words.length)); range.setEnd(words, Math.min(at.to, words.length)); list.push(range); bibSpots.push({ range, ...about })
  }
  for (const r of here) { const node = bibNodeOf(entry, bibFieldAt(entry, r.from, r.to)); if (node) spot(notes, node, bibReads(entry, node, r.from, r.to), { th: r.th }) }
  for (const node of bibParts()) {
    const name = bibNameOf(node), box = bibBoxOf(node), was = !file ? null : !old ? '' : name === '$type' ? old.type : name === '$key' ? old.key : old.fields.find(f => bibAliasKey(f.name) === bibAliasKey(name))?.value || ''
    const reads = was == null ? null : name === '$type' ? bibKindName(was) : node === bibHeld() && !node.bibReading ? was : node.bibShow(was), plain = reads === node.textContent, mine = name[0] === '$' ? was : entry.fields.find(f => bibAliasKey(f.name) === bibAliasKey(name))?.value || ''
    const changed = reads != null && (!plain || node !== bibHeld() && mine !== was)
    box.classList.toggle('bib-proposed', changed)
    if (!changed) continue
    if (plain) spot(changes, node, { from: 0, to: node.textContent.length }, { node, was, now: mine }) // it reads the same, but is written differently
    else if (name === '$type' || !node.textContent) bibSpots.push({ box, node, was: reads })
    else {
      const people = /^(author|editor)$/.test(name) && was && (node !== bibHeld() || node.bibReading) ? [was, mine] : null
      for (const at of people ? bibDiffNames(...people, node.textContent) : bibDiff(reads, node.textContent)) spot(changes, node, at, { node, was: reads, people })
    }
  }
  if (!window.CSS?.highlights) return
  CSS.highlights.set('bib-note', new Highlight(...notes)); CSS.highlights.set('bib-change', new Highlight(...changes))
}
function openBibChange(node, focus = null) { // the card of what a proposal changes here: accept, reject, discard
  const file = bibProposalFile(), entry = parseBib(getT())[bibSelected], box = bibBoxOf(node), field = bibNameOf(node)
  if (!file || !entry) return false
  const name = field[0] === '$' ? field : (entry.fields.find(f => bibAliasKey(f.name) === bibAliasKey(field)) || bibBefore(entry)?.fields.find(f => bibAliasKey(f.name) === bibAliasKey(field)))?.name
  const state = name && sessionBibField(file, { entry: bibSelected, name })
  if (!state || state.ambiguous || (state.before?.value || '') === (state.after?.value || '')) return false
  box.dataset.label = field === '$type' ? t('editor.entryType') : node.dataset.empty || ''
  openSessionField(state.after?.from, state.after?.to, box, state.before, null, { entry: bibSelected, name }, focus)
  return $('pop').style.display !== 'none'
}
function openBibNote(th) { // where the proposal changes the part as well, the arrows of the card lead there
  const { from, to } = threadEditorRange(th), node = !bibCm && bibNoteAt(from, to)
  cm.dispatch({ selection: { anchor: from } })
  if (bibCm) return openThreadCard(lineOf(from), th)
  if (!node?.matches('.bibPiece, .bibKind') || !openBibChange(node, 't:' + th.id)) openPop(lineOf(from), false, null, th.id)
}

// Hovering marked words shows what is said there, a click opens the card.
let bibTip = null, bibTipTimer = 0, bibOver = null, bibPointer = null
function bibTipHide() { clearTimeout(bibTipTimer); bibTip?.remove(); bibTip = bibOver = null; for (const name of ['bib-note-over', 'bib-change-over']) window.CSS?.highlights?.delete(name); bibPanel.classList.remove('overMark') }
function bibSpotAt(e) {
  const inside = r => e.clientX >= r.left && e.clientX <= r.right && e.clientY >= r.top && e.clientY <= r.bottom
  if (bibCm) return bibCm.spotAt(e.target)
  const here = bibSpots.filter(s => s.box ? s.box.contains(e.target) : [...s.range.getClientRects()].some(inside))
  return here.find(s => !s.th) || here[0] || null // a change lies inside of what a comment is about
}
const bibSame = (a, b) => a?.th ? a.th.id === b?.th?.id : a?.node === b?.node && a?.box === b?.box
function bibOverAgain() { // after a repaint: the hint stays while the pointer is still on the same words
  if (!bibOver) return
  const spot = bibPointer.target.isConnected && bibSpotAt(bibPointer)
  if (!spot || !bibSame(bibOver, spot)) return bibTipHide()
  bibOver = spot; bibLight(spot)
}
function bibLight(spot) {
  const all = bibSpots.filter(s => s.range && bibSame(s, spot)).map(s => s.range)
  if (!all.length || !window.CSS?.highlights) return
  const on = new Highlight(...all)
  on.priority = 1; CSS.highlights.set(spot.th ? 'bib-note-over' : 'bib-change-over', on)
}
bibPanel.addEventListener('pointermove', e => {
  bibPointer = { clientX: e.clientX, clientY: e.clientY, target: e.target }
  if (e.pointerType === 'touch' || e.buttons) return
  const spot = bibSpotAt(e)
  if (!spot) return bibOver && bibTipHide()
  if (bibOver && bibSame(bibOver, spot)) return
  bibTipHide(); bibOver = spot; bibPanel.classList.add('overMark')
  bibLight(spot)
  bibTipTimer = setTimeout(() => {
    const spot = bibOver
    const list = spot.th && threads.filter(th => String(th.id) === String(spot.th.id)), tip = list?.length ? commentPreview(list) : spot.was != null ? el('div', 'typ-hover') : null
    if (!tip || $('pop').style.display !== 'none' || spot.range && !spot.range.startContainer.isConnected) return
    if (!spot.th) { const [gone, come] = spot.people ? bibTurned('author', ...spot.people) : bibTurned(bibNameOf(spot.node), spot.was, spot.now ?? spot.node.textContent); if (gone) tip.append(el('s', null, gone), ' '); if (come) tip.append(el('span', 'hvNew', come)); if (!gone && !come) return }
    tip.classList.add('bibTip'); document.body.append(tip); bibTip = tip
    const at = spot.range?.getClientRects()[0] || (spot.box || spot.node).getBoundingClientRect(), up = at.top - tip.offsetHeight - 6
    tip.style.left = Math.max(8, Math.min(at.left, innerWidth - tip.offsetWidth - 8)) + 'px'; tip.style.top = (up > 8 ? up : at.bottom + 6) + 'px'
  }, 300)
})
bibPanel.addEventListener('pointerleave', bibTipHide)
bibPanel.addEventListener('scroll', bibTipHide, true)
bibPanel.addEventListener('click', e => {
  if (!getSelection().isCollapsed || bibCm && !bibCm.view.state.selection.main.empty) return
  const spot = bibSpotAt(e)
  if (!spot || spot.node?.matches('.bibKind')) return // its menu has it
  e.stopPropagation(); bibTipHide()
  spot.th ? openBibNote(spot.th) : spot.change ? spot.change() : spot.node && openBibChange(spot.node)
})
let bibTouched = null, bibMarked = null // the part one was in last, and the words marked there
bibPanel.addEventListener('pointerdown', e => { bibMarked = null; const box = e.target.closest?.(BIB_BOXES); if (box) bibTouched = box.querySelector('.bibPiece') })
document.addEventListener('selectionchange', () => {
  const s = getSelection(), node = s.rangeCount && s.anchorNode?.parentElement?.closest('.bibPiece') || s.anchorNode?.closest?.('.bibPiece')
  if (!node || !bibPanel.contains(node) || !node.contains(s.focusNode)) return
  if (s.isCollapsed && bibHeld() !== node) return
  const r = s.getRangeAt(0), before = new Range()
  before.selectNodeContents(node); before.setEnd(r.startContainer, r.startOffset)
  bibTouched = node; bibMarked = { node, text: node.textContent, from: before.toString().length, to: before.toString().length + r.toString().length }
})
function bibComment() { // on the words one marked, else on the part one is in, else on the title
  const mark = bibMarked
  bibHeld()?.blur() // what one typed counts
  const now = parseBib(getT())[bibSelected]
  if (!now) return
  const node = bibTouched?.isConnected ? bibTouched : null
  const at = { ...bibCm?.marked() || node && bibPlace(now, node, mark?.node === node && mark) || bibWhole(now, bibPanel.querySelector('.bibTitle .bibPiece')) || bibWhole(now, null) }
  cm.dispatch({ selection: { anchor: at.from, head: at.to } })
  openPop(lineOf(at.from), true)
  paintBibMarks()
}

// --- Suggestions: the same details, with the changed parts marked ---
const bibProposalFile = () => window.changeSession && !window.changeSession.original ? window.changeSession.files.get(sessionKey(sessionCurrent())) || null : null
const bibBefore = entry => { const file = bibProposalFile(); return file ? parseBib(file.base || '').find(e => e.key === entry.key) || null : null }
const bibChanged = file => { // also those the proposal only says something about
  const said = window.changeSession?.package ? threads.filter(th => th.package_id && th.a != null) : []
  return parseBib(file.content || '').flatMap((e, i) => sessionBibEntryPending(file, e) || said.some(th => th.a < e.to && th.b >= e.from) ? [i] : [])
}
function bibLostEntries() { // sources a proposal removes stand nowhere in the details: only the text shows them
  const file = bibProposalFile()
  if (!file) return false
  const keys = new Set(parseBib(file.content || '').map(e => e.key))
  return parseBib(file.base || '').some(e => !keys.has(e.key))
}
let bibLedTo = ''
function bibToChange(file) { // a proposal opens at its first changed source
  const s = window.changeSession, id = [s.package?.id, file.path].join('|')
  if (!s.package || s.original || bibLedTo === id) return
  bibLedTo = id
  const all = bibChanged(file)
  if (all.length && !all.includes(bibSelected)) { bibSelected = all[0]; bibSource = null }
}
function bibChangedExtra(entry, before, known) { // changed fields the details have no place for
  if (!before) return []
  const names = [...new Set([...entry.fields, ...before.fields].map(f => f.name))]
  return names.filter(name => !['title', 'author', ...known].some(k => bibAliasKey(k) === bibAliasKey(name)) && bibField(entry, name)?.value !== bibField(before, name)?.value)
}
function bibSteps() { // from one changed source to the next
  const file = bibProposalFile(), all = file ? bibChanged(file) : [], at = all.indexOf(bibSelected)
  if (!all.length || all.length === 1 && at === 0) return null
  const go = step => { closePop(true); bibSelected = at < 0 ? all[step > 0 ? 0 : all.length - 1] : all[(at + step + all.length) % all.length]; bibPicked.set(activeFile, bibSelected); bibSource = null; paintBib(); paintTabs(); if (srcOn) paintSources() }
  const button = (step, icon, key) => { const b = icoBtn('ibtn', icon); b.type = 'button'; b.title = t(key); b.setAttribute('aria-label', b.title); b.onclick = () => go(step); return b }
  const nav = el('span', 'bibSteps')
  nav.append(button(-1, ICO_PREV, 'comments.previousThread'), el('span', null, `${at < 0 ? '–' : at + 1} / ${all.length}`), button(1, ICO_NEXT, 'comments.nextThread'))
  return nav
}

// The bar of the details has the buttons of the text's toolbar that belong here.
const bibToolbar = () => [bibSwitch, $('suggestionToggle'), originalButton, reviewButton].filter(b => !b.hidden && !(b === reviewButton && reviewTools.hidden))
const bibReviewSig = () => [bibNoteMay(), bibLostEntries(), bibSteps()?.textContent, ...bibToolbar().map(b => [b.title, b.disabled, b.classList.contains('on')].join())].join()
function bibReviewButtons(note = true) { // a PDF has its own way to write on it
  const make = (like, title, run) => {
    const b = icoBtn('ibtn', like.querySelector('svg').outerHTML)
    b.type = 'button'; b.title = title; b.setAttribute('aria-label', title); b.disabled = like.disabled; b.classList.toggle('on', like.classList.contains('on'))
    if (like.hasAttribute('aria-pressed')) b.setAttribute('aria-pressed', like.getAttribute('aria-pressed'))
    b.onclick = e => { e.stopPropagation(); run() }
    return b
  }
  const out = bibToolbar().map(b => make(b, b.title, () => b.click()))
  if (!note && !bibSwitch.hidden) out.shift() // belongs to a .bib file
  if (note && bibNoteMay()) out.splice(bibToolbar().indexOf($('suggestionToggle')) + 1, 0, make($('cNew'), t('comments.newAria'), bibComment))
  return out
}
window.paintSourceReview = () => { // the same buttons above a PDF
  const box = srcBarBox.querySelector('.srcReview'), sig = box && bibReviewSig()
  if (!box || box.dataset.sig === sig) return
  box.dataset.sig = sig; box.replaceChildren(...bibReviewButtons(false))
}
Object.assign(window, { paintBibNotes, paintBibMarks })
Object.assign(window, { openBibNote, bibNoteAt, bibNoteName, bibShowAt })
