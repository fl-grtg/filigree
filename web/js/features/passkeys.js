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
function passkeyRows(nameHeading) {
  const box = el('div', 'pkRows')
  box.id = 'pkRows'; box.nameHeading = nameHeading
  paintPasskeys(box)
  if (!passkeyList && !passkeysLoading) {
    passkeysLoading = true
    api('GET', '/api/me/passkeys').then(d => { passkeyList = d.passkeys; paintPasskeys() }).catch(e => settingsError(e.message)).finally(() => { passkeysLoading = false })
  }
  return box
}
function paintPasskeys(box = $('pkRows')) {
  if (!box || box.childElementCount || !passkeyList || twoFactor === null) return // its dialogs have to know whether to ask for a code
  const rows = passkeyList.map(k => {
    const row = el('div', 'sessRow'), left = el('div', 'sessLeft'), info = el('span', 'val'), off = el('button', 'btnSecondary sessOut', t('share.remove'))
    off.type = 'button'
    const head = box.nameHeading(k, off, { field: 'passkeyName-' + k.id, title: t('menu.rename'), listed: () => passkeyList?.includes(k),
      send: async name => (await api('PATCH', `/api/me/passkeys/${k.id}`, { name })).passkeys.find(x => x.id === k.id).name })
    off.onclick = e => { e.stopPropagation(); removePasskey(k) }
    info.append(t('passkeys.created', { date: shortD(k.created_at) }), ' · ', k.last_used ? t('passkeys.used', { date: shortD(k.last_used) }) : t('passkeys.unused'))
    left.append(head, info)
    if (k.origin !== location.origin) left.append(el('span', 'val', t('passkeys.elsewhere', { address: k.origin.replace(/^https:\/\//, '') })))
    row.append(left, off)
    return row
  })
  if (passkeysWork()) {
    const line = el('div', 'accountForm tfRow'), add = el('button', null, t('passkeys.add'))
    add.type = 'button'; add.onclick = e => { e.stopPropagation(); addPasskey() }
    line.append(add); rows.push(line)
  } else rows.push(el('p', 'vp', t(window.isSecureContext && !window.PublicKeyCredential ? 'passkeys.unsupported' : 'passkeys.needHttps')))
  box.append(...rows)
}
function passkeysNow(d, step) { passkeyList = d.passkeys; renderSettings(); step() }
function nameField() {
  const input = el('input')
  input.type = 'text'; input.autocomplete = 'off'; input.maxLength = 64; input.placeholder = t('passkeys.name'); input.setAttribute('aria-label', input.placeholder)
  return input
}
function proof() { // password, and the code where the account has one: as much as signing in takes
  const pw = passwordField(t('settings.currentPasswordPlaceholder')), code = twoFactor ? codeField() : null
  return { nodes: code ? [pw.field, code] : [pw.field], body: () => ({ password: pw.input.value, code: code ? readCode(code) : '' }) }
}
function addPasskey() {
  const step = twoFactorDialog(), name = nameField(), { nodes, body } = proof()
  const start = text => step('passkeys.add', [el('p', 'vp', text), name, ...nodes], 'twofactor.next', async () => {
    const o = await api('POST', '/api/me/passkeys/options', body())
    // A second step, should the browser want a fresh click or the prompt be closed by mistake: the code is used up by now
    const make = async () => {
      const key = await navigator.credentials.create({ publicKey: { ...o, challenge: fromB64url(o.challenge), user: { ...o.user, id: fromB64url(o.user.id) },
        excludeCredentials: (o.excludeCredentials || []).map(c => ({ ...c, id: fromB64url(c.id) })) } })
      passkeysNow(await api('POST', '/api/me/passkeys', { id: toB64url(key.rawId), client_data: toB64url(key.response.clientDataJSON), attestation: toB64url(key.response.attestationObject), name: name.value.trim() }), step)
    }
    try { await make() } catch (e) {
      if (e.status) throw e
      step('passkeys.add', [el('p', 'vp', passkeyError(e) || e.message)], 'common.retry', () => make().catch(x => {
        if (!x.status) throw x
        if (nodes[1]) nodes[1].value = ''
        start(codeError(x)) // the server turned it down, so the challenge is gone too: from the top
      }))
    }
  })
  start(t('passkeys.about'))
}
function removePasskey(k) {
  const step = twoFactorDialog(), { nodes, body } = proof()
  step('passkeys.title', [el('p', 'vp', t('passkeys.removeText', { name: k.name })), ...nodes], 'share.remove', async () =>
    passkeysNow(await api('POST', `/api/me/passkeys/${k.id}/remove`, body()), step))
}
