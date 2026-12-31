import axios from 'axios'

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
    if (normalized.startsWith('/') && !normalized.startsWith('//')) {
      if (!normalized.endsWith('/api/v1')) {
        normalized = `${normalized}/api/v1`
      }
      return normalized
    }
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

export function getApiError(error) {
  const detail = error?.response?.data?.detail
  if (typeof detail === 'string') return detail
  if (detail?.message) return detail.message
  if (detail?.code) return detail.code
  if (error?.message) return 'Unable to reach CampusLoop. Check your connection.'
  return 'Unexpected error.'
}
