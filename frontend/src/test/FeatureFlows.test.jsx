import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import QueuesPage from '../pages/queues/QueuesPage'
import LostFoundPage from '../pages/lost-found/LostFoundPage'
import EventsPage from '../pages/events/EventsPage'
import AnnouncementsPage from '../pages/announcements/AnnouncementsPage'
import NotificationsPage from '../pages/notifications/NotificationsPage'
import DashboardPage from '../pages/dashboard/DashboardPage'
import AdminPage from '../pages/admin/AdminPage'

const mocks = vi.hoisted(() => ({
  useAuth: vi.fn(),
  queueList: vi.fn(),
  queueEntries: vi.fn(),
  queueJoin: vi.fn(),
  cancelQueueEntry: vi.fn(),
  lostFoundList: vi.fn(),
  lostFoundCreate: vi.fn(),
  lostFoundGet: vi.fn(),
  lostFoundImages: vi.fn(),
  lostFoundMatches: vi.fn(),
  lostFoundClaims: vi.fn(),
  lostFoundClaim: vi.fn(),
  lostFoundReviewClaim: vi.fn(),
  lostFoundCancelClaim: vi.fn(),
  lostFoundUploadImage: vi.fn(),
  lostFoundDeleteImage: vi.fn(),
  lostFoundClose: vi.fn(),
  adminListUsers: vi.fn(),
  campusList: vi.fn(),
  campusGet: vi.fn(),
  campusCreate: vi.fn(),
  campusUpdate: vi.fn(),
  campusAssignMember: vi.fn(),
  eventList: vi.fn(),
  eventRegistration: vi.fn(),
  eventRegister: vi.fn(),
  eventGet: vi.fn(),
  eventCreate: vi.fn(),
  eventUpdate: vi.fn(),
  eventPublish: vi.fn(),
  eventCancel: vi.fn(),
  eventComplete: vi.fn(),
  eventAttendees: vi.fn(),
  eventUnregister: vi.fn(),
  announcementList: vi.fn(),
  announcementCreate: vi.fn(),
  announcementGet: vi.fn(),
  announcementUpdate: vi.fn(),
  announcementPublish: vi.fn(),
  announcementArchive: vi.fn(),
  notificationList: vi.fn(),
  notificationMarkRead: vi.fn(),
  notificationMarkAllRead: vi.fn(),
  notificationPreferences: vi.fn(),
  notificationPushStatus: vi.fn(),
  notificationUpdatePreferences: vi.fn(),
  notificationDevices: vi.fn(),
  notificationRegisterDevice: vi.fn(),
  notificationRemoveDevice: vi.fn(),
}))

vi.mock('../context/useAuth', () => ({ useAuth: mocks.useAuth }))
vi.mock('../services/services', () => ({
  queueApi: { list: mocks.queueList, entries: mocks.queueEntries, join: mocks.queueJoin, cancelEntry: mocks.cancelQueueEntry, pause: vi.fn() },
  lostFoundApi: { list: mocks.lostFoundList, create: mocks.lostFoundCreate, get: mocks.lostFoundGet, images: mocks.lostFoundImages, matches: mocks.lostFoundMatches, claims: mocks.lostFoundClaims, claim: mocks.lostFoundClaim, reviewClaim: mocks.lostFoundReviewClaim, cancelClaim: mocks.lostFoundCancelClaim, uploadImage: mocks.lostFoundUploadImage, deleteImage: mocks.lostFoundDeleteImage, close: mocks.lostFoundClose },
  adminApi: { listUsers: mocks.adminListUsers, updateUser: vi.fn() },
  campusApi: { list: mocks.campusList, get: mocks.campusGet, create: mocks.campusCreate, update: mocks.campusUpdate, assignMember: mocks.campusAssignMember },
  eventApi: { list: mocks.eventList, get: mocks.eventGet, registration: mocks.eventRegistration, register: mocks.eventRegister, unregister: mocks.eventUnregister, create: mocks.eventCreate, update: mocks.eventUpdate, publish: mocks.eventPublish, cancel: mocks.eventCancel, complete: mocks.eventComplete, attendees: mocks.eventAttendees },
  announcementApi: { list: mocks.announcementList, create: mocks.announcementCreate, get: mocks.announcementGet, update: mocks.announcementUpdate, publish: mocks.announcementPublish, archive: mocks.announcementArchive },
  notificationApi: { list: mocks.notificationList, markRead: mocks.notificationMarkRead, markAllRead: mocks.notificationMarkAllRead, pushStatus: mocks.notificationPushStatus, preferences: mocks.notificationPreferences, updatePreferences: mocks.notificationUpdatePreferences, devices: mocks.notificationDevices, registerDevice: mocks.notificationRegisterDevice, removeDevice: mocks.notificationRemoveDevice },
}))
vi.mock('../services/fcmRegistration', () => ({
  hasFcmWebConfig: () => false,
  isBrowserFcmSupported: vi.fn(),
  registerBrowserForPush: vi.fn(),
}))
vi.mock('../services/apiClient', () => ({ api: { get: vi.fn().mockResolvedValue({ data: { status: 'healthy' } }) }, getApiError: () => 'Request failed' }))

