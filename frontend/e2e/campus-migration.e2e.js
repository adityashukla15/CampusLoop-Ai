import { expect, test } from '@playwright/test'
import { randomBytes } from 'node:crypto'
import process from 'node:process'

const adminEmail = process.env.CAMPUS_E2E_ADMIN_EMAIL
const adminPassword = process.env.CAMPUS_E2E_ADMIN_PASSWORD

test('authentication form fits a mobile viewport', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/signup')
  await expect(page.getByRole('heading', { name: 'Create your account' })).toBeVisible()
  await expect(page.getByLabel('Email')).toBeVisible()
  const dimensions = await page.evaluate(() => ({
    viewport: document.documentElement.clientWidth,
    content: document.documentElement.scrollWidth,
  }))
  expect(dimensions.content).toBeLessThanOrEqual(dimensions.viewport)
})

test('admin manages campuses, users, announcements, and events; student sees campus after reload', async ({ page }) => {
  expect(adminEmail).toBeTruthy()
  expect(adminPassword).toBeTruthy()

  const studentEmail = `campus-e2e-${Date.now()}@example.com`
  const studentPassword = randomBytes(32).toString('base64url')
  const campusName = `E2E Campus ${Date.now()}`
  const campusCode = `E2E-${Date.now()}`

  await page.goto('/signup')
  await page.getByLabel('Full name').fill('Campus E2E Student')
  await page.getByLabel('Email').fill(studentEmail)
  await page.getByRole('textbox', { name: 'Password', exact: true }).fill(studentPassword)
  await page.getByLabel('Confirm password').fill(studentPassword)
  await page.getByRole('button', { name: 'Create account' }).click()
  await expect(page).toHaveURL(/\/dashboard$/)
  await expect(page.getByRole('heading', { name: /Good day, Campus E2E Student/ })).toBeVisible()

  await page.getByRole('button', { name: 'Sign out' }).click()
  await page.goto('/login')
  await page.getByLabel('Email').fill(adminEmail)
  await page.getByRole('textbox', { name: 'Password', exact: true }).fill(adminPassword)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page).toHaveURL(/\/dashboard$/)
  await page.goto('/admin')
  await page.getByRole('button', { name: 'Create campus' }).first().click()

  await page.getByLabel('Campus name').fill(campusName)
  await page.getByLabel('Campus code').fill(campusCode)
  await page.getByLabel('Address line 1').fill('1 E2E Campus Road')
  await page.getByLabel('City').fill('Test City')
  await page.getByLabel('State').fill('Test State')
  await page.getByLabel('Postal code').fill('100001')
  await page.getByLabel('Country').fill('Testland')
  await page.locator('form').filter({ has: page.getByLabel('Campus name') }).getByRole('button', { name: 'Create campus' }).click()
  const campusSection = page.getByRole('heading', { name: 'Campus management' }).locator('xpath=../..')
  await expect(campusSection.locator('p.font-semibold').filter({ hasText: campusName })).toBeVisible()

  await page.getByLabel('Search students').fill(studentEmail)
  const memberEmail = page.getByText(studentEmail, { exact: true })
  await expect(memberEmail).toBeVisible()
  const memberRow = memberEmail.locator('xpath=../..')
  const memberRole = memberRow.getByLabel('Role')
  const facultyRoleResponse = page.waitForResponse((response) =>
    response.request().method() === 'PATCH'
    && /\/auth-v2\/campuses\/members\/[^/]+$/.test(response.url()))
  await memberRole.selectOption('FACULTY')
  const updatedToFaculty = await facultyRoleResponse
  expect(updatedToFaculty.status()).toBe(200)
  expect((await updatedToFaculty.json()).role).toBe('FACULTY')
  await expect(memberRole).toHaveValue('FACULTY')

  const studentRoleResponse = page.waitForResponse((response) =>
    response.request().method() === 'PATCH'
    && /\/auth-v2\/campuses\/members\/[^/]+$/.test(response.url()))
  await memberRole.selectOption('STUDENT')
  const updatedToStudent = await studentRoleResponse
  expect(updatedToStudent.status()).toBe(200)
  expect((await updatedToStudent.json()).role).toBe('STUDENT')
  await expect(memberRole).toHaveValue('STUDENT')

  page.once('dialog', (dialog) => dialog.accept())
  const assignmentResponse = page.waitForResponse((response) => response.request().method() === 'PUT' && response.url().includes('/auth-v2/campuses/') && response.status() === 200)
  await memberRow.getByLabel('Campus').selectOption({ label: campusName })
  expect((await assignmentResponse).status()).toBe(200)

  const announcementTitle = `Admin E2E announcement ${Date.now()}`
  await page.getByRole('link', { name: 'Announcements', exact: true }).click()
  await page.getByRole('button', { name: 'Create' }).click()
  await page.getByLabel('Title').fill(announcementTitle)
  await page.getByLabel('Body').fill('Administrator-created campus update.')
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

  const eventTitle = `Admin E2E event ${Date.now()}`
  await page.getByRole('link', { name: 'Events', exact: true }).click()
  await page.getByRole('button', { name: 'Create event' }).click()
  await page.getByLabel('Title').fill(eventTitle)
  await page.getByLabel('Description').fill('Administrator-created campus event.')
  await page.getByLabel('Location').fill('Administration Hall')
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

  await page.getByRole('button', { name: 'Sign out' }).click()
  await page.goto('/login')
  await page.getByLabel('Email').fill(studentEmail)
  await page.getByRole('textbox', { name: 'Password', exact: true }).fill(studentPassword)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page).toHaveURL(/\/dashboard$/)
  await expect(page.getByText(`Campus: ${campusName}`)).toBeVisible()
  await page.reload()
  await expect(page.getByText(`Campus: ${campusName}`)).toBeVisible()
})
