import { authV2Api } from './authV2Client'

export const authV2ApiService = {
  register: (payload) => authV2Api.post('/register', payload),
  login: (payload) => authV2Api.post('/login', payload),
  refresh: () => authV2Api.post('/refresh'),
  logout: () => authV2Api.post('/logout'),
  logoutAll: () => authV2Api.post('/logout-all'),
  getProfile: () => authV2Api.get('/profile'),
  updateProfile: (payload) => authV2Api.patch('/profile', payload),
  sessions: () => authV2Api.get('/sessions'),
  requestPasswordReset: (email) => authV2Api.post('/password-reset/request', { email }),
  confirmPasswordReset: (payload) => authV2Api.post('/password-reset/confirm', payload),
}

export const campusApi = {
  list: (params) => authV2Api.get('/campuses', { params }),
  get: (id) => authV2Api.get(`/campuses/${id}`),
  create: (payload) => authV2Api.post('/campuses', payload),
  update: (id, payload) => authV2Api.patch(`/campuses/${id}`, payload),
  assignMember: (campusId, uid) => authV2Api.put(`/campuses/${campusId}/members/${uid}`),
  listMembers: (params) => authV2Api.get('/campuses/members', { params }),
  assignmentHistory: (uid) => authV2Api.get(`/campuses/members/${uid}/assignments`),
}

export const adminApi = {
  listUsers: (params) => campusApi.listMembers(params),
  getUser: (uid) => authV2Api.get(`/campuses/members/${uid}`),
  updateUser: (uid, payload) => authV2Api.patch(`/campuses/members/${uid}`, payload),
}

export const queueApi = {
  list: (params) => authV2Api.get('/queues', { params }),
  get: (id) => authV2Api.get(`/queues/${id}`),
  status: (id) => authV2Api.get(`/queues/${id}/status`),
  entries: () => authV2Api.get('/queues/my-entries'),
  join: (id) => authV2Api.post(`/queues/${id}/entries`),
  cancelEntry: (id) => authV2Api.patch(`/queues/entries/${id}/cancel`),
  serveEntry: (id) => authV2Api.patch(`/queues/entries/${id}/serve`),
  completeEntry: (id) => authV2Api.patch(`/queues/entries/${id}/complete`),
  reconcile: (id, apply = false) => authV2Api.post(`/queues/${id}/reconcile`, { apply }),
  create: (payload, campusId) => authV2Api.post(
    '/queues',
    payload,
    { params: campusId ? { campus_id: campusId } : undefined },
  ),
  update: (id, payload) => authV2Api.patch(`/queues/${id}`, payload),
  pause: (id, isPaused) => authV2Api.patch(`/queues/${id}`, { is_paused: isPaused }),
}

export const lostFoundApi = {
  list: (params) => authV2Api.get('/lost-found/reports', { params }),
  mine: () => authV2Api.get('/lost-found/reports', { params: { mine: true } }),
  get: (id) => authV2Api.get(`/lost-found/reports/${id}`),
  create: (payload) => authV2Api.post('/lost-found/reports', payload),
  update: (id, payload) => authV2Api.patch(`/lost-found/reports/${id}`, payload),
  close: (id) => authV2Api.patch(`/lost-found/reports/${id}`, { status: 'CLOSED' }),
  images: (id) => authV2Api.get(`/lost-found/reports/${id}/images`),
  uploadImage: (id, file, onUploadProgress) => {
    const form = new FormData()
    form.append('file', file)
    return authV2Api.post(`/lost-found/reports/${id}/images`, form, {
      headers: { 'Content-Type': 'multipart/form-data' },
      onUploadProgress,
    })
  },
  deleteImage: (reportId, imageId) => authV2Api.delete(`/lost-found/reports/${reportId}/images/${imageId}`),
  matches: (id) => authV2Api.get(`/lost-found/reports/${id}/matches`),
  claims: (id) => authV2Api.get(`/lost-found/reports/${id}/claims`),
  claim: (id, payload) => authV2Api.post(`/lost-found/reports/${id}/claims`, payload),
  reviewClaim: (id, payload) => authV2Api.patch(`/lost-found/claims/${id}/review`, payload),
  cancelClaim: (id) => authV2Api.post(`/lost-found/claims/${id}/cancel`),
}

export const announcementApi = {
  list: (params) => authV2Api.get('/announcements', { params }),
  get: (id) => authV2Api.get(`/announcements/${id}`),
  create: (payload) => authV2Api.post('/announcements', payload),
  update: (id, payload) => authV2Api.patch(`/announcements/${id}`, payload),
  publish: (id) => authV2Api.post(`/announcements/${id}/publish`),
  archive: (id) => authV2Api.post(`/announcements/${id}/archive`),
}

export const eventApi = {
  list: (params) => authV2Api.get('/events', { params }),
  get: (id) => authV2Api.get(`/events/${id}`),
  create: (payload) => authV2Api.post('/events', payload),
  update: (id, payload) => authV2Api.patch(`/events/${id}`, payload),
  publish: (id) => authV2Api.post(`/events/${id}/publish`),
  cancel: (id) => authV2Api.post(`/events/${id}/cancel`),
  complete: (id) => authV2Api.post(`/events/${id}/complete`),
  register: (id) => authV2Api.post(`/events/${id}/register`),
  unregister: (id) => authV2Api.delete(`/events/${id}/register`),
  registration: (id) => authV2Api.get(`/events/${id}/registration`),
  attendees: (id, params) => authV2Api.get(`/events/${id}/attendees`, { params }),
  reconcile: (id) => authV2Api.post(`/events/${id}/reconcile-registration-count`),
}

export const notificationApi = {
  pushStatus: () => authV2Api.get('/notifications/push-status'),
  list: (limit = 20) => authV2Api.get('/notifications', { params: { limit } }),
  unreadCount: () => authV2Api.get('/notifications/unread-count'),
  markRead: (id) => authV2Api.patch(`/notifications/${id}/read`),
  markAllRead: () => authV2Api.patch('/notifications/read-all'),
  devices: () => authV2Api.get('/notifications/devices'),
  registerDevice: (payload) => authV2Api.post('/notifications/devices', payload),
  removeDevice: (id) => authV2Api.delete(`/notifications/devices/${id}`),
  preferences: () => authV2Api.get('/notifications/preferences'),
  updatePreferences: (payload) => authV2Api.patch('/notifications/preferences', payload),
  processOutbox: (batchSize) => authV2Api.post(
    '/notifications/admin/outbox/process',
    null,
    { params: { batch_size: batchSize } },
  ),
}
