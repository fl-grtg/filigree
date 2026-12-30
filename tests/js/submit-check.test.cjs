const test = require('node:test')
const assert = require('node:assert/strict')
const { readFileSync } = require('node:fs')
const vm = require('node:vm')

const read = file => readFileSync('web/js/' + file, 'utf8')
async function context() {
  const { typstParser } = await import('../../vendor-cm.js')
  const files = read('80-files-images.js'), editors = read('features/file-editors.js'), check = read('features/submit-check.js')
  const part = (text, from, to) => text.slice(text.indexOf(from), text.indexOf(to))
  const ctx = vm.createContext({ typstParser, docFolder: '', srcPlain: s => s.replace(/[{}]/g, ''), bibOpenAt: () => 0 })
  vm.runInContext(read('features/typst-index.js') + part(files, 'const bibRef =', 'function bibReadSource') + part(editors, 'function parseBib(', 'function bibField(') +
    part(editors, 'function bibField(', 'function bibResolveName(') + check.slice(0, check.indexOf('// --- The list.')), ctx)
  return ctx
}
const result = (text, more = {}) => ({ errors: [], warnings: [], pdfa: [], pictures: [], entry: '__doc__.typ', text, texts: [], files: [], ...more })
const short = rows => Array.from(rows, r => [r.level, r.kind, r.name].join(' ')).sort()
const only = (rows, kind) => Array.from(rows).filter(r => r.kind === kind)

test('a finished document has no findings, whatever its style', async () => {
  const c = await context()
  const bib = { path: 'refs.bib', text: '@book{a, title = {One}, crossref = {p}}\n@proceedings{p, title = {Parent}}\n@book{b, title={Two}}' }
  const text = `#import "lib.typ": note
= Introduction <intro>
As @a and #cite(<b>) say, see @fig and @intro. \`TODO in code\`
\`\`\`py
# TODO: an example of a comment
\`\`\`
#figure(image("img/a.png"), caption: [Plan]) <fig>
#figure(grid(figure(image("img/a.png")), figure(image("img/a.png"))), caption: [Two parts])
#bibliography("refs.bib")`
  const lib = { path: 'lib.typ', text: '#let note(body) = figure(body)\n#let todo(body) = highlight(body)\n#let filler() = lorem(20)' }
  assert.deepEqual(short(c.checkFindings(result(text, { texts: [bib, lib], files: ['refs.bib', 'lib.typ', 'img/a.png'] }))), [])
})

test('leftover notes and placeholder text are found in included files, once per line', async () => {
  const c = await context()
  const part = { path: 'chapters/one.typ', text: '== \nText here …\n// TODO: read again\n#todo[Formula: x TODO]\nLorem ipsum dolor\n#lorem(40)\nMotivation and goals.\nA TODO in the text' }
  const other = { path: 'unused.typ', text: 'TODO not part of the document' }
  const rows = c.checkFindings(result('#include "chapters/one.typ"', { texts: [part, other], files: [part.path, other.path] }), ['Motivation and goals.'])
  assert.deepEqual(short(rows), ['look note TODO in the text', 'look note TODO: read again', 'must filler Lorem ipsum', 'must filler Motivation and goals.',
    'must filler Text here …', 'must filler lorem(40)', 'must heading ', 'must note Formula: x TODO'])
  assert.ok(Array.from(rows).every(r => r.hit.file.path === part.path))
})

test('compiler messages point to their place, fonts once and without the ones inside packages', async () => {
  const c = await context()
  const one = { path: 'my chapters/one.typ', text: 'Ä 😀 @gone\n#image("x.png")\n#set text(font: "Foo Sans")\r\n#set text(font: "Foo Sans")' }
  const at = (line, col, message) => ({ file: one.path, line, col, message })
  const rows = c.checkFindings(result('#include "my chapters/one.typ"', { texts: [one], files: [one.path], errors: [at(1, 4, 'label `<gone>` does not exist in the document'), at(2, 7, 'file not found'),
    { file: '@preview/x:1.0.0/lib.typ', line: 3, col: 1, message: 'broken' }], warnings: [at(3, 16, 'unknown font family: foo sans'), at(4, 16, 'unknown font family: foo sans'),
    { file: '@preview/x:1.0.0/lib.typ', line: 1, col: 1, message: 'deprecated' }, { file: '', line: 0, col: 0, message: 'layout did not converge within 5 attempts' }], pdfa: null }))
  assert.deepEqual(short(rows), ['look error layout did not converge within 5 attempts', 'look font Foo Sans', 'must error broken', 'must file x.png', 'must reference gone'])
  const gone = only(rows, 'reference')[0].hit
  assert.equal(gone.file.text.slice(gone.from, gone.to), '@gone')
  assert.equal(only(rows, 'error')[0].hit, null)
})

