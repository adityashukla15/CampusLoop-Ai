import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import ProtectedRoute from '../routes/ProtectedRoute'
import { useAuth } from '../context/useAuth'

vi.mock('../context/useAuth', () => ({ useAuth: vi.fn() }))

function renderRoutes(path = '/secure', roles) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/login" element={<p>Login page</p>} />
        <Route path="/dashboard" element={<p>Dashboard page</p>} />
        <Route element={<ProtectedRoute roles={roles} />}>
          <Route path="/secure" element={<p>Protected content</p>} />
        </Route>
      </Routes>
    </MemoryRouter>,
  )
}

beforeEach(() => {
  useAuth.mockReturnValue({ firebaseUser: null, profile: null, loading: false, error: null, refreshProfile: vi.fn(), logout: vi.fn() })
})

describe('ProtectedRoute', () => {
  it('redirects unauthenticated users to login', async () => {
    renderRoutes()
    expect(await screen.findByText('Login page')).toBeInTheDocument()
  })

  it('redirects an authenticated user with the wrong role', async () => {
    useAuth.mockReturnValue({ firebaseUser: { uid: 'student-1' }, profile: { role: 'STUDENT' }, loading: false, error: null })
    renderRoutes('/secure', ['ADMIN'])
    expect(await screen.findByText('Dashboard page')).toBeInTheDocument()
  })

  it('allows the required role and provides recovery for profile failures', async () => {
    useAuth.mockReturnValue({ firebaseUser: { uid: 'admin-1' }, profile: { role: 'ADMIN' }, loading: false, error: null })
    const { rerender } = renderRoutes('/secure', ['ADMIN'])
    expect(screen.getByText('Protected content')).toBeInTheDocument()

    const retryProfile = vi.fn().mockResolvedValue(undefined)
    const logout = vi.fn().mockResolvedValue(undefined)
    useAuth.mockReturnValue({ firebaseUser: { uid: 'member-1' }, profile: null, loading: false, error: 'Account is suspended', refreshProfile: retryProfile, logout })
    rerender(
      <MemoryRouter initialEntries={['/secure']}>
        <Routes><Route path="/login" element={<p>Login page</p>} /><Route path="/dashboard" element={<p>Dashboard page</p>} /><Route element={<ProtectedRoute />}><Route path="/secure" element={<p>Protected content</p>} /></Route></Routes>
      </MemoryRouter>,
    )
    expect(screen.getByRole('alert')).toHaveTextContent('Account is suspended')
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }))
    await waitFor(() => expect(retryProfile).toHaveBeenCalledOnce())
    fireEvent.click(screen.getByRole('button', { name: 'Sign out' }))
    await waitFor(() => expect(logout).toHaveBeenCalledOnce())
  })
})
