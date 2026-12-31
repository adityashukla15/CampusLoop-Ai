import { expect, test } from '@playwright/test'
import process from 'node:process'

const apiBaseURL = process.env.VITE_API_BASE_URL || 'http://127.0.0.1:8000/api/v1'

const accounts = {
  admin: [process.env.CAMPUS_E2E_ADMIN_EMAIL, process.env.CAMPUS_E2E_ADMIN_PASSWORD],
  faculty: [process.env.CAMPUS_E2E_FACULTY_EMAIL, process.env.CAMPUS_E2E_FACULTY_PASSWORD],
  staff: [process.env.CAMPUS_E2E_STAFF_EMAIL, process.env.CAMPUS_E2E_STAFF_PASSWORD],
  student: [process.env.CAMPUS_E2E_STUDENT_EMAIL, process.env.CAMPUS_E2E_STUDENT_PASSWORD],
}

async function signIn(page, role) {
  const [email, password] = accounts[role]
  expect(email).toBeTruthy()
  expect(password).toBeTruthy()

  await page.goto('/login')
  await page.getByLabel('Email').fill(email)
  await page.getByRole('textbox', { name: 'Password', exact: true }).fill(password)
  const loginResponsePromise = page.waitForResponse((response) =>
    response.request().method() === 'POST'
    && response.url().endsWith('/auth-v2/login'))
  await page.getByRole('button', { name: 'Sign in' }).click()
  const loginResponse = await loginResponsePromise
  expect(loginResponse.status()).toBe(200)
  const auth = await loginResponse.json()
  expect(auth.profile.role).toBe(role.toUpperCase())
  await expect(page).toHaveURL(/\/dashboard$/)
  await expect(page.getByText(`${role.toUpperCase()} dashboard`)).toBeVisible()
  return auth
}

async function api(request, method, path, accessToken, data) {
  const response = await request[method](`${apiBaseURL}${path}`, {
    headers: { Authorization: `Bearer ${accessToken}` },
    data,
  })
  return response
}

async function signOut(page, request, auth) {
  await page.getByRole('button', { name: 'Sign out' }).click()
  await expect(page).toHaveURL(/\/(login)?$/)
  const profile = await api(request, 'get', '/auth-v2/profile', auth.access_token)
  expect(profile.status()).toBe(401)
}

