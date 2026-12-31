import { expect, test } from '@playwright/test'
import process from 'node:process'

const apiBaseURL = process.env.VITE_API_BASE_URL || 'http://127.0.0.1:8000/api/v1'
const webPushEnabled = process.env.CAMPUS_E2E_WEB_PUSH === '1'

test('web push delivers a PostgreSQL outbox notification to Chromium', async ({
  page,
  context,
  request,
}) => {
  test.skip(
    !webPushEnabled,
    'Requires an isolated PostgreSQL database, local VAPID keys, and a running worker.',
  )

  const studentEmail = process.env.CAMPUS_E2E_STUDENT_EMAIL
  const studentPassword = process.env.CAMPUS_E2E_STUDENT_PASSWORD
  const adminEmail = process.env.CAMPUS_E2E_ADMIN_EMAIL
  const adminPassword = process.env.CAMPUS_E2E_ADMIN_PASSWORD
  const facultyEmail = process.env.CAMPUS_E2E_FACULTY_EMAIL
  const facultyPassword = process.env.CAMPUS_E2E_FACULTY_PASSWORD
  expect([
    studentEmail,
    studentPassword,
    adminEmail,
    adminPassword,
    facultyEmail,
    facultyPassword,
    process.env.VITE_WEB_PUSH_PUBLIC_KEY,
  ].every(Boolean)).toBe(true)

  await context.grantPermissions(
    ['notifications'],
    { origin: new URL(process.env.CAMPUS_E2E_BASE_URL || 'http://127.0.0.1:5173').origin },
  )
  await page.goto('/login')
  await page.getByLabel('Email').fill(studentEmail)
  await page.getByRole('textbox', { name: 'Password', exact: true }).fill(studentPassword)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page).toHaveURL(/\/dashboard$/)
  await page.goto('/notifications')

  await page.getByRole('button', { name: 'Enable this browser' }).click()
  await expect(page.getByText('Browser push enabled')).toBeVisible()
  await expect(page.getByText(/WEB · WEB_PUSH · Active/)).toBeVisible()
  expect(await page.evaluate(() => Notification.permission)).toBe('granted')

  const studentLogin = await request.post(`${apiBaseURL}/auth-v2/login`, {
    data: { email: studentEmail, password: studentPassword },
  })
  expect(studentLogin.status()).toBe(200)
  const studentAuth = await studentLogin.json()
  const authorization = { Authorization: `Bearer ${studentAuth.access_token}` }
  const registeredDevices = await request.get(
    `${apiBaseURL}/auth-v2/notifications/devices`,
    { headers: authorization },
  )
  expect(registeredDevices.status()).toBe(200)
  expect((await registeredDevices.json()).items).toEqual([
    expect.objectContaining({ provider: 'WEB_PUSH', is_active: true }),
  ])

  const facultyLogin = await request.post(`${apiBaseURL}/auth-v2/login`, {
    data: { email: facultyEmail, password: facultyPassword },
  })
  expect(facultyLogin.status()).toBe(200)
  const facultyAuth = await facultyLogin.json()
  const subscription = await page.evaluate(async () => {
    const registration = await navigator.serviceWorker.ready
    const value = await registration.pushManager.getSubscription()
    return value?.toJSON()
  })
  const crossAccountRegistration = await request.post(
    `${apiBaseURL}/auth-v2/notifications/devices`,
    {
      headers: { Authorization: `Bearer ${facultyAuth.access_token}` },
      data: { platform: 'WEB', subscription },
    },
  )
  expect(crossAccountRegistration.status()).toBe(409)

  const adminLogin = await request.post(`${apiBaseURL}/auth-v2/login`, {
    data: { email: adminEmail, password: adminPassword },
  })
  expect(adminLogin.status()).toBe(200)
  const adminAuth = await adminLogin.json()
  const title = `Synthetic push ${Date.now()}`
  const created = await request.post(`${apiBaseURL}/auth-v2/notifications`, {
    headers: { Authorization: `Bearer ${adminAuth.access_token}` },
    data: {
      user_id: studentAuth.profile.id,
      type: 'SYSTEM',
      title,
      body: 'Synthetic local Web Push verification.',
      data: { url: '/notifications' },
    },
  })
  expect(created.status()).toBe(201)

  await page.waitForFunction(async (expectedTitle) => {
    const registration = await navigator.serviceWorker.getRegistration('/')
    const notifications = await registration?.getNotifications()
    return notifications?.some((notification) => notification.title === expectedTitle)
  }, title, { timeout: 60_000 })

  await page.goto('/dashboard')
  await expect.poll(() => context.serviceWorkers().length).toBeGreaterThan(0)
  const serviceWorker = context.serviceWorkers().find(
    (candidate) => new URL(candidate.url()).pathname === '/service-worker.js',
  )
  expect(serviceWorker).toBeTruthy()
  await serviceWorker.evaluate(async (expectedTitle) => {
    const notifications = await self.registration.getNotifications()
    const notification = notifications.find((item) => item.title === expectedTitle)
    if (!notification || notification.data.url !== '/notifications') {
      throw new Error('Expected notification data was not available.')
    }

    let completion
    const clickEvent = new Event('notificationclick')
    Object.defineProperties(clickEvent, {
      notification: { value: notification },
      waitUntil: { value: (promise) => { completion = promise } },
    })
    self.dispatchEvent(clickEvent)
    if (!completion) throw new Error('Notification click handler did not wait for navigation.')
    await completion
  }, title)
  await expect(page).toHaveURL(/\/notifications$/)

  await page.getByRole('button', { name: 'Remove' }).click()
  await expect(page.getByText('Device removed')).toBeVisible()
  const removedDevices = await request.get(
    `${apiBaseURL}/auth-v2/notifications/devices`,
    { headers: authorization },
  )
  expect((await removedDevices.json()).items).toEqual([])
  const browserSubscriptionRemains = await page.evaluate(async () => {
    const registration = await navigator.serviceWorker.getRegistration('/')
    return Boolean(await registration?.pushManager.getSubscription())
  })
  expect(browserSubscriptionRemains).toBe(false)
})
