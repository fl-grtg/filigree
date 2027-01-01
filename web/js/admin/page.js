// Account administration (/admin) and the page behind a password link (/set-password). Shares t() with the editor.
// Names and notes come from people: they only ever become text nodes, never HTML.
const $ = id => document.getElementById(id)
const h = (tag, props = {}, ...kids) => {
  const n = document.createElement(tag)
  for (const [k, v] of Object.entries(props)) if (v != null) k in n && k !== 'role' ? n[k] = v : n.setAttribute(k, v)
  n.append(...kids.flat(2).filter(x => x != null && x !== false))
  return n
}
const PATHS = {
  users: '<circle cx="6" cy="5.4" r="2.5"/><path d="M1.6 13.4c.4-2.7 2-4.1 4.4-4.1s4 1.4 4.4 4.1M10.6 3.1a2.4 2.4 0 0 1 0 4.6M12.2 9.7c1.3.6 2.1 1.8 2.3 3.7"/>',
  shield: '<path d="M8 1.8l5 1.9v3.8c0 3.2-2 5.5-5 6.7-3-1.2-5-3.5-5-6.7V3.7z"/><path d="M5.8 8l1.6 1.6 2.9-3.1"/>',
  shieldOff: '<path d="M8 1.8l5 1.9v3.8c0 3.2-2 5.5-5 6.7-3-1.2-5-3.5-5-6.7V3.7z"/><path d="M6.2 6.2l3.6 3.6M9.8 6.2L6.2 9.8"/>',
  block: '<circle cx="8" cy="8" r="5.8"/><path d="M4 4l8 8"/>',
  open: '<circle cx="8" cy="8" r="5.8"/><path d="M5.4 8.2l1.8 1.8 3.4-3.8"/>',
  mail: '<rect x="1.8" y="3.4" width="12.4" height="9.4" rx="1.5"/><path d="M2.2 4.4L8 8.8l5.8-4.4"/>',
  log: '<circle cx="8" cy="8" r="5.8"/><path d="M8 4.8V8l2.2 1.6"/>',
  back: '<path d="M9.8 3.6L5.4 8l4.4 4.4"/>',
  search: '<circle cx="7" cy="7" r="4.5"/><path d="M10.5 10.5L14 14"/>',
  key: '<circle cx="5.2" cy="10.8" r="2.7"/><path d="M7.2 8.8l5.6-5.6M10.6 5.4l1.9 1.9"/>',
  out: '<path d="M6.5 2.5H4A1.5 1.5 0 0 0 2.5 4v8A1.5 1.5 0 0 0 4 13.5h2.5M10 5.2L12.8 8 10 10.8M12.8 8H6"/>',
  trash: '<path d="M2.5 4.2h11M6.2 4.2V2.6h3.6v1.6M4.2 4.2l.7 9.2h6.2l.7-9.2M6.6 6.8v3.8M9.4 6.8v3.8"/>',
  hand: '<path d="M2 5.2h9.4M8.8 2.6l2.8 2.6-2.8 2.6M14 10.8H4.6M7.2 8.2l-2.8 2.6 2.8 2.6"/>',
  plug: '<path d="M5.5 2v3.3M10.5 2v3.3M3.5 5.3h9v2.2a4.5 4.5 0 0 1-9 0zM8 12v2.2"/>',
  plus: '<path d="M8 3v10M3 8h10"/>', close: '<path d="M4 4l8 8M12 4l-8 8"/>', up: '<path d="M3 10.5L8 5.5l5 5"/>',
  disk: '<path d="M1 9 3 3h10l2 6"/><rect x="1" y="9" width="14" height="5" rx="1.5"/><path d="M4 11.5h.1M7 11.5h.1"/>',
  theme: '<path d="M13.2 9.6A5.6 5.6 0 0 1 6.4 2.8 5.6 5.6 0 1 0 13.2 9.6z"/>',
}
const icon = name => { // only our own fixed paths
  const box = document.createElement('template')
  box.innerHTML = `<svg class="ico" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${PATHS[name]}</svg>`
  return box.content.firstChild
}
let data = null, view = 'all', query = '', sort = { by: 'name', down: false }, picked = '', noteT = 0