test('student completes queue, Lost & Found, event, notification, and logout flows', async ({ page, browser, request }) => {
  const studentAuth = await signIn(page, 'student')
  await expect(page.getByText('Campus: E2E Test Campus')).toBeVisible()

  const adminContext = await browser.newContext()
  const adminPage = await adminContext.newPage()
  const queueName = `Student E2E queue ${Date.now()}`
  const reportTitle = `Student found item ${Date.now()}`
  const eventTitle = `Student E2E event ${Date.now()}`
  const notificationTitle = `Student E2E notification ${Date.now()}`
  let queueId
  try {
    const adminAuth = await signIn(adminPage, 'admin')
    const campusId = adminAuth.profile.campus_id
    expect(campusId).toBeTruthy()

    const queueResponse = await api(request, 'post', '/auth-v2/queues', adminAuth.access_token, {
      name: queueName,
      estimated_service_minutes: 5,
      max_capacity: 10,
    })
    expect(queueResponse.status()).toBe(201)
    const queue = await queueResponse.json()
    queueId = queue.id

    const reportResponse = await api(request, 'post', '/auth-v2/lost-found/reports', adminAuth.access_token, {
      report_type: 'FOUND',
      item_title: reportTitle,
      description: 'A distinctive item left near the library.',
      category: 'ACCESSORIES',
      location: 'Main Library',
      lost_found_date: new Date().toISOString().slice(0, 10),
      item_characteristics: { color: 'blue' },
    })
    expect(reportResponse.status()).toBe(201)

    const startsAt = new Date(Date.now() + 86_400_000)
    const eventResponse = await api(request, 'post', '/auth-v2/events', adminAuth.access_token, {
      title: eventTitle,
      description: 'An event for the student registration journey.',
      category: 'OTHER',
      location: 'Student Center',
      starts_at: startsAt.toISOString(),
      ends_at: new Date(startsAt.getTime() + 3_600_000).toISOString(),
      capacity: 25,
      target_roles: ['STUDENT'],
    })
    expect(eventResponse.status()).toBe(201)
    const event = await eventResponse.json()
    const publishResponse = await api(request, 'post', `/auth-v2/events/${event.id}/publish`, adminAuth.access_token)
    expect(publishResponse.status()).toBe(200)

    const notificationResponse = await api(request, 'post', '/auth-v2/notifications', adminAuth.access_token, {
      user_id: studentAuth.profile.id,
      type: 'SYSTEM',
      title: notificationTitle,
      body: `Open this notification to verify read state: ${notificationTitle}`,
      data: {},
    })
    expect(notificationResponse.status()).toBe(201)
  } finally {
    await adminContext.close()
  }

  await page.reload()
  await page.getByRole('link', { name: 'Queues', exact: true }).click()
  const queueCard = page.locator('article').filter({ has: page.getByRole('heading', { name: queueName }) })
  await expect(queueCard).toBeVisible()
  const queueStatusResponse = page.waitForResponse((response) =>
    response.request().method() === 'POST'
    && /\/auth-v2\/queues\/[^/]+\/entries$/.test(response.url()))
  await queueCard.getByRole('button', { name: 'Join queue' }).click()
  expect((await queueStatusResponse).status()).toBe(201)
  await expect(page.getByText(/Status: WAITING/).first()).toBeVisible()
  const queueStatus = await api(request, 'get', `/auth-v2/queues/${queueId}/status`, studentAuth.access_token)
  expect(queueStatus.status()).toBe(200)
  expect((await queueStatus.json()).my_token).toBe(1)
  const activeEntries = await api(request, 'get', '/auth-v2/queues/my-entries', studentAuth.access_token)
  expect((await activeEntries.json()).length).toBe(1)
  await page.getByRole('button', { name: 'Cancel entry' }).click()
  await expect(page.getByText('You have no active queue entries.')).toBeVisible()
  expect((await (await api(request, 'get', '/auth-v2/queues/my-entries', studentAuth.access_token)).json()).length).toBe(0)

  await page.getByRole('link', { name: 'Lost & Found', exact: true }).click()
  await page.getByRole('button', { name: 'New report' }).click()
  const lostTitle = `Student lost item ${Date.now()}`
  await page.getByRole('combobox', { name: 'Report type', exact: true }).selectOption('LOST')
  await page.getByLabel('Item title').fill(lostTitle)
  await page.getByLabel('Description').fill('A personally owned item with identifying details.')
  await page.getByRole('combobox', { name: 'Category', exact: true }).selectOption('OTHER')
  await page.getByLabel('Location').fill('North Hall')
  const reportResponsePromise = page.waitForResponse((response) =>
    response.request().method() === 'POST'
    && response.url().endsWith('/auth-v2/lost-found/reports'))
  await page.getByRole('button', { name: 'Create report' }).click()
  expect((await reportResponsePromise).status()).toBe(201)
  await expect(page.getByRole('heading', { name: lostTitle, exact: true }).first()).toBeVisible()

  await page.getByRole('button', { name: new RegExp(reportTitle) }).click()
  await expect(page.getByRole('heading', { name: 'Submit a claim' })).toBeVisible()
  await page.getByLabel('Claim description').fill('I can identify this item and provide matching details.')
  const claimResponsePromise = page.waitForResponse((response) =>
    response.request().method() === 'POST'
    && /\/auth-v2\/lost-found\/reports\/[^/]+\/claims$/.test(response.url()))
  await page.getByRole('button', { name: 'Submit claim' }).click()
  expect((await claimResponsePromise).status()).toBe(201)

  await page.getByRole('link', { name: 'Events', exact: true }).click()
  const eventCard = page.locator('article').filter({ has: page.getByRole('heading', { name: eventTitle }) })
  const registrationResponsePromise = page.waitForResponse((response) =>
    response.request().method() === 'POST'
    && /\/auth-v2\/events\/[^/]+\/register$/.test(response.url()))
  await eventCard.getByRole('button', { name: 'Register' }).click()
  expect((await registrationResponsePromise).status()).toBe(201)
  await expect(eventCard.getByRole('button', { name: 'Cancel registration' })).toBeVisible()

  await page.getByRole('link', { name: 'Notifications', exact: true }).first().click()
  const notification = page.getByRole('button').filter({ hasText: notificationTitle })
  await expect(notification).toBeVisible()
  const notificationList = await api(request, 'get', '/auth-v2/notifications', studentAuth.access_token)
  expect(notificationList.status()).toBe(200)
  const notificationsBeforeRead = await notificationList.json()
  const createdNotification = notificationsBeforeRead.items.find((item) => item.title === notificationTitle)
  expect(createdNotification).toBeTruthy()
  const markReadResponsePromise = page.waitForResponse((response) =>
    response.request().method() === 'PATCH'
    && response.url().endsWith(`/auth-v2/notifications/${createdNotification.id}/read`))
  await notification.click()
  const markReadResponse = await markReadResponsePromise
  expect(markReadResponse.status()).toBe(200)
  expect((await markReadResponse.json()).is_read).toBe(true)
  const notificationListAfterRead = await api(request, 'get', '/auth-v2/notifications', studentAuth.access_token)
  expect(notificationListAfterRead.status()).toBe(200)
  const notificationsAfterRead = await notificationListAfterRead.json()
  expect(notificationsAfterRead.items.find((item) => item.title === notificationTitle)?.is_read).toBe(true)

  await signOut(page, request, studentAuth)
})

