const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const vm = require('node:vm')

test('an inbox answer that a later request overtook does not hide the new entry', async () => {
  const source = fs.readFileSync('web/js/features/inbox.js', 'utf8')
  const answers = []
  const context = vm.createContext({
    loadWatch: async () => {}, welcomeOn: () => false, paintWelcome() {}, paintInboxBadge() {}, $: () => ({ style: { display: 'none' } }),
    api: () => new Promise(done => answers.push(done)),
  })
  vm.runInContext(source.slice(source.indexOf('let inboxItems'), source.indexOf('\n}', source.indexOf('async function loadInbox')) + 2), context)
  const first = vm.runInContext('loadInbox()', context), second = vm.runInContext('loadInbox()', context)
  answers[1]({ items: ['mention'], unread: 1 })
  await second
  answers[0]({ items: [], unread: 0 })
  await first
  assert.equal(vm.runInContext('inboxUnread', context), 1)
  assert.equal(vm.runInContext('inboxItems.length', context), 1)
})

test('the first project ends the start page for new users even while another page is open', () => {
  const source = fs.readFileSync('web/js/60-docs.js', 'utf8')
  const line = source.indexOf('if (welcomeOn()) paintWelcome() // recent documents follow the list')
  assert.ok(line > 0)
  const paint = source.slice(line, source.indexOf('if (held', line))
  for (const open of [true, false]) {
    const calls = []
    vm.runInNewContext(paint, { welcomeOn: () => open, paintWelcome: () => calls.push('paint'), welcomeStartsOn: () => calls.push('remember') })
    assert.deepEqual(calls, [open ? 'paint' : 'remember']) // painting remembers it as well
  }
})

test('a name typed before the list of members was there gets its suggestions when the list arrives', async () => {
  const source = fs.readFileSync('web/js/86-insert-tools.js', 'utf8')
  const start = source.indexOf('async function loadMembers()')
  for (const open of [false, true]) {
    const events = []
    const inp = { matches: s => s === '[data-comment-input]', dispatchEvent: e => events.push(e.type) }
    const context = vm.createContext({
      docId: 'd', openN: 1, members: [], mentionAgents: [], popAnchor: null, paintMentionIcon() {}, Event,
      document: { activeElement: inp, querySelectorAll: () => [], querySelector: () => open ? {} : null },
      api: async () => ({ members: ['bob'], agents: [] }),
    })
    await vm.runInContext(source.slice(start, source.indexOf('\n}', start) + 2) + '; loadMembers()', context)
    assert.deepEqual(events, open ? [] : ['input']) // an open list keeps its selection
  }
})

test('a list from before a document was opened does not close it', async () => {
  const source = fs.readFileSync('web/js/60-docs.js', 'utf8')
  const start = source.indexOf('async function refreshSidebar()')
  const code = source.slice(start, source.indexOf('\n}', start) + 2)
  for (const late of [true, false]) {
    let closed = 0, painted = 0, answer
    const env = { Promise, sideN: 0, openN: 1, docId: 'new', docRole: 'owner', sideResourcesDirty: false, projects: [],
      closeView: () => closed++, paintOwn: () => painted++, holdPaint: () => false, sideFocusKey: () => null, importLocalPins: async () => {},
      document: { body: { classList: { contains: () => false } } }, window: { __navFadeArmed: true }, $: () => ({}), globalThis: {},
      api: (method, path) => path === '/api/docs' ? new Promise(done => { answer = done }) : Promise.resolve({ projects: [] }) }
    const world = new Proxy(env, { has: () => true, get: (o, key) => key === Symbol.unscopables ? undefined : key in o ? o[key] : () => {} })
    const refreshed = new Function('world', `with (world) { ${code}; return refreshSidebar() }`)(world)
    if (late) env.openN++ // the document was created while the list was on its way
    answer({ own: [], shared: [], trash: [] })
    await refreshed
    assert.equal(painted, 1)
    assert.equal(closed, late ? 0 : 1) // without a new document, one that is missing from the list is gone
  }
})
