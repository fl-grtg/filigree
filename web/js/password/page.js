// The page behind a password link (/set-password). Shares t() with the editor.
const $ = id => document.getElementById(id)
const h = (tag, props = {}, ...kids) => {
  const n = document.createElement(tag)
  for (const [k, v] of Object.entries(props)) if (v != null) k in n && k !== 'role' ? n[k] = v : n.setAttribute(k, v)
  n.append(...kids.flat(2).filter(x => x != null && x !== false))
  return n
}
async function api(method, path, body) {
  const r = await fetch(path, { method, headers: body ? { 'Content-Type': 'application/json' } : {}, body: body && JSON.stringify(body) })
  if (r.ok) return r.json()
  throw Object.assign(new Error(t('admin.failed')), { status: r.status })
}
const field = (text, input) => h('label', { className: 'field' }, text, input)
const solo = (title, text, ...more) => $('shell').replaceChildren(h('main', { className: 'solo' }, h('img', { src: './icon.svg?v=3', alt: '' }), h('h1', {}, title), h('p', {}, text), more))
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
document.title = `${t('admin.setTitle')} \u00b7 ${document.title}`
setPassword()
