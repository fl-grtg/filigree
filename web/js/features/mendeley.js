// Mendeley: the account in the settings. Importing, syncing and citing run through zotero.js, with the texts below.
let mendeleyOn = false // the server has a Mendeley app (/api/me); without one nothing of it shows
let mendeleyStatus = null, mendeleyStatusLoading = null, mendeleyUser = ''
const MENDELEY_TEXT = { // the texts of zotero.js that name Zotero; all others fit both
  'zotero.title': 'mendeley.title', 'zotero.importTitle': 'mendeley.importMenu', 'zotero.collection': 'mendeley.folder', 'zotero.loadingCollections': 'mendeley.loadingFolders',
  'zotero.overwriteConfirm': 'mendeley.overwriteConfirm', 'zotero.upToDate': 'mendeley.upToDate', 'zotero.localChangesConfirm': 'mendeley.localChangesConfirm',
  'zotero.forceConfirm': 'mendeley.forceConfirm', 'zotero.forceSync': 'mendeley.forceSync', 'zotero.forceSyncHint': 'mendeley.forceSyncHint',
  'zotero.unlinkAction': 'mendeley.unlinkAction', 'zotero.unlinkHint': 'mendeley.unlinkHint', 'zotero.unlinkConfirm': 'mendeley.unlinkConfirm', 'zotero.unlinked': 'mendeley.unlinked',
  'zotero.linkedBadge': 'mendeley.linkedBadge', 'zotero.syncing': 'mendeley.syncing', 'zotero.mirrorReadonly': 'mendeley.mirrorReadonly', 'sources.ofZotero': 'mendeley.ofMendeley',
  'zotero.notConnectedTitle': 'mendeley.notConnectedTitle', 'zotero.notConnectedHint': 'mendeley.notConnectedHint', 'zotero.openSettings': 'mendeley.openSettings',
  'zotero.searchZoteroPh': 'mendeley.searchPh', 'zotero.typeToSearch': 'mendeley.typeToSearch', 'zotero.searching': 'sources.searching', 'zotero.noZoteroHits': 'sources.noMatch',
}
const bibText = (from, key, vars) => t(from === 'mendeley' && MENDELEY_TEXT[key] || key, vars)

window.mendeleyResetSettings = () => { mendeleyStatus = null }
function loadMendeleyStatus(force = false) {
  if (!mendeleyOn) return Promise.resolve({ connected: false })
  const who = user
  if (who !== mendeleyUser) { mendeleyStatus = null; mendeleyUser = who }
  if (mendeleyStatusLoading) return mendeleyStatusLoading
  if (!force && mendeleyStatus) return Promise.resolve(mendeleyStatus)
  mendeleyStatusLoading = api('GET', '/api/mendeley/status').catch(() => ({ connected: false }))
    .then(d => { if (user === who) mendeleyStatus = d; return d })
    .finally(() => { mendeleyStatusLoading = null; if ($('setPop')?.style.display !== 'none') renderLoadedSettings() })
  return mendeleyStatusLoading
}

function mendeleySettingsView() {
  const help = settingHelp('mendeleyHelpCard', t('mendeley.about'), 'https://www.mendeley.com/', 'mendeley.com', t('mendeley.aboutText'), t('mendeley.unofficial'))
  const sec = el('div', 'sec'), wrap = integrationGroup(t('mendeley.title'), help, t('mendeley.description'), sec)
  if (!mendeleyStatus) {
    sec.append(el('div', 'val', t('settings.loading')))
    loadMendeleyStatus()
    return wrap
  }
  const { connected, name, connected_at: since, account_error: wrong } = mendeleyStatus
  const info = el('div', 'zoteroStatusRow'), meta = el('div', 'zoteroStatusMeta')
  const button = (cls, label, run) => {
    const b = el('button', cls, label)
    b.type = 'button'
    b.onclick = async e => {
      e.stopPropagation()
      b.disabled = true
      try { await run() } catch (err) { settingsError(err.message) } finally { b.disabled = false }
    }
    return b
  }
  const connect = button('btnSecondary', t('zotero.connect'), async () => {
    if (tabDirty && !await flushTab()) return // the page is left for the sign-in
    location.assign((await api('POST', '/api/mendeley/connect')).url)
  })
  connect.id = 'mendeleyConnect'
  if (connected) {
    meta.append(el('b', null, t('mendeley.connectedAs', { name })), el('span', 'val', t('zotero.connectedAt', { date: shortD(since) })))
    if (wrong) meta.append(el('span', 'zoteroErr', t('mendeley.accountError')))
    info.append(meta, ...wrong ? [connect] : [], button('btnSecondary', t('zotero.disconnect'), async () => {
      if (!await ask(t('mendeley.disconnectConfirm'), { noInput: true, danger: true, ok: t('zotero.disconnect') })) return
      await api('DELETE', '/api/mendeley/disconnect')
      mendeleyStatus = { connected: false }
      toast(t('mendeley.disconnected'))
      renderSettings()
    }))
  } else {
    meta.append(el('span', 'val', t('mendeley.signInHint')))
    info.append(meta, connect)
  }
  sec.append(info)
  return wrap
}

window.mendeleyReturned = () => { // back from Mendeley's sign-in: ?mendeley=connected, denied, expired or failed
  const q = new URLSearchParams(location.search), said = q.get('mendeley')
  if (!said) return
  q.delete('mendeley')
  history.replaceState(null, '', location.pathname + (q.size ? '?' + q : '') + location.hash)
  if (!mendeleyOn) return
  window.openSettingsCategory?.('integrations')
  if (said === 'connected') toast(t('mendeley.connected'))
  else toast(t(said === 'denied' ? 'mendeley.denied' : said === 'expired' ? 'mendeley.expired' : 'mendeley.failed'), null, null, 6000, 'error')
}
