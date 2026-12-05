import axios from 'axios'
import { signOut } from 'firebase/auth'
import { auth } from '../config/firebase'

export const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8000/api/v1'

export const api = axios.create({
  baseURL: API_BASE_URL,
  headers: { 'Content-Type': 'application/json' },
})

api.interceptors.request.use(async (config) => {
  if (!auth?.currentUser) throw new Error('Authentication is required for this request.')
  const token = await auth.currentUser.getIdToken()
  config.headers.Authorization = `Bearer ${token}`
  return config
})

api.interceptors.response.use(undefined, async (error) => {
  if (error?.response?.status === 401 && auth?.currentUser) {
    await signOut(auth).catch(() => undefined)
  }
  return Promise.reject(error)
})

export function getApiError(error) {
  const detail = error?.response?.data?.detail
  if (typeof detail === 'string') return detail
  if (detail?.message) return detail.message
  if (detail?.code) return detail.code
  if (error?.message) return 'Unable to reach CampusLoop. Check your connection.'
  return 'Unexpected error.'
}
