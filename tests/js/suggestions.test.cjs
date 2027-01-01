const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const vm = require('node:vm')
const { pathToFileURL } = require('node:url')
const path = require('node:path')
const { spawnSync } = require('node:child_process')
const code = fs.readFileSync('web/js/features/suggestions.js', 'utf8')
const context = vm.createContext({})
vm.runInContext(code.slice(code.indexOf('function suggestionChanges'), code.indexOf('function draftStashKey')), context)
const plain = v => JSON.parse(JSON.stringify(v))
test('comment suggestion mode cannot enter a starting or active project proposal', async () => {
  const source = code.slice(code.indexOf('async function startSuggestionDraft'), code.indexOf('function stopSuggestionDraft'))
  for (const values of [{ sessionStarting: true, window: {} }, { sessionStarting: false, window: { changeSession: {} } }]) {
    const c = vm.createContext(values)
    vm.runInContext(source, c)
    await c.startSuggestionDraft()
    assert.equal(c.window.suggestionDraft, undefined)
  }
})
async function propose(base, changes) {
  const { EditorState } = await import(pathToFileURL(path.resolve('web/static/vendor-cm.js')).href)
  const state = EditorState.create({ doc: base })
  const changeSet = state.changes(changes)
  return plain(context.suggestionChanges(base, changeSet.apply(state.doc).toString(), changeSet))
}

test('blank-line suggestion context terminates and preserves the edit', () => {
  const source = code.slice(code.indexOf('function suggestionChanges'), code.indexOf('function draftStashKey'))
  const script = `
    import vm from 'node:vm';
    import assert from 'node:assert/strict';
    import { EditorState } from ${JSON.stringify(pathToFileURL(path.resolve('web/static/vendor-cm.js')).href)};
    const context = {};
    vm.runInNewContext(${JSON.stringify(source)}, context);
    for (const base of ['\\n\\n', '\\n\\n\\n']) {
      const state = EditorState.create({doc: base}), delta = state.changes({from: 1, insert: 'x'});
      const current = delta.apply(state.doc).toString();
      const proposals = context.suggestionChanges(base, current, delta);
      let result = base;
      for (const proposal of proposals) result = result.replace(proposal.old_string, proposal.new_string);
      assert.equal(result, current);
    }
  `
  const result = spawnSync(process.execPath, ['--input-type=module', '-e', script], { timeout: 5000, encoding: 'utf8' })
  assert.ifError(result.error)
  assert.equal(result.status, 0, result.stderr)
})
test('separate edits become context anchored proposals', async () => {
  const base = 'First line\nMiddle line\nLast line\n'
  const changes = await propose(base, [{ from: 0, to: 5, insert: 'Changed' }, { from: 23, to: 27, insert: 'Final' }])
  assert.equal(changes.length, 2)
  assert.equal(changes[0].old_string, 'First line\n')
  assert.equal(changes[0].new_string, 'Changed line\n')
  assert.equal(changes[1].new_string, 'Final line\n')
})
test('repeated lines gain enough context and overlapping contexts merge', async () => {
  const base = 'Chapter A\nRepeated\nChapter B\nRepeated\n'
  const changes = await propose(base, [{ from: 10, to: 18, insert: 'First' }, { from: 29, to: 37, insert: 'Second' }])
  for (const c of changes) assert.equal(base.split(c.old_string).length, 2)
  let result = base
  for (const c of changes) result = result.replace(c.old_string, c.new_string)
  assert.equal(result, 'Chapter A\nFirst\nChapter B\nSecond\n')
})

test('a proposal never has more changes than the server takes', async () => {
  const { EditorState } = await import(pathToFileURL(path.resolve('web/static/vendor-cm.js')).href)
  const base = Array.from({ length: 1300 }, (_, i) => 'foo ' + i + '\n').join(''), content = base.replaceAll('foo', 'bar')
  const delta = EditorState.create({ doc: base }).changes([...base.matchAll(/foo/g)].map(m => ({ from: m.index, to: m.index + 3, insert: 'bar' })))
  const changes = plain(context.sessionChanges({ id: 'f', base, content, delta }))
  assert.ok(changes.length > 1 && changes.length <= 500, changes.length + ' changes')
  let result = base
  for (const c of changes) {
    assert.equal(base.split(c.old_string).length, 2)
    result = result.replace(c.old_string, c.new_string)
  }
  assert.equal(result, content)
})

