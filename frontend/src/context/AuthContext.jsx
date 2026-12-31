import { useEffect, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { authV2ApiService } from '../services/services'
import { getApiError } from '../services/apiClient'
import {
  getCsrfToken,
  refreshAuthV2Session,
  setAuthV2AccessToken,
} from '../services/authV2Client'
import { AuthContext } from './auth-context-value'

function normalizeProfile(profile) {
  if (!profile) return null
  return { ...profile, uid: profile.id }
}

export function AuthProvider({ children }) {
  const queryClient = useQueryClient()
  const [authUser, setAuthUser] = useState(null)
  const [profile, setProfile] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)

  async function loadProfile() {
    const response = await authV2ApiService.getProfile()
    const normalized = normalizeProfile(response.data)
    setAuthUser(normalized ? { uid: normalized.id } : null)
    setProfile(normalized)
    return normalized
  }

  useEffect(() => {
    let disposed = false

    async function restoreSession() {
      try {
        if (!getCsrfToken()) {
          setAuthV2AccessToken(null)
          setAuthUser(null)
          setProfile(null)
          return
        }
        await refreshAuthV2Session()
        await loadProfile()
      } catch (restoreError) {
        setAuthV2AccessToken(null)
        setAuthUser(null)
        setProfile(null)
        setError(restoreError?.response?.status === 401 ? null : getApiError(restoreError))
      } finally {
        if (!disposed) setLoading(false)
      }
    }

    restoreSession()
    return () => {
      disposed = true
    }
  }, [])

  async function login(email, password) {
    const response = await authV2ApiService.login({ email, password })
    setAuthV2AccessToken(response.data.access_token)
    const normalized = normalizeProfile(response.data.profile)
    setAuthUser(normalized ? { uid: normalized.id } : null)
    setProfile(normalized)
    setError(null)
    return normalized
  }

  async function signup({ name, email, password }) {
    const response = await authV2ApiService.register({
      name,
      email,
      password,
      password_confirmation: password,
    })
    setAuthV2AccessToken(response.data.access_token)
    const normalized = normalizeProfile(response.data.profile)
    setAuthUser(normalized ? { uid: normalized.id } : null)
    setProfile(normalized)
    setError(null)
    return normalized
  }

  async function logout() {
    try {
      await authV2ApiService.logout()
    } finally {
      setAuthV2AccessToken(null)
      setAuthUser(null)
      setProfile(null)
      setError(null)
      queryClient.clear()
    }
  }

  async function logoutAll() {
    await authV2ApiService.logoutAll()
    setAuthV2AccessToken(null)
    setAuthUser(null)
    setProfile(null)
    setError(null)
    queryClient.clear()
  }

  function resetPassword(email) {
    return authV2ApiService.requestPasswordReset(email)
  }

  function confirmPasswordReset(token, password) {
    return authV2ApiService.confirmPasswordReset({
      token,
      password,
      password_confirmation: password,
    })
  }

  async function refreshProfile() {
    return loadProfile()
  }

  async function updateProfileData(payload) {
    const response = await authV2ApiService.updateProfile(payload)
    const normalized = normalizeProfile(response.data)
    setProfile(normalized)
    return response.data
  }

  return (
    <AuthContext.Provider value={{
      authUser,
      authMode: 'auth-v2',
      profile,
      loading,
      error,
      login,
      signup,
      logout,
      logoutAll,
      resetPassword,
      confirmPasswordReset,
      refreshProfile,
      updateProfile: updateProfileData,
    }}>
      {children}
    </AuthContext.Provider>
  )
}
