import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import NotificationsPage from '../pages/notifications/NotificationsPage'

const mocks = vi.hoisted(() => ({
  pushStatus: vi.fn(),
  list: vi.fn(),
  unreadCount: vi.fn(),
  markRead: vi.fn(),
  markAllRead: vi.fn(),
  preferences: vi.fn(),
  updatePreferences: vi.fn(),
  devices: vi.fn(),
  registerDevice: vi.fn(),
  removeDevice: vi.fn(),
  hasConfig: true,
  browserSupported: vi.fn(),
  registerBrowserForPush: vi.fn(),
  unregisterBrowserPush: vi.fn(),
}))

vi.mock('../context/useAuth', () => ({
  useAuth: () => ({ profile: { uid: 'student-1' } }),
}))

vi.mock('../services/services', () => ({
  notificationApi: {
    pushStatus: mocks.pushStatus,
    list: mocks.list,
    unreadCount: mocks.unreadCount,
    markRead: mocks.markRead,
    markAllRead: mocks.markAllRead,
    preferences: mocks.preferences,
    updatePreferences: mocks.updatePreferences,
    devices: mocks.devices,
    registerDevice: mocks.registerDevice,
    removeDevice: mocks.removeDevice,
  },
}))

vi.mock('../services/webPushRegistration', () => ({
  hasWebPushConfig: () => mocks.hasConfig,
  isBrowserPushSupported: mocks.browserSupported,
  registerBrowserForPush: mocks.registerBrowserForPush,
  unregisterBrowserPush: mocks.unregisterBrowserPush,
}))

vi.mock('../services/apiClient', () => ({
  getApiError: () => 'Request failed',
}))

function renderPage() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  return render(
    <QueryClientProvider client={queryClient}>
      <NotificationsPage />
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  vi.clearAllMocks()
  mocks.hasConfig = true
  mocks.pushStatus.mockResolvedValue({
    data: {
      enabled: false,
      providers: { web_push: { enabled: false }, fcm: { enabled: false } },
    },
  })
  mocks.list.mockResolvedValue({
    data: {
      items: [{
        id: 'notification-1',
        type: 'SYSTEM',
        title: 'Campus update',
        body: 'In-app notifications are available.',
        is_read: false,
        created_at: '2026-12-01T10:00:00Z',
      }],
      unread_count: 1,
      total: 1,
    },
  })
  mocks.preferences.mockResolvedValue({
    data: { push_enabled: true, enabled_types: {} },
  })
  mocks.devices.mockResolvedValue({ data: { items: [], total: 0 } })
  mocks.registerDevice.mockResolvedValue({ data: { device_id: 'device-1' } })
  mocks.registerBrowserForPush.mockResolvedValue({
    endpoint: 'https://fcm.googleapis.com/fcm/send/synthetic',
    keys: { p256dh: 'synthetic-public-key', auth: 'synthetic-auth-key' },
  })
  mocks.browserSupported.mockResolvedValue(true)
})

describe('optional browser push', () => {
  it('keeps in-app notifications available when push is disabled', async () => {
    renderPage()

    expect(await screen.findByText('Campus update')).toBeInTheDocument()
    expect(await screen.findByText(/Web Push is not configured/i)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Enable this browser/i })).not.toBeInTheDocument()
    expect(mocks.registerBrowserForPush).not.toHaveBeenCalled()
    expect(mocks.browserSupported).not.toHaveBeenCalled()
  })

  it('shows a graceful unsupported-browser state without requesting permission', async () => {
    mocks.pushStatus.mockResolvedValue({
      data: { enabled: true, providers: { web_push: { enabled: true } } },
    })
    mocks.browserSupported.mockResolvedValue(false)
    Object.defineProperty(window, 'Notification', {
      configurable: true,
      value: { permission: 'default' },
    })
    Object.defineProperty(navigator, 'serviceWorker', {
      configurable: true,
      value: {},
    })

    renderPage()

    expect(await screen.findByText(/Browser push is unsupported/i)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Enable this browser/i })).not.toBeInTheDocument()
    expect(mocks.registerBrowserForPush).not.toHaveBeenCalled()
  })

  it('registers a browser token only after the user clicks enable', async () => {
    mocks.pushStatus.mockResolvedValue({
      data: { enabled: true, providers: { web_push: { enabled: true } } },
    })
    Object.defineProperty(window, 'Notification', {
      configurable: true,
      value: { permission: 'default' },
    })
    Object.defineProperty(navigator, 'serviceWorker', {
      configurable: true,
      value: {},
    })
    window.localStorage.setItem('campusloop:web-push-device:student-1', 'device-existing')

    renderPage()

    const enableButton = await screen.findByRole('button', {
      name: /Enable this browser/i,
    })
    expect(mocks.registerBrowserForPush).not.toHaveBeenCalled()

    fireEvent.click(enableButton)

    await waitFor(() => {
      expect(mocks.registerDevice).toHaveBeenCalledWith({
        subscription: {
          endpoint: 'https://fcm.googleapis.com/fcm/send/synthetic',
          keys: { p256dh: 'synthetic-public-key', auth: 'synthetic-auth-key' },
        },
        platform: 'WEB',
        device_id: 'device-existing',
      })
    })
    expect(mocks.registerBrowserForPush).toHaveBeenCalledTimes(1)
  })

  it('updates per-type preferences independently', async () => {
    mocks.preferences.mockResolvedValue({
      data: { push_enabled: true, enabled_types: { SYSTEM: true } },
    })
    renderPage()

    fireEvent.click(await screen.findByRole('checkbox', { name: 'System updates' }))

    await waitFor(() => {
      expect(mocks.updatePreferences).toHaveBeenCalledWith({
        enabled_types: { SYSTEM: false },
      })
    })
  })
})