test('repeated CSV rows expand context past overlapping occurrences', async () => {
  const base = 'a,b,c,d\n' + ',,,\n'.repeat(7)
  const at = base.indexOf(',,,') + 10
  const changes = await propose(base, { from: at, insert: 'changed' })
  for (const change of changes) assert.equal(base.indexOf(change.old_string), base.lastIndexOf(change.old_string))
  let result = base
  for (const change of changes) result = result.replace(change.old_string, change.new_string)
  assert.equal(result, base.slice(0, at) + 'changed' + base.slice(at))
})
test('inserting into an empty document and deleting the whole text are proposals', async () => {
  assert.deepEqual(await propose('', { from: 0, insert: 'New text' }), [{ old_string: '', new_string: 'New text' }])
  assert.deepEqual(await propose('Old text', { from: 0, to: 8 }), [{ old_string: 'Old text', new_string: '' }])
})

const highlight = fs.readFileSync('web/js/30-highlight-theme.js', 'utf8'), completion = fs.readFileSync('web/js/20-completions.js', 'utf8')
const posOfLine = (t, line) => { let p = 0; for (let l = 1; l < line; l++) { p = t.indexOf('\n', p) + 1; if (!p) return t.length } return p }
function placed(text, threads, ranges = {}) { // initRanges and mapThreads over a live text; ranges: what the stored positions say now
  const c = vm.createContext({ window: {}, activeFile: '', mainThreads: null, popAnchor: null, shadow: '', getT: () => c.text, text, threads, posOfLine, gutter() {}, refreshHl() {}, dirtyAnchor() {},
    timers: [], setTimeout: fn => c.timers.push(fn), typstParser: null })
  const sync = fs.readFileSync('web/js/40-editor-sync.js', 'utf8')
  vm.runInContext(sync.slice(sync.indexOf('function diffSpan'), sync.indexOf('const diffMap')), c)
  vm.runInContext(completion.slice(completion.indexOf('function tokenCut'), completion.indexOf('function refreshHl')), c)
  vm.runInContext(code.slice(code.indexOf('function suggestionCore'), code.indexOf('function suggestionCard')), c)
  vm.runInContext(highlight.slice(highlight.indexOf('function mapThreads'), highlight.indexOf('// A block replacement')), c)
  c.commentY = () => c.text ? { ytext: { toString: () => c.text } } : null
  c.resolveCommentRange = id => ranges[id]
  return c
}
test('a suggestion stands where the server says, reduced to the words it changes', () => {
  const text = 'one two\none two\n'
  const th = { suggestion_status: 'pending', suggestion_state: 'open', suggestion_old: 'one two', replacement: 'one three', anchor: 2, anchor_range: 'r' }
  const c = placed('', [th], { r: { from: 8, to: 15 } })
  c.initRanges()
  assert.equal(th.a, undefined) // before the first sync there is no text to stand in
  c.text = text
  c.initRanges()
  assert.deepEqual([th.a, th.b, th._moved], [12, 15, false]) // the second "two", though the passage stands there twice
})
test('an edit in the text of a suggestion hides it and asks the server again, an edit next to it does not', () => {
  const th = { suggestion_status: 'pending', suggestion_state: 'open', suggestion_old: 'one two', replacement: 'one three', anchor: 1, anchor_range: 'r' }
  const c = placed('one two', [th], { r: { from: 0, to: 7 } })
  c.initRanges()
  c.text = 'xx one two'
  c.mapThreads(p => p + 3, false, 7)
  assert.deepEqual([th.a, th.b, th._moved, c.timers.length], [7, 10, false, 0])
  c.text = 'xx one tXwo'
  c.mapThreads(p => p > 8 ? p + 1 : p, false, 10)
  assert.equal(th._moved, true)
  assert.equal(c.timers.length, 1)
  c.text = 'xx one two' // undone before the answer came
  c.mapThreads(p => p > 9 ? p - 1 : p, false, 11)
  assert.equal(th._moved, false)
})
test('a conflict stands on what the text says instead, and without a place on its line', () => {
  const known = { suggestion_status: 'pending', suggestion_state: 'conflict', suggestion_old: 'b', replacement: 'c', suggestion_now: 'hand', anchor: 2, anchor_range: 'r' }
  const lost = { suggestion_status: 'pending', suggestion_state: 'conflict', suggestion_old: 'b', replacement: 'c', suggestion_now: null, anchor: 2, anchor_range: null }
  const c = placed('a\nhand\n', [known, lost], { r: { from: 2, to: 6 } })
  c.initRanges()
  assert.deepEqual([known.a, known.b, known._moved], [2, 6, false])
  assert.deepEqual([lost.a, lost.b, lost._moved], [2, 2, false])
})
test('an empty buffer derives no range for a comment: real text must re-derive it after sync', () => {
  const threads = [{ quote: '', anchor: 1 }]
  const c = placed('', threads)
  c.initRanges()
  assert.ok(threads[0].a == null && threads[0].b == null) // no (0,0) ghost that a full-text insert delta would balloon to the whole doc
})
function decider(api) {
  const reply = { value: 'wait, why?', commitMentions() {} }, button = { disabled: false }, log = []
  const c = vm.createContext({ docId: 'd', openN: 1, docRole: 'owner', window: {}, t: k => k, commentTooLong: () => false, popDrafts: new Map(),
    document: { getElementById: () => reply, querySelectorAll: () => [button] }, closePop: () => log.push('close'), refresh: async () => { log.push('refresh') },
    toast: o => { log.push(o.title || o); c.undo = o.action?.onClick }, api: (m, url, body) => { log.push(url.replace('/api/docs/d/', '')); return api(url, body) } })
  vm.runInContext(code.slice(code.indexOf('const suggestionError'), code.indexOf('class SuggestionReplacement')), c)
  return { c, reply, button, log }
}
test('deciding sends an unsent answer first, runs once and can be undone', async () => {
  let release
  const { c, reply, button, log } = decider(url => url.endsWith('/accept') ? new Promise(r => { release = r }) : Promise.resolve())
  const th = { id: 's', anchor: 3, suggestion_state: 'open' }
  const first = c.decideSuggestion(th, 'accept')
  await c.decideSuggestion(th, 'accept') // a second click
  assert.equal(button.disabled, true)
  release(); await first
  assert.deepEqual(log, ['comments', 'suggestions/s/accept', 'close', 'refresh', 'comments.suggestionaccepted'])
  assert.equal(reply.value, '')
  log.length = 0
  await c.undo()
  assert.deepEqual(log, ['suggestions/s/reopen', 'close', 'refresh'])
})
test('a refused decision says why and shows how the suggestion stands now', async () => {
  const sent = []
  const { c, button, log } = decider((url, body) => { sent.push(body); return url.endsWith('/accept') ? Promise.reject(Object.assign(Error('x'), { status: 409, detail: { code: 'decided' } })) : Promise.resolve() })
  await c.decideSuggestion({ id: 's', anchor: 3, suggestion_state: 'conflict', suggestion_now: 'hand' }, 'accept')
  assert.equal(sent[1].now, 'hand') // the passage the reviewer saw
  assert.deepEqual(log, ['comments', 'suggestions/s/accept', 'comments.suggestionDecided', 'refresh'])
  assert.equal(button.disabled, false)
})
test('the texts of a proposal get the line breaks of the editor, conflicts included', async () => {
  const { EditorState } = await import(pathToFileURL(path.resolve('web/static/vendor-cm.js')).href)
  const packages = fs.readFileSync('web/js/features/zz-change-packages.js', 'utf8'), sync = fs.readFileSync('web/js/40-editor-sync.js', 'utf8')
  const c = vm.createContext({ EditorState, t: k => k, sessionSequence: 0 })
  vm.runInContext(sync.slice(sync.indexOf('function diffSpan'), sync.indexOf('const diffMap')), c)
  vm.runInContext(packages.slice(packages.indexOf('const plainBreaks'), packages.indexOf('function sessionFiles')), c)
  vm.runInContext(packages.slice(packages.indexOf('function sessionConflictRanges'), packages.indexOf('function openSessionConflict')), c)
  const file = c.sessionRuntime({ id: 'f', action: 'modify', base: 'a\r\nb\r\nhand\r\n', content: 'a long\r\nb\r\nhand\r\n',
    changes: [{ id: '1', old_string: 'a\r\n', new_string: 'a long\r\n' }], conflicts: [{ id: '2', old_string: 'c\r\n', new_string: 'd\r\n', now: 'hand\r\n' }] })
  assert.equal(file.content, 'a long\nb\nhand\n')
  assert.equal(file.delta.apply(file.state.doc).toString(), file.content)
  const [clash] = c.sessionConflictRanges(file)
  assert.equal(file.content.slice(clash.a, clash.b), 'hand\n') // behind an earlier change
  assert.equal(c.sessionChanged({ ...file, content: file.base }), true) // a proposal of conflicts only is still one
})
test('a comment with an empty quote stays unset pre-sync and derives its anchor line after the sync', () => {
  const threads = [{ quote: '', anchor: 3 }]
  const c = vm.createContext({ window: {}, getT: () => '', threads, posOfLine })
  const source = fs.readFileSync('web/js/30-highlight-theme.js', 'utf8')
  vm.runInContext(source.slice(source.indexOf('function initRanges')), c)
  c.initRanges()
  assert.ok(threads[0].a == null) // openDoc pre-sync on '' must not cache a (0,0) range
  const text = 'one\ntwo\nthree text\nfour'
  c.getT = () => text
  c.initRanges()
  assert.equal(threads[0].a, text.indexOf('three text'))
  assert.equal(threads[0].b, text.indexOf('three text') + 'three text'.length)
})
test('two edits on adjacent lines stay separate suggestions (no giant cross-merge)', async () => {
  const changes = await propose('alpha\nbeta\n', [{ from: 0, to: 5, insert: 'ALPHA' }, { from: 6, to: 10, insert: 'BETA' }])
  assert.equal(changes.length, 2)
  assert.deepEqual(changes.map(c => c.old_string), ['alpha\n', 'beta\n'])
  assert.deepEqual(changes.map(c => c.new_string), ['ALPHA\n', 'BETA\n'])
})
test('a clean suggestion draft removes a previously stored draft', () => {
  const removed = []
  const c = vm.createContext({ window: { suggestionDraft: { changed: false } }, localStorage: { removeItem: key => removed.push(key) }, draftStashKey: () => 'draft' })
  vm.runInContext(code.slice(code.indexOf('function stashSuggestionDraft'), code.indexOf('async function startSuggestionDraft')), c)
  assert.equal(c.stashSuggestionDraft(), true)
  assert.deepEqual(removed, ['draft'])
})

