const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const vm = require('node:vm')
const code = fs.readFileSync('web/js/98-format-toolbar.js', 'utf8')

let CMV
test.before(async () => { CMV = await import('../../web/static/vendor-cm.js') })

function editor(marked) { // [ and ] around the selection as « », | for a cursor
  const from = marked.search(/[«|]/), to = marked.includes('»') ? marked.indexOf('»') - 1 : from
  let state = CMV.EditorState.create({ doc: marked.replace(/[«»|]/g, ''), selection: { anchor: from, head: to }, extensions: CMV.typst_lezer() })
  const cm = { get state() { return state }, dispatch(spec) { state = state.update(spec).state }, focus() {} }
  const c = vm.createContext({ CMV, cm, window: {}, tplName: '', activeFile: '', tabName: () => 'main.typ', EditorView: CMV.EditorView, t: key => key })
  vm.runInContext(code.slice(0, code.indexOf('document.querySelectorAll')), c)
  return { active: () => [...c.fmtActive(state)], apply: (...args) => { c.fmtApply(...args); return state.doc.toString() } }
}

test('the buttons show the formatting at the cursor', () => {
  for (const [text, want] of [
    ['a *bo|ld* b', ['bold']], ['a *bold* |b', []], ['a «*bold*» b', ['bold']], ['a «*bold* b»', []],
    ['_it *bo|th*_', ['bold', 'italic']], ['#underline[he|y]', ['underline']], ['#text[he|y]', []],
    ['$a^|2$', ['math']], ['`ra|w`', ['code']], ['```py\nx|\n```', []], ['x *not clo|sed', []],
    ['== He|ad', ['heading']], ['- on|e', ['bullets']], ['+ on|e', ['numbers']], ['|', []],
  ]) assert.deepEqual(editor(text).active(), want, text)
})

test('a lit button takes the formatting away, wherever the cursor stands in it', () => {
  assert.equal(editor('a *bo|ld* b').apply('bold'), 'a bold b')
  assert.equal(editor('a *some «bold» words* b').apply('bold'), 'a some bold words b')
  assert.equal(editor('_it *bo|th*_').apply('italic'), 'it *both*')
  assert.equal(editor('see #underline[th|is] now').apply('underline'), 'see this now')
  assert.equal(editor('a «word» b').apply('bold'), 'a *word* b')
})
