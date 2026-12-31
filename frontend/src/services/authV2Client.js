import axios from 'axios'
import { resolveApiBaseUrl, getApiError } from './apiClient'

export const AUTH_V2_BASE_URL = `${resolveApiBaseUrl(import.meta.env.VITE_API_BASE_URL).replace(/\/+$/, '')}/auth-v2`

let accessToken = null

export function getAuthV2AccessToken() {
  return accessToken
}

export function setAuthV2AccessToken(token) {
  accessToken = token || null
}

export function getCsrfToken() {
  const match = document.cookie
    .split(';')
    .map((value) => value.trim())
    .find((value) => value.startsWith('campusloop_csrf='))
  return match ? decodeURIComponent(match.split('=').slice(1).join('=')) : null
}

export const authV2Api = axios.create({
  baseURL: AUTH_V2_BASE_URL,
  withCredentials: true,
  headers: { 'Content-Type': 'application/json' },
})

authV2Api.interceptors.request.use((config) => {
  if (accessToken && config.url !== '/login' && config.url !== '/register') {
    config.headers.Authorization = `Bearer ${accessToken}`
  }

  if (['post', 'put', 'patch', 'delete'].includes(config.method?.toLowerCase())) {
    const csrfToken = getCsrfToken()
    if (csrfToken) config.headers['X-CSRF-Token'] = csrfToken
  }
  return config
})

let refreshPromise = null

export async function refreshAuthV2Session() {
  if (!refreshPromise) {
    refreshPromise = authV2Api.post('/refresh').then((response) => {
      setAuthV2AccessToken(response.data.access_token)
      return response.data
    }).finally(() => {
      refreshPromise = null
    })
  }
  return refreshPromise
}

authV2Api.interceptors.response.use(undefined, async (error) => {
  const config = error?.config
  if (
    error?.response?.status === 401
    && config
    && !config._authV2Retry
    && !['/login', '/register', '/refresh'].includes(config.url)
  ) {
    config._authV2Retry = true
    try {
      await refreshAuthV2Session()
      config.headers = config.headers || {}
      config.headers.Authorization = `Bearer ${getAuthV2AccessToken()}`
      return authV2Api(config)
    } catch {
      setAuthV2AccessToken(null)
    }
  }
  return Promise.reject(error)
})

export { getApiError }
