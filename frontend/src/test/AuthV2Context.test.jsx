import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { AuthProvider } from '../context/AuthContext'
import { useAuth } from '../context/useAuth'

const mocks = vi.hoisted(() => ({
  refresh: vi.fn(),
  getCsrfToken: vi.fn(),
  setAccessToken: vi.fn(),
  getProfile: vi.fn(),
  login: vi.fn(),
  register: vi.fn(),
  logout: vi.fn(),
  logoutAll: vi.fn(),
  updateProfile: vi.fn(),
  requestPasswordReset: vi.fn(),
  confirmPasswordReset: vi.fn(),
}))

vi.mock('../services/authV2Client', () => ({
  getCsrfToken: mocks.getCsrfToken,
  refreshAuthV2Session: mocks.refresh,
  setAuthV2AccessToken: mocks.setAccessToken,
}))
vi.mock('../services/services', () => ({
  authV2ApiService: {
    getProfile: mocks.getProfile,
    login: mocks.login,
    register: mocks.register,
    logout: mocks.logout,
    logoutAll: mocks.logoutAll,
    updateProfile: mocks.updateProfile,
    requestPasswordReset: mocks.requestPasswordReset,
    confirmPasswordReset: mocks.confirmPasswordReset,
  },
}))

function Probe() {
  const { profile, loading, login, logout } = useAuth()
  return <><output data-testid="profile">{profile?.display_name || 'none'}</output><output data-testid="loading">{String(loading)}</output><button onClick={() => login('student@example.com', 'Strong-Password-123')}>login</button><button onClick={logout}>logout</button></>
}

beforeEach(() => {
  vi.clearAllMocks()
  mocks.getCsrfToken.mockReturnValue('csrf-token')
  mocks.refresh.mockRejectedValue({ response: { status: 401 } })
  mocks.login.mockResolvedValue({ data: { access_token: 'in-memory-access-token', profile: { id: 'student-1', email: 'student@example.com', display_name: 'Student', role: 'STUDENT', status: 'ACTIVE', email_verified: false, created_at: '2026-01-01T00:00:00Z', updated_at: '2026-01-01T00:00:00Z' } } })
  mocks.logout.mockResolvedValue({ data: { message: 'Logged out.' } })
})

function renderAuth() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={queryClient}><AuthProvider><Probe /></AuthProvider></QueryClientProvider>)
}

describe('auth-v2 provider', () => {
  it('does not attempt initial refresh when no CSRF cookie exists', async () => {
    mocks.getCsrfToken.mockReturnValue(null)
    renderAuth()

    await waitFor(() => expect(screen.getByTestId('loading')).toHaveTextContent('false'))
    expect(mocks.refresh).not.toHaveBeenCalled()
  })

  it('restores no session without silently switching to Firebase', async () => {
    renderAuth()
    await waitFor(() => expect(mocks.refresh).toHaveBeenCalledOnce())
    expect(screen.getByTestId('profile')).toHaveTextContent('none')
  })

  it('stores auth-v2 access token in memory and profile in context', async () => {
    renderAuth()
    await waitFor(() => expect(mocks.refresh).toHaveBeenCalledOnce())
    fireEvent.click(screen.getByRole('button', { name: 'login' }))
    await waitFor(() => expect(screen.getByTestId('profile')).toHaveTextContent('Student'))
    expect(mocks.setAccessToken).toHaveBeenCalledWith('in-memory-access-token')
  })

  it('logs out and clears in-memory identity', async () => {
    renderAuth()
    await waitFor(() => expect(mocks.refresh).toHaveBeenCalledOnce())
    fireEvent.click(screen.getByRole('button', { name: 'login' }))
    await waitFor(() => expect(screen.getByTestId('profile')).toHaveTextContent('Student'))
    fireEvent.click(screen.getByRole('button', { name: 'logout' }))
    await waitFor(() => expect(screen.getByTestId('profile')).toHaveTextContent('none'))
    expect(mocks.logout).toHaveBeenCalledOnce()
  })
})
