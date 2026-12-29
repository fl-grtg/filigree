const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const vm = require('node:vm')
const read = name => fs.readFileSync('web/js/' + name, 'utf8')
const cut = (s, a, b) => s.slice(s.indexOf(a), s.indexOf(b))

function setup(files, { main = '', activeFile = '', folder = '' } = {}) { // a file with the text null is listed but not loaded yet
  const enc = new TextEncoder()
  const c = vm.createContext({
    window: {}, activeFile, docFolder: folder,
    lastFiles: Object.keys(files).map(path => ({ path })),
    fileCache: new Map(Object.entries(files).filter(([, text]) => text !== null).map(([path, text]) => [path, { bytes: enc.encode(text) }])),
    splitEntryPath: p => ({ dir: p.includes('/') ? p.slice(0, p.lastIndexOf('/')) : '' }),
    mainText: () => main, getT: () => activeFile ? files[activeFile] : main,
  })
  c.cachedText = p => new TextDecoder().decode(c.fileCache.get(p).bytes)
  vm.runInContext(cut(read('50-preview.js'), 'function srcMask', 'function pvOlNorm') + cut(read('80-files-images.js'), 'const bibRef', 'const BIB_GAP') + read('features/outline-doc.js'), c)
  return c
}
const show = c => { const { root, heads } = c.docHeadings(); return [root, Array.from(heads, h => `${h.path}:${h.line} ${'='.repeat(h.level)} ${h.title}`)] }

test('the outline of a document includes its chapters where they stand', () => {
  const main = '= Preface\n#include "ch/one.typ"\n// #include "ch/gone.typ"\n#include("ch/two.typ")\n= End'
  const files = { 'ch/one.typ': '= One\n#include "../parts/deep.typ"\n== After', 'ch/two.typ': '= Two', 'parts/deep.typ': '== Deep', 'ch/gone.typ': '= Gone', 'lib.typ': '= Alone' }
  const whole = ['', [':1 = Preface', 'ch/one.typ:1 = One', 'parts/deep.typ:1 == Deep', 'ch/one.typ:3 == After', 'ch/two.typ:1 = Two', ':5 = End']]
  assert.deepEqual(show(setup(files, { main })), whole)
  assert.deepEqual(show(setup(files, { main, activeFile: 'ch/one.typ' })), whole) // the same while a chapter is open
  assert.deepEqual(show(setup({ ...files, 'refs.bib': '' }, { main, activeFile: 'refs.bib' })), whole)
  assert.deepEqual(show(setup(files, { main, activeFile: 'lib.typ' })), ['lib.typ', ['lib.typ:1 = Alone']]) // not part of the document
})

test('the outline survives loops, missing files, packages and a document in a folder', () => {
  const main = '#include "a.typ"\n#include "missing.typ"\n#include "late.typ"\n#include "@preview/x:1.0.0"\n#include "a.typ"'
  const files = { 'Text/a.typ': '= A\n#include "b.typ"', 'Text/b.typ': '== B\n#include "a.typ"\n#include "b.typ"', 'Text/late.typ': null }
  const twice = ['Text/a.typ:1 = A', 'Text/b.typ:1 == B']
  assert.deepEqual(show(setup(files, { main, folder: 'Text' })), ['', [...twice, ...twice]])
})

test('a changed file brings its new headings', () => {
  const c = setup({ 'a.typ': '= Old' }, { main: '#include "a.typ"' })
  assert.deepEqual(show(c)[1], ['a.typ:1 = Old'])
  c.fileCache.set('a.typ', { bytes: new TextEncoder().encode('= New') })
  assert.deepEqual(show(c)[1], ['a.typ:1 = New'])
})
