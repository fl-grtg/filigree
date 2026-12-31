const test = require('node:test')
const assert = require('node:assert/strict')
const { readFileSync } = require('node:fs')
const vm = require('node:vm')

const read = file => readFileSync('web/js/' + file, 'utf8')
async function context() {
  const { typstParser } = await import('../../web/static/vendor-cm.js')
  const files = read('80-files-images.js'), editors = read('features/file-editors.js'), check = read('features/submit-check.js')
  const part = (text, from, to) => text.slice(text.indexOf(from), text.indexOf(to))
  const ctx = vm.createContext({ typstParser, docFolder: '', srcPlain: s => String(s || '').replace(/[{}]/g, ''), bibOpenAt: () => 0 })
  const zotero = read('features/zotero.js'), cite = read('features/cite-lookup.js')
  vm.runInContext(read('features/typst-index.js') + part(files, 'const bibRef =', 'function bibReadSource') + part(editors, 'function parseBib(', 'function bibField(') +
    part(editors, 'function bibField(', 'function bibResolveName(') +
    part(zotero, 'const zoteroNormDoi', 'function collectLocalCiteEntries') + part(cite, 'const citeArxiv', 'async function citeProjectTexts') + check.slice(0, check.indexOf('// --- The list.')), ctx)
  return ctx
}
const result = (text, more = {}) => ({ errors: [], warnings: [], pdfa: [], pictures: [], entry: '__doc__.typ', text, texts: [], files: [], ...more })
const short = rows => Array.from(rows, r => [r.level, r.kind, r.name].join(' ')).sort()
const only = (rows, kind) => Array.from(rows).filter(r => r.kind === kind)