test('one error that stops Typst does not hide the other missing files and references', async () => {
  const c = await context()
  const text = '#image("b.png")\n#image("a.png")\n#read("/data/x.csv")\n@lost and @known and @gls <known>\n#let terms = ((key: "gls"),)'
  const input = { files: ['a.png'], errors: [{ file: '__doc__.typ', line: 1, col: 7, message: 'file not found' }], pdfa: null, pictures: null }
  assert.deepEqual(short(c.checkFindings(result(text, input))), ['must file /data/x.csv', 'must file b.png', 'must reference lost'])
  const lost = only(c.checkFindings(result(text, input)), 'reference')[0].hit
  assert.deepEqual([lost.name, text.slice(lost.from, lost.from + 5)], [undefined, '@lost']) // a name would make it an entry of a .bib file
  // Labels made by code can be anything, and a document that compiles has none that is missing.
  assert.deepEqual(only(c.checkFindings(result(text + '\n#label("a" + "b")', input)), 'reference'), [])
  assert.deepEqual(short(c.checkFindings(result(text))), [])
})

test('sources that nobody cites, over several .bib files', async () => {
  const c = await context()
  const texts = [{ path: 'a.bib', text: '@book{one, title={{One}}}\n@book{two, title={Two}}' }, { path: 'refs/b.bib', text: '@book{three}\n@book{four, title={Four}}' },
    { path: 'other.bib', text: '@book{unread, title={Of another document}}' }, { path: 'part.typ', text: 'See @three.' }]
  const run = more => c.checkFindings(result('@one\n#include "part.typ"\n' + more, { texts }))
  const rows = run('#bibliography(("a.bib", "refs/b.bib"))')
  assert.deepEqual(short(rows), ['info uncited Four', 'info uncited Two'])
  assert.equal(only(rows, 'uncited')[0].hit.name, 'two')
  assert.deepEqual(short(run('#bibliography(("a.bib", "refs/b.bib"), full: true)')), [])
})

test('figures: captions only matter where others have one, labelled ones should be mentioned', async () => {
  const c = await context()
  assert.deepEqual(short(c.checkFindings(result('#figure(rect())\n#figure(circle())'))), [])
  assert.deepEqual(short(c.checkFindings(result('#figure(rect()) <one>\n#figure(circle(), caption: [B]) <two>\n#link(<two>)[there]'))), ['info caption ', 'info unmentioned one'])
})

test('blurry pictures lead to the place that shows them', async () => {
  const c = await context()
  const part = { path: 'ch/one.typ', text: 'Text\n#image("../img/a.png")' }
  const [row, loose] = c.checkFindings(result('#include "ch/one.typ"', { texts: [part], files: [], pictures: [{ path: 'img/a.png', page: 2, dpi: 71 }, { path: '', page: 3, dpi: 90 }] }))
  assert.deepEqual([row.kind, row.name, row.dpi, row.hit.file.path, row.hit.from], ['picture', 'a.png', 71, 'ch/one.typ', 12])
  assert.deepEqual([loose.name, loose.page, loose.hit], ['', 3, null])
})

test('a place is found again after edits around it', async () => {
  const c = await context()
  const file = { text: 'One\nSee @lost here\nSee @lost there' }, hit = { file, from: file.text.lastIndexOf('@lost'), to: file.text.lastIndexOf('@lost') + 5 }
  const find = now => { const at = c.checkFind(hit, now); return at < 0 ? at : now.slice(at) }
  assert.equal(find(file.text), '@lost there')
  assert.equal(find('New line\n' + file.text), '@lost there')
  assert.equal(find('One\nSee also @lost there'), '@lost there') // the line itself changed
  assert.equal(find('One\nAll fixed'), -1)
})
