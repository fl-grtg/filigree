// Insert menu: table, figure, footnote and cross-reference as Typst code at the cursor.
function insertBlock(template) { // on its own lines, fields reached with Tab
  const { doc, selection } = cm.state, line = doc.lineAt(selection.main.to)
  const blank = !line.text.trim()
  snippetCompletion((blank ? '' : '\n\n') + template, { label: '' }).apply(cm, null, blank ? line.from : line.to, line.to)
}
function freeLabel(prefix) {
  const text = cm.state.doc.toString()
  let n = 1
  while (text.includes(`<${prefix}-${n}>`)) n++
  return `<${prefix}-${n}>`
}
function insertItem(kind) {
  if (!/\.typ$/i.test(tplName || tabName(activeFile)) || !cm.state.facet(EditorView.editable)) return
  cm.focus()
  if (kind === 'footnote') fmtWrap('#footnote[', ']')
  else if (kind === 'table') {
    insertBlock(`#figure(\n  table(\n    columns: 2,\n    table.header[\${}][\${}],\n    [\${}], [\${}],\n  ),\n  caption: [\${}],\n) ${freeLabel('tab')}`)
  } else if (kind === 'figure') {
    const images = lastFiles.some(f => /\.(png|jpe?g|gif|svg|webp|pdf)$/i.test(f.path))
    // Without a picture in the project a box keeps the place, so the document still compiles.
    const body = images ? `image("\${}", width: 80%)` : `\${rect(width: 80%, height: 4cm)}`
    insertBlock(`#figure(\n  ${body},\n  caption: [\${}],\n) ${freeLabel('fig')}`)
    if (images) startCompletion(cm)
  } else if (kind === 'reference') {
    const { state } = cm, { to } = state.selection.main
    if (!bibKeys.length && !typstReachableLabels(state, state.doc).size) { toast(t('editor.noLabels')); return }
    const insert = /[\p{L}\p{N}]$/u.test(state.sliceDoc(Math.max(0, to - 1), to)) ? ' @' : '@'
    cm.dispatch({ changes: { from: to, insert }, selection: { anchor: to + insert.length }, userEvent: 'input' })
    startCompletion(cm)
  }
}
window.insertItem = insertItem