test('faculty can manage campus announcements and events but not administer users', async ({ page, browser, request }) => {
  const facultyAuth = await signIn(page, 'faculty')
  const campusResponse = await api(request, 'get', `/auth-v2/campuses/${facultyAuth.profile.campus_id}`, facultyAuth.access_token)
  expect(campusResponse.status()).toBe(200)
  expect((await campusResponse.json()).name).toBe('E2E Test Campus')

  const deniedUsers = await api(request, 'get', '/auth-v2/campuses/members', facultyAuth.access_token)
  expect(deniedUsers.status()).toBe(403)
  await page.goto('/admin')
  await expect(page).toHaveURL(/\/dashboard$/)

  const adminContext = await browser.newContext()
  const adminPage = await adminContext.newPage()
  try {
    const adminAuth = await signIn(adminPage, 'admin')
    const otherCampus = await api(request, 'post', '/auth-v2/campuses', adminAuth.access_token, {
      name: `Faculty scope campus ${Date.now()}`,
      code: `F-${Date.now()}`,
      address: {
        address_line1: '2 Test Road',
        city: 'Test City',
        state: 'Test State',
        postal_code: '100002',
        country: 'Testland',
      },
    })
    expect(otherCampus.status()).toBe(201)
    const crossCampus = await api(
      request,
      'get',
      `/auth-v2/campuses/${(await otherCampus.json()).id}`,
      facultyAuth.access_token,
    )
    expect(crossCampus.status()).toBe(404)
  } finally {
    await adminContext.close()
  }

  const announcementTitle = `Faculty E2E announcement ${Date.now()}`
  await page.getByRole('link', { name: 'Announcements', exact: true }).click()
  await page.getByRole('button', { name: 'Create' }).click()
  await page.getByLabel('Title').fill(announcementTitle)
  await page.getByLabel('Body').fill('Faculty-created campus update for the role journey.')
  const announcementCreate = page.waitForResponse((response) =>
    response.request().method() === 'POST'
    && response.url().endsWith('/auth-v2/announcements'))
  await page.getByRole('button', { name: 'Create', exact: true }).last().click()
  expect((await announcementCreate).status()).toBe(201)
  const announcementCard = page.locator('article').filter({ hasText: announcementTitle })
  await expect(announcementCard).toBeVisible()
  const announcementPublish = page.waitForResponse((response) =>
    response.request().method() === 'POST'
    && /\/auth-v2\/announcements\/[^/]+\/publish$/.test(response.url()))
  await announcementCard.getByRole('button', { name: 'Publish' }).click()
  expect((await announcementPublish).status()).toBe(200)

  const eventTitle = `Faculty E2E event ${Date.now()}`
  await page.getByRole('link', { name: 'Events', exact: true }).click()
  await page.getByRole('button', { name: 'Create event' }).click()
  await page.getByLabel('Title').fill(eventTitle)
  await page.getByLabel('Description').fill('Faculty-created campus event.')
  await page.getByLabel('Location').fill('Faculty Hall')
  await page.getByLabel('Starts at').fill(new Date(Date.now() + 86_400_000).toISOString().slice(0, 16))
  await page.getByLabel('Ends at').fill(new Date(Date.now() + 90_000_000).toISOString().slice(0, 16))
  const eventCreate = page.waitForResponse((response) =>
    response.request().method() === 'POST'
    && response.url().endsWith('/auth-v2/events'))
  await page.getByRole('button', { name: 'Create event' }).last().click()
  expect((await eventCreate).status()).toBe(201)
  const eventCard = page.locator('article').filter({ hasText: eventTitle })
  await expect(eventCard).toBeVisible()
  const eventPublish = page.waitForResponse((response) =>
    response.request().method() === 'POST'
    && /\/auth-v2\/events\/[^/]+\/publish$/.test(response.url()))
  await eventCard.getByRole('button', { name: 'Publish' }).click()
  expect((await eventPublish).status()).toBe(200)

  await signOut(page, request, facultyAuth)
})

