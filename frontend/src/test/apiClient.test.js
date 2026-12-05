import { AxiosError } from 'axios'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const mocks = vi.hoisted(() => ({
  auth: { currentUser: { getIdToken: vi.fn() } },
  signOut: vi.fn(),
}))

vi.mock('../config/firebase', () => ({ auth: mocks.auth }))
vi.mock('firebase/auth', () => ({ signOut: mocks.signOut }))

import { api, getApiError } from '../services/apiClient'

beforeEach(() => {
  vi.clearAllMocks()
  mocks.auth.currentUser = { getIdToken: vi.fn().mockResolvedValue('test-id-token') }
  mocks.signOut.mockResolvedValue(undefined)
})

describe('central API client', () => {
  it('attaches a Firebase bearer token to a protected request', async () => {
    let capturedConfig
    const adapter = async (config) => {
      capturedConfig = config
      return { data: { ok: true }, status: 200, statusText: 'OK', headers: {}, config }
    }

    await api.get('/auth/profile', { adapter })

    expect(mocks.auth.currentUser.getIdToken).toHaveBeenCalledOnce()
    expect(capturedConfig.headers.Authorization).toBe('Bearer test-id-token')
  })

  it('blocks application requests when no Firebase user is signed in', async () => {
    mocks.auth.currentUser = null
    const adapter = vi.fn()

    await expect(api.get('/queues', { adapter })).rejects.toThrow('Authentication is required')
    expect(adapter).not.toHaveBeenCalled()
  })

  it('clears a Firebase session when the backend rejects its ID token', async () => {
    const adapter = async (config) => {
      const response = { status: 401, data: { detail: { code: 'TOKEN_REVOKED' } }, headers: {}, config }
      throw new AxiosError('Unauthorized', 'ERR_BAD_REQUEST', config, undefined, response)
    }

    await expect(api.get('/auth/profile', { adapter })).rejects.toMatchObject({ response: { status: 401 } })
    expect(mocks.signOut).toHaveBeenCalledWith(mocks.auth)
  })

  it('normalizes backend, validation, and network errors without exposing request data', () => {
    expect(getApiError({ response: { data: { detail: { message: 'Not permitted' } } } })).toBe('Not permitted')
    expect(getApiError({ response: { data: { detail: [{ msg: 'bad field', input: 'private-value' }] } } })).toBe('Unexpected error.')
    expect(getApiError({ message: 'Network Error' })).toBe('Unable to reach CampusLoop. Check your connection.')
  })
})
