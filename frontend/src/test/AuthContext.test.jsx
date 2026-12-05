import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { AuthProvider } from '../context/AuthContext'
import { AuthContext } from '../context/auth-context-value'
import { useAuth } from '../context/useAuth'

const mocks = vi.hoisted(() => ({
  auth: { currentUser: null },
  onAuthStateChanged: vi.fn(),
  createUserWithEmailAndPassword: vi.fn(),
  signInWithEmailAndPassword: vi.fn(),
  setPersistence: vi.fn(),
  signOut: vi.fn(),
  updateProfile: vi.fn(),
  syncProfile: vi.fn(),
  getProfile: vi.fn(),
  updateBackendProfile: vi.fn(),
  listener: null,
  localPersistence: { name: 'local' },
  sessionPersistence: { name: 'session' },
}))

vi.mock('../config/firebase', () => ({ auth: mocks.auth, isConfigured: true }))
vi.mock('firebase/auth', () => ({
  browserLocalPersistence: mocks.localPersistence,
  browserSessionPersistence: mocks.sessionPersistence,
  onAuthStateChanged: mocks.onAuthStateChanged,
  createUserWithEmailAndPassword: mocks.createUserWithEmailAndPassword,
  signInWithEmailAndPassword: mocks.signInWithEmailAndPassword,
  setPersistence: mocks.setPersistence,
  signOut: mocks.signOut,
  updateProfile: mocks.updateProfile,
  sendPasswordResetEmail: vi.fn(),
}))
vi.mock('../services/services', () => ({
  authApi: {
    syncProfile: mocks.syncProfile,
    getProfile: mocks.getProfile,
    updateProfile: mocks.updateBackendProfile,
  },
}))
vi.mock('../services/apiClient', () => ({ getApiError: () => 'Profile request failed' }))

function AuthProbe() {
  const { profile, login, signup, logout } = useAuth()
  return (
    <div>
      <output data-testid="profile">{profile?.display_name || 'none'}</output>
      <button onClick={() => signup({ name: 'Riley Student', email: 'riley@example.test', password: 'valid-pass-1' })}>signup</button>
      <button onClick={() => login('riley@example.test', 'valid-pass-1', false)}>login</button>
      <button onClick={logout}>logout</button>
    </div>
  )
}

function renderAuth() {
  expect(AuthProvider).toBeTypeOf('function')
  expect(AuthContext.Provider).toBeDefined()
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={queryClient}><AuthProvider><AuthProbe /></AuthProvider></QueryClientProvider>)
}

const user = { uid: 'user-1', getIdToken: vi.fn().mockResolvedValue('fresh-id-token') }

beforeEach(() => {
  vi.clearAllMocks()
  mocks.auth.currentUser = null
  mocks.listener = null
  mocks.onAuthStateChanged.mockImplementation((_auth, listener) => {
    mocks.listener = listener
    return vi.fn()
  })
  mocks.syncProfile.mockResolvedValue({ data: { display_name: 'Riley Student', role: 'STUDENT' } })
  mocks.getProfile.mockResolvedValue({ data: { display_name: 'Riley Student', role: 'STUDENT' } })
  mocks.updateBackendProfile.mockResolvedValue({ data: { display_name: 'Riley Student', role: 'STUDENT' } })
  mocks.setPersistence.mockResolvedValue(undefined)
  mocks.updateProfile.mockResolvedValue(undefined)
  mocks.signOut.mockImplementation(async () => { mocks.auth.currentUser = null })
  mocks.createUserWithEmailAndPassword.mockImplementation(async () => {
    mocks.auth.currentUser = user
    return { user }
  })
  mocks.signInWithEmailAndPassword.mockImplementation(async () => {
    mocks.auth.currentUser = user
    return { user }
  })
})

describe('AuthContext backend integration', () => {
  it('syncs a new account and persists the signup name through the profile API', async () => {
    mocks.getProfile.mockResolvedValueOnce({ data: { display_name: null, role: 'STUDENT' } })
    renderAuth()
    await screen.findByTestId('profile')

    fireEvent.click(screen.getByText('signup'))

    await waitFor(() => expect(mocks.updateBackendProfile).toHaveBeenCalledWith({ display_name: 'Riley Student' }))
    expect(mocks.syncProfile).toHaveBeenCalledOnce()
    expect(mocks.getProfile).toHaveBeenCalledOnce()
    expect(mocks.auth.currentUser).toBe(user)
    expect(mocks.updateProfile).toHaveBeenCalledWith(user, { displayName: 'Riley Student' })
    expect(user.getIdToken).toHaveBeenCalledWith(true)
  })

  it('sets session persistence before login and loads the backend profile', async () => {
    renderAuth()
    await screen.findByTestId('profile')

    fireEvent.click(screen.getByText('login'))

    await waitFor(() => expect(mocks.getProfile).toHaveBeenCalled())
    expect(mocks.setPersistence).toHaveBeenCalledWith(mocks.auth, mocks.sessionPersistence)
    expect(mocks.signInWithEmailAndPassword).toHaveBeenCalledWith(mocks.auth, 'riley@example.test', 'valid-pass-1')
    expect(screen.getByTestId('profile')).toHaveTextContent('Riley Student')
  })

  it('restores a Firebase session and signs out cleanly', async () => {
    renderAuth()
    await waitFor(() => expect(mocks.listener).toBeTypeOf('function'))

    await act(async () => { await mocks.listener(user) })
    expect(await screen.findByTestId('profile')).toHaveTextContent('Riley Student')

    fireEvent.click(screen.getByText('logout'))
    await waitFor(() => expect(mocks.signOut).toHaveBeenCalledWith(mocks.auth))
    expect(screen.getByTestId('profile')).toHaveTextContent('none')
  })
})