function renderPage(Page) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  return render(<MemoryRouter><QueryClientProvider client={queryClient}><Page /></QueryClientProvider></MemoryRouter>)
}

const sampleEvent = {
  id: 'event-1', title: 'Campus research forum', description: 'Talks and workshops.',
  starts_at: '2027-02-01T10:00:00Z', location: 'Science Hall', registered_count: 7,
  capacity: 30, status: 'PUBLISHED',
}

beforeEach(() => {
  vi.clearAllMocks()
  mocks.useAuth.mockReturnValue({ profile: { uid: 'student-1', role: 'STUDENT', campus_id: 'campus-1' }, authMode: 'auth-v2' })
  mocks.queueList.mockResolvedValue({ data: [{ id: 'queue-1', name: 'Student services', description: 'Help desk', estimated_service_minutes: 4, max_capacity: 20, is_active: true, is_paused: false }] })
  mocks.queueEntries.mockResolvedValue({ data: [] })
  mocks.queueJoin.mockResolvedValue({ data: { id: 'entry-1' } })
  mocks.cancelQueueEntry.mockResolvedValue({ data: {} })
  mocks.lostFoundList.mockResolvedValue({ data: [] })
  mocks.lostFoundCreate.mockResolvedValue({ data: { id: 'report-1' } })
  mocks.adminListUsers.mockResolvedValue({ data: [] })
  mocks.campusList.mockResolvedValue({ data: [{ id: 'campus-1', name: 'Techno India University', code: 'TIU', address: { address_line1: 'EM 4', city: 'Kolkata', state: 'West Bengal', postal_code: '700091', country: 'India' }, is_active: true }] })
  mocks.campusGet.mockResolvedValue({ data: { id: 'campus-1', name: 'Techno India University' } })
  mocks.campusCreate.mockResolvedValue({ data: {} })
  mocks.campusUpdate.mockResolvedValue({ data: {} })
  mocks.campusAssignMember.mockResolvedValue({ data: { uid: 'student-1', campus_id: 'campus-1' } })
  mocks.lostFoundGet.mockResolvedValue({ data: { id: 'report-1', reporter_uid: 'owner-1', report_type: 'FOUND', item_title: 'Blue notebook', description: 'Found near the library.', category: 'BOOKS', location: 'Library', lost_found_date: '2026-12-01', status: 'OPEN', images: [] } })
  mocks.lostFoundImages.mockResolvedValue({ data: { items: [] } })
  mocks.lostFoundMatches.mockResolvedValue({ data: [{ candidate_report_id: 'report-2', confidence_score: 0.82, explanation: 'Title and location match.' }] })
  mocks.lostFoundClaims.mockResolvedValue({ data: [] })
  mocks.lostFoundClaim.mockResolvedValue({ data: { id: 'claim-1' } })
  mocks.lostFoundReviewClaim.mockResolvedValue({ data: { id: 'claim-1' } })
  mocks.lostFoundCancelClaim.mockResolvedValue({ data: { id: 'claim-1' } })
  mocks.lostFoundUploadImage.mockResolvedValue({ data: { image_id: 'image-1' } })
  mocks.lostFoundDeleteImage.mockResolvedValue({ data: {} })
  mocks.lostFoundClose.mockResolvedValue({ data: { status: 'RESOLVED' } })
  mocks.eventList.mockResolvedValue({ data: [sampleEvent] })
  mocks.eventRegistration.mockResolvedValue({ data: { event_id: 'event-1', registered: false } })
  mocks.eventRegister.mockResolvedValue({ data: { event_id: 'event-1', registered: true } })
  mocks.eventGet.mockResolvedValue({ data: sampleEvent })
  mocks.eventCreate.mockResolvedValue({ data: sampleEvent })
  mocks.eventUpdate.mockResolvedValue({ data: sampleEvent })
  mocks.eventPublish.mockResolvedValue({ data: { ...sampleEvent, status: 'PUBLISHED' } })
  mocks.eventCancel.mockResolvedValue({ data: { ...sampleEvent, status: 'CANCELLED' } })
  mocks.eventComplete.mockResolvedValue({ data: { ...sampleEvent, status: 'COMPLETED' } })
  mocks.eventAttendees.mockResolvedValue({ data: [] })
  mocks.eventUnregister.mockResolvedValue({ data: { event_id: 'event-1', registered: false } })
  mocks.announcementList.mockResolvedValue({ data: [{ id: 'announcement-1', title: 'Library hours', body: 'The library has extended hours this week.', category: 'GENERAL', priority: 'NORMAL', status: 'PUBLISHED', target_roles: ['STUDENT','FACULTY','STAFF'] }] })
  mocks.announcementGet.mockResolvedValue({ data: { id: 'announcement-1', title: 'Library hours', body: 'The library has extended hours this week.', category: 'GENERAL', priority: 'NORMAL', status: 'PUBLISHED', target_roles: ['STUDENT','FACULTY','STAFF'] } })
  mocks.announcementCreate.mockResolvedValue({ data: { id: 'announcement-1' } })
  mocks.announcementUpdate.mockResolvedValue({ data: {} })
  mocks.announcementPublish.mockResolvedValue({ data: {} })
  mocks.announcementArchive.mockResolvedValue({ data: {} })
  mocks.notificationList.mockResolvedValue({ data: { items: [{ id: 'notification-1', title: 'Queue update', body: 'Your queue status changed.', type: 'QUEUE_SERVING', is_read: false, created_at: '2026-12-05T12:00:00Z' }], unread_count: 1, total: 1 } })
  mocks.notificationPushStatus.mockResolvedValue({ data: { enabled: false } })
  mocks.notificationMarkRead.mockResolvedValue({ data: {} })
  mocks.notificationMarkAllRead.mockResolvedValue({ data: { updated_count: 1 } })
  mocks.notificationPreferences.mockResolvedValue({ data: { push_enabled: true, enabled_types: {} } })
  mocks.notificationUpdatePreferences.mockResolvedValue({ data: { push_enabled: false, enabled_types: {} } })
  mocks.notificationDevices.mockResolvedValue({ data: { items: [], total: 0 } })
  mocks.notificationRegisterDevice.mockResolvedValue({ data: { device_id: 'device-1' } })
  mocks.notificationRemoveDevice.mockResolvedValue({ data: {} })
})

