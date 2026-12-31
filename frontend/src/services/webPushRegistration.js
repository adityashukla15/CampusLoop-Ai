const configuredVapidPublicKey = import.meta.env.VITE_WEB_PUSH_PUBLIC_KEY

export function hasWebPushConfig(publicKey = configuredVapidPublicKey) {
  return Boolean(publicKey)
}

export async function isBrowserPushSupported() {
  if (
    typeof window === 'undefined'
    || !('Notification' in window)
    || !('serviceWorker' in navigator)
    || !('PushManager' in window)
    || !window.isSecureContext
  ) {
    return false
  }
  return true
}

function decodeVapidPublicKey(value) {
  const normalized = value.replace(/-/g, '+').replace(/_/g, '/')
  const binary = window.atob(normalized.padEnd(Math.ceil(normalized.length / 4) * 4, '='))
  return Uint8Array.from(binary, (character) => character.charCodeAt(0))
}

function getServiceWorkerScope() {
  return new URL(import.meta.env.BASE_URL, window.location.origin).href
}

async function getBrowserPushSubscription() {
  const registration = await navigator.serviceWorker.getRegistration(
    getServiceWorkerScope(),
  )
  if (!registration) return null
  return registration.pushManager.getSubscription()
}

export async function registerBrowserForPush(
  vapidPublicKey = configuredVapidPublicKey,
) {
  if (!hasWebPushConfig(vapidPublicKey)) {
    throw new Error('Web Push public key is not configured.')
  }
  if (!(await isBrowserPushSupported())) {
    throw new Error('Browser push is not supported.')
  }

  const permission = Notification.permission === 'granted'
    ? 'granted'
    : await Notification.requestPermission()
  if (permission !== 'granted') {
    throw new Error('Browser notification permission was not granted.')
  }

  const serviceWorkerRegistration = await navigator.serviceWorker.register(
    `${import.meta.env.BASE_URL}service-worker.js`,
    { scope: getServiceWorkerScope() },
  )
  const applicationServerKey = decodeVapidPublicKey(vapidPublicKey)
  let existing = await serviceWorkerRegistration.pushManager.getSubscription()
  const existingApplicationServerKey = existing?.options?.applicationServerKey
    ? new Uint8Array(existing.options.applicationServerKey)
    : null
  if (
    existing
    && (
      !existingApplicationServerKey
      || existingApplicationServerKey.length !== applicationServerKey.length
      || existingApplicationServerKey.some(
        (byte, index) => byte !== applicationServerKey[index],
      )
    )
  ) {
    await existing.unsubscribe()
    existing = null
  }
  const subscription = existing ?? await serviceWorkerRegistration.pushManager.subscribe({
    userVisibleOnly: true,
    applicationServerKey,
  })
  const json = subscription.toJSON()
  if (!json.endpoint || !json.keys?.p256dh || !json.keys?.auth) {
    throw new Error('The browser returned an incomplete Web Push subscription.')
  }
  return json
}

export async function unregisterBrowserPush() {
  const subscription = await getBrowserPushSubscription()
  if (subscription) await subscription.unsubscribe()
}