test('repeated sentences across a two-language draft fuse the document-end insert into one valid suggestion', async () => {
  const base = 'Erster Satz\nFirst sentence\nSelber Satz\nSelber Satz\n'
  const changes = await propose(base, [{ from: 27, insert: 'NEU' }, { from: base.length, insert: 'X' }])
  assert.equal(changes.length, 1) // fused: strict-overlap splitting produced two filings with a duplicate/empty old and a guaranteed 409
  assert.ok(changes.every(c => base.split(c.old_string).length === 2)) // backend create_batch accepts: every old occurs exactly once
  const [c] = changes
  assert.ok(c.new_string.includes('NEU') && c.new_string.endsWith('X'))
})

test('a draft batch that would be ambiguous refuses to send instead of a 409 storm', async () => {
  const { EditorState } = await import(pathToFileURL(path.resolve('web/static/vendor-cm.js')).href)
  const base = 'Erster Satz\nSelber Satz\nErster Satz\nSelber Satz\n'
  const state = EditorState.create({ doc: base })
  const cs = state.changes([{ from: 0, insert: 'X' }, { from: base.length, insert: 'Y' }])
  const toasts = []
  const c = vm.createContext({
    window: { suggestionDraft: { base, changed: true, busy: false, changes: cs, view: { state: { doc: { toString: () => cs.apply(state.doc).toString() } } } } },
    shadow: base, t: key => key, toast: key => toasts.push(key), api: () => { throw Error('must not hit the network') } })
  c.suggestionChanges = () => [{ old_string: 'Erster Satz\n', new_string: 'XErster Satz\n' }] // stands twice in the text
  vm.runInContext(code.slice(code.indexOf('async function sendSuggestionDraft'), code.indexOf('async function leaveSuggestionDraft')), c)
  assert.equal(await c.sendSuggestionDraft(), false)
  assert.deepEqual(toasts, ['comments.suggestionConflict'])
  assert.equal(c.window.suggestionDraft.busy, false) // the draft stays editable: no spam of rejected POSTs
})

