const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const vm = require('node:vm')

const source = fs.readFileSync(path.join(__dirname, '../../web/js/features/passkeys.js'), 'utf8')
const head = source.slice(0, source.indexOf("$('passkeyGo').onclick"))

test('passkeys are offered only where a browser can use them', () => {
  const works = (hostname, secure = true, api = true) => {
    const c = vm.createContext({ window: { isSecureContext: secure, PublicKeyCredential: api ? class {} : undefined }, navigator: { credentials: {} }, location: { hostname } })
    vm.runInContext(head, c)
    return c.passkeysWork()
  }
  for (const host of ['typst.example.com', 'localhost', 'server', '1password.example']) assert.equal(works(host), true, host)
  for (const host of ['127.0.0.1', '192.168.1.20', '[::1]']) assert.equal(works(host), false, host)
  assert.equal(works('typst.example.com', false), false)
  assert.equal(works('typst.example.com', true, false), false)
})