async function api(method, path, body) {
  const r = await fetch(path, { method, headers: body ? { 'Content-Type': 'application/json' } : {}, body: body && JSON.stringify(body) })
  if (r.ok) return r.json()
  const locked = r.status === 409 && String((await r.json().catch(() => ({}))).detail).startsWith('Unblock')
  const known = { 401: 'admin.signedOutT', 404: 'admin.gone', 409: locked ? 'admin.unblockFirst' : 'admin.lastAdmin', 429: 'admin.busy' }[r.status]
  throw Object.assign(new Error(t(known || 'admin.failed')), { status: r.status })
}
const big = text => text.split(/(∞)/).map(x => x === '∞' ? h('span', { className: 'inf' }, x) : x)
const say = text => { $('note').replaceChildren(...big(text)); clearTimeout(noteT); noteT = setTimeout(() => { $('note').textContent = '' }, 4000) }
const day = iso => new Date(iso).toLocaleDateString(langCur, { dateStyle: 'medium' })
const moment = iso => new Date(iso).toLocaleString(langCur, { dateStyle: 'medium', timeStyle: 'short' })
const NO_LIMIT = 2 ** 50
const size = n => {
  if (n >= NO_LIMIT) return '∞'
  let i = 0
  while (n >= 1000 && i < 3) { n /= 1024; i++ }
  return n.toLocaleString(langCur, { maximumFractionDigits: n < 10 && i ? 1 : 0 }) + '\u00a0' + ['B', 'KB', 'MB', 'GB'][i]
}
function ago(iso) {
  if (!iso) return t('admin.never')
  const min = Math.round((Date.now() - new Date(iso)) / 60000)
  if (min < 20) return t('admin.now') // the server writes it at most every 15 minutes
  const f = new Intl.RelativeTimeFormat(langCur, { numeric: 'auto' })
  if (min < 60) return f.format(-min, 'minute')
  if (min < 1440) return f.format(-Math.round(min / 60), 'hour')
  return min < 43200 ? f.format(-Math.round(min / 1440), 'day') : day(iso)
}
const COLORS = ['#c2410c', '#059669', '#7c3aed', '#0369a1', '#be123c', '#a16207', '#0f766e', '#4338ca', '#b91c1c', '#15803d', '#9333ea', '#0e7490'] // same as in the editor, see colOf()
function face(name, picture) {
  const color = COLORS[[...name].reduce((a, c) => (a * 31 + c.charCodeAt(0)) >>> 0, 7) % COLORS.length]
  const n = h('span', { className: 'av', 'aria-hidden': 'true' }, picture ? '' : name.slice(0, 2).toUpperCase())
  n.style.background = picture ? `${color} url("/api/avatar/${encodeURIComponent(name)}") center/cover` : color
  return n
}
const userOf = name => data.users.find(u => u.name === name)
const tags = (u, since) => {
  const role = [u.name === data.me && t('admin.you'), u.admin && t('admin.admin')].filter(Boolean).join(', ')
  return [role && h('small', {}, role), u.blocked && h('small', { className: 'bad' }, since ? `${t('admin.blockedSince')} ${day(u.blocked)}` : t('admin.blocked'))]
}
const method = u => t(u.password && u.sso ? 'admin.pwSso' : u.sso ? 'admin.sso' : 'admin.pw')
const button = (text, onclick, className = 'btn') => h('button', { type: 'button', className, onclick }, text)

// --- dialogs ---
function show(title, ...kids) {
  $('ask').replaceChildren(h('h2', { id: 'askT' }, title), ...kids.flat().filter(Boolean))
  if (!$('ask').open) $('ask').showModal()
}
function ask({ title, body = [], ok, bad, ready = () => true, run }) {
  const err = h('p', { className: 'err', role: 'alert' }), go = h('button', { className: 'save primary' + (bad ? ' danger' : '') }, ok)
  let busy = false
  const check = () => { go.disabled = busy || !ready() }
  show(title, h('form', { oninput: check, onsubmit: async e => {
    e.preventDefault(); busy = true; check(); err.textContent = ''
    try { await run() } catch (x) { err.textContent = x.message } finally { busy = false; check() }
  } }, body, err, h('div', { className: 'buttons' }, button(t('common.cancel'), () => $('ask').close()), go)))
  check()
}
function showLink(title, text, url) { // one line, or several to pass on together
  const lines = url.split('\n').length, box = h(lines > 1 ? 'textarea' : 'input', { readOnly: true, value: url, rows: lines > 1 ? lines : null, 'aria-label': title, onfocus: () => box.select() })
  const copy = button(t(lines > 1 ? 'admin.copyAll' : 'admin.copy'), async () => {
    try { await navigator.clipboard.writeText(url) } catch (e) { box.select(); document.execCommand('copy') } // no clipboard API on plain http
    copy.textContent = t('admin.copied')
  })
  copy.className = 'save primary'
  show(title, h('p', {}, text), h('div', { className: 'link' }, box), h('div', { className: 'buttons' }, button(t('admin.done'), () => $('ask').close()), copy))
  copy.focus()
}
const para = text => h('p', {}, text)
const field = (text, input) => h('label', { className: 'field' }, text, input)
function choice(options, change) { // the dropdown of the editor's settings. A <select> opens the system's own menu in some browsers
  const b = h('button', { type: 'button', className: 'choice', 'aria-haspopup': 'menu' })
  const items = options.map(([value, text]) => h('button', { type: 'button', role: 'menuitem', value, onclick: () => { menu.hidePopover(); b.set(value) } }, text))
  const menu = h('div', { className: 'choices', role: 'menu', popover: 'auto', ontoggle: e => e.newState === 'open' && items.find(x => x.value === b.value).focus(),
    onbeforetoggle: () => { const r = b.getBoundingClientRect(); Object.assign(menu.style, { left: r.left + 'px', top: r.bottom + 4 + 'px', width: r.width + 'px' }) },
    onkeydown: e => {
      const step = { ArrowDown: 1, ArrowUp: -1 }[e.key]
      if (step) { e.preventDefault(); items.at((items.indexOf(document.activeElement) + step) % items.length).focus() }
    } }, items)
  b.set = value => { b.value = value; b.textContent = items.find(x => x.value === value).textContent; change() }
  b.popoverTargetElement = b.menu = menu
  return b
}

