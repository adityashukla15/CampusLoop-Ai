import { useEffect, useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { browserLocalPersistence, browserSessionPersistence, createUserWithEmailAndPassword, onAuthStateChanged, sendPasswordResetEmail, setPersistence, signInWithEmailAndPassword, signOut, updateProfile } from 'firebase/auth'
import { auth, isConfigured } from '../config/firebase'
import { authApi } from '../services/services'
import { getApiError } from '../services/apiClient'

import { AuthContext } from './auth-context-value'

export function AuthProvider({ children }) {
  const queryClient = useQueryClient()
  const previousUid = useRef(null)
  const [firebaseUser, setFirebaseUser] = useState(null)
  const [profile, setProfile] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)

  async function loadProfile() {
    try {
      await authApi.syncProfile()
      const response = await authApi.getProfile()
      setProfile(response.data)
      return response.data
    } catch (syncError) {
      if (syncError?.response?.status === 404) {
        setProfile(null)
      }
      throw syncError
    }
  }

  useEffect(() => {
    if (!isConfigured || !auth) {
      const timer = window.setTimeout(() => {
        setLoading(false)
        setError('Firebase client configuration is missing.')
      }, 0)
      return () => window.clearTimeout(timer)
    }
    const intervalId = window.setInterval(() => {
      if (previousUid.current) {
        loadProfile().catch((profileError) => setError(getApiError(profileError)))
      }
    }, 30000)

    const unsubscribe = onAuthStateChanged(auth, async (user) => {
      const nextUid = user?.uid || null
      if (previousUid.current && previousUid.current !== nextUid) {
        queryClient.clear()
      }
      previousUid.current = nextUid
      setFirebaseUser(user)
      setError(null)
      if (user) {
        try {
          await loadProfile()
        } catch (profileError) {
          setError(getApiError(profileError))
        }
      } else {
        setProfile(null)
      }
      setLoading(false)
    })

    return () => {
      window.clearInterval(intervalId)
      unsubscribe()
    }
  }, [queryClient])

  async function login(email, password, remember = true) {
    if (!auth) throw new Error('Firebase client is not configured.')
    await setPersistence(auth, remember ? browserLocalPersistence : browserSessionPersistence)
    const credential = await signInWithEmailAndPassword(auth, email, password)
    await loadProfile()
    return credential.user
  }

  async function signup({ name, email, password }) {
    if (!auth) throw new Error('Firebase client is not configured.')
    const credential = await createUserWithEmailAndPassword(auth, email, password)
    if (name) {
      await updateProfile(credential.user, { displayName: name })
      await credential.user.getIdToken(true)
    }
    const syncedProfile = await loadProfile()
    if (name && syncedProfile?.display_name !== name) {
      const response = await authApi.updateProfile({ display_name: name })
      setProfile(response.data)
    }
    return credential.user
  }

  async function logout() {
    if (auth) await signOut(auth)
    setFirebaseUser(null)
    setProfile(null)
  }

  async function resetPassword(email) {
    if (!auth) throw new Error('Firebase client is not configured.')
    await sendPasswordResetEmail(auth, email)
  }

  async function refreshProfile() {
    if (!firebaseUser) return null
    return loadProfile()
  }

  return (
    <AuthContext.Provider value={{ firebaseUser, profile, loading, error, login, signup, logout, resetPassword, refreshProfile }}>
      {children}
    </AuthContext.Provider>
  )
}
