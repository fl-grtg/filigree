// --- Settings for administrators: users, invites and the log (Settings > Backup and storage, below it) ---
let adminData = null, adminLoading = false, adminError = ''
let adminFilter = 'all', adminQuery = ''
let admListEl = null, admInvitesEl = null, admLogEl = null, admSearchInp = null, admClearBtn = null
let admCreateBtn = null, admInviteBtn = null, admInviteOffEl = null
const admChips = {}
let admDialog = null
const ADM_ICONS = {
  key: '<circle cx="6" cy="10" r="3.2"/><path d="M8.5 7.5L14 2M11.5 4.5l2 2M9.8 6.2l1.8 1.8"/>',
  out: '<path d="M6.5 2.5H4A1.5 1.5 0 0 0 2.5 4v8A1.5 1.5 0 0 0 4 13.5h2.5M10 5.2L12.8 8 10 10.8M12.8 8H6"/>',
  block: '<circle cx="8" cy="8" r="5.8"/><path d="M4 4l8 8"/>',
  open: '<circle cx="8" cy="8" r="5.8"/><path d="M5.4 8.2l1.8 1.8 3.4-3.8"/>',
  shield: '<path d="M8 1.8l5 1.9v3.8c0 3.2-2 5.5-5 6.7-3-1.2-5-3.5-5-6.7V3.7z"/><path d="M5.8 8l1.6 1.6 2.9-3.1"/>',
  shieldOff: '<path d="M8 1.8l5 1.9v3.8c0 3.2-2 5.5-5 6.7-3-1.2-5-3.5-5-6.7V3.7z"/><path d="M6.2 6.2l3.6 3.6M9.8 6.2L6.2 9.8"/>',
  trash: '<path d="M2.5 4.2h11M6.2 4.2V2.6h3.6v1.6M4.2 4.2l.7 9.2h6.2l.7-9.2M6.6 6.8v3.8M9.4 6.8v3.8"/>',
  hand: '<path d="M2 5.2h9.4M8.8 2.6l2.8 2.6-2.8 2.6M14 10.8H4.6M7.2 8.2l-2.8 2.6 2.8 2.6"/>',
  plus: '<path d="M8 3v10M3 8h10"/>',
}
async function admApi(method, path, body, conflictKey) {
  try { return await api(method, path, body) } catch (e) {
    const detail = String(e.detail || e.message || '')
    const key = e.status === 404 ? 'admin.gone' : e.status === 429 ? 'admin.busy'
      : e.status === 409 ? (conflictKey || (detail.includes('last') ? 'admin.lastAdmin' : detail.includes('Unblock') ? 'admin.unblockFirst' : null)) : null
    if (key) throw Object.assign(new Error(t(key)), { status: e.status })
    throw e
  }
}
function resetAdminSettings() {
  adminData = null; adminLoading = false; adminError = ''; adminFilter = 'all'; adminQuery = ''
  admListEl = admInvitesEl = admLogEl = admSearchInp = admClearBtn = admCreateBtn = admInviteBtn = admInviteOffEl = null
  for (const key of Object.keys(admChips)) delete admChips[key]
  if (admDialog) admCloseDialog(false)
}
function loadAdmin() {
  if (adminLoading || !isAdmin) return Promise.resolve()
  adminLoading = true; admPaintAll()
  return admApi('GET', '/api/admin').then(d => { adminData = d; adminError = '' })
    .catch(e => { adminError = e.message }).finally(() => {
      adminLoading = false; admPaintAll()
      if (adminData && $('setPop')?.style.display !== 'none') renderSettings() // re-index the settings search now that the rows it can find are painted
    })
}
function admFade(el) { // same faded edges as the other scrolling lists (fadeEdges in 70-comments-popovers)
  if (!el?.isConnected) return
  el.classList.toggle('moreAbove', el.scrollTop > 1)
  el.classList.toggle('moreBelow', el.scrollHeight - el.clientHeight - el.scrollTop > 1)
}
function admPaintAll() { // paint even while a list is not attached yet: the view builders run before put() appends them, and a later repaint is not guaranteed
  admPaintUsers()
  admPaintInvites()
  admPaintLog()
  admFade(admListEl); admFade(admInvitesEl)
}
const admSize = n => {
  let i = 0
  while (n >= 1000 && i < 3) { n /= 1024; i++ }
  return n.toLocaleString(langCur, { maximumFractionDigits: n < 10 && i ? 1 : 0 }) + '\u00a0' + ['B', 'KB', 'MB', 'GB'][i]
}
function admAgo(iso) {
  if (!iso) return t('admin.never')
  const min = Math.round((Date.now() - new Date(iso)) / 60000)
  if (min < 20) return t('admin.now')
  const f = new Intl.RelativeTimeFormat(langCur, { numeric: 'auto' })
  if (min < 60) return f.format(-min, 'minute')
  if (min < 1440) return f.format(-Math.round(min / 60), 'hour')
  return min < 43200 ? f.format(-Math.round(min / 1440), 'day') : shortD(iso)
}
const admDay = iso => shortD(iso)
const admMoment = iso => new Date(iso).toLocaleString(langCur, { dateStyle: 'medium', timeStyle: 'short' })
const admMethod = u => t(u.password && u.sso ? 'admin.pwSso' : u.sso ? 'admin.sso' : 'admin.pw')
const admUserOf = name => adminData?.users.find(u => u.name === name)
function admStateBox(box) { // loading or failed overview: one line, plus a way back
  if (adminError) {
    const retry = el('button', 'btn', t('common.retry')); retry.type = 'button'
    retry.onclick = () => { adminError = ''; loadAdmin() }
    box.replaceChildren(el('div', 'admEmpty', adminError), retry)
  } else box.replaceChildren(el('div', 'admEmpty', t('settings.loading')))
}
const ADM_FILTERS = { all: () => true, admins: u => u.admin, blocked: u => u.blocked }
function admPaintUsers() {
  if (!admListEl) return
  if (admCreateBtn) admCreateBtn.hidden = !(adminData && adminData.password_login)
  if (admInviteBtn) admInviteBtn.hidden = !(adminData && adminData.can_invite)
  if (admInviteOffEl) admInviteOffEl.hidden = !(adminData && !adminData.can_invite)
  for (const [key, btn] of Object.entries(admChips)) {
    btn.setAttribute('aria-pressed', String(adminFilter === key))
    if (adminData) {
      const n = key === 'all' ? adminData.users.length : adminData.users.filter(ADM_FILTERS[key]).length
      btn.replaceChildren(t(key === 'all' ? 'admin.filterAll' : key === 'admins' ? 'admin.admins' : 'admin.blockedOnes'), el('span', 'n', String(n)))
    }
  }
  if (!adminData) { admStateBox(admListEl); admFade(admListEl); return }
  const q = adminQuery.trim().toLowerCase()
  const rows = adminData.users.filter(u => ADM_FILTERS[adminFilter](u) && u.name.toLowerCase().includes(q))
    .sort((a, b) => a.name.localeCompare(b.name, langCur, { sensitivity: 'base' }))
  if (!rows.length) {
    admListEl.replaceChildren(el('div', 'admEmpty', t(q || adminFilter !== 'blocked' ? 'admin.noHits' : 'admin.noBlocked')))
    admFade(admListEl)
    return
  }
  admListEl.replaceChildren(...rows.map(u => {
    const row = el('button', 'admUserRow' + (u.blocked ? ' off' : '')); row.type = 'button'; row.dataset.user = u.name
    const face = el('span', 'admAvatar'); face.setAttribute('aria-hidden', 'true'); paintAvatar(face, u.name, colOf(u.name))
    const main = el('span', 'admUserMain'), nameRow = el('span', 'admUserNameRow')
    nameRow.append(el('b', null, u.name))
    for (const text of [u.name === adminData.me && t('admin.you'), u.admin && t('admin.admin')]) if (text) nameRow.append(el('small', null, text))
    if (u.blocked) nameRow.append(el('small', 'bad', t('admin.blocked')))
    main.append(nameRow, el('span', 'val admMeta', [
      admMethod(u), admAgo(u.seen),
      String(u.projects) + (u.shared ? ` (${t('admin.shared', { n: u.shared })})` : ''),
      admSize(u.storage),
    ].join(' \u00b7 ')))
    const gear = el('span', 'admUserGear'); gear.innerHTML = svgI('<path d="M2 5h2m4 0h6M2 11h6m4 0h2"/><circle cx="6" cy="5" r="2"/><circle cx="10" cy="11" r="2"/>')
    gear.setAttribute('aria-hidden', 'true')
    row.append(face, main, gear)
    row.onclick = e => { e.stopPropagation(); openAdminUser(u.name, row) }
    return row
  }))
  admFade(admListEl)
}
const admInviteState = i => i.used_at ? 'used' : new Date(i.expires_at) < new Date() ? 'old' : 'open'
function admPaintInvites() {
  if (!admInvitesEl) return
  if (!adminData) { admStateBox(admInvitesEl); admFade(admInvitesEl); return }
  if (!adminData.invites.length) { admInvitesEl.replaceChildren(el('div', 'admEmpty', t('admin.noInvites'))); admFade(admInvitesEl); return }
  admInvitesEl.replaceChildren(...adminData.invites.map(i => {
    const state = admInviteState(i), live = state === 'open'
    const places = i.max_uses > 1 ? ` (${t('admin.of', { a: i.uses, b: i.max_uses })})` : ''
    const text = (state !== 'used' ? t(live ? 'admin.openTill' : 'admin.expired', { date: admDay(i.expires_at) }) : places ? t('admin.used') : t('admin.usedBy', { name: i.used_by })) + places
    const row = el('div', 'admInviteRow')
    const main = el('div', 'admInviteMain')
    main.append(el('b', null, i.note || t('admin.noNote')), el('small', null, t('admin.by', { name: i.created_by, date: admDay(i.created_at) })))
    const btn = el('button', 'btn admRevoke', t(live ? 'admin.revoke' : 'admin.remove')); btn.type = 'button'
    btn.onclick = async () => {
      btn.disabled = true
      try { await admApi('DELETE', '/api/admin/invites/' + encodeURIComponent(i.id)); await loadAdmin(); if (live) toast(t('admin.revoked')) }
      catch (e) { settingsError(e.message); loadAdmin() }
    }
    row.append(main, el('span', 'admInviteState', text), btn)
    return row
  }))
  admFade(admInvitesEl)
}
const ADM_LOG = {
  admin_on: 'admin.logAdminOn', admin_off: 'admin.logAdminOff', block: 'admin.logBlock', unblock: 'admin.logUnblock', sign_out: 'admin.logOut', reset_link: 'admin.logReset', reset_used: 'admin.logResetUsed',
  create: 'admin.logCreate', invite: 'admin.logInvite', joined: 'admin.logJoined', invite_off: 'admin.logInviteOff', delete: 'admin.logDelete', handover: 'admin.logHandover', rename: 'admin.logRename',
}
function admPaintLog() {
  if (!admLogEl) return
  if (!adminData) return admStateBox(admLogEl)
  if (!adminData.log.length) return admLogEl.replaceChildren(el('div', 'admEmpty', t('admin.noLog')))
  const year = new Date().getFullYear()
  admLogEl.replaceChildren(...adminData.log.map(e => {
    const names = { actor: e.actor || t('admin.server'), target: e.target || t('admin.noNote'), detail: e.detail }, at = new Date(e.at)
    const text = t(e.action === 'sign_out' && e.detail === 'keys' ? 'admin.logOutKeys' : ADM_LOG[e.action] || 'admin.failed').split(/\{(\w+)\}/)
      .flatMap((x, i) => i % 2 ? [el('b', null, names[x])] : [document.createTextNode(x)])
    const when = { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit', ...(at.getFullYear() !== year && { year: 'numeric' }) }
    const time = el('time', null, at.toLocaleString(langCur, when)); time.dateTime = e.at; time.title = admMoment(e.at)
    return (row => { row.append(textEl(text), time); return row })(el('div', 'admLogRow'))
  }))
}
const textEl = nodes => { const s = el('span', 'admLogText'); s.append(...nodes); return s }
function adminUsersView(sec, grp) {
  const wrap = el('div')
  const list = el('div', 'scrollFade admUserList'); admListEl = list
  const invites = el('div', 'scrollFade admInviteList'); admInvitesEl = invites
  if (typeof fadeEdges === 'function') { fadeEdges(list); fadeEdges(invites) } // faded scroll edges like the other lists
  const tools = el('div', 'admToolbar')
  const field = el('div', 'setSearch admSearch')
  field.innerHTML = svgI('<circle cx="7" cy="7" r="4.8"/><path d="m10.5 10.5 3.5 3.5"/>')
  const search = el('input'); search.type = 'search'; search.id = 'adminUserSearch'
  search.placeholder = t('admin.search'); search.setAttribute('aria-label', search.placeholder)
  search.spellcheck = false; search.value = adminQuery
  const clear = icoBtn('qClear', ICO_X); clear.type = 'button'; clear.title = t('admin.clearSearch'); clear.setAttribute('aria-label', clear.title)
  clear.hidden = !adminQuery
  clear.onclick = () => { search.value = ''; adminQuery = ''; clear.hidden = true; admPaintUsers(); search.focus() }
  search.oninput = () => { adminQuery = search.value; clear.hidden = !search.value; admPaintUsers() }
  field.append(search, clear); admSearchInp = search; admClearBtn = clear
  tools.append(field)
  const chips = el('div', 'admChips'); chips.setAttribute('role', 'group')
  for (const [key, labelKey] of [['all', 'admin.filterAll'], ['admins', 'admin.admins'], ['blocked', 'admin.blockedOnes']]) {
    const chip = el('button', 'admChip', t(labelKey)); chip.type = 'button'
    chip.onpointerdown = e => e.stopPropagation() // a settings repaint between pointerdown and click must not turn this into an outside click
    chip.onclick = e => { e.stopPropagation(); adminFilter = key; admPaintUsers() }
    admChips[key] = chip; chips.append(chip)
  }
  tools.append(chips)
  const create = el('button', 'save primary', t('admin.create')); create.type = 'button'; create.id = 'create'; create.hidden = true
  create.onclick = e => { e.stopPropagation(); admNewAccount() }
  const invite = el('button', 'save primary admInviteBtn', t('admin.invite')); invite.type = 'button'; invite.id = 'invite'; invite.hidden = true
  invite.onclick = e => { e.stopPropagation(); admNewInvite() }
  admCreateBtn = create; admInviteBtn = invite
  tools.append(create)
  const inviteOff = el('p', 'val admNote', t('admin.inviteOff')); inviteOff.hidden = true; admInviteOffEl = inviteOff
  const invitesGrp = el('div', 'grp'), invitesHead = el('h4', 'setHead admInvitesHead')
  invitesHead.append(el('span', null, t('admin.invites')), invite)
  invitesGrp.append(invitesHead, sec(inviteOff, invites))
  wrap.append(grp(t('admin.all'), sec(tools, list)), invitesGrp)
  if (!adminData && !adminLoading) loadAdmin(); else admPaintAll()
  return wrap
}
function adminLogView(sec, grp) {
  const list = el('div', 'admLogList'); admLogEl = list
  const wrap = grp(t('admin.log'), sec(list))
  if (!adminData && !adminLoading) loadAdmin(); else admPaintAll()
  return wrap
}
async function admShowLinkAsk(title, text, link, multiline, copyLabel) {
  const inp = el(multiline ? 'textarea' : 'input', 'admLinkInput'); inp.readOnly = true; inp.value = link
  if (multiline) inp.rows = link.split('\n').length
  const body = el('div'); body.append(el('p', 'admDialogText', text), inp)
  if (await ask(title, { noInput: true, body, ok: copyLabel })) copyTxt(link)
}
async function admNewInvite(noteVal = '', peopleVal = 1, daysVal = '7') {
  for (;;) {
    const note = el('input'); note.type = 'text'; note.maxLength = 60; note.placeholder = t('admin.invitePh'); note.value = noteVal
    const people = el('input'); people.type = 'number'; people.min = 1; people.max = 200; people.required = true; people.value = peopleVal
    const days = el('select')
    for (const n of [1, 7, 30]) { const opt = el('option', null, n === 1 ? t('admin.day') : t('admin.days', { n })); opt.value = String(n); days.append(opt) }
    days.value = String(daysVal)
    const field = (label, input) => { const f = el('label', 'admDialogField'); f.append(el('span', null, label), input); return f }
    const body = el('div'); body.append(field(t('admin.inviteFor'), note), field(t('admin.people'), people), field(t('admin.valid'), days))
    if (!await ask(t('admin.invite'), { noInput: true, body, ok: t('admin.makeLink') })) return
    try {
      const n = Math.max(1, Math.min(200, Math.round(+people.value) || 1))
      const r = await admApi('POST', '/api/admin/invites', { note: note.value, days: +days.value, people: n })
      await loadAdmin()
      await admShowLinkAsk(t('admin.inviteDone'), t(n > 1 ? 'admin.inviteDoneN' : 'admin.inviteDoneT', { date: admMoment(r.expires), n }), `${location.origin}/?invite=${r.token}`, false, t('admin.copy'))
      return
    } catch (e) { settingsError(e.message); noteVal = note.value; peopleVal = people.value; daysVal = String(+days.value || 7) }
  }
}
async function admNewAccount(nameVal = '', pwVal = '') {
  const draw = 'abcdefghjkmnpqrstuvwxyz23456789'
  for (;;) {
    const name = el('input'); name.type = 'text'; name.required = true; name.pattern = '[A-Za-z0-9_\\-]{2,20}'; name.title = t('admin.nameRule')
    name.autocomplete = 'off'; name.spellcheck = false; name.value = nameVal
    if (!pwVal) pwVal = Array.from({ length: 12 }, () => { let n; do n = crypto.getRandomValues(new Uint8Array(1))[0]; while (n >= 248); return draw[n % 31] }).join('')
    const pw = el('input'); pw.type = 'text'; pw.required = true; pw.minLength = 8; pw.maxLength = 200; pw.value = pwVal
    pw.autocomplete = 'off'; pw.spellcheck = false
    const field = (label, input) => { const f = el('label', 'admDialogField'); f.append(el('span', null, label), input); return f }
    const body = el('div'); body.append(field(t('admin.name'), name), field(t('shell.pwPh'), pw))
    if (!await ask(t('admin.create'), { noInput: true, body, ok: t('admin.create') })) return
    try {
      const created = name.value.trim()
      await admApi('POST', '/api/admin/users', { username: name.value, password: pw.value }, 'admin.nameTaken')
      await loadAdmin()
      await admShowLinkAsk(t('admin.createDone', { name: created }), t('admin.createDoneT'),
        `${location.origin}\n${t('shell.userPh')}: ${created}\n${t('shell.pwPh')}: ${pw.value}`, true, t('admin.copyAll'))
      return
    } catch (e) { settingsError(e.message); nameVal = name.value }
  }
}
function admCloseDialog(restore = true) {
  if (!admDialog) return
  const { overlay, prev } = admDialog; admDialog = null
  overlay.remove(); modalInert(false)
  if (restore) {
    const target = prev?.isConnected ? prev : document.querySelector('#setPop .setNavItem.active')
    target?.focus({ preventScroll: true })
  }
}
function admDialogPersonHead(onClose) { // same head in every user dialog view: avatar, name, badges, close
  const u = admUserOf(admDialog.name)
  const head = el('div', 'admDialogHead admDialogPerson')
  const face = el('span', 'admDialogAvatar'); face.setAttribute('aria-hidden', 'true'); paintAvatar(face, u.name, colOf(u.name))
  const idBox = el('div', 'admDialogId'); idBox.append(el('b', 'admDialogTitle', u.name))
  idBox.firstChild.id = 'admDialogTitle'
  const badges = el('div', 'admDialogBadges')
  for (const text of [u.name === adminData.me && t('admin.you'), u.admin && t('admin.admin')]) if (text) badges.append(el('small', null, text))
  if (u.blocked) badges.append(el('small', 'bad', t('admin.blocked')))
  idBox.append(badges)
  const close = icoBtn('admDialogClose', ICO_X); close.type = 'button'; close.title = t('common.close'); close.setAttribute('aria-label', close.title)
  close.onclick = e => { e.stopPropagation(); onClose() }
  head.append(face, idBox, close)
  return head
}
function admDialogMain() {
  if (!admDialog) return
  const u = admUserOf(admDialog.name)
  if (!u) return admCloseDialog()
  const card = admDialog.card
  const me = u.name === adminData.me
  const head = admDialogPersonHead(() => admCloseDialog())
  const fact = (name, value, bad) => [el('dt', null, name), el('dd', bad ? 'bad' : null, String(value))]
  const use = el('div')
  use.append(el('h4', null, t('admin.use')), el('dl', 'admFacts'))
  use.lastChild.append(...fact(t('admin.seen'), admAgo(u.seen)), ...fact(t('admin.since'), u.created ? admDay(u.created) : t('admin.unknown')),
    ...(u.blocked ? fact(t('admin.blockedSince'), admDay(u.blocked)) : []),
    ...fact(t('admin.projects'), u.shared ? `${u.projects} (${t('admin.shared', { n: u.shared })})` : u.projects),
    ...fact(t('admin.storage'), t('admin.of', { a: admSize(u.storage), b: admSize(adminData.limit) }), u.storage >= adminData.limit * .9))
  const access = el('div')
  access.append(el('h4', null, t('admin.access')), el('dl', 'admFacts'))
  access.lastChild.append(...fact(t('admin.signIn'), admMethod(u)), ...fact(t('admin.devices'), u.sessions), ...fact(t('admin.keys'), u.keys))
  const actionBtn = (key, icon, label, danger) => {
    const b = el('button', 'admAction' + (danger ? ' danger' : '')); b.type = 'button'; b.id = 'act-' + key
    b.innerHTML = svgI(icon); b.append(el('span', null, label))
    b.onclick = e => { e.stopPropagation(); admUserAction(key, u, b) }
    return b
  }
  const group = el('div')
  group.append(el('h4', null, t('admin.actions')), el('div', 'admActions'))
  const groupActions = group.querySelector('.admActions')
  if (!me) { // the access options stay present for blocked accounts too; the server refuses reset and admin until unblocked
    if (u.password && adminData.password_login) groupActions.append(actionBtn('reset', ADM_ICONS.key, t('admin.reset')))
    groupActions.append(actionBtn('out', ADM_ICONS.out, t('admin.out')))
  }
  if (u.admin) groupActions.append(actionBtn('drop', ADM_ICONS.shieldOff, t('admin.drop')))
  else groupActions.append(actionBtn('make', ADM_ICONS.shield, t('admin.make')))
  const account = el('div')
  if (!me) {
    account.append(el('h4', null, t('admin.account')), el('div', 'admActions'))
    const accountActions = account.querySelector('.admActions')
    accountActions.append(u.blocked ? actionBtn('unblock', ADM_ICONS.open, t('admin.unblock')) : actionBtn('block', ADM_ICONS.block, t('admin.block')))
    accountActions.append(actionBtn('del', ADM_ICONS.trash, t('admin.del'), true))
  }
  const wrap = el('div', 'admDialogView'), body = el('div', 'admDialogBody')
  body.append(use, access, group, ...(me ? [el('p', 'admDialogHint', t('admin.self'))] : [account]))
  wrap.append(head, body)
  card.replaceChildren(wrap)
}
function admDialogConfirm({ title, text, extra, okLabel, danger, ready, onOk }) {
  const card = admDialog.card
  const wrap = el('div', 'admDialogView'), body = el('div', 'admDialogBody')
  wrap.append(admDialogPersonHead(() => admDialogMain()))
  body.append(el('p', 'admDialogQ', title))
  if (text) body.append(el('p', 'admDialogText', text))
  if (extra) body.append(extra)
  wrap.append(body)
  const err = el('p', 'admErr'); err.setAttribute('role', 'alert')
  const foot = el('div', 'admDialogFoot')
  const cancel = el('button', 'btn', t('common.cancel')); cancel.type = 'button'
  cancel.onclick = e => { e.stopPropagation(); admDialogMain() }
  const ok = el('button', null, okLabel); ok.className = danger ? 'admDangerBtn' : 'save primary'; ok.type = 'button'; ok.id = 'admConfirmBtn'
  const paint = () => { ok.disabled = !ready() }
  ok.onclick = async e => {
    e.stopPropagation()
    if (ok.disabled) return
    cancel.disabled = ok.disabled = true; err.textContent = ''
    try { await onOk() } catch (x) { err.textContent = x.message; cancel.disabled = false; paint() }
  }
  foot.append(err, cancel, ok)
  wrap.append(foot)
  card.replaceChildren(wrap)
  paint()
  ;(wrap.querySelector('input') || ok).focus()
  return { ok, paint, err }
}
function admDialogLink({ title, text, link, multiline }) {
  const card = admDialog.card
  const wrap = el('div', 'admDialogView'), body = el('div', 'admDialogBody')
  wrap.append(admDialogPersonHead(() => admCloseDialog()))
  body.append(el('p', 'admDialogQ', title), el('p', 'admDialogText', text))
  const inp = el(multiline ? 'textarea' : 'input', 'admLinkInput'); inp.readOnly = true; inp.value = link
  if (multiline) inp.rows = link.split('\n').length
  inp.onfocus = () => inp.select()
  body.append(inp)
  wrap.append(body)
  const foot = el('div', 'admDialogFoot')
  const done = el('button', 'btn', t('admin.done')); done.type = 'button'; done.onclick = e => { e.stopPropagation(); admCloseDialog() }
  const copy = el('button', 'save primary', t(multiline ? 'admin.copyAll' : 'admin.copy')); copy.type = 'button'
  copy.onclick = e => { e.stopPropagation(); copyTxt(link); copy.textContent = t('admin.copied') }
  foot.append(done, copy)
  wrap.append(foot)
  card.replaceChildren(wrap)
  inp.focus(); inp.select()
}
async function admAfterUserAction(name, message) {
  await loadAdmin()
  if (message) toast(message)
  if (!admDialog) return
  if (!admUserOf(name)) return admCloseDialog()
  admDialogMain()
}
const admAct = (name, path, body = {}) => admApi('POST', `/api/admin/users/${encodeURIComponent(name)}/${path}`, body)
async function admUserAction(key, u, btn) {
  const name = u.name
  btn.disabled = true
  const fail = e => { settingsError(e.message); btn.disabled = false }
  try {
    if (key === 'reset') {
      const r = await admAct(name, 'reset-link')
      loadAdmin()
      admDialogLink({ title: t('admin.resetDone', { name }), text: t('admin.resetDoneT', { name, date: admMoment(r.expires) }), link: `${location.origin}/set-password#${r.token}`, multiline: false })
    } else if (key === 'unblock') {
      await admAct(name, 'block', { on: false }); await admAfterUserAction(name, t('admin.unblockOk', { name }))
    } else if (key === 'out') {
      const keys = el('input'); keys.type = 'checkbox'
      const check = el('label', 'admCheck'); check.append(keys)
      const texts = el('span'); texts.append(document.createTextNode(t('admin.outKeys', { n: u.keys })))
      if (u.keys > 0) { texts.append(el('small', null, t('admin.outKeysT'))); check.append(texts) }
      admDialogConfirm({ title: t('admin.outQ', { name }), text: t('admin.outQT'), extra: u.keys > 0 ? check : null, okLabel: t('admin.outB'), ready: () => true,
        onOk: async () => { await admAct(name, 'sign-out', { keys: keys.checked }); await admAfterUserAction(name, t('admin.outOk', { name })) } })
    } else if (key === 'block') {
      admDialogConfirm({ title: t('admin.blockQ', { name }), text: t('admin.blockQT'), okLabel: t('admin.blockB'), danger: true, ready: () => true,
        onOk: async () => { await admAct(name, 'block', { on: true }); await admAfterUserAction(name, t('admin.blockOk', { name })) } })
    } else if (key === 'make') {
      admDialogConfirm({ title: t('admin.makeQ', { name }), text: t('admin.makeQT'), okLabel: t('admin.make'), ready: () => true,
        onOk: async () => { await admAct(name, 'admin', { on: true }); await admAfterUserAction(name, t('admin.makeOk', { name })) } })
    } else if (key === 'drop') {
      const self = name === adminData.me
      admDialogConfirm({ title: t('admin.dropQ', { name }), text: t(self ? 'admin.dropSelf' : 'admin.dropQT'), okLabel: t('admin.drop'), ready: () => true,
        onOk: async () => {
          await admAct(name, 'admin', { on: false })
          if (self) {
            admCloseDialog(false); isAdmin = false; window.isAdmin = false; resetAdminSettings(); renderSettings(); toast(t('admin.dropOk', { name }))
          } else await admAfterUserAction(name, t('admin.dropOk', { name }))
        } })
    } else if (key === 'del') {
      const plan = await admApi('GET', `/api/admin/users/${encodeURIComponent(name)}/delete`)
      const rows = Object.entries(plan.to).map(([to, n]) => {
        const li = el('li'); li.innerHTML = svgI(ADM_ICONS.hand); li.append(el('span', null, t(n === 1 ? 'admin.delTo1' : 'admin.delTo', { n, name: to }))); return li
      })
      if (plan.lost) {
        const li = el('li', 'bad'); li.innerHTML = svgI(ADM_ICONS.trash); li.append(el('span', null, t(plan.lost === 1 ? 'admin.delLost1' : 'admin.delLost', { n: plan.lost }))); rows.push(li)
      }
      const typed = el('input'); typed.type = 'text'; typed.autocomplete = 'off'; typed.spellcheck = false
      const extra = el('div')
      extra.append(el('ul', 'admPlan'))
      extra.lastChild.append(...rows)
      if (plan.others > 0) extra.append(el('p', 'admErrText', t('admin.delOthers', { n: plan.others })))
      extra.append(el('p', 'admDialogText', t('admin.delTip')))
      const field = el('label', 'admDialogField'); field.append(el('span', null, t('admin.delType', { name })), typed); extra.append(field)
      const view = admDialogConfirm({ title: t('admin.delQ', { name }), extra, okLabel: t('admin.delGo'), danger: true,
        ready: () => typed.value.trim() === name,
        onOk: async () => { await admAct(name, 'delete', { confirm: name }); await loadAdmin(); admCloseDialog(); toast(t('admin.delOk', { name })) } })
      typed.oninput = () => view.paint()
    }
  } catch (e) { fail(e) }
}
function openAdminUser(name, anchor) {
  if (!adminData || !admUserOf(name)) return
  admCloseDialog(false)
  const overlay = el('div', 'admDialogOverlay'); overlay.id = 'adminUserDialog'
  overlay.setAttribute('role', 'dialog'); overlay.setAttribute('aria-modal', 'true'); overlay.setAttribute('aria-labelledby', 'admDialogTitle')
  const card = el('div', 'admDialogCard')
  overlay.append(card); document.body.appendChild(overlay)
  admDialog = { overlay, card, prev: anchor || document.activeElement, name }
  overlay.addEventListener('pointerdown', e => e.stopPropagation()) // a click beside the dialog must not reach the settings outside click closer
  overlay.onclick = e => { e.stopPropagation(); if (e.target === overlay) admCloseDialog() }
  overlay.onkeydown = e => {
    if (e.key === 'Escape' && !e.isComposing) { e.preventDefault(); e.stopPropagation(); admCloseDialog(); return }
    if (e.key !== 'Tab') return
    const focusable = [...card.querySelectorAll('button:not(:disabled), input:not(:disabled), textarea:not(:disabled), select:not(:disabled), [tabindex]:not([tabindex="-1"])')]
      .filter(n => n.offsetParent !== null || n === document.activeElement)
    if (!focusable.length) return
    const i = focusable.indexOf(document.activeElement)
    if (e.shiftKey && i <= 0) { e.preventDefault(); focusable[focusable.length - 1].focus() }
    else if (!e.shiftKey && i === focusable.length - 1) { e.preventDefault(); focusable[0].focus() }
  }
  modalInert(true)
  admDialogMain()
  card.querySelector('.admDialogClose')?.focus({ preventScroll: true })
}