test('retyping removed text cancels the recorded change while preserving other edits', async () => {
  const { EditorState } = await import(pathToFileURL(path.resolve('web/static/vendor-cm.js')).href)
  const c = vm.createContext({})
  const sync = fs.readFileSync('web/js/40-editor-sync.js', 'utf8')
  vm.runInContext(sync.slice(sync.indexOf('function diffSpan'), sync.indexOf('const diffMap')), c)
  vm.runInContext(code.slice(code.indexOf('function normalizeSuggestionChanges'), code.indexOf('function draftRanges')), c)
  const base = EditorState.create({ doc: 'Hello world' })
  let state = base, changes = base.changes([])
  for (const edit of [{ from: 0, to: 5 }, { from: 0, insert: 'Hello' }, { from: 6, to: 11, insert: 'everyone' }]) {
    const transaction = state.update({ changes: edit })
    state = transaction.state
    changes = c.normalizeSuggestionChanges(base, state.doc.toString(), changes.compose(transaction.changes))
    if (state.doc.toString() === base.doc.toString()) assert.equal(changes.empty, true)
  }
  const ranges = []
  changes.iterChanges((from, to, a, b) => ranges.push([from, to, a, b]))
  assert.deepEqual(ranges, [[6, 11, 6, 14]])
})

test('draft edits bypass all document writes and comment anchor mutations', () => {
  const source = fs.readFileSync('web/js/30-highlight-theme.js', 'utf8')
  const calls = [], changes = {}
  const c = vm.createContext({ window: { suggestionDraft: {} }, recordSuggestionEdit: value => calls.push(value), queueContentRefresh: () => {},
    gutter: () => assert.fail('must not paint source anchors'), pushLocal: () => assert.fail('must not sync draft'), queueSave: () => assert.fail('must not save draft') })
  vm.runInContext(source.slice(source.indexOf('function onEdit'), source.indexOf('let anchorT')), c)
  c.onEdit(null, changes, 0)
  assert.deepEqual(calls, [changes])
})
test('accepting one draft change preserves the text of remaining changes', async () => {
  const { EditorState } = await import(pathToFileURL(path.resolve('web/static/vendor-cm.js')).href)
  const state = EditorState.create({ doc: 'first middle last' })
  const selected = state.changes({ from: 0, to: 5, insert: 'longer first' })
  const rest = state.changes({ from: 13, to: 17, insert: 'end' })
  assert.equal(rest.map(selected).apply(selected.apply(state.doc)).toString(), 'longer first middle end')
})