test('a finished document has no findings, whatever its style', async () => {
  const c = await context()
  const bib = { path: 'refs.bib', text: '@book{a, title = {One}, crossref = {p}}\n@proceedings{p, title = {Parent}}\n@misc{b, title={Two}}' }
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
  const texts = [{ path: 'a.bib', text: '@misc{one, title={{One}}}\n@misc{two, title={Two}}' }, { path: 'refs/b.bib', text: '@misc{three, title={Three}}\n@misc{four, title={Four}}' },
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

const bibOf = (c, text, facts, main = '') => c.checkFindings(result((main || [...text.matchAll(/@\w+\{(\w+)/g)].map(m => '@' + m[1]).join(' ')) + '\n#bibliography("r.bib")', { texts: [{ path: 'r.bib', text }] }), [], facts)
const crossref = (biblatex, more = {}) => ({ title: /title = \{([^}]*)/.exec(biblatex)[1], biblatex, years: ['2015'], retracted: false, published_doi: '', ...more })

test('printed sources with gaps, and only gaps that count', async () => {
  const c = await context()
  const whole = `@article{a, author={A, B}, title={One}, date={2015}, journal={J}}
@article{b, author={A, B}, title={Preprint}, year=2015, eprint={1706.03762}}
@book{d, editor={A, B}, title={Two}, year={2015}, publisher={P}}
@online{e, title={Page}, url={https://x.org}, urldate={2026-01-01}}
@mastersthesis{f, author={A, B}, title={T}, year={2015}, school={S}}
@inbook{g, title={Chapter}, crossref={d}}
@misc{h, title={Talk}}`
  assert.deepEqual(short(bibOf(c, whole)), [])
  const rows = bibOf(c, '@article{a, title={One}, year={}}\n@misc{b, title={Page}, url={https://x.org}}\n@book{unused, title={Gone}}', {}, '@a @b')
  assert.deepEqual(only(rows, 'incomplete').map(r => [r.name, ...r.missing]), [['One', 'author', 'year', 'journaltitle'], ['Page', 'urldate']])
  assert.equal(rows.some(r => r.fix), false)
})

test('Crossref fills gaps and knows wrong years, retracted works and wrong DOIs', async () => {
  const c = await context()
  const known = '@article{x,\n  title = {Deep learning},\n  author = {LeCun, Yann},\n  date = {2015-05-28},\n  journaltitle = {Nature},\n  doi = {10.1/a_b},\n}'
  const one = (entry, more) => bibOf(c, entry, { '10.1/a_b': crossref(known, more) })
  const gap = only(one('@article{a, title={Deep Learning}, date={2015}, doi={https://doi.org/10.1/A\\_B}}'), 'incomplete')[0]
  assert.deepEqual(JSON.parse(JSON.stringify(gap.fix)), { path: 'r.bib', key: 'a', fields: [{ names: ['author'], value: 'LeCun, Yann' }, { names: ['journaltitle', 'journal'], value: 'Nature' }] })
  const full = year => `@article{a, author={LeCun, Yann}, title={Deep learning}, ${year}, journal={Nature}, doi={10.1/a_b}}`
  assert.deepEqual(short(one(full('year={2015}'))), [])
  const wrong = one(full('year=2016'))
  assert.deepEqual(short(wrong), ['look year Deep learning'])
  assert.deepEqual(JSON.parse(JSON.stringify(wrong[0].fix.fields)), [{ names: ['year'], value: '2015' }])
  assert.equal(one(full('date={2016-01}'))[0].fix.fields[0].value, '2015-05-28')
  assert.deepEqual(Array.from(one(full('year={2015}, date={2016-05}'))[0].fix.fields[0].names), ['date']) // Typst prints the date
  assert.deepEqual(short(one(full('year={2015}'), { retracted: true, published_doi: '10.1/new' })), ['info published Deep learning', 'look retracted Deep learning'])
  assert.deepEqual(short(one('@article{a, author={A, B}, title={Rain gardens in dense cities}, year={1999}, journal={J}, doi={10.1/a_b}}')), ['look otherdoi Rain gardens in dense cities']) // nothing else follows from the wrong work
})

test('one work under two keys, only when both are printed', async () => {
  const c = await context()
  const text = '@misc{a, title={One}, doi={10.1/x}}\n@misc{b, title={One again}, doi={https://doi.org/10.1/X}}'
  assert.deepEqual(only(bibOf(c, text), 'twin').map(r => [r.a, r.b]), [['a', 'b']])
  assert.deepEqual(only(bibOf(c, text, {}, '@a'), 'twin'), [])
})

test('sources are checked however the document names its .bib file', async () => {
  const c = await context(), bib = { path: 'refs.bib', text: '@misc{a, title={One}}\n@misc{b, title={Two}}' }
  const run = (text, texts = [bib]) => c.checkFindings(result('@a\n' + text, { texts }))
  for (const text of ['#set bibliography(style: "apa")\n#bibliography("refs.bib")', '#show bibliography: set text(9pt)\n#bibliography("refs.bib")', '// bibliography(full: true)\n#bibliography("refs.bib")',
    '#show: conf.with(refs: "refs.bib")', '#let refs = bibliography("refs.bib", full: false)\n#refs']) {
    assert.deepEqual([short(run(text)), run(text).unread], [['info uncited Two'], false], text)
  }
  assert.deepEqual(short(run('#set bibliography(full: true)\n#bibliography("refs.bib")')), [])
  for (const text of ['#let b = bibliography.with(full: true)\n#b("refs.bib")', '#let b = bibliography\n#b("refs.bib", full: true)']) assert.deepEqual(short(run(text)), [], text)
  for (const name of ['bibliography', 'std.bibliography']) assert.equal(run(`#${name}("refs.yml")`, []).unread, true)
  assert.equal(run('#let conf(refs: none, body) = { body; if refs != none { bibliography(refs) } }\n#show: conf', []).unread, false)
  assert.equal(run('#let conf(refs: none, body) = { body; bibliography(refs) }\n#show: conf.with(refs: "refs.yml")', []).unread, true)
  assert.equal(run('#set bibliography(style: "apa")', []).unread, false)
})

test('a font is replaced where it is set, not where a sentence quotes it', async () => {
  const c = await context(), text = '#set text(font: "Foo")\nThe typo "Foo" and #emph("Foo") stay. #text(font: ("Foo", "Bar"))[x]\n// font: "Foo"\n`font: "Foo"`'
  assert.deepEqual(Array.from(c.checkFontPlaces(text, 'Foo'), p => p.from), [16, text.indexOf('("Foo", ') + 1])
})

test('an ignored row is known again after edits elsewhere, and problems cannot be ignored', async () => {
  const c = await context()
  const keys = text => Array.from(c.checkFindings(result(text)), r => c.checkKey(r))
  const text = '// TODO: ask\n#figure(rect())\n#figure(circle(), caption: [B])'
  assert.deepEqual(keys('New line\n\n' + text), keys(text))
  assert.equal(new Set(keys(text)).size, 2)
  assert.deepEqual(['error', 'reference', 'file', 'comment', 'proposal'].map(kind => c.checkKey({ kind, level: 'must', name: 'x' })), ['', '', '', '', ''])
  assert.ok(c.checkKey({ kind: 'error', level: 'look', name: 'layout did not converge' })) // a warning
})
