// The BibTeX of one source in a small editor of its own: for rare fields, and to repair what is broken.
// What is valid is saved as one types. The rest is a draft: it stays in this browser until it is valid or dropped.
const BIB_DRAFTS_KEY = 'typst_bib_drafts'
let bibCm = null // { view, follow, faulty } of the editor on screen
const bibDrafts = (() => { try { return new Map(JSON.parse(localStorage.getItem(BIB_DRAFTS_KEY) || '[]')) } catch { return new Map() } })()
const bibSlot = (path, key) => [user, docProject || docId, path, key, ...window.changeSession ? ['draft'] : []].join('|')
const bibDraft = entry => entry?.key && bibDrafts.get(bibSlot(entry.path || activeFile, entry.key)) // its text while it cannot be saved, '' or undefined without
function setBibDraft(slot, text) {
  if (text ? bibDrafts.get(slot) === text : !bibDrafts.has(slot)) return
  const listed = !!text === bibDrafts.has(slot)
  bibDrafts.delete(slot)
  if (text) bibDrafts.set(slot, text)
  lsSet(BIB_DRAFTS_KEY, JSON.stringify([...bibDrafts].slice(-40)))
  if (!listed) setTimeout(() => { paintSources(); paintBibBar() }, text ? 900 : 0) // half a word is no mistake yet
}
function bibInk(state) { // the colours of the editor
  const marks = [], text = state.doc.toString(), re = /(@\w+)|([\w-]+)(?=\s*=)|(\{|\}|,|=|#)/g
  for (const m of text.matchAll(re)) marks.push(Decoration.mark({ class: m[1] ? 'tyFn' : m[2] ? 'tyKey' : 'tyMark' }).range(m.index, m.index + m[0].length))
  return Decoration.set(marks)
}
function bibWords(context) { // names of fields at the start of a line, types after the @
  const line = context.state.doc.lineAt(context.pos), left = line.text.slice(0, context.pos - line.from), m = /^(\s*)(@?)([A-Za-z]*)$/.exec(left)
  if (!m || !m[2] && (line.number === 1 || !m[3] && !context.explicit)) return null
  if (m[2]) return { from: context.pos - m[3].length, options: BIB_COMMON_ENTRY_TYPES.map(label => ({ label, type: 'type' })) }
  const has = new Set([...context.state.doc.toString().matchAll(/^\s*([\w-]+)\s*=/gm)].map(x => x[1].toLowerCase()))
  return { from: context.pos - m[3].length, options: BIB_ALL_FIELDS.filter(name => !has.has(name)).map(name => snippetCompletion(name + ' = {${}},', { label: name, type: 'property' })) }
}
function bibEntryText(host, entry, editable) {
  let wait = 0, was = getT().slice(entry.from, entry.to), key = entry.invalid ? '' : entry.key, moving = null, setting = false
  const slot = bibSlot(activeFile, entry.key), box = el('div', 'bibCm'), foot = el('div', 'bibCmFoot'), said = el('p', 'bibWrong'), drop = el('button', 'btn', t('comments.draftDiscard'))
  let twins = srcTwins(entry), from = entry.invalid ? null : parseBib(was)[0] // what the other files have too
  const others = () => { const all = parseBib(getT()), at = getT().indexOf(was); return all.filter(e => e.from !== at && e.from !== entry.from).map(e => e.key).filter(Boolean) }
  const faultLine = StateEffect.define()
  const faultField = StateField.define({
    create: () => Decoration.none,
    update(marks, tr) {
      marks = marks.map(tr.changes)
      for (const e of tr.effects) if (e.is(faultLine)) marks = e.value ? Decoration.set(Decoration.line({ class: 'cm-errLine' }).range(tr.state.doc.line(Math.min(e.value, tr.state.doc.lines)).from)) : Decoration.none
      return marks
    },
    provide: f => EditorView.decorations.from(f)
  })
  const noted = StateEffect.define()
  const noteField = StateField.define({
    create: () => Decoration.none,
    update(marks, tr) { marks = marks.map(tr.changes); for (const e of tr.effects) if (e.is(noted)) marks = e.value; return marks },
    provide: f => EditorView.decorations.from(f)
  })
  const text = () => view.state.doc.toString(), same = () => text() === was.trim() // else its places are not those of the file
  const write = value => {
    const now = getT(), at = now.slice(entry.from, entry.from + was.length) === was ? entry.from : now.indexOf(was)
    if (at < 0) { said.textContent = t('nav.stale'); return false }
    const next = value.trim() + was.slice(was.trimEnd().length)
    bibEditing = true
    try { replaceBib(at, at + was.length, next) } finally { bibEditing = false }
    was = next
    return true
  }
  const check = (calm = false) => { // says what is wrong, and in which line; not in the middle of a word
    clearTimeout(wait)
    const wrong = bibTextWrong(text(), others())
    if (wrong && calm) { wait = setTimeout(() => { if (box.isConnected) check() }, 900); return false }
    const line = wrong && +(/\d+/.exec(wrong.replace(/@\S+/, '')) || [1])[0]
    said.textContent = wrong; said.title = wrong && wrong + ' ' + t('sources.draftKept')
    foot.hidden = !wrong; drop.hidden = !wrong || !!entry.invalid && text().trim() === was.trim()
    view.dispatch({ effects: faultLine.of(line || 0) })
    return !wrong
  }
  const typed = () => {
    if (window.changeSession) paintBibMarks()
    if (!check(true)) return setBibDraft(slot, text().trim() === was.trim() ? '' : text())
    setBibDraft(slot, '')
    const value = text(), next = parseBib(value)[0], late = bibAlone() && !window.changeSession && key && next.key !== key // the citations follow the new key, so not with each letter
    if (!write(late ? value.slice(0, next.keyFrom) + key + value.slice(next.keyTo) : value)) return
    if (!key) { key = next.key; bibAsText = true; paintBibBar() } // repaired: it stays open while one types
  }
  const left = () => {
    if (moving || !key || !box.isConnected || bibTextWrong(text(), others())) return
    const to = parseBib(text())[0], next = to.key
    titleTwins(twins, bibField(to, 'title')?.value)
    if (from && twins.length) {
      if (from.type !== to.type) fieldTwins(twins, '', to.type)
      for (const name of new Set([...from.fields, ...to.fields].map(f => f.name))) {
        const now = bibField(to, name), old = bibField(from, name)
        if (!/^title$/i.test(name) && now?.value !== old?.value && (!now || now.simple)) fieldTwins(twins, name, (now?.value || '').replace(/\s+/g, ' ').trim())
      }
    }
    from = to
    if (next === key || !bibAlone() || window.changeSession) return
    moving = rekeySource(key, next).then(() => { bibCm = null; bibSource = null; paintBib() }, e => { foot.hidden = false; drop.hidden = true; said.textContent = bibKeyWrong(e, key) }).finally(() => { moving = null })
  }
  const set = value => { setting = true; try { view.dispatch({ changes: { from: 0, to: view.state.doc.length, insert: value } }) } finally { setting = false } check() }
  const view = new EditorView({ parent: box, doc: bibDrafts.get(slot) || was.trim(), extensions: [
    keymap.of([{ key: 'Tab', run: v => acceptCompletion(v) || nextSnippetField(v) || (v.state.selection.main.empty ? (v.dispatch(v.state.replaceSelection('  '), { userEvent: 'input', scrollIntoView: true }), true) : indentMore(v)), shift: v => prevSnippetField(v) || indentLess(v) }]),
    lineNumbers(), cmHistory(), drawSelection(), highlightSpecialChars(), closeBrackets(), bracketMatching(), autocompletion({ override: [bibWords] }),
    keymap.of([...defaultKeymap, ...historyKeymap]), EditorView.lineWrapping, EditorState.tabSize.of(2), indentUnit.of('  '),
    EditorView.decorations.compute(['doc'], bibInk), faultField, noteField,
     EditorView.editable.of(editable), EditorView.contentAttributes.of({ 'aria-label': 'BibTeX', spellcheck: 'false' }),
    EditorView.updateListener.of(u => {
      if (u.docChanged && !setting) queueMicrotask(typed) // not inside the update itself
      if (u.focusChanged) { if (u.view.hasFocus) { twins = srcTwins(entry); if (!bibTextWrong(text(), others())) from = parseBib(text())[0] } else left() }
    })
  ] })
  drop.type = 'button'; drop.onclick = () => { setBibDraft(slot, ''); if (entry.invalid) set(was.trim()); else { bibCm = null; bibSource = null; paintBib() } }
  said.setAttribute('role', 'status')
  drop.title = t('sources.dropDraft'); foot.append(said, drop); host.append(box, foot); check()
  bibCm = {
    view, entry, foot,
    lineAt(at) { // the line that shows this place of the file
      const node = view.domAtPos(Math.max(0, Math.min(at - entry.from, view.state.doc.length))).node
      return (node.nodeType === 1 ? node : node.parentElement).closest('.cm-line') || box
    },
    marked() { // what a comment is put on: the marked text, else the field the cursor is in
      const s = view.state.selection.main, now = parseBib(getT())[bibSelected]
      if (!same() || !now) return null
      if (!s.empty) return { from: entry.from + s.from, to: entry.from + s.to }
      const field = bibFieldAt(now, entry.from + s.from, entry.from + s.from)
      return field && bibWhole(now, { dataset: { field: field.name } })
    },
    notes(list, old) { // the marked words; old: the entry before the proposal
      const end = view.state.doc.length, at = n => Math.max(0, Math.min(n - entry.from, end))
      const mark = (cls, from, to, id = '') => Decoration.mark({ class: cls, attributes: { 'data-note': String(id) } }).range(from, to)
      const all = same() ? list.filter(r => at(r.from) < at(r.to)).map(r => mark('bibNoted', at(r.from), at(r.to), r.th?.id)) : []
      if (old != null) all.push(...bibDiff(old.trim(), text()).map(r => mark('bibAltered', r.from, r.to)))
      queueMicrotask(() => { if (box.isConnected) view.dispatch({ effects: noted.of(Decoration.set(all.filter(r => r.to <= view.state.doc.length), true)) }) }) // not inside an update
    },
    spotAt(target) {
      const node = target.closest('.bibNoted, .bibAltered'), id = node?.closest('.bibNoted')?.dataset.note || node?.querySelector('.bibNoted')?.dataset.note
      const th = id && threads.find(x => String(x.id) === id)
      if (th) return { th, node }
      return node?.matches('.bibAltered') || node?.closest('.bibAltered') ? { node, change: () => openSessionLine(lineOf(entry.from + view.posAtDOM(node)), null, [node.closest('.cm-line')]) } : null
    },
    faulty: () => bibDrafts.has(slot),
    follow() { // someone else changed the file: the cursor stays; true when this entry is still here
      if (!box.isConnected || slot !== bibSlot(activeFile, entry.key)) return false
      const now = parseBib(getT())[bibSelected]
      if (!now || now.key !== entry.key || !!now.invalid !== !!entry.invalid) return false
      const next = getT().slice(now.from, now.to), mine = text().trim() !== was.trim()
      entry.from = now.from; entry.to = now.to
      if (next === was) return true
      was = next
      if (!mine) { const at = view.state.selection.main.head; set(next.trim()); view.dispatch({ selection: { anchor: Math.min(at, view.state.doc.length) } }) }
      return true
    }
  }
  if (bibAlone()) bibBarBox.querySelector('.bibState')?.replaceChildren(foot) // in the bar, not in the way of the text
  paintBibMarks()
}
