const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const vm = require('node:vm')

// The find bar over a plain string instead of the editor: dispatch applies the changes of one transaction.
function findBar(text) {
  const nodes = {}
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
        let out = '', at = 0
        for (const c of [].concat(changes)) { out += text.slice(at, c.from) + c.insert; at = c.to }
        text = out + text.slice(at)
      }
    }
  })
  vm.runInContext(fs.readFileSync('web/js/94-find.js', 'utf8'), ctx)
  return { nodes, run: code => vm.runInContext(code, ctx), text: () => text }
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
