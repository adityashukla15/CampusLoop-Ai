import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import LoginPage from '../pages/auth/LoginPage'
import SignupPage from '../pages/auth/SignupPage'
import { useAuth } from '../context/useAuth'
import { toast } from 'sonner'
import { ThemeProvider } from '../context/ThemeProvider'

vi.mock('../context/useAuth', () => ({ useAuth: vi.fn() }))
vi.mock('sonner', () => ({ toast: { error: vi.fn(), success: vi.fn() } }))

beforeEach(() => {
  vi.clearAllMocks()
})

function renderForm(Page) {
  return render(
    <ThemeProvider>
      <MemoryRouter><Page /></MemoryRouter>
    </ThemeProvider>,
  )
}

describe('authentication forms', () => {
  it('blocks a short login password before calling the backend', async () => {
    const login = vi.fn()
    useAuth.mockReturnValue({ login })
    renderForm(LoginPage)

    fireEvent.change(screen.getByLabelText('Email'), { target: { value: 'riley@example.test' } })
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'x' } })
    fireEvent.click(screen.getByRole('button', { name: 'Sign in' }))

    expect(await screen.findByText('Password must be at least 12 characters')).toBeInTheDocument()
    expect(login).not.toHaveBeenCalled()
  })

  it('shows a generic authentication error without logging sensitive details', async () => {
    const login = vi.fn().mockRejectedValue({ response: { data: { detail: { code: 'INVALID_CREDENTIALS', message: 'Email or password is incorrect.' } } } })
    useAuth.mockReturnValue({ login })
    renderForm(LoginPage)

    fireEvent.change(screen.getByLabelText('Email'), { target: { value: 'riley@example.test' } })
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'valid-pass-1' } })
    fireEvent.click(screen.getByRole('button', { name: 'Sign in' }))

    await waitFor(() => expect(toast.error).toHaveBeenCalledWith('Email or password is incorrect.'))
    expect(login).toHaveBeenCalledWith('riley@example.test', 'valid-pass-1', true)
  })

  it('rejects mismatched signup passwords and never asks for a role', async () => {
    const signup = vi.fn()
    useAuth.mockReturnValue({ signup })
    renderForm(SignupPage)

    fireEvent.change(screen.getByLabelText('Full name'), { target: { value: 'Riley Student' } })
    fireEvent.change(screen.getByLabelText('Email'), { target: { value: 'riley@example.test' } })
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'valid-pass-1' } })
    fireEvent.change(screen.getByLabelText('Confirm password'), { target: { value: 'different-pass' } })
    fireEvent.click(screen.getByRole('button', { name: 'Create account' }))

    expect(await screen.findByText('Passwords do not match')).toBeInTheDocument()
    expect(signup).not.toHaveBeenCalled()
    expect(screen.queryByLabelText(/role/i)).not.toBeInTheDocument()
  })
})
