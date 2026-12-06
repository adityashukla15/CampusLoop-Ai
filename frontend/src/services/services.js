import { api } from './apiClient'

export const authApi = {
  verify: () => api.post('/auth/verify'),
  syncProfile: () => api.post('/auth/profile/sync'),
  getProfile: () => api.get('/auth/profile'),
  updateProfile: (payload) => api.put('/auth/profile', payload),
}
export const campusApi = {
  list: (params) => api.get('/campuses', { params }),
  get: (id) => api.get(`/campuses/${id}`),
  create: (payload) => api.post('/campuses', payload),
  update: (id, payload) => api.patch(`/campuses/${id}`, payload),
  assignMember: (campusId, uid) => api.put(`/campuses/${campusId}/members/${uid}`),
}
export const adminApi = {
  listUsers: (params) => api.get('/admin/users', { params }),
  getUser: (uid) => api.get(`/admin/users/${uid}`),
  updateUser: (uid, payload) => api.patch(`/admin/users/${uid}`, payload),
}
export const queueApi = {
  list: (params) => api.get('/queues', { params }),
  get: (id) => api.get(`/queues/${id}`),
  status: (id) => api.get(`/queues/${id}/status`),
  entries: () => api.get('/queues/my-entries'),
  join: (id) => api.post(`/queues/${id}/entries`),
  cancelEntry: (id) => api.patch(`/queues/entries/${id}/cancel`),
  serveEntry: (id) => api.patch(`/queues/entries/${id}/serve`),
  completeEntry: (id) => api.patch(`/queues/entries/${id}/complete`),
  analytics: (id, days = 7) => api.get(`/queues/${id}/analytics`, { params: { days } }),
  insights: (id, days = 7) => api.get(`/queues/${id}/insights`, { params: { days } }),
  create: (payload, campusId) => api.post('/queues', payload, { params: campusId ? { campus_id: campusId } : undefined }),
  update: (id, payload) => api.patch(`/queues/${id}`, payload),
  pause: (id, isPaused) => api.patch(`/queues/${id}/pause`, null, { params: { is_paused: isPaused } }),
}
export const lostFoundApi = {
  list: (params) => api.get('/lost-found/reports', { params }),
  mine: () => api.get('/lost-found/reports/my-reports'),
  get: (id) => api.get(`/lost-found/reports/${id}`),
  create: (payload) => api.post('/lost-found/reports', payload),
  update: (id, payload) => api.patch(`/lost-found/reports/${id}`, payload),
  close: (id) => api.delete(`/lost-found/reports/${id}`),
  images: (id) => api.get(`/lost-found/reports/${id}/images`),
  uploadImage: (id, file, onUploadProgress) => {
    const form = new FormData()
    form.append('file', file)
    return api.post(`/lost-found/reports/${id}/images`, form, {
      headers: { 'Content-Type': 'multipart/form-data' },
      onUploadProgress,
    })
  },
  deleteImage: (reportId, imageId) => api.delete(`/lost-found/reports/${reportId}/images/${imageId}`),
  matches: (id) => api.get(`/lost-found/reports/${id}/matches`),
  claims: (id) => api.get(`/lost-found/reports/${id}/claims`),
  claim: (id, payload) => api.post(`/lost-found/reports/${id}/claims`, payload),
  reviewClaim: (id, payload) => api.patch(`/lost-found/claims/${id}/review`, payload),
  cancelClaim: (id) => api.post(`/lost-found/claims/${id}/cancel`),
}
export const announcementApi = {
  list: (params) => api.get('/announcements', { params }),
  get: (id) => api.get(`/announcements/${id}`),
  create: (payload) => api.post('/announcements', payload),
  update: (id, payload) => api.patch(`/announcements/${id}`, payload),
  publish: (id) => api.post(`/announcements/${id}/publish`),
  archive: (id) => api.post(`/announcements/${id}/archive`),
}
export const eventApi = {
  list: (params) => api.get('/events', { params }),
  get: (id) => api.get(`/events/${id}`),
  create: (payload) => api.post('/events', payload),
  update: (id, payload) => api.patch(`/events/${id}`, payload),
  publish: (id) => api.post(`/events/${id}/publish`),
  cancel: (id) => api.post(`/events/${id}/cancel`),
  complete: (id) => api.post(`/events/${id}/complete`),
  register: (id) => api.post(`/events/${id}/register`),
  unregister: (id) => api.delete(`/events/${id}/register`),
  registration: (id) => api.get(`/events/${id}/registration`),
  attendees: (id, params) => api.get(`/events/${id}/attendees`, { params }),
  reconcile: (id) => api.post(`/events/${id}/reconcile-registration-count`),
}
export const notificationApi = {
  list: (limit = 20) => api.get('/notifications', { params: { limit } }),
  unreadCount: () => api.get('/notifications/unread-count'),
  markRead: (id) => api.patch(`/notifications/${id}/read`),
  markAllRead: () => api.patch('/notifications/read-all'),
  devices: () => api.get('/notifications/devices'),
  registerDevice: (payload) => api.post('/notifications/devices', payload),
  removeDevice: (id) => api.delete(`/notifications/devices/${id}`),
  preferences: () => api.get('/notifications/preferences'),
  updatePreferences: (payload) => api.patch('/notifications/preferences', payload),
  processOutbox: (batchSize) => api.post('/notifications/admin/outbox/process', null, { params: { batch_size: batchSize } }),
}