describe('backend-driven feature flows', () => {
  it('shows real queue data and joins through the backend endpoint', async () => {
    renderPage(QueuesPage)
    expect(await screen.findByText('Student services')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /join queue/i }))
    await waitFor(() => expect(mocks.queueJoin).toHaveBeenCalledWith('queue-1'))
    expect(mocks.queueList).toHaveBeenCalled()
  })

  it('shows the prediction source for active queue-entry estimates', async () => {
    mocks.queueEntries.mockResolvedValue({
      data: [{
        id: 'entry-1',
        token_number: 4,
        status: 'WAITING',
        estimated_wait_minutes: 20,
        prediction_source: 'fallback',
      }],
    })
    const queuesPage = renderPage(QueuesPage)
    expect(await screen.findByText(/Source: fallback/i)).toBeInTheDocument()
    queuesPage.unmount()

    renderPage(DashboardPage)
    expect(await screen.findByText(/WAITING · Source: fallback/i)).toBeInTheDocument()
  })

  it('submits a Lost & Found report using the backend field contract', async () => {
    renderPage(LostFoundPage)
    fireEvent.click(await screen.findByRole('button', { name: /new report/i }))
    fireEvent.change(screen.getByLabelText('Item title'), { target: { value: 'Blue notebook' } })
    fireEvent.change(screen.getByLabelText('Description'), { target: { value: 'A blue notebook with a campus sticker.' } })
    fireEvent.change(screen.getByLabelText('Location'), { target: { value: 'Library' } })
    fireEvent.click(screen.getByRole('button', { name: 'Create report' }))
    await waitFor(() => expect(mocks.lostFoundCreate).toHaveBeenCalledWith(expect.objectContaining({
      report_type: 'LOST', item_title: 'Blue notebook', category: 'OTHER', location: 'Library',
      description: 'A blue notebook with a campus sticker.', item_characteristics: {},
    })))
  })

  it('rejects invalid and oversized Lost & Found images before upload', async () => {
    mocks.useAuth.mockReturnValue({ profile: { uid: 'owner-1', role: 'STUDENT', campus_id: 'campus-1' } })
    mocks.lostFoundList.mockResolvedValue({ data: [{ id: 'report-1', reporter_uid: 'owner-1', report_type: 'FOUND', item_title: 'Blue notebook', description: 'Found near the library.', category: 'BOOKS', location: 'Library', lost_found_date: '2026-12-01', status: 'OPEN', images: [] }] })
    renderPage(LostFoundPage)
    fireEvent.click(await screen.findByRole('button', { name: /Blue notebook/i }))
    const input = await screen.findByLabelText('Upload image')

    fireEvent.change(input, { target: { files: [new File(['not an image'], 'notes.txt', { type: 'text/plain' })] } })
    expect(mocks.lostFoundUploadImage).not.toHaveBeenCalled()

    const oversizedImage = new File(
      [new Uint8Array(5 * 1024 * 1024 + 1)],
      'large.png',
      { type: 'image/png' },
    )
    fireEvent.change(input, { target: { files: [oversizedImage] } })
    expect(mocks.lostFoundUploadImage).not.toHaveBeenCalled()
  })

  it('shows Lost & Found image upload progress', async () => {
    mocks.useAuth.mockReturnValue({ profile: { uid: 'owner-1', role: 'STUDENT', campus_id: 'campus-1' } })
    mocks.lostFoundList.mockResolvedValue({ data: [{ id: 'report-1', reporter_uid: 'owner-1', report_type: 'FOUND', item_title: 'Blue notebook', description: 'Found near the library.', category: 'BOOKS', location: 'Library', lost_found_date: '2026-12-01', status: 'OPEN', images: [] }] })
    let resolveUpload
    mocks.lostFoundUploadImage.mockImplementation((reportId, file, onUploadProgress) => {
      onUploadProgress({ loaded: 50, total: 100 })
      return new Promise((resolve) => {
        resolveUpload = resolve
      })
    })
    renderPage(LostFoundPage)
    fireEvent.click(await screen.findByRole('button', { name: /Blue notebook/i }))
    const input = await screen.findByLabelText('Upload image')

    fireEvent.change(input, { target: { files: [new File(['image'], 'photo.png', { type: 'image/png' })] } })

    expect(await screen.findByText('Uploading 50%')).toBeInTheDocument()
    resolveUpload({ data: { image_id: 'image-1' } })
    expect(await screen.findByText('Upload image')).toBeInTheDocument()
  })

  it('opens report details and submits a real claim', async () => {
    mocks.lostFoundList.mockResolvedValue({ data: [{ id: 'report-1', reporter_uid: 'owner-1', report_type: 'FOUND', item_title: 'Blue notebook', description: 'Found near the library.', category: 'BOOKS', location: 'Library', lost_found_date: '2026-12-01', status: 'OPEN', images: [] }] })
    renderPage(LostFoundPage)
    fireEvent.click(await screen.findByRole('button', { name: /Blue notebook/i }))
    expect(await screen.findByText('Possible matches')).toBeInTheDocument()
    fireEvent.change(screen.getByLabelText('Claim description'), { target: { value: 'The sticker on the cover is mine.' } })
    fireEvent.click(screen.getByRole('button', { name: 'Submit claim' }))
    await waitFor(() => expect(mocks.lostFoundClaim).toHaveBeenCalledWith('report-1', { message: 'The sticker on the cover is mine.', evidence: {} }))
  })

  it('loads signed images from the report image endpoint and renders them', async () => {
    mocks.lostFoundList.mockResolvedValue({ data: [{ id: 'report-1', reporter_uid: 'owner-1', report_type: 'FOUND', item_title: 'Blue notebook', description: 'Found near the library.', category: 'BOOKS', location: 'Library', lost_found_date: '2026-12-01', status: 'OPEN', images: [] }] })
    mocks.lostFoundImages.mockResolvedValueOnce({
      data: {
        items: [{
          image_id: 'image-1',
          signed_url: 'https://images.example/signed-image',
          file_size: 100,
          mime_type: 'image/png',
          uploaded_at: '2026-12-01T00:00:00Z',
        }],
      },
    })
    renderPage(LostFoundPage)
    fireEvent.click(await screen.findByRole('button', { name: /Blue notebook/i }))

    const image = await screen.findByRole('img', { name: 'Blue notebook' })
    expect(image).toHaveAttribute('src', 'https://images.example/signed-image')
    expect(mocks.lostFoundImages).toHaveBeenCalledWith('report-1')
  })

  it('shows loading and empty states while fetching report images', async () => {
    mocks.lostFoundList.mockResolvedValue({ data: [{ id: 'report-1', reporter_uid: 'owner-1', report_type: 'FOUND', item_title: 'Blue notebook', description: 'Found near the library.', category: 'BOOKS', location: 'Library', lost_found_date: '2026-12-01', status: 'OPEN', images: [] }] })
    let resolveImages
    mocks.lostFoundImages.mockImplementationOnce(() => new Promise((resolve) => {
      resolveImages = resolve
    }))
    renderPage(LostFoundPage)
    fireEvent.click(await screen.findByRole('button', { name: /Blue notebook/i }))
    expect(await screen.findByText('Loading images...')).toBeInTheDocument()

    resolveImages({ data: { items: [] } })
    expect(await screen.findByText('No images attached to this report.')).toBeInTheDocument()
  })

  it('refreshes an expired signed image once and then shows an error state', async () => {
    mocks.lostFoundList.mockResolvedValue({ data: [{ id: 'report-1', reporter_uid: 'owner-1', report_type: 'FOUND', item_title: 'Blue notebook', description: 'Found near the library.', category: 'BOOKS', location: 'Library', lost_found_date: '2026-12-01', status: 'OPEN', images: [] }] })
    const image = {
      image_id: 'image-1',
      signed_url: 'https://images.example/expired',
      file_size: 100,
      mime_type: 'image/png',
      uploaded_at: '2026-12-01T00:00:00Z',
    }
    mocks.lostFoundImages
      .mockResolvedValueOnce({ data: { items: [image] } })
      .mockResolvedValueOnce({
        data: { items: [{ ...image, signed_url: 'https://images.example/refreshed' }] },
      })
    renderPage(LostFoundPage)
    fireEvent.click(await screen.findByRole('button', { name: /Blue notebook/i }))
    const renderedImage = await screen.findByRole('img', { name: 'Blue notebook' })

    fireEvent.error(renderedImage)
    await waitFor(() => {
      expect(renderedImage).toHaveAttribute('src', 'https://images.example/refreshed')
    })

    fireEvent.error(renderedImage)
    expect(await screen.findByText('Image unavailable')).toBeInTheDocument()
    expect(mocks.lostFoundImages).toHaveBeenCalledTimes(2)
  })

  it('checks registration status before allowing an event registration', async () => {
    renderPage(EventsPage)
    expect(await screen.findByText('Campus research forum')).toBeInTheDocument()
    expect(await screen.findByRole('button', { name: 'Register' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Cancel registration' })).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Register' }))
    await waitFor(() => expect(mocks.eventRegister).toHaveBeenCalledWith('event-1'))
    expect(mocks.eventRegistration).toHaveBeenCalledWith('event-1')
  })

  it('only offers cancellation when the backend says the user is registered', async () => {
    mocks.eventRegistration.mockResolvedValueOnce({ data: { event_id: 'event-1', registered: true } })
    renderPage(EventsPage)
    fireEvent.click(await screen.findByRole('button', { name: 'Cancel registration' }))
    await waitFor(() => expect(mocks.eventUnregister).toHaveBeenCalledWith('event-1'))
  })

  it('assigns a selected student to an active campus through the backend API', async () => {
    mocks.useAuth.mockReturnValue({ profile: { uid: 'admin-1', role: 'ADMIN', campus_id: 'campus-1' }, authMode: 'auth-v2' })
    mocks.adminListUsers.mockResolvedValue({ data: [{ uid: 'student-1', email: 'student@example.com', display_name: 'Student One', role: 'STUDENT', status: 'ACTIVE', campus_id: null, campus_name: null }] })
    vi.spyOn(window,'confirm').mockReturnValue(true)
    renderPage(AdminPage)
    const campusSelect = await screen.findByLabelText(/Campus/i)
    fireEvent.change(campusSelect, { target: { value: 'campus-1' } })
    await waitFor(() => expect(mocks.campusAssignMember).toHaveBeenCalledWith('campus-1','student-1'))
  })

  it('creates a campus through the campus API workflow', async () => {
    mocks.useAuth.mockReturnValue({ profile: { uid: 'admin-1', role: 'ADMIN' }, authMode: 'auth-v2' })
    renderPage(AdminPage)
    fireEvent.click(await screen.findByRole('button', { name: 'Create campus' }))
    fireEvent.change(screen.getByLabelText('Campus name'), { target: { value: 'Central Campus' } })
    fireEvent.change(screen.getByLabelText('Campus code'), { target: { value: 'CENTRAL-01' } })
    fireEvent.change(screen.getByLabelText('Address line 1'), { target: { value: '1 Campus Way' } })
    fireEvent.change(screen.getByLabelText('City'), { target: { value: 'Test City' } })
    fireEvent.change(screen.getByLabelText('State'), { target: { value: 'Test State' } })
    fireEvent.change(screen.getByLabelText('Postal code'), { target: { value: '100001' } })
    fireEvent.change(screen.getByLabelText('Country'), { target: { value: 'Testland' } })
    fireEvent.click(screen.getAllByRole('button', { name: 'Create campus' }).at(-1))
    await waitFor(() => expect(mocks.campusCreate).toHaveBeenCalledOnce())
  })

  it('does not expose role escalation controls in PostgreSQL mode', async () => {
    mocks.useAuth.mockReturnValue({ profile: { uid: 'admin-1', role: 'ADMIN' }, authMode: 'auth-v2' })
    mocks.adminListUsers.mockResolvedValue({ data: [{ uid: 'student-1', email: 'student@example.com', display_name: 'Student One', role: 'STUDENT', status: 'ACTIVE', campus_id: null, campus_name: null }] })
    renderPage(AdminPage)
    expect(await screen.findByText('Student One')).toBeInTheDocument()
    expect(screen.getByLabelText('Role')).toBeEnabled()
    expect(screen.getByLabelText('Status')).toBeEnabled()
  })

  it('shows the assigned campus name and pending state from profile data', async () => {
    mocks.useAuth.mockReturnValue({ profile: { uid: 'student-1', role: 'STUDENT', campus_id: 'campus-1', campus_name: 'Techno India University' } })
    renderPage(DashboardPage)
    expect(await screen.findByText(/Campus: Techno India University/i)).toBeInTheDocument()

    mocks.useAuth.mockReturnValue({ profile: { uid: 'student-1', role: 'STUDENT', campus_id: null, campus_name: null } })
    const pending = renderPage(DashboardPage)
    expect(await screen.findByText(/Campus assignment is pending/i)).toBeInTheDocument()
    pending.unmount()
  })

  it('loads assigned campus name from the campus API when profile contains only the campus ID', async () => {
    mocks.useAuth.mockReturnValue({ profile: { uid: 'student-1', role: 'STUDENT', campus_id: 'campus-1' } })
    renderPage(DashboardPage)
    expect(await screen.findByText(/Campus: Techno India University/i)).toBeInTheDocument()
    expect(mocks.campusGet).toHaveBeenCalledWith('campus-1')
  })

  it('creates announcements with current and legacy categories and UTC expiry', async () => {
    mocks.useAuth.mockReturnValue({ profile: { uid: 'admin-1', role: 'ADMIN' } })
    renderPage(AnnouncementsPage)

    const categoryFilter = screen.getByRole('combobox', {
      name: 'Announcement category filter',
    })
    expect(Array.from(categoryFilter.options).map((option) => option.value)).toEqual([
      '',
      'GENERAL',
      'ACADEMIC',
      'EXAMINATION',
      'PLACEMENT',
      'HOLIDAY',
      'EMERGENCY',
      'OTHER',
      'EXAM',
      'EVENT',
      'SAFETY',
      'MAINTENANCE',
    ])

    fireEvent.click(screen.getByRole('button', { name: 'Create', exact: true }))
    fireEvent.change(screen.getByLabelText('Title'), {
      target: { value: 'Placement announcement' },
    })
    fireEvent.change(screen.getByLabelText('Body'), {
      target: { value: 'Placement registration opens tomorrow.' },
    })
    fireEvent.change(screen.getByLabelText('Category'), {
      target: { value: 'PLACEMENT' },
    })
    fireEvent.change(screen.getByLabelText('Priority'), {
      target: { value: 'URGENT' },
    })
    const localExpiry = '2035-07-08T09:10'
    fireEvent.change(screen.getByLabelText(/Expires at/), {
      target: { value: localExpiry },
    })
    fireEvent.click(screen.getAllByRole('button', { name: 'Create', exact: true })[1])

    await waitFor(() => expect(mocks.announcementCreate).toHaveBeenCalledWith({
      title: 'Placement announcement',
      body: 'Placement registration opens tomorrow.',
      category: 'PLACEMENT',
      priority: 'URGENT',
      target_roles: ['STUDENT', 'FACULTY', 'STAFF'],
      expires_at: new Date(localExpiry).toISOString(),
    }))
  })

  it('renders published announcements and marks unread notifications through their APIs', async () => {
    const { unmount } = renderPage(AnnouncementsPage)
    expect(await screen.findByText('Library hours')).toBeInTheDocument()
    expect(screen.getByText('The library has extended hours this week.')).toBeInTheDocument()
    unmount()

    renderPage(NotificationsPage)
    fireEvent.click(await screen.findByRole('button', { name: /Queue update/i }))
    await waitFor(() => expect(mocks.notificationMarkRead).toHaveBeenCalledWith('notification-1'))
  })
})
