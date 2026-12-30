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
let completionGap = null // the text for which the list was opened by completeArgument, not by a key
const completionAsked = ctx => ctx.explicit && completionGap !== ctx.state.doc
function completionQuiet(state, pos) { // nothing to complete: after a closed group, on a new line, or in plain text
  const before = state.sliceDoc(state.doc.lineAt(pos).from, pos), blank = before.match(/[ \t]*$/)[0].length
  if (blank && blank === before.length) return true
  if (/^Right(Paren|Bracket|Brace)$/.test(CMV.syntaxTree(state).resolveInner(pos - blank, -1).name)) return true
  return CMV.syntaxTree(state).resolveInner(pos, -1).name === 'Text' && /(?:^|[\s([*_])[\p{L}\p{N}'’-]*$/u.test(before)
}
function completionFit(ctx, result) { // what of the bundled suggestions helps at this place
  if (!result?.options) return result
  const { state, pos } = ctx
  // "(" starts an array or a group here, it must not accept the selected function: "columns: (" became "columns: f("
  let options = result.options.map(o => o.commitCharacters ? { ...o, commitCharacters: undefined } : o)
  if (CMV.syntaxTree(state).resolveInner(pos, -1).name === 'Str') options = options.filter(o => o.label.startsWith('"')) // inside quotes only quoted values
  else if (!completionAsked(ctx) && result.from === pos && /[(,:]\s*$/.test(state.sliceDoc(Math.max(0, pos - 256), pos))) {
    // Nothing typed yet: the whole library, or only sample values such as 0 and 1, say less than the signature help.
    const choice = o => !/^(?!Accepted|Typst|Label).* value$|^Local function/.test(o.detail || '')
    if (options.filter(o => !/^Local /.test(o.detail || '')).length > 100 || !options.some(choice)) return null
  }
  return options.length ? { ...result, options } : null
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
