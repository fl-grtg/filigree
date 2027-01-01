// --- The session ended while the page is open (signed out elsewhere, expired): sign in on top of the work, never reload it away ---
let sessionLeft = false // signing out on purpose: the page reloads anyway
const sessionBrand = $('login').querySelector('.brand').cloneNode(true), sessionEye = $('showPw').cloneNode(true), sessionPasskey = $('passkeyGo').cloneNode(true) // the sign-in card leaves the page after signing in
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
function passwordField(label) { // with the eye to show it
  const field = el('div', 'pwField'), input = el('input'), eye = sessionEye.cloneNode(true)
  input.type = 'password'; input.required = true; input.autocomplete = 'current-password'; input.placeholder = label; input.setAttribute('aria-label', label)
  eye.removeAttribute('id'); eye.removeAttribute('aria-controls'); eye.title = t('shell.showPw'); eye.setAttribute('aria-label', eye.title)
  bindPwToggle(eye, input)
  field.append(input, eye)
  return { field, input }
}
function openSessionBox(config) {
  const box = sessionBox = el('dialog', 'sessionBox'), form = el('form'), title = el('b', null, t('login.endedTitle')), info = el('p', 'vp')
  title.id = 'sessionTitle'; box.setAttribute('aria-labelledby', title.id)
  const close = icoBtn('mCloseX', ICO_X); close.type = 'button'; close.title = t('common.close'); close.setAttribute('aria-label', close.title)
  close.onclick = () => box.close()
  info.append(title, t('login.endedText'))
  form.append(sessionBrand.cloneNode(true), close, info)
  const err = el('div', 'sessionErr'); err.setAttribute('role', 'alert')
  const password = hasPassword && config.password_login !== false
  if (config.oidc?.enabled) { // in a new tab: this one keeps the text
    const sso = el('a', 'btn oidcBtn', t('login.signInWith', { provider: config.oidc.provider_name || t('login.ssoDefault') }))
    sso.href = '/api/oidc/login'; sso.target = '_blank'; sso.rel = 'noopener'
    form.append(sso)
    if (password) { const sep = el('div', 'oidcSep'); sep.append(el('span', null, t('login.or'))); form.append(sep) }
  }
  if (password) {
    const name = el('input', 'sr-only'), { field, input: pw } = passwordField(t('shell.pwPh')), go = el('button', 'save primary', t('login.signIn'))
    name.value = user; name.autocomplete = 'username'; name.readOnly = true; name.tabIndex = -1; name.setAttribute('aria-hidden', 'true') // unseen: tells password managers which account
    go.type = 'submit'
    form.append(name, field, go)
    if (passkeysWork()) {
      const key = sessionPasskey.cloneNode(true)
      key.removeAttribute('id'); key.hidden = false; key.lastElementChild.textContent = t('passkeys.signIn')
      key.onclick = async () => {
        key.disabled = true; err.textContent = ''
        try { await passkeyLogin(user); sessionBack() } catch (x) { err.textContent = loginError(x) } finally { key.disabled = false }
      }
      form.append(key)
    }
    form.append(err)
    let code = null // for two-factor sign-in, once the password was right
    form.onsubmit = async e => {
      e.preventDefault()
      go.disabled = true; err.textContent = ''
      try { await api('POST', '/api/login', { username: user, password: pw.value, code: code ? readCode(code) : undefined }); sessionBack() }
      catch (x) {
        if (x.detail?.code !== 'two_factor') err.textContent = codeError(x)
        else if (!code) field.after(code = codeField())
        ;(code || pw).select()
      }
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