test('comment navigation uses mapped draft positions', async () => {
  const source = fs.readFileSync('web/js/70-comments-popovers.js', 'utf8')
  let dispatched, opened
  const c = vm.createContext({ window: { suggestionDraft: {} }, docId: 'doc', openN: 1, activeFile: '',
    getT: () => 'draft text', threadEditorRange: () => ({ from: 2, to: 6 }),
    cm: { dispatch: value => dispatched = value, focus() {}, state: { doc: { lineAt: () => ({ number: 1 }) } } },
    EditorView: { scrollIntoView() {} }, openPop: line => opened = line, $: () => ({ focus() {} }) })
  vm.runInContext(source.slice(source.indexOf('async function jumpThread'), source.indexOf('async function refresh(')), c)
  await c.jumpThread({ a: 1000, b: 2000 })
  assert.deepEqual(plain(dispatched.selection), { anchor: 2 })
  assert.equal(opened, 1)
})

test('multiline deletions retain the entire old text and open the shared popup directly', () => {
  let opened
  const c = vm.createContext({ WidgetType: class {}, el: (tag, cls, text) => ({ className: cls, textContent: text, dataset: {}, setAttribute() {} }),
    t: value => value, openSuggestionBox: node => opened = node })
  const ui = fs.readFileSync('web/js/70-comments-popovers.js', 'utf8')
  vm.runInContext(ui.slice(ui.indexOf('function bindPick('), ui.indexOf('function kb(')), c)
  vm.runInContext(code.slice(code.indexOf('class DraftDeletion'), code.indexOf('function sourceToEditor')) + ';globalThis.Deletion = DraftDeletion', c)
  const old = 'removed line\n'.repeat(100), widget = new c.Deletion({ key: '0:1300', old })
  const node = widget.toDOM()
  assert.equal(node.textContent, old)
  assert.equal(widget.lineBreaks, 100)
  assert.ok(node.className.includes('suggestionDeleted'))
  const down = { isPrimary: true, pointerType: 'touch', pointerId: 1, button: 0, clientX: 0, clientY: 0, timeStamp: 0, preventDefault() {}, stopPropagation() {} }
  node.onpointerdown(down)
  node.onpointerup({ ...down, clientY: 30 })
  assert.equal(opened, undefined)
  node.onpointerdown(down)
  node.onpointercancel()
  node.onpointerup(down)
  assert.equal(opened, undefined)
  node.onpointerdown(down)
  node.onpointerup({ ...down, timeStamp: 150 })
  assert.equal(opened, node)
  opened = undefined
  node.onpointerdown({ ...down, pointerType: 'mouse' })
  assert.equal(opened, node)
})
test('the sync fallback cannot publish recorded draft text', () => {
  const source = fs.readFileSync('web/js/40-editor-sync.js', 'utf8')
  const c = vm.createContext({ window: { suggestionDraft: {} }, setYText: () => assert.fail('draft leaked to source') })
  vm.runInContext(source.slice(source.indexOf('function pushLocal'), source.indexOf('function pullRemote')), c)
  c.pushLocal()
})
test('suggestion hits use the comment opener and include overlapping comments', () => {
  let opened
  const range = { key: '2:4', a: 2, b: 5 }
  const c = vm.createContext({ window: { suggestionDraft: {} }, draftRanges: () => [range],
    threads: [{ id: 'comment', a: 3, b: 6 }], threadEditorRange: th => ({ from: th.a, to: th.b }),
    cm: { state: { doc: { lineAt: () => ({ number: 1 }) } } }, openPop: (...args) => opened = args })
  vm.runInContext(code.slice(code.indexOf('function openSuggestionBox'), code.indexOf('function draftSuggestionCard')), c)
  const node = { dataset: { suggestionChange: range.key } }
  c.openSuggestionBox(node)
  assert.equal(opened[0], 1)
  assert.equal(opened[2].nodes[0], node)
  assert.deepEqual(plain(opened[2].threadIds), ['comment'])
})