// --- one account: the panel over the edge of the list ---
const act = (name, path, body = {}) => api('POST', `/api/admin/users/${encodeURIComponent(name)}/${path}`, body)
async function finish(text) { $('ask').close(); await load().catch(e => { text += ' ' + e.message }); say(text) }
const LINKS = {
  reset: async name => {
    const r = await act(name, 'reset-link')
    showLink(t('admin.resetDone', { name }), t('admin.resetDoneT', { name, date: moment(r.expires) }), `${location.origin}/set-password#${r.token}`)
    load()
  },
  out: name => {
    const keys = h('input', { type: 'checkbox' })
    ask({ title: t('admin.outQ', { name }), body: [para(t('admin.outQT')), userOf(name).keys > 0 && h('label', { className: 'check' }, keys, h('span', {}, t('admin.outKeys', { n: userOf(name).keys }), h('span', {}, t('admin.outKeysT'))))], ok: t('admin.outB'),
      run: async () => { await act(name, 'sign-out', { keys: keys.checked }); await finish(t('admin.outOk', { name })) } })
  },
  block: name => ask({ title: t('admin.blockQ', { name }), body: [para(t('admin.blockQT'))], ok: t('admin.blockB'), bad: true,
    run: async () => { await act(name, 'block', { on: true }); await finish(t('admin.blockOk', { name })) } }),
  unblock: async name => { await act(name, 'block', { on: false }); await finish(t('admin.unblockOk', { name })) },
  limit: async name => {
    await load() // how much is in use may have changed since the page was opened
    const u = userOf(name), GB = 1024 ** 3
    if (!u) return
    const gb = h('input', { type: 'number', min: .01, max: 100000, step: 'any', required: true, 'aria-label': t('admin.limitOwn'), value: +((u.own_limit < NO_LIMIT && u.own_limit || data.limit) / GB).toFixed(2) })
    const unit = h('div', { className: 'gb' }, gb), use = para(''), over = h('p', { className: 'err', role: 'status' }, t('admin.limitOver', { size: size(u.storage) }))
    const wanted = () => ({ none: NO_LIMIT, own: Math.round(gb.value * GB) })[kind.value] ?? null
    const fit = () => {
      const cap = wanted() ?? (u.own_limit ? data.limit : u.limit), full = u.storage > cap
      unit.hidden = gb.disabled = kind.value !== 'own'
      use.replaceChildren(...big(t('admin.of', { a: size(u.storage), b: size(cap) })))
      use.style.visibility = full ? 'hidden' : ''; over.style.visibility = full ? '' : 'hidden' // both keep their place: nothing moves
    }
    const kind = choice([['default', t('admin.limitDefault', { size: size(data.limit) })], ['own', t('admin.limitOwn')], ['none', t('admin.limitNone')]], fit)
    kind.set(!u.own_limit ? 'default' : u.own_limit < NO_LIMIT ? 'own' : 'none')
    ask({ title: t('admin.limitQ', { name }), body: h('div', { className: 'limit', oninput: fit }, h('div', {}, kind, kind.menu, unit), h('div', {}, use, over)), ok: t('common.save'),
      run: async () => { const limit = wanted(); await act(name, 'storage-limit', { limit }); await finish(`${t('admin.limitQ', { name })}: ${size(limit ?? data.limit)}`) } })
  },
  make: name => ask({ title: t('admin.makeQ', { name }), body: [para(t('admin.makeQT'))], ok: t('admin.make'),
    run: async () => { await act(name, 'admin', { on: true }); await finish(t('admin.makeOk', { name })) } }),
  drop: name => ask({ title: t('admin.dropQ', { name }), body: [para(t(name === data.me ? 'admin.dropSelf' : 'admin.dropQT'))], ok: t('admin.drop'),
    run: async () => { await act(name, 'admin', { on: false }); if (name === data.me) location.reload(); else await finish(t('admin.dropOk', { name })) } }),
  tf: name => ask({ title: t('admin.tfQ', { name }), body: [para(t('admin.tfQT'))], ok: t('admin.tfReset'), bad: true,
    run: async () => { await act(name, 'reset-two-factor'); await finish(t('admin.logTwoFactor', { actor: data.me, target: name })) } }),
  pk: name => ask({ title: t('admin.pkQ', { name }), body: [para(t('admin.pkQT'))], ok: t('admin.pkReset'), bad: true,
    run: async () => { await act(name, 'reset-passkeys'); await finish(t('admin.logPasskeys', { actor: data.me, target: name })) } }),
  del: async name => {
    const plan = await api('GET', `/api/admin/users/${encodeURIComponent(name)}/delete`)
    const typed = h('input', { type: 'text', autocomplete: 'off', spellcheck: false })
    const rows = Object.entries(plan.to).map(([to, n]) => h('li', {}, icon('hand'), t(n === 1 ? 'admin.delTo1' : 'admin.delTo', { n, name: to })))
    const lost = t(plan.lost === 1 ? 'admin.delLost1' : 'admin.delLost', { n: plan.lost })
    if (plan.lost) rows.push(h('li', { className: 'bad' }, icon('trash'), lost))
    ask({ title: t('admin.delQ', { name }), ok: t('admin.delGo'), bad: true, ready: () => typed.value.trim() === name,
      body: [h('ul', {}, rows), plan.others > 0 && h('p', { className: 'err' }, t('admin.delOthers', { n: plan.others })), para(t('admin.delTip')), field(t('admin.delType', { name }), typed)],
      run: async () => { await act(name, 'delete', { confirm: name }); picked = ''; await finish(t('admin.delOk', { name })) } })
  },
}
function action(u, key, pic, title, { bad, off } = {}) {
  return h('button', { type: 'button', disabled: !!off, className: 'mgItem act' + (bad ? ' danger' : ''), id: 'act-' + key, onclick: async e => {
    const b = e.currentTarget
    b.disabled = true
    try { await LINKS[key](u.name) } catch (x) { say(x.message) } finally { b.disabled = false }
  } }, icon(pic), title)
}
function info(u) {
  const me = u.name === data.me
  const acts = [ // the same lines for everybody, so that nothing moves from one account to the next. The server says when one has to be unblocked first
    action(u, 'reset', 'key', t('admin.reset'), { off: me || !u.password || !data.password_login }),
    action(u, 'out', 'out', t('admin.out'), { off: me }),
    action(u, 'tf', 'shieldOff', t('admin.tfReset'), { off: me || !u.two_factor }),
    action(u, 'pk', 'key', t('admin.pkReset'), { off: me || !u.passkeys }),
    action(u, 'limit', 'disk', t('admin.limit')),
    u.admin ? action(u, 'drop', 'shieldOff', t('admin.drop')) : action(u, 'make', 'shield', t('admin.make')),
    u.blocked ? action(u, 'unblock', 'open', t('admin.unblock')) : action(u, 'block', 'block', t('admin.block'), { off: me }),
    action(u, 'del', 'trash', t('admin.del'), { bad: true, off: me }),
  ]
  const fact = (name, value, bad) => [h('dt', {}, name), h('dd', { className: bad ? 'bad' : '' }, big(String(value)))]
  return h('aside', { className: 'mgInfo', 'aria-label': u.name },
    h('div', { className: 'bar' }, h('button', { type: 'button', className: 'ibtn', title: t('common.close'), 'aria-label': t('common.close'), onclick: () => pick('') }, icon('close'))),
    h('div', { className: 'id' + (u.blocked ? ' off' : '') }, face(u.name, u.avatar), h('h2', {}, u.name), h('div', {}, tags(u, true))),
    h('dl', {}, fact(t('admin.seen'), ago(u.seen)), fact(t('admin.since'), u.created ? day(u.created) : t('admin.unknown')),
      fact(t('admin.projects'), u.shared ? `${u.projects} (${t('admin.shared', { n: u.shared })})` : u.projects),
      fact(t('admin.storage'), t('admin.of', { a: size(u.storage), b: size(u.limit) }), u.storage >= u.limit * .9),
      fact(t('admin.signIn'), method(u)), fact(t('admin.devices'), u.sessions), fact(t('admin.keys'), u.keys)),
    h('div', { className: 'acts' }, acts),
    me && h('p', { className: 'hint' }, t('admin.self')))
}
function pick(name) {
  const was = picked
  picked = name === picked ? '' : name
  paint()
  if (!picked && was) document.querySelector(`[data-user="${CSS.escape(was)}"]`)?.focus()
}

