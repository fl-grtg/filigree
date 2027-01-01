const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const vm = require('node:vm')

const src = fs.readFileSync('web/js/features/project-search.js', 'utf8')
const plain = value => JSON.parse(JSON.stringify(value))

const ctx = vm.createContext({})
vm.runInContext(src, ctx)
const found = (text, query, options = {}) => plain(ctx.searchMatches([text], ctx.searchPattern(query, options), 100).map(h => text.slice(h.from, h.to)))
const replaceAll = (text, query, template, options = {}) => {
  let out = '', at = 0
  for (const hit of ctx.searchMatches([text], ctx.searchPattern(query, options), 100)) {
    out += text.slice(at, hit.from) + ctx.searchExpand(template, text, hit.groups)
    at = hit.to
  }
  return out + text.slice(at)
}

test('plain search takes special characters literally and can match the case', () => {
  assert.deepEqual(found('#Badge(1) #badge(1) #badge(2)', '#badge(1)'), ['#Badge(1)', '#badge(1)'])
  assert.deepEqual(found('Über über', 'über', { matchCase: true }), ['über'])
  assert.deepEqual(found('İ a.b axb', 'A.B'), ['a.b']) // İ is longer in lower case and must not shift the match
  for (const query of ['\\', '[', ']', '{', '}', '|', '/', '^', '$', '-', '#', '**']) assert.deepEqual(found('x' + query + 'y', query), [query])
})

test('whole words know letters outside ASCII and only guard the word side of a query', () => {
  const word = { word: true }
  assert.deepEqual(found('for fort before for_1 for', 'for', word), ['for', 'for'])
  assert.deepEqual(found('für fürs Tür', 'r', word), [])
  assert.deepEqual(found('a#let b #letter', '#let', word), ['#let'])
  assert.deepEqual(found('foobar', 'foo|foobar', { word: true, regex: true }), ['foobar'])
  assert.deepEqual(found('\\#let für', '\\#let|f', { word: true, regex: true }), ['#let']) // \# is refused with the u flag
})

test('regular expressions work per line, skip empty matches and keep emoji whole', () => {
  const regex = { regex: true }
  assert.deepEqual(found('= One\r\ntext\r\n= Two', '^= .+$', regex), ['= One', '= Two'])
  assert.deepEqual(found('xxay', 'x*', regex), ['xx'])
  assert.deepEqual(found('abc', '^|$|(?=b)', regex), [])
  assert.deepEqual(found('😀', '.', regex), ['😀'])
  for (const bad of ['(', '[a', 'a)(b', '*']) assert.throws(() => ctx.searchPattern(bad, { regex: true, word: true }), /regular expression/i)
})

test('replacements insert groups for regular expressions only', () => {
  const regex = { regex: true }
  assert.equal(replaceAll('fig-1 fig-22', 'fig-(\\d+)', '<fig:$1>', regex), '<fig:1> <fig:22>')
  assert.equal(replaceAll('ab', '(a)(b)', '$2$1$3$10$0$$1$&', regex), 'ba$3a0$0$1ab')
  assert.equal(replaceAll('ab', 'a(x)?b', '[$1]', regex), '[]')
  assert.equal(replaceAll('x', 'x', '$1$$ $&'), '$1$$ $&') // Typst formulas are full of dollar signs
})

test('a search stops at its limit', () => {
  assert.deepEqual(plain(ctx.searchMatches(['a', 'aa'], /a/g, 2)), [{ file: 0, from: 0, to: 1 }, { file: 1, from: 0, to: 1 }])
})

test('file filter takes globs, exclusions and documents without an ending', () => {
  const files = [{ doc_id: 'd', label: 'Guide' }, { doc_id: 'e', label: 'parts/Intro' }, ...['lib.typ', 'data/a.csv', 'data/old/b.csv', 'vendor/x/lib.typ', 'refs.bib'].map(label => ({ label }))]
  const shown = filter => files.filter(ctx.searchFilter(filter)).map(f => f.label).join(' ')
  const every = files.map(f => f.label).join(' ')
  assert.equal(shown(''), every)
  assert.equal(shown(' , !'), every)
  assert.equal(shown('**/*.typ'), 'Guide parts/Intro lib.typ vendor/x/lib.typ')
  assert.equal(shown('**/*.typ, !vendor/**'), 'Guide parts/Intro lib.typ')
  assert.equal(shown('!**/*.typ'), 'data/a.csv data/old/b.csv refs.bib')
  assert.equal(shown('*.typ'), 'Guide lib.typ')
  assert.equal(shown('data/*.csv,refs.???'), 'data/a.csv refs.bib')
  assert.equal(shown('data/**'), 'data/a.csv data/old/b.csv')
  assert.equal(shown('data?a.csv'), '')
  assert.equal(shown('Guide.typ'), 'Guide')
  assert.equal(shown('refsxbib'), '')
  assert.equal(ctx.globMatches('a*'.repeat(60) + 'b', 'a'.repeat(240)), false) // hangs as a regular expression
})
