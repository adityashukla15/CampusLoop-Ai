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
  register: vi.fn(),
  requestPasswordReset: vi.fn(),
}))

vi.mock('../services/authV2Client', () => ({
  getCsrfToken: mocks.getCsrfToken,
  refreshAuthV2Session: mocks.refresh,
  setAuthV2AccessToken: mocks.setAccessToken,
}))
vi.mock('../services/services', () => ({
  authV2ApiService: {
    getProfile: mocks.getProfile,
    register: mocks.register,
    requestPasswordReset: mocks.requestPasswordReset,
  },
}))
vi.mock('../services/apiClient', () => ({
  getApiError: () => 'Backend request failed',
}))

function AuthProbe() {
  const { profile, signup, resetPassword } = useAuth()
  return (
    <div>
      <output data-testid="profile">{profile?.display_name || 'none'}</output>
      <button onClick={() => signup({
        name: 'Riley Student',
        email: 'riley@example.com',
        password: 'Strong-Password-123',
      })}>signup</button>
      <button onClick={() => resetPassword('riley@example.com')}>reset</button>
    </div>
  )
}

function renderAuth() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={queryClient}>
      <AuthProvider><AuthProbe /></AuthProvider>
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  vi.clearAllMocks()
  mocks.getCsrfToken.mockReturnValue('csrf-token')
  mocks.refresh.mockRejectedValue({ response: { status: 401 } })
  mocks.register.mockResolvedValue({
    data: {
      access_token: 'in-memory-access-token',
      profile: { id: 'student-1', display_name: 'Riley Student', role: 'STUDENT' },
    },
  })
  mocks.requestPasswordReset.mockResolvedValue({ data: { message: 'If an account exists, instructions will be sent.' } })
})

describe('backend-only auth context', () => {
  it('registers with the backend and stores only the backend-issued access token', async () => {
    renderAuth()
    await waitFor(() => expect(mocks.refresh).toHaveBeenCalledOnce())
    fireEvent.click(screen.getByRole('button', { name: 'signup' }))

    await waitFor(() => expect(screen.getByTestId('profile')).toHaveTextContent('Riley Student'))
    expect(mocks.register).toHaveBeenCalledWith({
      name: 'Riley Student',
      email: 'riley@example.com',
      password: 'Strong-Password-123',
      password_confirmation: 'Strong-Password-123',
    })
    expect(mocks.setAccessToken).toHaveBeenCalledWith('in-memory-access-token')
  })

  it('sends password-reset requests only through the FastAPI client', async () => {
    renderAuth()
    await waitFor(() => expect(mocks.refresh).toHaveBeenCalledOnce())
    fireEvent.click(screen.getByRole('button', { name: 'reset' }))

    await waitFor(() => {
      expect(mocks.requestPasswordReset).toHaveBeenCalledWith('riley@example.com')
    })
  })
})
