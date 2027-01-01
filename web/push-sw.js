self.addEventListener('push', event => {
  event.waitUntil(self.registration.showNotification('filigree', {
    body: self.navigator.language.startsWith('de') ? 'Neuer Eintrag im Posteingang' : 'New inbox item',
    icon: '/icon-192.png?v=3', tag: 'typst-inbox'
  }))
})

self.addEventListener('notificationclick', event => {
  event.notification.close()
  event.waitUntil((async () => {
    const tabs = await self.clients.matchAll({ type: 'window', includeUncontrolled: true })
    const editor = tabs.find(tab => /^\/([dpmt]\/.*|settings.*)?$/.test(new URL(tab.url).pathname))
    if (!editor) return self.clients.openWindow('/#inbox')
    await editor.focus()
    editor.postMessage('open-inbox')
  })())
})
