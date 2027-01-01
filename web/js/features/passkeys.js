// --- Passkeys: signing in with one (sign-in form, signed-out box) and the own ones in the settings ---
let passkeyList = null, passkeysLoading = false // null = not loaded yet
// Browsers offer them over HTTPS and on localhost only, and never at a bare IP address
function passkeysWork() { return !!(window.isSecureContext && window.PublicKeyCredential && navigator.credentials) && !/^[\d.]+$|:/.test(location.hostname) }

const fromB64url = s => Uint8Array.from(atob(s.replace(/-/g, '+').replace(/_/g, '/')), c => c.charCodeAt(0))
const toB64url = buf => btoa(Array.from(new Uint8Array(buf || []), b => String.fromCharCode(b)).join('')).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')
// By hand: toJSON() and parse…OptionsFromJSON() are missing in older browsers, and some password managers break them
async function passkeyLogin(username) { // with a name only that account may come out of it
  const o = await api('POST', '/api/login/passkey/options')
  const key = await navigator.credentials.get({ publicKey: { ...o, challenge: fromB64url(o.challenge) } })
  const r = key.response
  return api('POST', '/api/login/passkey', { id: toB64url(key.rawId), client_data: toB64url(r.clientDataJSON), authenticator_data: toB64url(r.authenticatorData),
    signature: toB64url(r.signature), user_handle: toB64url(r.userHandle), username })
}
function passkeyError(e) { // '' = not about a passkey
  const known = { passkey_failed: 'passkeys.failed', passkey_other: 'passkeys.other', passkey_many: 'passkeys.many', passkey_address: 'passkeys.needHttps',
    NotAllowedError: 'passkeys.cancelled', AbortError: 'passkeys.cancelled', InvalidStateError: 'passkeys.twice', NotSupportedError: 'passkeys.unsupported', ConstraintError: 'passkeys.unsupported', SecurityError: 'passkeys.needHttps' }[e.detail?.code || e.name]
  return known ? t(known) : ''
}
$('passkeyGo').onclick = () => {
  const b = $('passkeyGo')
  b.disabled = true; $('err').textContent = ''
  login('', '', true).catch(e => { $('err').textContent = loginError(e) }).finally(() => { b.disabled = false })
}

// Settings > Account
function loadPasskeys() {
  if (passkeyList || passkeysLoading) return
  passkeysLoading = true
  api('GET', '/api/me/passkeys').then(d => { passkeyList = d.passkeys; paintSignIn() }).catch(e => settingsError(e.message)).finally(() => { passkeysLoading = false })
}
const passkeyHelp = () => passkeysWork() ? '' : t(window.isSecureContext && !window.PublicKeyCredential ? 'passkeys.unsupported' : 'passkeys.needHttps')
function paintPasskeys(row) {
  const some = passkeyList.length > 0
  signInRow(row, '<circle cx="5.2" cy="10.8" r="2.7"/><path d="M7.2 8.8l5.6-5.6M10.6 5.4l1.9 1.9"/>', 'passkeys.title',
    some ? passkeyList.map(k => k.name).join(', ') : passkeyHelp() || t('passkeys.about'),
    some ? 'passkeys.manage' : passkeysWork() && 'passkeys.addShort', () => some ? managePasskeys() : addPasskey())
}
function managePasskeys(step = twoFactorDialog()) {
  if (!passkeyList.length) { step(); return }
  const list = el('ul', 'passkeyList'), help = passkeyHelp()
  list.append(...passkeyList.map(k => {
    const row = el('li'), used = k.last_used ? t('passkeys.used', { date: shortD(k.last_used) }) : t('passkeys.unused')
    const tool = (icon, label, run) => { const b = icoBtn('', icon); b.type = 'button'; b.title = t(label); b.setAttribute('aria-label', `${b.title}: ${k.name}`); b.onclick = run; return b }
    const text = signInText(k.name, `${t('passkeys.created', { date: shortD(k.created_at) })} · ${used}`)
    if (k.origin !== location.origin) text.append(el('span', null, t('passkeys.elsewhere', { address: k.origin.replace(/^https:\/\//, '') })))
    row.append(text, tool(ICO_EDIT, 'menu.rename', () => renamePasskey(step, k)), tool(ICO_TRASH, 'share.remove', () => removePasskey(step, k)))
    return row
  }))
  step('passkeys.title', help ? [list, el('p', 'vp', help)] : [list], help ? '' : 'passkeys.add', () => addPasskey(step))
}
function passkeysNow(d, step) { passkeyList = d.passkeys; managePasskeys(step) }
function nameField(value = '') {
  const input = el('input')
  input.type = 'text'; input.autocomplete = 'off'; input.maxLength = 64; input.value = value; input.placeholder = t('passkeys.name'); input.setAttribute('aria-label', input.placeholder)
  return input
}
function proof() { // password, and the code where the account has one: as much as signing in takes
  const pw = passwordField(t('settings.currentPasswordPlaceholder')), code = twoFactor ? codeField() : null
  return { nodes: code ? [pw.field, code] : [pw.field], body: () => ({ password: pw.input.value, code: code ? readCode(code) : '' }) }
}
function addPasskey(from) { // from: the dialog with the list, which comes back afterwards
  const step = from || twoFactorDialog(), back = from && (() => managePasskeys(step)), name = nameField(), { nodes, body } = proof()
  const start = text => step('passkeys.add', [el('p', 'vp', text), name, ...nodes], 'twofactor.next', async () => {
    const o = await api('POST', '/api/me/passkeys/options', body())
    // A second step, should the browser want a fresh click or the prompt be closed by mistake: the code is used up by now
    const make = async () => {
      const key = await navigator.credentials.create({ publicKey: { ...o, challenge: fromB64url(o.challenge), user: { ...o.user, id: fromB64url(o.user.id) },
        excludeCredentials: (o.excludeCredentials || []).map(c => ({ ...c, id: fromB64url(c.id) })) } })
      const d = await api('POST', '/api/me/passkeys', { id: toB64url(key.rawId), client_data: toB64url(key.response.clientDataJSON), attestation: toB64url(key.response.attestationObject), name: name.value.trim() })
      if (from) passkeysNow(d, step)
      else { passkeyList = d.passkeys; step() }
    }
    try { await make() } catch (e) {
      if (e.status) throw e
      step('passkeys.add', [el('p', 'vp', passkeyError(e) || e.message)], 'common.retry', () => make().catch(x => {
        if (!x.status) throw x
        if (nodes[1]) nodes[1].value = ''
        start(codeError(x)) // the server turned it down, so the challenge is gone too: from the top
      }), back)
    }
  }, back)
  start(t('passkeys.about'))
}
function renamePasskey(step, k) {
  const name = nameField(k.name)
  name.required = true
  step('menu.rename', [name], 'common.save', async () => passkeysNow(await api('PATCH', `/api/me/passkeys/${k.id}`, { name: name.value.trim() }), step), () => managePasskeys(step))
  name.select()
}
function removePasskey(step, k) {
  const { nodes, body } = proof()
  step('passkeys.remove', [el('p', 'vp', t('passkeys.removeText', { name: k.name })), ...nodes], 'share.remove', async () =>
    passkeysNow(await api('POST', `/api/me/passkeys/${k.id}/remove`, body()), step), () => managePasskeys(step)).querySelector('.primary').classList.add('tfBad')
}
