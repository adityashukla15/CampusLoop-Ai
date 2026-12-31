import { useLayoutEffect, useState } from 'react'
import { Eye, EyeOff, Users } from 'lucide-react'
import { Link } from 'react-router-dom'
import { toast } from 'sonner'
import { useAuth } from '../../context/useAuth'
import ThemeToggle from '../../components/layout/ThemeToggle'

function getResetTokenFromLocation() {
  const url = new URL(window.location.href)
  return url.searchParams.get('token')
    || new URLSearchParams(url.hash.slice(1)).get('token')
    || ''
}

function removeResetTokenFromLocation() {
  const url = new URL(window.location.href)
  url.searchParams.delete('token')

  const fragment = new URLSearchParams(url.hash.slice(1))
  fragment.delete('token')
  url.hash = fragment.toString()

  window.history.replaceState(
    window.history.state,
    '',
    `${url.pathname}${url.search}${url.hash}`,
  )
}

export default function ResetPasswordPage() {
  const [token, setToken] = useState(getResetTokenFromLocation)
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [confirmation, setConfirmation] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [requested, setRequested] = useState(false)
  const [completed, setCompleted] = useState(false)
  const { resetPassword, confirmPasswordReset } = useAuth()

  useLayoutEffect(() => {
    if (token) removeResetTokenFromLocation()
  }, [token])

  async function requestReset(event) {
    event.preventDefault()
    setSubmitting(true)
    try {
      const response = await resetPassword(email)
      setRequested(true)
      toast.success(response?.data?.message || 'Password reset requested.')
    } catch (error) {
      toast.error(error?.response?.data?.detail?.message || 'Unable to request a password reset.')
    } finally {
      setSubmitting(false)
    }
  }

  async function completeReset(event) {
    event.preventDefault()
    if (password !== confirmation) {
      toast.error('Passwords do not match')
      return
    }
    if (password.length < 12) {
      toast.error('Password must be at least 12 characters')
      return
    }
    setSubmitting(true)
    try {
      await confirmPasswordReset(token, password)
      toast.success('Password reset completed. Sign in again.')
      setPassword('')
      setConfirmation('')
      setToken('')
      setCompleted(true)
    } catch (error) {
      if (error?.response?.status === 400) {
        setToken('')
        toast.error('This reset link has expired or was already used. Request a new reset email.')
      } else {
        toast.error(error?.response?.data?.detail?.message || 'Unable to reset your password.')
      }
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div className="min-h-screen bg-slate-50 px-5 py-10">
      <div className="mx-auto max-w-md">
        <div className="flex items-center justify-between">
          <Link to="/" className="flex items-center gap-2 font-bold">
            <span className="grid h-9 w-9 place-items-center rounded-xl bg-indigo-600 text-white"><Users size={18} /></span>
            CampusLoop AI
          </Link>
          <ThemeToggle />
        </div>
        <div className="mt-8 rounded-2xl border border-slate-200 bg-white p-6 shadow-xl shadow-slate-200/50 md:p-8">
          {token ? (
            <>
              <h1 className="text-2xl font-bold">Choose a new password</h1>
              <form onSubmit={completeReset} className="mt-7 space-y-4">
                <label className="block text-sm font-semibold" htmlFor="password">New password
                  <div className="relative mt-1.5"><input id="password" type={showPassword ? 'text' : 'password'} minLength={12} autoComplete="new-password" value={password} onChange={(event) => setPassword(event.target.value)} className="w-full rounded-xl border border-slate-300 px-3 py-2.5 pr-10" /><button type="button" className="absolute right-3 top-2.5 text-slate-400" onClick={() => setShowPassword((value) => !value)} aria-label={showPassword ? 'Hide password' : 'Show password'}>{showPassword ? <EyeOff size={18} /> : <Eye size={18} />}</button></div>
                </label>
                <label className="block text-sm font-semibold" htmlFor="confirmation">Confirm password
                  <input id="confirmation" type="password" minLength={12} autoComplete="new-password" value={confirmation} onChange={(event) => setConfirmation(event.target.value)} className="mt-1.5 w-full rounded-xl border border-slate-300 px-3 py-2.5" />
                </label>
                <button disabled={submitting} className="w-full rounded-xl bg-indigo-600 py-3 text-sm font-semibold text-white disabled:opacity-60">{submitting ? 'Resetting...' : 'Reset password'}</button>
              </form>
            </>
          ) : completed ? (
            <>
              <h1 className="text-2xl font-bold">Password updated</h1>
              <p role="status" className="mt-3 text-sm text-slate-600">Your password has been updated. Sign in with your new password.</p>
            </>
          ) : (
            <>
              <h1 className="text-2xl font-bold">Reset your password</h1>
              <p className="mt-1 text-sm text-slate-500">We’ll send reset instructions to the email address on your account if it exists.</p>
              <form onSubmit={requestReset} className="mt-7 space-y-4">
                <label className="block text-sm font-semibold" htmlFor="email">Email
                  <input id="email" type="email" autoComplete="email" value={email} onChange={(event) => setEmail(event.target.value)} className="mt-1.5 w-full rounded-xl border border-slate-300 px-3 py-2.5" />
                </label>
                {requested && <p role="status" className="text-sm text-slate-600">If an account exists for that address, password reset instructions have been sent.</p>}
                <button disabled={submitting || !email} className="w-full rounded-xl bg-indigo-600 py-3 text-sm font-semibold text-white disabled:opacity-60">{submitting ? 'Requesting...' : 'Request reset'}</button>
              </form>
            </>
          )}
          <Link to="/login" className="mt-5 block text-center text-sm font-semibold text-indigo-600">Back to sign in</Link>
        </div>
      </div>
    </div>
  )
}