test('source and draft comment positions map through replacement without changing source', async () => {
  const { EditorState } = await import(pathToFileURL(path.resolve('web/static/vendor-cm.js')).href)
  const base = EditorState.create({ doc: 'before old after' })
  const changes = base.changes({ from: 7, to: 10, insert: 'replacement' })
  const c = vm.createContext({ window: { suggestionDraft: { base: base.doc.toString(), changes } }, shadow: base.doc.toString() })
  const sync = fs.readFileSync('web/js/40-editor-sync.js', 'utf8')
  vm.runInContext(sync.slice(sync.indexOf('function diffSpan'), sync.indexOf('const deltaMap')), c)
  vm.runInContext(code.slice(code.indexOf('function sourceToEditor'), code.indexOf('function threadEditorRange')), c)
  assert.equal(c.sourceToEditor(11), 19)
  assert.equal(c.editorToSource(19), 11)
  assert.equal(c.editorToSource(8), 7)
  assert.equal(c.editorToSource(8, true), 10)
})

test('sent proposal highlights trim context before mapping into a new draft', async () => {
  const { EditorState } = await import(pathToFileURL(path.resolve('web/static/vendor-cm.js')).href)
  const base = 'before old after'
  const changes = EditorState.create({ doc: base }).changes({ from: 0, insert: 'prefix ' })
  const highlights = fs.readFileSync('web/js/20-completions.js', 'utf8')
  const sync = fs.readFileSync('web/js/40-editor-sync.js', 'utf8')
  const c = vm.createContext({ window: {}, threads: [{ id: 's', a: 7, b: 10, suggestion_status: 'pending', suggestion_state: 'open', suggestion_old: base, replacement: 'before new after' }],
    threadEditorRange: th => ({ from: c.window.suggestionDraft ? changes.mapPos(th.a, -1) : th.a, to: c.window.suggestionDraft ? changes.mapPos(th.b, 1) : th.b }),
    Decoration: { mark: spec => ({ range: (from, to) => ({ from, to, spec }) }) }, SuggestionReplacement: class { constructor() { this.text = '' } } })
  vm.runInContext(sync.slice(sync.indexOf('function diffSpan'), sync.indexOf('const diffMap')), c)
  vm.runInContext(highlights.slice(highlights.indexOf('function threadHighlights'), highlights.indexOf('function refreshHl')), c)
  vm.runInContext(code.slice(code.indexOf('function suggestionCore'), code.indexOf('function placeSuggestion')) + code.match(/const suggestionDrawn = .*/)[0], c)
  assert.deepEqual(plain(c.threadHighlights()).map(r => [r.from, r.to]), [[7, 10]])
  c.window.suggestionDraft = {}
  assert.deepEqual(plain(c.threadHighlights()).map(r => [r.from, r.to]), [[14, 17]])
})
test('draft gutter marks include mapped comments and new draft suggestions', () => {
  const source = fs.readFileSync('web/js/70-comments-popovers.js', 'utf8')
  let painted
  const c = vm.createContext({ window: { suggestionDraft: {} }, docId: 'doc', tplName: '', activeFile: '', marks: new Set(), markStyle: '',
    threads: [{ id: 'comment', anchor: 1, a: 0 }], threadEditorRange: () => ({ from: 20 }), draftRanges: () => [{ a: 40 }],
    cm: { state: { doc: { lines: 5, lineAt: pos => ({ number: pos / 10 + 1 }), line: n => ({ from: (n - 1) * 10 }) } },
      dispatch: value => painted = value.effects },
    ThreadDot: class { range(from) { return from } }, RangeSet: { of: ranges => ranges }, setMarks: { of: ranges => ranges } })
  vm.runInContext(source.slice(source.indexOf('function gutter'), source.indexOf('let popFresh')), c)
  c.gutter()
  assert.deepEqual(Array.from(c.marks).sort(), [3, 5])
  assert.deepEqual(plain(painted), [20, 40])
  c.threads = []
  c.marks.clear()
  c.gutter()
  assert.deepEqual(plain(painted), [40])
})
test('gutter opens every draft change on the same line', () => {
  let box
  const c = vm.createContext({ window: { suggestionDraft: {} }, threads: [], draftRanges: () => [{ key: 'a', a: 1, b: 2 }, { key: 'b', a: 4, b: 5 }],
    cm: { state: { doc: { lineAt: () => ({ number: 1 }) } }, dom: { querySelectorAll: () => [] } },
    openPop: (...args) => box = args[2] })
  vm.runInContext(code.slice(code.indexOf('function openLinePop'), code.indexOf('function draftSuggestionCard')), c)
  c.openLinePop(1)
  assert.equal(box.ranges.length, 2)
})