// --- lists ---
const SORT = {
  name: (a, b) => a.name.localeCompare(b.name, langCur, { sensitivity: 'base' }),
  seen: (a, b) => (b.seen || '').localeCompare(a.seen || ''), // first click: who was here last
  storage: (a, b) => b.storage - a.storage,
}
const FILTER = { all: () => true, admins: u => u.admin, blocked: u => u.blocked }
const none = (pic, text, more) => h('div', { className: 'mgNone' }, icon(pic), text, more)
function userTable() {
  const rows = data.users.filter(u => FILTER[view](u) && u.name.toLowerCase().includes(query.trim().toLowerCase())).sort((a, b) => (sort.down ? -1 : 1) * SORT[sort.by](a, b) || SORT.name(a, b))
  if (!rows.length) return none('search', t(query ? 'admin.noHits' : 'admin.noBlocked'))
  const className = { storage: 'num hide2' } // the column that gives way on a narrow page
  const up = by => (by === 'name') !== sort.down // the others start with the newest or largest
  const head = (by, text) => h('th', { scope: 'col', className: className[by] || '', 'aria-sort': sort.by === by ? (up(by) ? 'ascending' : 'descending') : null },
    h('button', { type: 'button', id: 'sort-' + by, onclick: () => { sort = { by, down: sort.by === by && !sort.down }; paint() } }, text, icon('up')))
  const box = h('div', { className: 'mgScroll' }, h('table', { className: 'mgTable' },
    h('thead', {}, h('tr', {}, head('name', t('admin.name')), head('seen', t('admin.seen')), head('storage', t('admin.storage')))),
    h('tbody', {}, rows.map(u => h('tr', { className: (u.name === picked ? 'on' : '') + (u.blocked ? ' off' : ''), onclick: () => pick(u.name) },
      h('td', {}, h('div', { className: 'who' }, face(u.name, u.avatar), h('button', { type: 'button', 'data-user': u.name, 'aria-pressed': String(u.name === picked) }, u.name), tags(u))),
      h('td', {}, ago(u.seen)), h('td', { className: 'num hide2' }, size(u.storage)))))))
  const fade = () => box.classList.toggle('more', box.scrollHeight - box.clientHeight - box.scrollTop > 1)
  box.onscroll = fade
  new ResizeObserver(fade).observe(box)
  return box
}
const inviteState = i => i.used_at ? 'used' : new Date(i.expires_at) < new Date() ? 'old' : 'open'
function newInvite() {
  const note = h('input', { type: 'text', maxLength: 60, placeholder: t('admin.invitePh') })
  const days = h('select', {}, [1, 7, 30].map(n => h('option', { value: String(n), selected: n === 7 }, n === 1 ? t('admin.day') : t('admin.days', { n }))))
  const people = h('input', { type: 'number', min: 1, max: 200, value: 1, required: true })
  ask({ title: t('admin.invite'), body: [field(t('admin.inviteFor'), note), field(t('admin.people'), people), field(t('admin.valid'), days)], ok: t('admin.makeLink'),
    run: async () => {
      const r = await api('POST', '/api/admin/invites', { note: note.value, days: +days.value, people: +people.value })
      showLink(t('admin.inviteDone'), t(+people.value > 1 ? 'admin.inviteDoneN' : 'admin.inviteDoneT', { date: moment(r.expires), n: people.value }), `${location.origin}/?invite=${r.token}`)
      load()
    } })
}
function newAccount() {
  const name = h('input', { type: 'text', required: true, pattern: '[A-Za-z0-9_\\-]{2,20}', title: t('admin.nameRule'), autocomplete: 'off', spellcheck: false })
  const draw = 'abcdefghjkmnpqrstuvwxyz23456789' // no letters that look alike
  const word = Array.from({ length: 12 }, () => { let n; do n = crypto.getRandomValues(new Uint8Array(1))[0]; while (n >= 248); return draw[n % 31] }).join('')
  const pw = h('input', { type: 'text', required: true, minLength: 8, maxLength: 200, value: word, autocomplete: 'off', spellcheck: false })
  ask({ title: t('admin.create'), body: [field(t('shell.userPh'), name), field(t('shell.pwPh'), pw)], ok: t('admin.create'),
    run: async () => {
      await api('POST', '/api/admin/users', { username: name.value, password: pw.value }).catch(e => { throw e.status === 409 ? new Error(t('admin.nameTaken')) : e })
      showLink(t('admin.createDone', { name: name.value }), t('admin.createDoneT'), `${location.origin}\n${t('shell.userPh')}: ${name.value}\n${t('shell.pwPh')}: ${pw.value}`)
      load()
    } })
}
function inviteList() {
  if (!data.invites.length) return none('mail', t('admin.noInvites'))
  return h('ul', { className: 'mgRows' }, data.invites.map(i => {
    const state = inviteState(i), live = state === 'open'
    const places = i.max_uses > 1 ? ` (${t('admin.of', { a: i.uses, b: i.max_uses })})` : ''
    const text = (state !== 'used' ? t(live ? 'admin.openTill' : 'admin.expired', { date: day(i.expires_at) }) : places ? t('admin.used') : t('admin.usedBy', { name: i.used_by })) + places
    return h('li', {}, h('div', { className: 'main' }, h('b', {}, i.note || t('admin.noNote')), h('small', {}, t('admin.by', { name: i.created_by, date: day(i.created_at) }))),
      h('span', { className: 'state' }, text),
      button(t(live ? 'admin.revoke' : 'admin.remove'), async e => {
        e.currentTarget.disabled = true
        try { await api('DELETE', '/api/admin/invites/' + encodeURIComponent(i.id)); await load(); if (live) say(t('admin.revoked')) } catch (x) { say(x.message); load() }
      }, 'btn' + (live ? ' danger' : '')))
  }))
}
const LOG = {
  admin_on: 'admin.logAdminOn', admin_off: 'admin.logAdminOff', block: 'admin.logBlock', unblock: 'admin.logUnblock', sign_out: 'admin.logOut', reset_link: 'admin.logReset', reset_used: 'admin.logResetUsed',
  create: 'admin.logCreate', invite: 'admin.logInvite', joined: 'admin.logJoined', invite_off: 'admin.logInviteOff', delete: 'admin.logDelete', handover: 'admin.logHandover', rename: 'admin.logRename', storage_limit: 'admin.logLimit', two_factor_off: 'admin.logTwoFactor', passkeys_off: 'admin.logPasskeys',
  integration_on: 'admin.logIntOn', integration_off: 'admin.logIntOff', zotero_app: 'admin.logApp', zotero_app_off: 'admin.logAppOff',
}
function logList() {
  if (!data.log.length) return none('log', t('admin.noLog'))
  const year = new Date().getFullYear()
  return h('ul', { className: 'mgRows log' }, data.log.map(e => {
    const names = { actor: e.actor || t('admin.server'), target: e.target || t('admin.noNote'), detail: e.action !== 'storage_limit' ? e.detail : e.detail ? size(+e.detail) : t('admin.limitDefault', { size: size(data.limit) }) }, at = new Date(e.at)
    const text = t(e.action === 'sign_out' && e.detail === 'keys' ? 'admin.logOutKeys' : LOG[e.action] || 'admin.failed').split(/\{(\w+)\}/).map((x, i) => i % 2 ? h('b', {}, big(names[x])) : x)
    const when = { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit', ...(at.getFullYear() !== year && { year: 'numeric' }) }
    return h('li', {}, h('div', { className: 'main' }, text), h('time', { dateTime: e.at, title: moment(e.at) }, at.toLocaleString(langCur, when)))
  }))
}

// --- integrations ---
function integration(id, name, state, ...more) {
  const sw = h('input', { type: 'checkbox', role: 'switch', className: 'mgSwitch', id: 'int-' + id, checked: state.on, onchange: async () => {
    sw.disabled = true
    try { await api('POST', '/api/admin/integrations/' + id, { on: sw.checked }); await load(); $(sw.id)?.focus(); say(t(data.integrations[id].on ? 'admin.intOn' : 'admin.intOff', { name })) } catch (x) { sw.checked = !sw.checked; sw.disabled = false; sw.focus(); say(x.message) }
  } })
  return h('li', {}, h('label', { className: 'mgInt', htmlFor: sw.id }, h('b', {}, name), sw), more)
}
function setUpApp(callback) { // the app at Zotero behind the sign-in of the users
  const url = h('input', { type: 'text', readOnly: true, value: callback, onfocus: () => url.select() })
  const copy = button(t('admin.copyAll'), async () => {
    try { await navigator.clipboard.writeText(callback) } catch (e) { url.select(); document.execCommand('copy') } // no clipboard API on plain http
    copy.textContent = t('admin.copied')
  })
  const input = hide => h('input', { type: 'text', maxLength: 200, autocomplete: 'off', spellcheck: false, className: hide ? 'mono secret' : 'mono' })
  const key = input(false), secret = input(true)
  ask({ title: t('admin.app'), ok: t('common.save'), ready: () => key.value.trim() && secret.value.trim(),
    body: [h('p', {}, h('a', { href: 'https://www.zotero.org/oauth/apps', target: '_blank', rel: 'noopener noreferrer' }, t('admin.appLink'))),
      h('div', { className: 'mgPair' }, field(t('admin.appCallback'), url), copy), field('Client Key', key), field('Client Secret', secret)],
    run: async () => {
      await api('PUT', '/api/admin/integrations/zotero/app', { client_key: key.value.trim(), client_secret: secret.value.trim() }).catch(e => { throw e.status === 400 ? new Error(t('admin.appBad')) : e.status === 502 ? new Error(t('admin.appDown')) : e })
      await finish(t('admin.appSaved'))
    } })
}
function zoteroApp(z) {
  const drop = () => ask({ title: t('admin.appDropQ'), body: [para(t('admin.appDropT'))], ok: t('admin.remove'), bad: true, run: async () => { await api('DELETE', '/api/admin/integrations/zotero/app'); await finish(t('admin.appDropped')) } })
  const change = z.client_key ? button(t('admin.remove'), drop) : button(t('admin.appSetup'), () => setUpApp(z.callback))
  change.id = 'zoteroApp'
  return h('div', { className: 'mgInt mgApp' }, h('span', {}, t('admin.appRow')), z.client_key && h('code', { title: z.client_key }, z.client_key), z.in_config ? h('small', {}, t('admin.appLocked')) : change)
}
function integrationList() {
  const { git, zotero } = data.integrations
  return h('ul', { className: 'mgInts' }, integration('git', 'Git', git, !git.installed && h('p', { className: 'err' }, t('admin.intGitNone'))), integration('zotero', 'Zotero', zotero, zotero.on && zoteroApp(zotero)))
}

// --- the frame ---
const place = () => '/admin' + (picked ? `/${view}/${encodeURIComponent(picked)}` : view === 'all' ? '' : '/' + view)
function readPlace() { // the address names the list and the account: it can be copied, and Back works
  const [, , v, name] = location.pathname.split('/')
  view = Object.hasOwn(FILTER, v) || ['invites', 'integrations', 'log'].includes(v) ? v : 'all'
  picked = FILTER[view] && data.users.some(u => u.name === name) ? name : ''
  query = ''
}
addEventListener('popstate', () => { if (data) { readPlace(); history.replaceState(null, '', place()); paint() } })
const setView = v => { view = v; picked = ''; query = ''; document.querySelectorAll('.mgMain, .mgScroll').forEach(n => { n.scrollTop = 0 }); paint() }
const inviteButton = () => data.can_invite && h('button', { type: 'button', className: 'save primary', id: 'invite', onclick: newInvite }, icon('plus'), t('admin.invite'))
function usersPage() {
  const list = h('div', { id: 'list', className: 'mgList' }), typed = text => { query = text; list.replaceChildren(userTable()) }
  const field = h('input', { type: 'search', id: 'search', placeholder: t('admin.search'), 'aria-label': t('admin.search'), value: query, oninput: e => typed(e.target.value) })
  const clear = h('button', { type: 'button', className: 'ibtn', title: t('admin.clearSearch'), 'aria-label': t('admin.clearSearch'), onclick: e => { if (!field.value) return e.currentTarget.blur(); field.value = ''; typed(''); field.focus() } }, icon('close'))
  const chip = (id, text) => h('button', { type: 'button', className: 'mgItem', id: 'filter-' + id, 'aria-pressed': String(id === view), onclick: () => { view = id; picked = ''; document.querySelector('.mgScroll')?.scrollTo(0, 0); paint() } },
    text, h('span', { className: 'n' }, String(data.users.filter(FILTER[id]).length)))
  typed(query)
  return [
    h('div', { className: 'mgHead' }, h('h1', {}, t('admin.all')), h('div', { className: 'mgTools' },
      data.password_login && h('button', { type: 'button', className: 'btn', id: 'create', onclick: newAccount }, t('admin.create')),
      inviteButton())),
    h('div', { className: 'mgBar' }, h('div', { className: 'mgChips' }, chip('all', t('admin.filterAll')), chip('admins', t('admin.admins')), chip('blocked', t('admin.blockedOnes'))),
      h('div', { className: 'mgSearch' }, icon('search'), field, clear)),
    list]
}
const invitesPage = () => [
  h('div', { className: 'mgHead' }, h('h1', {}, t('admin.invites')), h('div', { className: 'mgTools' }, inviteButton())),
  !data.can_invite && h('p', { className: 'mgHint' }, t('admin.inviteOff')), inviteList()]
const integrationsPage = () => [h('div', { className: 'mgHead' }, h('h1', {}, t('admin.integrations'))), integrationList()]
const logPage = () => [h('div', { className: 'mgHead' }, h('h1', {}, t('admin.log'))), logList()]
const SCROLLS = ['.mgMain', '.mgScroll', '.mgInfo']
function paint() {
  if (location.pathname !== place()) history.pushState(null, '', place())
  const keep = document.activeElement?.id || '', user = document.activeElement?.dataset?.user, scrolled = SCROLLS.map(s => document.querySelector(s)?.scrollTop || 0)
  const u = picked && FILTER[view] ? userOf(picked) : null
  const item = (id, pic, text, n) => h('button', { type: 'button', className: 'mgItem', id: 'nav-' + id, 'aria-current': (FILTER[view] ? 'all' : view) === id ? 'page' : null, onclick: () => setView(id) }, icon(pic), text, n != null && h('span', { className: 'n' }, String(n)))
  $('shell').replaceChildren(h('div', { className: 'frame ' + view },
    h('nav', { className: 'mgSide', 'aria-label': t('shell.admin') },
      h('div', { className: 'mgBrand' }, h('img', { src: '/icon.svg?v=3', alt: '' }), t('shell.admin')),
      h('div', { className: 'mgNav' }, item('all', 'users', t('admin.all')), item('invites', 'mail', t('admin.invites'), data.invites.filter(i => inviteState(i) === 'open').length || null), item('integrations', 'plug', t('admin.integrations')), item('log', 'log', t('admin.log'))),
      h('div', { className: 'mgFoot' }, h('a', { className: 'mgItem', href: '/' }, icon('back'), t('admin.back')),
        h('button', { type: 'button', className: 'ibtn', id: 'theme', title: t('shell.railTheme'), 'aria-label': t('shell.railTheme'), onclick: flipTheme }, icon('theme')))),
    h('main', { className: 'mgMain' }, h('div', { className: 'mgInner' }, FILTER[view] ? usersPage() : view === 'invites' ? invitesPage() : view === 'integrations' ? integrationsPage() : logPage())),
    u && info(u)))
  SCROLLS.forEach((s, i) => { const n = document.querySelector(s); if (n) n.scrollTop = scrolled[i] })
  const nav = document.querySelector('.mgNav'), on = nav.querySelector('[aria-current]') // on a narrow phone the row scrolls
  nav.scrollLeft = on.offsetLeft + on.offsetWidth / 2 - nav.clientWidth / 2
  if (user) document.querySelector(`[data-user="${CSS.escape(user)}"]`)?.focus({ preventScroll: true })
  else if (keep) $(keep)?.focus({ preventScroll: true })
}
function flipTheme() {
  const now = document.documentElement.getAttribute('data-theme') || (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'), next = now === 'dark' ? 'light' : 'dark'
  document.documentElement.setAttribute('data-theme', next)
  try { localStorage.setItem('typst_theme', next) } catch (e) {}
}
async function load() {
  const first = !data
  data = await api('GET', '/api/admin')
  try { localStorage.setItem('typst_in', '1') } catch (e) {} // the editor opens without showing its sign-in form first
  if (first) { readPlace(); history.replaceState(null, '', place()) } // without the hash: a sign-in token must not be copied along
  if (picked && !userOf(picked)) picked = ''
  paint()
}
addEventListener('keydown', e => { if (e.key === 'Escape' && picked && !$('ask').open) pick('') })

// --- pages without data ---
const solo = (title, text, ...more) => $('shell').replaceChildren(h('main', { className: 'solo' }, h('img', { src: '/icon.svg?v=3', alt: '' }), h('h1', {}, title), h('p', {}, text), more))
const editorLink = () => h('a', { className: 'save primary', href: '/' }, t('admin.toEditor'))
function setPassword() {
  const token = location.hash.slice(1)
  history.replaceState(null, '', location.pathname + location.search) // the link is a secret: out of the address bar and the history
  if (!token) return solo(t('admin.setTitle'), t('admin.setBad'), editorLink())
  const a = h('input', { type: 'password', autocomplete: 'new-password' }), b = h('input', { type: 'password', autocomplete: 'new-password' })
  const err = h('p', { className: 'err', role: 'alert' }), go = h('button', { className: 'save primary' }, t('admin.setGo'))
  solo(t('admin.setTitle'), t('admin.setT'), h('form', { onsubmit: async e => {
    e.preventDefault(); err.textContent = a.value.length < 8 ? t('admin.setShort') : a.value !== b.value ? t('admin.setDiffer') : ''
    if (err.textContent) return
    go.disabled = true
    try { solo(t('admin.setDone'), t('admin.setDoneT', { name: (await api('POST', '/api/password-reset', { token, password: a.value })).user }), editorLink()) } catch (x) { err.textContent = x.status === 404 ? t('admin.setBad') : x.message; go.disabled = false }
  } }, field(t('admin.setLabel'), a), field(t('admin.setRepeat'), b), err, go))
  a.focus()
}
async function boot() {
  const setting = location.pathname === '/set-password'
  document.title = `${t(setting ? 'admin.setTitle' : 'shell.admin')} · ${document.title}`
  if (setting) return setPassword()
  const login = new URLSearchParams(location.hash.slice(1)).get('token') // login links (scripts/login_token.py) work here as in the editor
  if (login) await api('POST', '/api/login/token', { token: login }).catch(() => {})
  await load().catch(e => solo(...(e.status === 403 ? [t('admin.noAccess'), t('admin.noAccessT')] : e.status === 401 ? [t('admin.signedOut'), t('admin.signedOutT')] : [t('shell.admin'), e.message]), editorLink()))
}
boot()
