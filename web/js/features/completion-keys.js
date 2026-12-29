// When the completion list opens by itself, and when Enter takes an entry instead of starting a new line.
let completionPicked = null // the text for which the arrow keys chose an entry
function completionMove(forward, by) {
  const move = moveCompletionSelection(forward, by)
  return view => {
    if (!currentCompletions(view.state).length || !move(view)) return false
    completionPicked = view.state.doc
    return true
  }
}
const completionChosen = state => completionPicked === state.doc && currentCompletions(state).length > 0
function completionQuiet(state, pos) { // nothing to complete: right after a closed group, or in plain text
  const { name } = CMV.syntaxTree(state).resolveInner(pos, -1)
  if (/^Right(Paren|Bracket|Brace)$/.test(name)) return true
  return name === 'Text' && /(?:^|[\s([*_])[\p{L}\p{N}'’-]*$/u.test(state.sliceDoc(state.doc.lineAt(pos).from, pos))
}
function completionTakesEnter(state) {
  const options = currentCompletions(state)
  if (!options.length || CMV.completionStatus(state) !== 'active') return false
  if (completionChosen(state)) return true
  const { head } = state.selection.main, node = CMV.syntaxTree(state).resolveInner(head, -1)
  const before = state.sliceDoc(state.doc.lineAt(head).from, head)
  if (node.name === 'Str' || (before.match(/"/g) || []).length % 2) return true // a file or a value: no line break belongs there
  for (let n = node; n; n = n.parent) if (/^(Math|Equation)$/.test(n.name)) return false
  if (/(?:^|[^\p{L}\p{N}])@$/u.test(before)) return true
  const word = before.match(/(?<![\p{L}\p{N}_-])[\p{L}_][\p{L}\p{N}_:.-]*$/u)?.[0]
  if (!word || word.split('.').pop().length < 2) return false
  // A word that is already complete ends the line.
  return !options.some(o => { const label = o.label.replace(/^[#@<]|>$/g, ''); return word === label || word.endsWith('.' + label) })
}
const completionEnter = view => completionTakesEnter(view.state) && acceptCompletion(view)
