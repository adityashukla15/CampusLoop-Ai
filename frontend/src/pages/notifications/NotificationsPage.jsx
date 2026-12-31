import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Bell, CheckCheck } from 'lucide-react'
import { toast } from 'sonner'
import { getApiError } from '../../services/apiClient'
import { notificationApi } from '../../services/services'
import { useAuth } from '../../context/useAuth'
import {
  hasWebPushConfig,
  isBrowserPushSupported,
  registerBrowserForPush,
  unregisterBrowserPush,
} from '../../services/webPushRegistration'

const notificationTypes = [
  ['QUEUE_JOINED', 'Queue joined'],
  ['QUEUE_SERVING', 'Queue serving'],
  ['QUEUE_COMPLETED', 'Queue completed'],
  ['QUEUE_CANCELLED', 'Queue cancelled'],
  ['QUEUE_APPROACHING', 'Queue approaching'],
  ['QUEUE_DELAYED', 'Queue delayed'],
  ['QUEUE_OVERLOADED', 'Queue overloaded'],
  ['SYSTEM', 'System updates'],
]

export default function NotificationsPage() {
  const queryClient = useQueryClient()
  const { profile } = useAuth()
  const pushStatus = useQuery({
    queryKey: ['notificationPushStatus'],
    queryFn: async () => (await notificationApi.pushStatus()).data,
  })
  const list = useQuery({
    queryKey: ['notifications'],
    queryFn: async () => (await notificationApi.list()).data,
    refetchInterval: 30_000,
  })
  const preferences = useQuery({
    queryKey: ['notificationPreferences'],
    queryFn: async () => (await notificationApi.preferences()).data,
  })
  const devices = useQuery({
    queryKey: ['notificationDevices'],
    queryFn: async () => (await notificationApi.devices()).data,
  })
  const webPushEnabled = pushStatus.data?.providers?.web_push?.enabled === true
  const webPushConfigAvailable = hasWebPushConfig()
  const browserPushSupport = useQuery({
    queryKey: ['browserPushSupport'],
    queryFn: isBrowserPushSupported,
    enabled: webPushEnabled && webPushConfigAvailable,
  })
  const markAll = useMutation({
    mutationFn: () => notificationApi.markAllRead(),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['notifications'] })
      toast.success('Notifications marked as read')
    },
    onError: (error) => toast.error(getApiError(error)),
  })
  const mark = useMutation({
    mutationFn: (id) => notificationApi.markRead(id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['notifications'] }),
    onError: (error) => toast.error(getApiError(error)),
  })
  const updatePreferences = useMutation({
    mutationFn: (payload) => notificationApi.updatePreferences(payload),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['notificationPreferences'] })
      toast.success('Notification preferences updated')
    },
    onError: (error) => toast.error(getApiError(error)),
  })
  const removeDevice = useMutation({
    mutationFn: async (id) => {
      await notificationApi.removeDevice(id)
      const deviceKey = `campusloop:web-push-device:${profile?.uid ?? 'current'}`
      if (window.localStorage.getItem(deviceKey) === id) {
        await unregisterBrowserPush()
        window.localStorage.removeItem(deviceKey)
      }
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['notificationDevices'] })
      toast.success('Device removed')
    },
    onError: (error) => toast.error(getApiError(error)),
  })
  const enableBrowserPush = useMutation({
    mutationFn: async () => {
      const subscription = await registerBrowserForPush()
      const deviceKey = `campusloop:web-push-device:${profile?.uid ?? 'current'}`
      const deviceId = window.localStorage.getItem(deviceKey)
      const payload = {
        subscription,
        platform: 'WEB',
        ...(deviceId ? { device_id: deviceId } : {}),
      }
      let response
      try {
        response = await notificationApi.registerDevice(payload)
      } catch (error) {
        if (!deviceId || error?.response?.status !== 404) throw error
        response = await notificationApi.registerDevice({
          subscription,
          platform: 'WEB',
        })
      }
      window.localStorage.setItem(deviceKey, response.data.device_id)
      return response
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['notificationDevices'] })
      toast.success('Browser push enabled')
    },
    onError: (error) => toast.error(
      error?.message || getApiError(error) || 'Browser push could not be enabled.',
    ),
  })
  const browserSupported = typeof window !== 'undefined'
    && 'Notification' in window
    && 'serviceWorker' in navigator
  const permission = typeof window !== 'undefined' && 'Notification' in window
    ? Notification.permission
    : 'unsupported'

  return (
    <div>
      <section className="mb-6 grid gap-4 md:grid-cols-2">
        <div className="rounded-lg border border-slate-200 bg-white p-5">
          <h2 className="font-bold">Browser push status</h2>
          <p className="mt-2 text-sm text-slate-500">
            {pushStatus.isLoading
              ? 'Checking push configuration...'
              : pushStatus.isError
                ? 'Push status is unavailable; in-app notifications remain available.'
              : !webPushEnabled
                ? 'Web Push is not configured; in-app notifications remain available.'
                  : !browserSupported || browserPushSupport.data === false
                    ? 'Browser push is unsupported in this browser or context.'
                    : !webPushConfigAvailable
                      ? 'Web Push is enabled on the server, but the public VAPID key is missing.'
                      : browserPushSupport.isLoading
                        ? 'Checking browser push support...'
                        : browserPushSupport.isError
                          ? 'Browser push support could not be checked.'
                          : Notification.permission === 'denied'
                            ? 'Browser notification permission is blocked.'
                            : 'Browser push registration is available; delivery depends on worker configuration.'}
          </p>
          <p className="mt-1 text-xs text-slate-500">Permission: {permission}</p>
          <p className="mt-3 text-xs leading-5 text-slate-500">
            In-app notification history and read status do not depend on push delivery.
          </p>
          {webPushEnabled
            && browserSupported
            && webPushConfigAvailable
            && browserPushSupport.data
            && Notification.permission !== 'denied' && (
              <button
                onClick={() => enableBrowserPush.mutate()}
                disabled={enableBrowserPush.isPending}
                className="mt-4 rounded-md bg-indigo-600 px-3 py-2 text-sm font-semibold text-white disabled:opacity-60"
              >
                {enableBrowserPush.isPending ? 'Enabling...' : 'Enable this browser'}
              </button>
          )}
        </div>
        <div className="rounded-lg border border-slate-200 bg-white p-5">
          <div className="flex items-center justify-between">
            <h2 className="font-bold">Registered devices</h2>
            <span className="text-xs text-slate-500">{devices.data?.total ?? 0}</span>
          </div>
          {devices.isLoading ? (
            <p className="mt-3 text-sm text-slate-500">Loading devices...</p>
          ) : devices.isError ? (
            <p className="mt-3 text-sm text-red-600">Devices unavailable.</p>
          ) : (
            <div className="mt-3 space-y-2">
              {devices.data?.items?.map((device) => (
                <div
                  key={device.device_id}
                  className="flex items-center justify-between rounded-md border border-slate-200 px-3 py-2"
                >
                  <span className="text-sm font-semibold">
                    {device.platform} · {device.provider} · {device.is_active ? 'Active' : 'Inactive'}
                  </span>
                  <button
                    onClick={() => removeDevice.mutate(device.device_id)}
                    disabled={removeDevice.isPending}
                    className="text-xs font-semibold text-red-600"
                  >
                    Remove
                  </button>
                </div>
              ))}
              {!devices.data?.items?.length && (
                <p className="text-sm text-slate-500">No devices registered.</p>
              )}
            </div>
          )}
        </div>
      </section>

      <section className="mb-6 rounded-lg border border-slate-200 bg-white p-5">
        <div className="flex items-center justify-between gap-4">
          <div>
            <h2 className="font-bold">Push notifications</h2>
            <p className="mt-1 text-sm text-slate-500">
              Preferences are saved to your account. Push delivery requires an enabled provider and a running worker.
            </p>
          </div>
          {preferences.isLoading ? (
            <span className="text-xs text-slate-500">Loading</span>
          ) : preferences.isError ? (
            <span className="text-xs text-red-600">Unavailable</span>
          ) : (
            <button
              role="switch"
              aria-checked={preferences.data?.push_enabled}
              onClick={() => updatePreferences.mutate({
                push_enabled: !preferences.data?.push_enabled,
              })}
              disabled={updatePreferences.isPending}
              className={`relative h-7 w-12 rounded-full transition-colors ${
                preferences.data?.push_enabled ? 'bg-indigo-600' : 'bg-slate-300'
              }`}
            >
              <span className={`absolute top-1 h-5 w-5 rounded-full bg-white shadow transition-transform ${
                preferences.data?.push_enabled ? 'left-6' : 'left-1'
              }`} />
            </button>
          )}
        </div>
        {!preferences.isLoading && !preferences.isError && (
          <div className="mt-4 grid gap-2 border-t border-slate-100 pt-4 sm:grid-cols-2">
            {notificationTypes.map(([type, label]) => {
              const enabled = preferences.data?.enabled_types?.[type] !== false
              return (
                <label key={type} className="flex items-center gap-2 text-sm text-slate-700">
                  <input
                    type="checkbox"
                    checked={enabled}
                    disabled={updatePreferences.isPending}
                    onChange={(event) => updatePreferences.mutate({
                      enabled_types: { [type]: event.target.checked },
                    })}
                  />
                  {label}
                </label>
              )
            })}
          </div>
        )}
      </section>

      <div className="flex items-end justify-between">
        <div>
          <p className="text-sm font-semibold text-indigo-600">Updates</p>
          <h1 className="mt-1 text-2xl font-bold md:text-3xl">Notifications</h1>
        </div>
        {list.data?.unread_count > 0 && (
          <button
            onClick={() => markAll.mutate()}
            className="flex items-center gap-2 rounded-md border border-slate-200 bg-white px-3 py-2 text-sm font-semibold"
          >
            <CheckCheck size={16} />
            Mark all read
          </button>
        )}
      </div>
      <div className="mt-6 overflow-hidden rounded-lg border border-slate-200 bg-white">
        {list.data?.items?.map((item) => (
          <button
            key={item.id}
            onClick={() => !item.is_read && mark.mutate(item.id)}
            className={`flex w-full gap-3 border-b border-slate-100 px-5 py-4 text-left last:border-0 ${
              item.is_read ? '' : 'bg-indigo-50/50'
            }`}
          >
            <span className="grid h-9 w-9 shrink-0 place-items-center rounded-md bg-white text-indigo-600 shadow-sm">
              <Bell size={16} />
            </span>
            <span className="min-w-0 flex-1">
              <span className="flex justify-between gap-3">
                <span className="font-semibold">{item.title}</span>
                {!item.is_read && <span className="h-2 w-2 shrink-0 rounded-full bg-indigo-600" />}
              </span>
              <span className="mt-1 block text-sm text-slate-600">{item.body}</span>
              <span className="mt-2 block text-xs text-slate-400">
                {item.type.replaceAll('_', ' ')} · {new Date(item.created_at).toLocaleString()}
              </span>
            </span>
          </button>
        ))}
      </div>
      {!list.isLoading && !list.data?.items?.length && (
        <div className="mt-6 rounded-lg border border-dashed border-slate-300 bg-white py-12 text-center text-sm text-slate-500">
          No notifications yet.
        </div>
      )}
    </div>
  )
}
