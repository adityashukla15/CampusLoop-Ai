import axios from 'axios'
import { signOut } from 'firebase/auth'
import { auth } from '../config/firebase'

export function resolveApiBaseUrl(value, production = import.meta.env.PROD) {
  const configuredValue = typeof value === 'string' ? value.trim() : ''

  if (!configuredValue) {
    if (production) {
      throw new Error('VITE_API_BASE_URL is required in production.')
    }
    return '/api/v1'
  }

  let normalized = configuredValue.replace(/\/+$/, '')

  if (production) {
    let parsed
    try {
      parsed = new URL(normalized)
    } catch {
      throw new Error('VITE_API_BASE_URL must be an absolute HTTPS URL in production.')
    }

    if (parsed.protocol !== 'https:' || parsed.hostname === 'localhost' || parsed.hostname === '127.0.0.1' || parsed.hostname === '::1') {
      throw new Error('VITE_API_BASE_URL must be an absolute HTTPS URL in production.')
    }
  }

  if (!normalized.endsWith('/api/v1')) {
    normalized = `${normalized}/api/v1`
  }

  return normalized
}

export const API_BASE_URL = resolveApiBaseUrl(import.meta.env.VITE_API_BASE_URL)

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