test('cards label comments and editors accept or reject a suggestion by name', async () => {
  const node = (tag, cls, text) => ({ tag, className: cls, textContent: text, style: {}, dataset: {}, children: [], classList: { add() {} },
    append(...items) { this.children.push(...items) }, appendChild(item) { this.children.push(item) }, setAttribute() {} })
  const calls = []
  const c = vm.createContext({ window: {}, docId: 'doc', openN: 1, docRole: 'editor', openedTrashed: false, user: 'editor',
    el: node, icoBtn: cls => node('button', cls), ICO_TRASH: 'trash', ICO_SEND: 'send', t: value => value,
    ago: () => 'now', colOf: () => 'blue', paintAvatar() {}, tokenSafeSpan: (old, span) => span, richText: text => node('p', 'tx', text), popDrafts: new Map(), wireMentions() {}, refresh() {},
    decideSuggestion: (...args) => { calls.push(args); return Promise.resolve() } })
  const sync = fs.readFileSync('web/js/40-editor-sync.js', 'utf8')
  vm.runInContext(sync.slice(sync.indexOf('function diffSpan'), sync.indexOf('const diffMap')), c)
  vm.runInContext(code.slice(0, code.indexOf('const suggestionError')), c)
  const comments = fs.readFileSync('web/js/70-comments-popovers.js', 'utf8')
  vm.runInContext(comments.slice(comments.indexOf('function agentLabel'), comments.indexOf('async function loadComments')), c)
  const walk = root => [root, ...root.children.flatMap(walk)]
  const th = { id: 's', username: 'author', created_at: '', replies: [], text: '', quote: '', suggestion_status: 'pending', suggestion_old: 'abc', replacement: 'axc', suggestion_state: 'open', a: 0 }
  const card = c.threadCard(th)
  assert.equal(walk(card).filter(n => n.textContent === 'comments.accept').length, 1)
  assert.equal(walk(card).find(n => n.title === 'comments.delThread'), undefined)
  await walk(card).find(n => n.textContent === 'comments.reject').onclick()
  assert.equal(calls[0][1], 'reject')
  const comment = c.threadCard({ ...th, suggestion_status: null })
  assert.ok(walk(comment).some(n => n.textContent === 'comments.newAria'))
})

test('editors decide a conflict on the text of now, its author can withdraw it, others can do nothing', async () => {
  const node = (tag, cls, text) => ({ tag, className: cls, textContent: text, style: {}, dataset: {}, children: [], classList: { add() {} },
    append(...items) { this.children.push(...items) }, appendChild(item) { this.children.push(item) }, setAttribute() {} })
  const calls = []
  const mkCtx = (docRole, user) => {
    const c = vm.createContext({ window: {}, docId: 'doc', openN: 1, docRole, openedTrashed: false, user,
      el: node, icoBtn: cls => node('button', cls), ICO_TRASH: 'trash', ICO_SEND: 'send', ICO_EDIT: 'edit', t: value => value,
      ago: () => 'now', colOf: () => 'blue', paintAvatar() {}, tokenSafeSpan: (old, span) => span, richText: text => node('p', 'tx', text), popDrafts: new Map(), wireMentions() {}, refresh() {}, api: () => { throw Error('must not call DELETE') },
      decideSuggestion: (...args) => { calls.push(args); return Promise.resolve() } })
    const sync = fs.readFileSync('web/js/40-editor-sync.js', 'utf8')
    vm.runInContext(sync.slice(sync.indexOf('function diffSpan'), sync.indexOf('const diffMap')), c)
    vm.runInContext(code.slice(0, code.indexOf('const suggestionError')), c)
    const comments = fs.readFileSync('web/js/70-comments-popovers.js', 'utf8')
    vm.runInContext(comments.slice(comments.indexOf('function agentLabel'), comments.indexOf('async function loadComments')), c)
    return c
  }
  const walk = root => [root, ...root.children.flatMap(walk)]
  const th = { id: 's1', username: 'alice', created_at: '', replies: [], text: '', quote: 'abc', suggestion_status: 'pending', suggestion_old: 'abc', replacement: 'axc', suggestion_state: 'conflict', suggestion_now: 'hand', a: 0 }
  const ownerCard = mkCtx('owner', 'alice').threadCard(th)
  assert.ok(walk(ownerCard).some(n => n.className === 'sugNow' && n.textContent === 'hand'))
  await walk(ownerCard).find(n => n.textContent === 'comments.reject').onclick()
  assert.equal(calls[0][1], 'reject')
  walk(ownerCard).find(n => n.textContent === 'comments.suggestionUse').onclick()
  assert.equal(calls[1][1], 'accept')
  const authorCard = mkCtx('reviewer', 'alice').threadCard(th)
  assert.ok(!walk(authorCard).some(n => n.className === 'sugAccept'))
  walk(authorCard).find(n => n.title === 'comments.withdraw').onclick()
  assert.equal(calls[2][1], 'reject')
  assert.ok(!walk(mkCtx('reviewer', 'bob').threadCard(th)).some(n => n.textContent === 'comments.reject' || ['comments.withdraw', 'comments.reject', 'comments.delThread'].includes(n.title)))
})

