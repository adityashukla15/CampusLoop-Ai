import { describe, expect, it } from 'vitest'
import { api, getApiError, resolveApiBaseUrl } from '../services/apiClient'
import { authV2Api } from '../services/authV2Client'

describe('API configuration and public client', () => {
  it('resolves local development and HTTPS production API URLs safely', () => {
    expect(resolveApiBaseUrl(undefined, false)).toBe('/api/v1')
    expect(resolveApiBaseUrl('http://127.0.0.1:8000', false)).toBe('http://127.0.0.1:8000/api/v1')
    expect(resolveApiBaseUrl('/api/v1', true)).toBe('/api/v1')
    expect(resolveApiBaseUrl('https://api.example.com/', false)).toBe('https://api.example.com/api/v1')
    expect(resolveApiBaseUrl('https://api.example.com/api/v1/', true)).toBe('https://api.example.com/api/v1')
  })

  it('sends Auth-v2 requests with browser credentials', () => {
    expect(authV2Api.defaults.withCredentials).toBe(true)
    expect(authV2Api.defaults.baseURL.endsWith('/api/v1/auth-v2')).toBe(true)
  })

  it('sends the readable same-origin CSRF cookie as a request header', async () => {
    let capturedConfig
    document.cookie = 'campusloop_csrf=csrf%2Btoken; path=/'
    const adapter = async (config) => {
      capturedConfig = config
      return { data: {}, status: 200, statusText: 'OK', headers: {}, config }
    }

    try {
      await authV2Api.post('/refresh', {}, { adapter })

      expect(capturedConfig.withCredentials).toBe(true)
      expect(capturedConfig.headers.get('X-CSRF-Token')).toBe('csrf+token')
    } finally {
      document.cookie = 'campusloop_csrf=; Max-Age=0; path=/'
    }
  })

  it('rejects missing, loopback, insecure, or malformed production API URLs', () => {
    expect(() => resolveApiBaseUrl(undefined, true)).toThrow('VITE_API_BASE_URL is required')
    expect(() => resolveApiBaseUrl('http://127.0.0.1:8000/api/v1', true)).toThrow('absolute HTTPS URL')
    expect(() => resolveApiBaseUrl('not-a-url', true)).toThrow('absolute HTTPS URL')
  })

  it('does not attach a legacy identity token to public requests', async () => {
    let capturedConfig
    const adapter = async (config) => {
      capturedConfig = config
      return { data: { status: 'healthy' }, status: 200, statusText: 'OK', headers: {}, config }
    }

    await api.get('/health', { adapter })

    expect(capturedConfig.headers.Authorization).toBeUndefined()
  })

  it('normalizes backend, validation, and network errors without exposing request data', () => {
    expect(getApiError({ response: { data: { detail: { message: 'Not permitted' } } } })).toBe('Not permitted')
    expect(getApiError({ response: { data: { detail: [{ msg: 'bad field', input: 'private-value' }] } } })).toBe('Unexpected error.')
    expect(getApiError({ message: 'Network Error' })).toBe('Unable to reach CampusLoop. Check your connection.')
  })
})
