// The outline of the whole document: its own headings and those of every file it includes, in reading order.
function outlineParts(text) { // headings and static #include calls of one text, by line
  const parts = srcHeadings(text).map(h => ({ line: h.line, h }))
  srcMask(text).split('\n').forEach((line, i) => {
    for (const m of line.matchAll(/#include\s*\(?\s*"([^"]*)"/g)) parts.push({ line: i + 1, ref: m[1] })
  })
  return parts.sort((a, b) => a.line - b.line) // stable: a heading comes before an #include on its line
}
function outlineFile(path) { // of a closed file, as long as its bytes stay the same
  const bytes = fileCache.get(path)?.bytes
  if (!bytes) return []
  const cache = outlineFile._c ||= new WeakMap()
  if (!cache.has(bytes)) cache.set(bytes, outlineParts(cachedText(path)))
  return cache.get(bytes)
}
function docHeadings() { // root: where the outline starts, '' = the document; heads: [{ path, line, level, title }]
  const walk = root => {
    const heads = [], files = new Set()
    const visit = (path, above) => {
      files.add(path)
      const parts = path === activeFile ? outlineParts(getT()) : path ? outlineFile(path) : outlineParts(window.changeSession ? sessionMainText() : mainText())
      for (const { h, ref } of parts) {
        if (h) { heads.push({ ...h, path }); continue }
        const to = /\.typ$/i.test(ref) && !ref.startsWith('@') ? bibRef(ref, path ? splitEntryPath(path).dir : docFolder) : ''
        if (to && !above.includes(to) && lastFiles.some(f => f.path === to)) visit(to, [...above, to]) // a file never includes itself
      }
    }
    visit(root, [root])
    return { root, heads, files }
  }
  const whole = walk('')
  return !/\.typ$/i.test(activeFile) || whole.files.has(activeFile) ? whole : walk(activeFile) // a file outside the document has its own outline
}
async function openHeading({ path, line, title }) {
  if (path !== activeFile && !await switchTab(path)) return
  if (!path && !await waitForDocumentText()) return
  const now = srcHeadings(getT()).filter(x => x.title === title).sort((a, b) => Math.abs(a.line - line) - Math.abs(b.line - line))[0] // the text may have moved on
  if (!now) return toast(t('nav.stale'))
  revealDrawerFile()
  cmJump(posOfLine(getT(), now.line), false, true) // preview follows even with follow off
}
