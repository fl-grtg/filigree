// --- The session ended while the page is open (signed out elsewhere, expired): sign in on top of the work, never reload it away ---
let sessionLeft = false // signing out on purpose: the page reloads anyway
let sessionBox = null, sessionChecking = false, sessionLater = false
async function sessionEnded(method, url) { // api() got a 401
  if (!user || sessionLeft || sessionBox || sessionChecking || /^\/api\/login\b/.test(url)) return
  if (method === 'GET' && sessionLater) return // closed by hand: the background polls stay quiet, the next save asks again
  sessionChecking = true
  try {
    if (await sessionUser() !== '') return
    stashRooms() // a copy in this browser, should the tab be closed now
    const config = await fetch('/api/auth/config').then(r => r.ok ? r.json() : {}).catch(() => ({}))
    if (!sessionLeft && !sessionBox) openSessionBox(config)
  } finally { sessionChecking = false }
}
async function sessionUser() { // name, '' = signed out, null = the server did not say
  try {
    const r = await fetch('/api/me')
    return r.status === 401 ? '' : r.ok ? (await r.json()).user : null
  } catch (e) { return null }
}
function openSessionBox(config) {
  const box = sessionBox = el('dialog', 'sessionBox'), form = el('form'), title = el('b', null, t('login.endedTitle'))
  title.id = 'sessionTitle'; box.setAttribute('aria-labelledby', title.id)
  const close = icoBtn('mCloseX', ICO_X); close.type = 'button'; close.title = t('common.close'); close.setAttribute('aria-label', close.title)
  close.onclick = () => box.close()
  form.append(title, close, el('p', null, t('login.endedText', { name: user })))
  const err = el('div', 'sessionErr'); err.setAttribute('role', 'alert')
  if (config.oidc?.enabled) { // in a new tab: this one keeps the text
    const sso = el('a', 'btn', t('login.signInWith', { provider: config.oidc.provider_name || t('login.ssoDefault') }))
    sso.href = '/api/oidc/login'; sso.target = '_blank'; sso.rel = 'noopener'
    form.append(sso)
  }
  if (hasPassword && config.password_login !== false) {
    const name = el('input', 'sr-only'), pw = el('input'), go = el('button', 'save primary', t('login.signIn'))
    name.value = user; name.autocomplete = 'username'; name.readOnly = true; name.tabIndex = -1; name.setAttribute('aria-hidden', 'true') // tells password managers which account
    pw.type = 'password'; pw.required = true; pw.autocomplete = 'current-password'; pw.placeholder = t('shell.pwPh'); pw.setAttribute('aria-label', pw.placeholder)
    go.type = 'submit'
    form.append(name, pw, err, go)
    form.onsubmit = async e => {
      e.preventDefault()
      go.disabled = true; err.textContent = ''
      try { await api('POST', '/api/login', { username: user, password: pw.value }); sessionBack() }
      catch (x) { err.textContent = x.message; pw.select() }
      finally { go.disabled = false }
    }
  }
  box.append(form)
  box.onkeydown = e => e.stopPropagation() // no app shortcuts behind it
  box.onclose = () => { box.remove(); if (sessionBox === box) { sessionBox = null; sessionLater = true } }
  document.body.append(box)
  box.showModal()
  form.querySelector('input[type=password]')?.focus()
}
function sessionBack() { // signed in again: connect everything that gave up meanwhile
  const box = sessionBox
  sessionBox = null; sessionLater = false
  box?.close()
  for (const pp of [prov, fileLive?.prov]) if (pp && !pp.wsconnected) { pp.disconnect(); pp.connect() }
  watchSidebar(); sidebar().catch(() => {}); loadInbox().catch(() => {})
  if (docId) loadComments().catch(() => {})
  if (tplName && tplDirty) flushTpl()
  else if (docId && activeFile && tabDirty) saveNow(false, true)
  updConn()
}
addEventListener('focus', async () => { // signed in again in another tab
  if (!sessionBox && !sessionLater) return
  const now = await sessionUser()
  if (!now || !sessionBox && !sessionLater) return
  if (now === user) sessionBack()
  else location.reload() // another account: the copy above waits for this one
})
