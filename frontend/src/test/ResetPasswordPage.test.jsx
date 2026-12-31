import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { toast } from 'sonner'
import { useAuth } from '../context/useAuth'
import { ThemeProvider } from '../context/ThemeProvider'
import ResetPasswordPage from '../pages/auth/ResetPasswordPage'

const mocks = vi.hoisted(() => ({
  resetPassword: vi.fn(),
  confirmPasswordReset: vi.fn(),
}))

vi.mock('../context/useAuth', () => ({ useAuth: vi.fn() }))
vi.mock('sonner', () => ({
  toast: { error: vi.fn(), success: vi.fn() },
}))

function renderPage() {
  return render(
    <ThemeProvider>
      <MemoryRouter initialEntries={['/reset-password']}>
        <ResetPasswordPage />
      </MemoryRouter>
    </ThemeProvider>,
  )
}

beforeEach(() => {
  vi.clearAllMocks()
  window.history.replaceState({}, '', '/reset-password')
  useAuth.mockReturnValue({
    resetPassword: mocks.resetPassword,
    confirmPasswordReset: mocks.confirmPasswordReset,
  })
})

describe('password reset page', () => {
  it('shows the generic email response without claiming email delivery is unavailable', async () => {
    mocks.resetPassword.mockResolvedValue({
      data: { message: 'If an account exists, password reset instructions will be sent.' },
    })
    renderPage()

    expect(screen.queryByText(/email delivery is not configured/i)).not.toBeInTheDocument()
    fireEvent.change(screen.getByLabelText('Email'), {
      target: { value: 'imported@example.com' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Request reset' }))

    expect(await screen.findByRole('status')).toHaveTextContent(
      'If an account exists for that address, password reset instructions have been sent.',
    )
    expect(mocks.resetPassword).toHaveBeenCalledWith('imported@example.com')
  })

  it('removes a reset token from the URL and reports successful password setup', async () => {
    window.history.replaceState({}, '', '/reset-password?token=secret-reset-token')
    mocks.confirmPasswordReset.mockResolvedValue({})
    renderPage()

    expect(await screen.findByRole('heading', { name: 'Choose a new password' })).toBeInTheDocument()
    expect(window.location.search).toBe('')

    fireEvent.change(screen.getByLabelText('New password'), {
      target: { value: 'New-Password-123' },
    })
    fireEvent.change(screen.getByLabelText('Confirm password'), {
      target: { value: 'New-Password-123' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Reset password' }))

    await waitFor(() => {
      expect(mocks.confirmPasswordReset).toHaveBeenCalledWith(
        'secret-reset-token',
        'New-Password-123',
      )
    })
    expect(await screen.findByRole('heading', { name: 'Password updated' })).toBeInTheDocument()
    expect(toast.success).toHaveBeenCalledWith('Password reset completed. Sign in again.')
  })

  it('explains that an expired or reused token requires a fresh reset request', async () => {
    window.history.replaceState({}, '', '/reset-password#token=expired-reset-token')
    mocks.confirmPasswordReset.mockRejectedValue({
      response: { status: 400 },
    })
    renderPage()

    expect(await screen.findByRole('heading', { name: 'Choose a new password' })).toBeInTheDocument()
    expect(window.location.hash).toBe('')
    fireEvent.change(screen.getByLabelText('New password'), {
      target: { value: 'New-Password-123' },
    })
    fireEvent.change(screen.getByLabelText('Confirm password'), {
      target: { value: 'New-Password-123' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Reset password' }))

    await waitFor(() => {
      expect(toast.error).toHaveBeenCalledWith(
        'This reset link has expired or was already used. Request a new reset email.',
      )
    })
    expect(await screen.findByRole('heading', { name: 'Reset your password' })).toBeInTheDocument()
  })
})
