import { Navigate, Outlet, useLocation, useNavigate } from 'react-router-dom'
import { useAuth } from '../context/useAuth'
import { useState } from 'react'

export default function ProtectedRoute({ roles }) {
  const { firebaseUser, profile, loading, error, refreshProfile, logout } = useAuth()
  const location = useLocation()
  const navigate = useNavigate()
  const [retrying, setRetrying] = useState(false)

  if (loading) return <div className="min-h-screen grid place-items-center bg-slate-50"><div className="h-8 w-8 animate-spin rounded-full border-2 border-indigo-600 border-t-transparent" /></div>
  if (!firebaseUser) return <Navigate to="/login" replace state={{ from: location }} />
  if (error && !profile) {
    async function retryProfile() {
      setRetrying(true)
      try {
        await refreshProfile()
      } catch {
        return
      } finally {
        setRetrying(false)
      }
    }

    async function signOut() {
      await logout()
      navigate('/login', { replace: true })
    }

    return (
      <main className="grid min-h-screen place-items-center bg-slate-50 p-5">
        <section className="w-full max-w-md rounded-lg border border-slate-200 bg-white p-6 text-center">
          <h1 className="text-xl font-bold">Campus profile unavailable</h1>
          <p role="alert" className="mt-2 text-sm text-slate-600">{error}</p>
          <div className="mt-5 flex justify-center gap-2">
            <button disabled={retrying} onClick={retryProfile} className="rounded-md bg-indigo-600 px-4 py-2 text-sm font-semibold text-white">{retrying ? 'Retrying...' : 'Retry'}</button>
            <button onClick={signOut} className="rounded-md border border-slate-300 px-4 py-2 text-sm font-semibold">Sign out</button>
          </div>
        </section>
      </main>
    )
  }
  if (roles && !roles.includes(profile?.role)) return <Navigate to="/dashboard" replace />
  return <Outlet />
}
