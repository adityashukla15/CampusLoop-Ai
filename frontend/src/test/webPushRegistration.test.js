import { describe, expect, it, vi } from 'vitest'
import {
  hasWebPushConfig,
  isBrowserPushSupported,
  registerBrowserForPush,
  unregisterBrowserPush,
} from '../services/webPushRegistration'

const publicKey = window.btoa(
  String.fromCharCode(4, ...Array.from({ length: 64 }, () => 1)),
).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/g, '')

function installBrowserMocks({ permission = 'default', secure = true } = {}) {
  const subscription = {
    endpoint: 'https://fcm.googleapis.com/fcm/send/synthetic',
    options: { applicationServerKey: null },
    toJSON: () => ({
      endpoint: 'https://fcm.googleapis.com/fcm/send/synthetic',
      expirationTime: null,
      keys: { p256dh: 'synthetic-p256dh', auth: 'synthetic-auth' },
    }),
    unsubscribe: vi.fn().mockResolvedValue(true),
  }
  const registration = {
    pushManager: {
      getSubscription: vi.fn().mockResolvedValue(null),
      subscribe: vi.fn().mockResolvedValue(subscription),
    },
  }
  const register = vi.fn().mockResolvedValue(registration)
  const getRegistration = vi.fn().mockResolvedValue(registration)

  Object.defineProperty(window, 'Notification', {
    configurable: true,
    value: {
      permission,
      requestPermission: vi.fn().mockResolvedValue('granted'),
    },
  })
  Object.defineProperty(window, 'PushManager', {
    configurable: true,
    value: class PushManager {},
  })
  Object.defineProperty(window, 'isSecureContext', {
    configurable: true,
    value: secure,
  })
  Object.defineProperty(navigator, 'serviceWorker', {
    configurable: true,
    value: { register, getRegistration },
  })
  return { subscription, registration, register, getRegistration }
}

describe('standard browser Web Push registration', () => {
  it('detects an unsupported or insecure browser without requesting permission', async () => {
    const browser = installBrowserMocks({ secure: false })

    expect(await isBrowserPushSupported()).toBe(false)
    expect(browser.register).not.toHaveBeenCalled()
    expect(window.Notification.requestPermission).not.toHaveBeenCalled()
  })

  it('requests permission only when registering and posts subscription data shape', async () => {
    const browser = installBrowserMocks({ permission: 'default' })

    expect(hasWebPushConfig(publicKey)).toBe(true)
    const result = await registerBrowserForPush(publicKey)

    expect(window.Notification.requestPermission).toHaveBeenCalledTimes(1)
    expect(browser.register).toHaveBeenCalledWith(
      '/service-worker.js',
      { scope: new URL('/', window.location.origin).href },
    )
    expect(browser.registration.pushManager.subscribe).toHaveBeenCalledWith({
      userVisibleOnly: true,
      applicationServerKey: expect.any(Uint8Array),
    })
    expect(result.endpoint).toContain('fcm.googleapis.com')
    expect(result.keys).toEqual({
      p256dh: 'synthetic-p256dh',
      auth: 'synthetic-auth',
    })
  })

  it('reuses an existing subscription with the configured VAPID key', async () => {
    const browser = installBrowserMocks({ permission: 'granted' })
    const existing = {
      endpoint: 'https://fcm.googleapis.com/fcm/send/existing',
      options: {
        applicationServerKey: Uint8Array.from([
          4,
          ...Array.from({ length: 64 }, () => 1),
        ]),
      },
      toJSON: () => ({
        endpoint: 'https://fcm.googleapis.com/fcm/send/existing',
        keys: { p256dh: 'existing-public', auth: 'existing-auth' },
      }),
    }
    browser.registration.pushManager.getSubscription.mockResolvedValue(existing)

    await expect(registerBrowserForPush(publicKey)).resolves.toMatchObject({
      endpoint: existing.endpoint,
    })
    expect(window.Notification.requestPermission).not.toHaveBeenCalled()
    expect(browser.registration.pushManager.subscribe).not.toHaveBeenCalled()
  })

  it('unsubscribes an existing subscription when the VAPID key rotates', async () => {
    const browser = installBrowserMocks({ permission: 'granted' })
    const existing = {
      endpoint: 'https://fcm.googleapis.com/fcm/send/old-key',
      options: { applicationServerKey: new Uint8Array(65) },
      toJSON: () => ({
        endpoint: 'https://fcm.googleapis.com/fcm/send/new-key',
        keys: { p256dh: 'new-public', auth: 'new-auth' },
      }),
      unsubscribe: vi.fn().mockResolvedValue(true),
    }
    browser.registration.pushManager.getSubscription.mockResolvedValue(existing)

    await registerBrowserForPush(publicKey)

    expect(existing.unsubscribe).toHaveBeenCalledOnce()
    expect(browser.registration.pushManager.subscribe).toHaveBeenCalledOnce()
  })

  it('surfaces service worker registration errors', async () => {
    const browser = installBrowserMocks({ permission: 'granted' })
    browser.register.mockRejectedValue(new Error('registration failed'))

    await expect(registerBrowserForPush(publicKey)).rejects.toThrow(
      'registration failed',
    )
  })

  it('does not register a service worker after permission denial', async () => {
    const browser = installBrowserMocks({ permission: 'default' })
    window.Notification.requestPermission.mockResolvedValue('denied')

    await expect(registerBrowserForPush(publicKey)).rejects.toThrow(
      'Browser notification permission was not granted.',
    )
    expect(browser.register).not.toHaveBeenCalled()
  })

  it('unsubscribes the current browser subscription when removing its device', async () => {
    const browser = installBrowserMocks({ permission: 'granted' })
    browser.registration.pushManager.getSubscription.mockResolvedValue(
      browser.subscription,
    )

    await unregisterBrowserPush()

    expect(browser.getRegistration).toHaveBeenCalled()
    expect(browser.subscription.unsubscribe).toHaveBeenCalledTimes(1)
  })
})
