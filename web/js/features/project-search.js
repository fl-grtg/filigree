// --- Project search: options, file filter, matches, $1 in replacements. The dialog is replacePreview (project-tools.js) ---
const SEARCH_MAX = 10000 // matches of one search
const SEARCH_TIME = 3000 // a regular expression can backtrack for hours: ms until its worker is ended

function searchPattern(query, { matchCase, word, regex }) { // throws when the regular expression is invalid
  const flags = matchCase ? 'gm' : 'gim'
  let source = regex ? query : query.replace(/[\\^$.*+?()[\]{}|/]/g, '\\$&'), unicode = 'u'
  // u keeps emoji whole and knows \p{L}, but refuses harmless escapes such as \#
  try { new RegExp(source, flags + unicode) } catch (e) { unicode = ''; new RegExp(source, flags) }
  if (word) { // neither end inside a word; \b would take the ü in "für" for a gap
    const w = unicode ? '[\\p{L}\\p{M}\\p{N}_]' : '[\\w\\u00c0-\\u024f]'
    source = `(?:(?<!${w})|(?!${w}))(?:${source})(?:(?!${w})|(?<!${w}))`
  }
  return new RegExp(source, flags + unicode + (regex ? 'd' : ''))
}
function searchMatches(texts, re, max) { // also runs as a copy in the worker: no outer names
  const hits = []
  for (let file = 0; file < texts.length; file++) {
    for (const m of texts[file].matchAll(re)) {
      if (hits.length === max) return hits
      // x* also matches between two letters: nothing to show. Groups are positions, a captured text can be as long as the file
      if (m[0]) hits.push({ file, from: m.index, to: m.index + m[0].length, groups: m.indices })
    }
  }
  return hits
}
function searchInWorker(texts, re, done) { // -> function that ends it; done gets the matches, or nothing when it took too long
  const url = URL.createObjectURL(new Blob([`${searchMatches}\nonmessage = ({ data }) => postMessage(searchMatches(...data))`], { type: 'text/javascript' }))
  const worker = new Worker(url)
  URL.revokeObjectURL(url)
  const stop = () => { clearTimeout(timer); worker.terminate() }
  const finish = hits => { stop(); done(hits) }
  const timer = setTimeout(finish, SEARCH_TIME)
  worker.onmessage = ({ data }) => finish(data)
  worker.onerror = () => finish()
  worker.postMessage([texts, re, SEARCH_MAX])
  return stop
}
function searchExpand(template, text, groups) { // $1 to $9, $& and $$ as in JavaScript; plain searches have no groups
  return !groups ? template : template.replace(/\$([$&1-9])/g, (all, key) =>
    key === '$' ? '$' : +key >= groups.length ? all : text.slice(...(groups[+key || 0] || [0, 0])))
}

function globMatches(glob, path) { // follows all positions at once: a regular expression would hang on a*a*a*a*a*
  const chars = [...path]
  let row = [true, ...chars.map(() => false)]
  for (const part of glob.match(/\*\*\/?|[^]/gu) || []) {
    let open = false
    row = row.map((was, i) => {
      const char = chars[i - 1]
      if (part === '**/') { open ||= was; return was || (open && char === '/') }
      if (part[0] === '*') return open = was || (open && (part === '**' || char !== '/'))
      return row[i - 1] && (part === '?' ? char !== '/' : part === char)
    })
  }
  return row.at(-1)
}
function searchFilter(value) { // "**/*.typ,!vendor/**" -> file => shown?
  const globs = value.split(',').map(g => g.trim()).filter(Boolean), only = globs.filter(g => g[0] !== '!')
  return file => {
    const path = file.label + (file.doc_id ? '.typ' : '') // the title of a document has no ending
    return (!only.length || only.some(g => globMatches(g, path))) && !globs.some(g => g[0] === '!' && globMatches(g.slice(1), path))
  }
}