test('staff manages a queue and reviews a Lost & Found claim within their campus', async ({ page, browser, request }) => {
  const staffAuth = await signIn(page, 'staff')
  const queueName = `Staff E2E queue ${Date.now()}`
  const queueResponse = await api(request, 'post', '/auth-v2/queues', staffAuth.access_token, {
    name: queueName,
    estimated_service_minutes: 4,
  })
  expect(queueResponse.status()).toBe(201)
  const queue = await queueResponse.json()

  await page.reload()
  await page.getByRole('link', { name: 'Queues', exact: true }).click()
  const queueCard = page.locator('article').filter({ has: page.getByRole('heading', { name: queueName }) })
  await expect(queueCard).toBeVisible()
  const pauseResponsePromise = page.waitForResponse((response) =>
    response.request().method() === 'PATCH'
    && response.url().endsWith(`/auth-v2/queues/${queue.id}`))
  await queueCard.getByRole('button', { name: 'Pause queue' }).click()
  expect((await pauseResponsePromise).status()).toBe(200)
  await expect(queueCard.getByText('Paused')).toBeVisible()

  const deniedUsers = await api(request, 'get', '/auth-v2/campuses/members', staffAuth.access_token)
  expect(deniedUsers.status()).toBe(403)

  const foundReport = await api(request, 'post', '/auth-v2/lost-found/reports', staffAuth.access_token, {
    report_type: 'FOUND',
    item_title: `Staff review item ${Date.now()}`,
    description: 'An item submitted for staff claim review.',
    category: 'OTHER',
    location: 'Service Desk',
    lost_found_date: new Date().toISOString().slice(0, 10),
  })
  expect(foundReport.status()).toBe(201)
  const report = await foundReport.json()

  const studentContext = await browser.newContext()
  const studentPage = await studentContext.newPage()
  try {
    const studentAuth = await signIn(studentPage, 'student')
    await studentPage.getByRole('link', { name: 'Lost & Found', exact: true }).click()
    await studentPage.getByRole('button', { name: new RegExp(report.item_title) }).click()
    await studentPage.getByLabel('Claim description').fill('I can provide identifying information for this item.')
    const claimResponsePromise = studentPage.waitForResponse((response) =>
      response.request().method() === 'POST'
      && response.url().endsWith(`/auth-v2/lost-found/reports/${report.id}/claims`))
    await studentPage.getByRole('button', { name: 'Submit claim' }).click()
    expect((await claimResponsePromise).status()).toBe(201)
    await signOut(studentPage, request, studentAuth)
  } finally {
    await studentContext.close()
  }

  await page.getByRole('link', { name: 'Lost & Found', exact: true }).click()
  await page.getByRole('button', { name: new RegExp(report.item_title) }).click()
  const approveResponsePromise = page.waitForResponse((response) =>
    response.request().method() === 'PATCH'
    && /\/auth-v2\/lost-found\/claims\/[^/]+\/review$/.test(response.url()))
  await page.getByRole('button', { name: 'Approve' }).click()
  expect((await approveResponsePromise).status()).toBe(200)
  await expect(page.getByText('APPROVED')).toBeVisible()

  await signOut(page, request, staffAuth)
})
