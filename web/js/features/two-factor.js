// --- Two-factor sign-in: the field for the code (sign-in form, signed-out box) and its part of the settings ---
let twoFactor = null // on or off, null = not known yet
let loginCode = null // the field in the sign-in form, there once the password was right

function codeField(label = t('twofactor.anyCode')) { // the server tells a code of the app from a backup code
  const input = el('input')
  for (const x of ['lp', '1p-', 'bw']) input.removeAttribute(`data-${x}ignore`) // password managers may fill this one
  input.type = 'text'; input.name = input.autocomplete = 'one-time-code'; input.maxLength = 40; input.spellcheck = false; input.autocapitalize = 'none'
  input.placeholder = label; input.setAttribute('aria-label', label)
  return input
}
function readCode(input) { // 6 digits, or the 16 characters of a backup code: anything else is not worth a try
  const code = input.value.replace(/[\s-]/g, '')
  if (/^(\d{6}|[a-z\d]{16})$/i.test(code)) return code
  input.focus()
  throw new Error(t('twofactor.incomplete'))
}
const codeError = e => ({ two_factor: t('twofactor.incomplete'), two_factor_wrong: t('twofactor.wrong'), two_factor_wait: t('twofactor.wait') })[e.detail?.code] || passkeyError(e) || e.message
function askLoginCode() {
  if (!loginCode) $('go').before(loginCode = codeField())
  loginCode.focus()
  $('u').oninput = dropLoginCode // another account may not need one
}
function dropLoginCode() { loginCode?.remove(); loginCode = null }

// Settings > Account
function twoFactorRow() {
  const row = el('div', 'accountForm tfRow')
  row.id = 'tfRow'
  paintTwoFactor(row)
  return row
}
function paintTwoFactor(row = $('tfRow')) {
  if (!row || twoFactor === null) return
  const button = (text, run, cls) => { const b = el('button', cls, t(text)); b.type = 'button'; b.onclick = e => { e.stopPropagation(); run() }; return b }
  row.replaceChildren(...twoFactor
    ? [button('twofactor.newCodes', () => confirmTwoFactor('twofactor.newCodes', 'common.create', 'backup-codes', showBackupCodes)),
      button('twofactor.turnOff', () => confirmTwoFactor('twofactor.title', 'twofactor.turnOff', 'disable', (_, step) => { twoFactor = false; step() }), 'btnDanger')]
    : [button('twofactor.turnOn', turnOnTwoFactor)])
}
function twoFactorDialog() { // returns step(): the next content of the card, or none to close it
  const box = el('dialog', 'sessionBox tfBox')
  box.onkeydown = box.onclick = box.onpointerdown = e => e.stopPropagation() // no app shortcuts behind it, and the settings stay open
  box.onclose = () => { box.remove(); paintTwoFactor() }
  document.body.append(box)
  return (title, nodes, ok, run) => {
    if (!title) { box.close(); return }
    const form = el('form'), head = el('h2', null, t(title)), err = el('div', 'sessionErr'), go = el('button', 'save primary', t(ok)), close = icoBtn('mCloseX', ICO_X)
    err.setAttribute('role', 'alert'); box.setAttribute('aria-label', head.textContent)
    go.type = 'submit'; close.type = 'button'; close.title = t('common.close'); close.setAttribute('aria-label', close.title); close.onclick = () => box.close()
    form.append(head, close, ...nodes, err, go)
    form.onsubmit = async e => {
      e.preventDefault()
      go.disabled = true; err.textContent = ''
      try { await run() } catch (x) { err.textContent = codeError(x) } finally { go.disabled = false }
    }
    box.replaceChildren(form)
    if (!box.open) box.showModal()
    ;(form.querySelector('input') || go).focus()
    return box
  }
}
function copyRow(node, text, file) { // with a file name also as a download
  const row = el('div', 'tfCopy'), tools = el('div'), area = el('textarea', 'sr-only')
  area.value = text; area.tabIndex = -1; area.setAttribute('aria-hidden', 'true') // over plain http only a field inside the dialog can be copied from
  const tool = (icon, label, run) => {
    const b = icoBtn('', icon), name = text => { b.title = text; b.setAttribute('aria-label', text) }
    b.type = 'button'; name(t(label))
    b.onclick = () => { run(); b.innerHTML = ICO_CHECK; b.focus(); if (run === copy) name(t('common.copied')) } // a toast is behind the dialog
    tools.append(b)
  }
  const copy = () => copyTxt(text, area)
  tool(ICO_DUP, 'common.copy', copy)
  if (file) tool(svgI('<path d="M8 2.5v7.5M4.8 7L8 10.2 11.2 7M3 13.2h10"/>'), 'twofactor.download', () => dlBlob(new Blob([text + '\n'], { type: 'text/plain' }), file))
  row.append(node, area, tools)
  return row
}
function turnOnTwoFactor() {
  const step = twoFactorDialog(), pw = passwordField(t('settings.currentPasswordPlaceholder'))
  step('twofactor.title', [...(passkeyList?.length ? [el('p', 'vp', t('passkeys.twoFactorNote'))] : []), pw.field], 'twofactor.next', async () => {
    const { secret, uri } = await api('POST', '/api/me/two-factor/setup', { password: pw.input.value })
    const qr = el('div', 'tfQr'), code = codeField(t('twofactor.code'))
    qr.innerHTML = qrSvg(qrCode(uri))
    step('twofactor.title', [qr, copyRow(el('code', null, secret.match(/.{4}/g).join(' ')), secret), code], 'twofactor.turnOn', async () => {
      showBackupCodes(await api('POST', '/api/me/two-factor/enable', { code: readCode(code) }), step)
      sessList = null; loadSess() // the other devices are signed out
    })
  })
}
function showBackupCodes({ backup_codes: codes }, step) { // the only time they can be seen
  twoFactor = true
  const list = el('ol', 'tfCodes')
  list.append(...codes.map(c => el('li', null, c)))
  const box = step('twofactor.newCodes', [copyRow(list, codes.join('\n'), 'typst-editor-backup-codes.txt')], 'twofactor.saved', () => box.close())
  box.querySelector('.mCloseX').remove()
  box.oncancel = e => e.preventDefault() // Escape would lose them
}
function confirmTwoFactor(title, ok, path, done) { // password and code again
  const step = twoFactorDialog(), pw = passwordField(t('settings.currentPasswordPlaceholder')), code = codeField()
  step(title, [pw.field, code], ok, async () => done(await api('POST', `/api/me/two-factor/${path}`, { password: pw.input.value, code: readCode(code) }), step))
}
