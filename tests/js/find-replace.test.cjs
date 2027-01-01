const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const vm = require('node:vm')

// The find bar over a plain string instead of the editor: dispatch applies the changes of one transaction.
function findBar(text) {
  const nodes = {}, sizes = []
  const node = () => ({ value: '', hidden: false, classList: { toggle() {} }, setAttribute() {}, addEventListener() {} })
  const ctx = vm.createContext({
    $: id => nodes[id] ||= node(),
    document: { querySelector: () => null },
    t: key => key,
    getT: () => text,
    srcFindDoc: () => null,
    setFind: { of: value => value },
    RangeSet: { of: value => value },
    Decoration: { mark: () => ({ range: (from, to) => ({ from, to }) }) },
    EditorView: { editable: {}, scrollIntoView: () => null },
    cm: {
      state: { facet: () => true, selection: { main: { from: 0, head: 0 } } },
      dispatch({ changes = [] }) {
        if (changes.length) sizes.push(changes.length)
        let out = '', at = 0
        for (const c of [].concat(changes)) { out += text.slice(at, c.from) + c.insert; at = c.to }
        text = out + text.slice(at)
      }
    }
  })
  for (const file of ['features/project-search.js', '94-find.js']) vm.runInContext(fs.readFileSync('web/js/' + file, 'utf8'), ctx)
  return { nodes, sizes, run: code => vm.runInContext(code, ctx), text: () => text }
}

for (const [name, regex, query, replacement] of [['plain text', false, 'foo', 'bar'], ['a regular expression', true, 'f(o+)', 'b$1']]) {
  test('replace all reaches every match of ' + name, () => {
    const bar = findBar('foo\n'.repeat(1234))
    bar.run('findRe = ' + regex)
    bar.nodes.fQ.value = query
    bar.nodes.fR.value = replacement
    bar.run('markFind()')
    assert.equal(bar.nodes.fN.textContent, '1/1234')
    bar.nodes.fAll.onclick()
    assert.equal(bar.text(), (regex ? 'boo\n' : 'bar\n').repeat(1234))
    assert.equal(bar.nodes.fN.textContent, 0)
  })
}

test('a huge replace all stays small enough for the live sync and keeps the text between the matches', () => {
  const lines = Array.from({ length: 25001 }, (_, i) => 'foo ' + i + '\n').join('')
  const bar = findBar(lines)
  bar.nodes.fQ.value = 'foo'
  bar.nodes.fR.value = 'quux'
  bar.run('markFind()')
  bar.nodes.fAll.onclick()
  assert.equal(bar.text(), lines.replaceAll('foo', 'quux'))
  assert.equal(bar.sizes.length, 1) // one transaction, one undo step
  assert.ok(bar.sizes[0] <= 10000, bar.sizes[0] + ' changes')
})

test('a letter that grows in lower case does not shift the matches after it', () => {
  const bar = findBar('İ Foo (foo)')
  bar.nodes.fQ.value = 'foo'
  bar.nodes.fR.value = '$&'
  bar.run('markFind()')
  bar.nodes.fAll.onclick()
  assert.equal(bar.text(), 'İ $& ($&)')
})
