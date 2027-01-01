const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const vm = require('node:vm')
const path = require('node:path')
const { pathToFileURL } = require('node:url')

const sync = fs.readFileSync('web/js/40-editor-sync.js', 'utf8')
const load = file => import(pathToFileURL(path.resolve(file)).href)
function context(extra = {}) {
  const c = vm.createContext(extra)
  vm.runInContext(sync, c)
  return c
}
const apply = (old, changes) => {
  let out = '', at = 0
  for (const c of changes) {
    assert.ok(c.from >= at && c.to >= c.from)
    out += old.slice(at, c.from) + c.insert; at = c.to
  }
  return out + old.slice(at)
}

// A co-author types at `typed` while this client rewrites the text; a comment sits on `quote`.
async function race(source, file, start, run, base, typed, quote) {
  const Y = await load('vendor/yjs-13.6.27-232b4982bc3f.js'), CMV = await load('web/static/vendor-cm.js')
  const mine = new Y.Doc(), peer = new Y.Doc(), ytext = mine.getText('typst')
  ytext.insert(0, base)
  Y.applyUpdate(peer, Y.encodeStateAsUpdate(mine))
  const anchor = Y.createRelativePositionFromTypeIndex(ytext, base.indexOf(quote))
  let state = CMV.EditorState.create({ doc: base }), shadow = base
  const c = context({ docId: 'd', tplName: '', activeFile: '', openN: 1, fmtEditable: () => true, tabName: () => 'main.typ', t: key => key, toast() {},
    fmtLoad: async () => ({ format: text => text.replace(/ +/g, ' ').replace('b)', 'b,)') }),
    getT: () => state.doc.toString(),
    cm: { get state() { return state }, focus() {}, dispatch(spec) {
      const tr = state.update(spec), old = state.doc.length
      state = tr.state
      shadow = c.yPush(mine, ytext, shadow, tr.changes, old)
    } } })
  const js = fs.readFileSync(file, 'utf8')
  vm.runInContext(js.slice(js.indexOf(source), js.indexOf(start)), c)
  peer.getText('typst').insert(base.indexOf(typed) + typed.length, 'NEW')
  await run(c)
  Y.applyUpdate(mine, Y.encodeStateAsUpdate(peer))
  const text = ytext.toString(), at = Y.createAbsolutePositionFromRelativePosition(anchor, mine).index
  mine.destroy(); peer.destroy()
  return { text, quoted: text.slice(at, at + quote.length) }
}

test('formatting keeps what a co-author types meanwhile and the comment anchors', async () => {
  const { text, quoted } = await race('async function formatDoc(', 'web/js/features/format.js', 'const fmtSaveOn', c => c.formatDoc(true),
    'One   word here\n#f(a,   b)\nLast   line\n', 'word', 'here')
  assert.equal(text, 'One wordNEW here\n#f(a, b,)\nLast line\n')
  assert.equal(quoted, 'here')
})

test('a cell edit that also normalizes the table keeps the other cells', async () => {
  const { text, quoted } = await race('function parseCsv(', 'web/js/features/csv.js', 'function csvRectangle(', c => {
    const js = fs.readFileSync('web/js/features/csv.js', 'utf8')
    vm.runInContext("let csvRows = parseCsv(getT()), csvDelimiter = ',', csvSource\n" + js.slice(js.indexOf('function csvUsed('), js.indexOf('function csvPut(')) + "\ncsvRows[2][1] = '9'; csvSave()", c)
  }, '"a",b\nx,peer\ny,1\nz,note\n"q",r', 'peer', 'note')
  assert.equal(text, 'a,b\nx,peerNEW\ny,9\nz,note\nq,r\n')
  assert.equal(quoted, 'note')
})

test('the changes always rebuild the new text, never split a character and stay small', () => {
  const c = context()
  let seed = 7
  const rnd = n => (seed = seed * 48271 % 2147483647) % n
  const bits = ['a', 'bc', ' ', '  ', '\n', ',', '"', '😀', '😁', 'é', '#f(']
  const make = n => Array.from({ length: n }, () => bits[rnd(bits.length)]).join('')
  for (let i = 0; i < 1500; i++) {
    const old = make(rnd(40)), now = rnd(2) ? make(rnd(40)) : old.replace(/ +/g, ' ').replace(',', '')
    const changes = c.textChanges(old, now)
    assert.equal(apply(old, changes), now)
    for (const ch of changes) assert.ok(!/^[\uDC00-\uDFFF]|[\uD800-\uDBFF]$/.test(old.slice(ch.from, ch.to)) && !/^[\uDC00-\uDFFF]|[\uD800-\uDBFF]$/.test(ch.insert))
  }
  // Far more differences than one search covers: still no replacement of the whole text.
  const rows = Array.from({ length: 4000 }, (_, i) => `"k${i}","v${i}"`).join('\n'), plain = rows.replaceAll('"', '')
  const changes = c.textChanges(rows, plain)
  assert.equal(apply(rows, changes), plain)
  assert.equal(changes.reduce((n, ch) => n + ch.to - ch.from, 0), rows.length - plain.length)
  const other = Array.from({ length: 20000 }, (_, i) => 'w' + i).join(' '), rest = other.replaceAll('w', 'z')
  assert.equal(apply(other, c.textChanges(other, rest)), rest)
})
