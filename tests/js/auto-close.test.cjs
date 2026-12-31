const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const vm = require('node:vm')

test('Typst delimiters close themselves only where they begin something', async () => {
  const CMV = await import('../../web/static/vendor-cm.js'), typstSupport = CMV.typst_lezer()
  const source = fs.readFileSync('web/js/20-completions.js', 'utf8')
  const pairs = vm.runInNewContext(source.slice(source.indexOf('const TYPST_PAIRS'), source.indexOf('// Both vendor labels')) + 'typstPairs', { CMV, typstSupport })
  const type = (before, keys) => { // "|" is the cursor, "⌫" is Backspace; runs the real input handlers without a DOM
    const view = {
      state: CMV.EditorState.create({ doc: before.replace('|', ''), selection: { anchor: before.indexOf('|') }, extensions: [typstSupport.language, pairs, CMV.closeBrackets()] }),
      dispatch: (...specs) => { view.state = (specs[0].startState ? specs[0] : view.state.update(...specs)).state },
    }
    for (const key of keys) {
      const { from, to } = view.state.selection.main
      if (key === '⌫') view.state.facet(CMV.keymap).flat().some(b => b.run(view)) || view.dispatch({ changes: { from: from - 1, to } })
      else if (!view.state.facet(CMV.EditorView.inputHandler).some(handle => handle(view, from, to, key))) view.dispatch(view.state.replaceSelection(key))
    }
    const { head } = view.state.selection.main
    return view.state.sliceDoc(0, head) + '|' + view.state.sliceDoc(head)
  }
  for (const [before, keys, after] of [
    ['|', '$', '$|$'], ['|', '*', '*|*'], ['|', '_', '_|_'], ['|', '`', '`|`'], ['|', '"', '"|"'], ['#f(|)', '$', '#f($|$)'], ['$ #box[|] $', '*', '$ #box[*|*] $'],
    ['|', '$ x $, *Hi!* _a b_ `c`', '$ x $, *Hi!* _a b_ `c`|'], ['|', '```typ\na\n```', '```typ\na\n```|'], // typed closers step over the added ones
    ['#let x = 2 |', '*', '#let x = 2 *|'], ['$ (a) |$', '_', '$ (a) _|$'], ['$ a + |', '$', '$ a + $|'], ['*Hi! |', '*', '*Hi! *|'],
    ['\\|', '$', '\\$|'], ['// |', '$', '// $|'], ['/|', '*', '/*|'], ['#f("|")', '_', '#f("_|")'],
    ['a |', '$⌫', 'a |'], ['#f("_|_")', '⌫', '#f("|_")'],
  ]) assert.equal(type(before, keys), after, `${before} + ${keys}`)
})
