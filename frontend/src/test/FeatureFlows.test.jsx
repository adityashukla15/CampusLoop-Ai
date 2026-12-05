import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import QueuesPage from '../pages/queues/QueuesPage'
import LostFoundPage from '../pages/lost-found/LostFoundPage'
import EventsPage from '../pages/events/EventsPage'
import AnnouncementsPage from '../pages/announcements/AnnouncementsPage'
import NotificationsPage from '../pages/notifications/NotificationsPage'

const mocks = vi.hoisted(() => ({
  useAuth: vi.fn(),
  queueList: vi.fn(),
  queueEntries: vi.fn(),
  cancelQueueEntry: vi.fn(),
  lostFoundList: vi.fn(),
  lostFoundCreate: vi.fn(),
  eventList: vi.fn(),
  eventRegistration: vi.fn(),
  eventRegister: vi.fn(),
  eventUnregister: vi.fn(),
  announcementList: vi.fn(),
  notificationList: vi.fn(),
  notificationMarkRead: vi.fn(),
  notificationMarkAllRead: vi.fn(),
}))

vi.mock('../context/useAuth', () => ({ useAuth: mocks.useAuth }))
vi.mock('../services/services', () => ({
  queueApi: { list: mocks.queueList, entries: mocks.queueEntries, cancelEntry: mocks.cancelQueueEntry },
  lostFoundApi: { list: mocks.lostFoundList, create: mocks.lostFoundCreate },
  eventApi: { list: mocks.eventList, registration: mocks.eventRegistration, register: mocks.eventRegister, unregister: mocks.eventUnregister },
  announcementApi: { list: mocks.announcementList },
  notificationApi: { list: mocks.notificationList, markRead: mocks.notificationMarkRead, markAllRead: mocks.notificationMarkAllRead },
}))
vi.mock('../services/apiClient', () => ({ getApiError: () => 'Request failed' }))

function renderPage(Page) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  return render(<QueryClientProvider client={queryClient}><Page /></QueryClientProvider>)
}

const sampleEvent = {
  id: 'event-1', title: 'Campus research forum', description: 'Talks and workshops.',
  starts_at: '2027-02-01T10:00:00Z', location: 'Science Hall', registered_count: 7,
  capacity: 30, status: 'PUBLISHED',
}

beforeEach(() => {
  vi.clearAllMocks()
  mocks.useAuth.mockReturnValue({ profile: { uid: 'student-1', role: 'STUDENT', campus_id: 'campus-1' } })
  mocks.queueList.mockResolvedValue({ data: [{ id: 'queue-1', name: 'Student services', description: 'Help desk', estimated_service_minutes: 4, max_capacity: 20, is_active: true, is_paused: false }] })
  mocks.queueEntries.mockResolvedValue({ data: [] })
  mocks.cancelQueueEntry.mockResolvedValue({ data: {} })
  mocks.lostFoundList.mockResolvedValue({ data: [] })
  mocks.lostFoundCreate.mockResolvedValue({ data: { id: 'report-1' } })
  mocks.eventList.mockResolvedValue({ data: [sampleEvent] })
  mocks.eventRegistration.mockResolvedValue({ data: { event_id: 'event-1', registered: false } })
  mocks.eventRegister.mockResolvedValue({ data: { event_id: 'event-1', registered: true } })
  mocks.eventUnregister.mockResolvedValue({ data: { event_id: 'event-1', registered: false } })
  mocks.announcementList.mockResolvedValue({ data: [{ id: 'announcement-1', title: 'Library hours', body: 'The library has extended hours this week.', category: 'GENERAL', priority: 'NORMAL', status: 'PUBLISHED' }] })
  mocks.notificationList.mockResolvedValue({ data: { items: [{ id: 'notification-1', title: 'Queue update', body: 'Your queue status changed.', type: 'QUEUE_SERVING', is_read: false, created_at: '2026-12-05T12:00:00Z' }], unread_count: 1, total: 1 } })
  mocks.notificationMarkRead.mockResolvedValue({ data: {} })
  mocks.notificationMarkAllRead.mockResolvedValue({ data: { updated_count: 1 } })
})

describe('backend-driven feature flows', () => {
  it('shows real queue data and makes the missing join capability explicit', async () => {
    renderPage(QueuesPage)
    expect(await screen.findByText('Student services')).toBeInTheDocument()
    expect(screen.getByText(/public backend join endpoint/i)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /join queue/i })).not.toBeInTheDocument()
    expect(mocks.queueList).toHaveBeenCalledOnce()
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
