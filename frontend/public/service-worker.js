self.addEventListener('push', (event) => {
  let payload
  try {
    payload = event.data?.json() ?? {}
  } catch {
    payload = { body: event.data?.text() ?? '' }
  }

  const title = typeof payload.title === 'string'
    ? payload.title
    : 'CampusLoop update'
  const body = typeof payload.body === 'string' ? payload.body : ''
  const data = payload.data && typeof payload.data === 'object'
    ? payload.data
    : {}

  event.waitUntil(
    self.registration.showNotification(title, { body, data }),
  )
})

self.addEventListener('notificationclick', (event) => {
  event.notification.close()
  const requestedUrl = typeof event.notification.data?.url === 'string'
    ? event.notification.data.url
    : '/'
  const target = new URL(requestedUrl, self.location.origin)
  const safeTarget = target.origin === self.location.origin
    ? target.href
    : self.location.origin

  event.waitUntil(
    self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then((clients) => {
      const existing = clients.find((client) => client.url.startsWith(self.location.origin))
      return existing ? existing.navigate(safeTarget) : self.clients.openWindow(safeTarget)
    }),
  )
})