test('conflicted pending suggestions mark anchor line cleanly without slicing or replacement widgets', () => {
  const highlights = fs.readFileSync('web/js/20-completions.js', 'utf8')
  const sync = fs.readFileSync('web/js/40-editor-sync.js', 'utf8')
  let widgetCreated = false
  const c = vm.createContext({
    window: {},
    threads: [{ id: 's1', a: 10, b: 30, suggestion_state: 'conflict', suggestion_status: 'pending', suggestion_old: 'old text', replacement: 'new text' }],
    threadEditorRange: th => ({ from: th.a, to: th.b }),
    Decoration: {
      mark: spec => ({ range: (from, to) => ({ from, to, spec }) }),
      widget: spec => ({ range: pos => ({ pos, spec }) }),
    },
    SuggestionReplacement: class { constructor() { widgetCreated = true; this.text = 'new' } },
  })
  vm.runInContext(sync.slice(sync.indexOf('function diffSpan'), sync.indexOf('const diffMap')), c)
  vm.runInContext(highlights.slice(highlights.indexOf('function threadHighlights'), highlights.indexOf('function refreshHl')), c)
  vm.runInContext(code.slice(code.indexOf('function suggestionCore'), code.indexOf('function placeSuggestion')) + code.match(/const suggestionDrawn = .*/)[0], c)
  const out = plain(c.threadHighlights())
  assert.equal(widgetCreated, false)
  assert.equal(out.length, 1)
  assert.deepEqual([out[0].from, out[0].to], [10, 30])
  assert.ok(out[0].spec.class.includes('cm-suggestion-conflict'))
})
test('deleted commented text leaves no gutter marker and a deleted suggestion base no replacement', () => {
  const source = fs.readFileSync('web/js/70-comments-popovers.js', 'utf8')
  const c = vm.createContext({ window: {}, docId: 'doc', tplName: '', activeFile: '', marks: new Set(), markStyle: '',
    threads: [{ id: 'gone', anchor: 4, a: null, _deleted: true }, { id: 'moved', anchor: 4, a: 10 }],
    threadEditorRange: th => ({ from: th.a }),
    cm: { state: { doc: { lines: 5, lineAt: pos => ({ number: pos / 10 + 1 }), line: n => ({ from: (n - 1) * 10 }) } }, dispatch() {} },
    ThreadDot: class { range(from) { return from } }, RangeSet: { of: ranges => ranges }, setMarks: { of: ranges => ranges } })
  vm.runInContext(source.slice(source.indexOf('function gutter'), source.indexOf('let popFresh')), c)
  c.gutter()
  assert.deepEqual(Array.from(c.marks), [2])
  const highlights = fs.readFileSync('web/js/20-completions.js', 'utf8')
  const sync = fs.readFileSync('web/js/40-editor-sync.js', 'utf8')
  const widgets = []
  const h = vm.createContext({ window: { suggestionDraft: {} }, threads: [{ id: 's', a: 0, b: 7, suggestion_status: 'pending', suggestion_state: 'open', suggestion_old: 'Einsatz', replacement: 'Pilot' }],
    threadEditorRange: () => ({ from: 3, to: 3 }), tokenSafeSpan: (old, span) => span,
    Decoration: { mark: spec => ({ range: (from, to) => ({ from, to, spec }) }), widget: spec => ({ range: at => { widgets.push(at); return { at } } }) },
    SuggestionReplacement: class { constructor() { this.text = 'Pilot' } } })
  vm.runInContext(sync.slice(sync.indexOf('function diffSpan'), sync.indexOf('const diffMap')), h)
  vm.runInContext(highlights.slice(highlights.indexOf('function threadHighlights'), highlights.indexOf('function refreshHl')), h)
  vm.runInContext(code.slice(code.indexOf('function suggestionCore'), code.indexOf('function placeSuggestion')) + code.match(/const suggestionDrawn = .*/)[0], h)
  h.threadHighlights()
  assert.deepEqual(widgets, [])
})

test('text added on the empty last line keeps a passage the server can find once', async () => {
  for (const base of ['= Title\nWe asked 25 people.\n', 'a\n\n', 'x\nx\n', '\n']) {
    const [change, ...rest] = await propose(base, { from: base.length, insert: 'New.' })
    assert.equal(rest.length, 0)
    assert.ok(change.old_string, JSON.stringify(base))
    assert.equal(base.split(change.old_string).length, 2, JSON.stringify(base))
    assert.equal(base.replace(change.old_string, () => change.new_string), base + 'New.')
  }
  assert.deepEqual(await propose('', { from: 0, insert: 'New.' }), [{ old_string: '', new_string: 'New.' }])
  assert.equal((await propose('one\ntwo\nthree\n', [{ from: 0, to: 3, insert: 'ONE' }, { from: 14, insert: 'End.' }])).length, 2)
})
