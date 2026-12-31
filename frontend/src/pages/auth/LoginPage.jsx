import { useState } from 'react'
import { useForm } from 'react-hook-form'
import { z } from 'zod'
import { zodResolver } from '@hookform/resolvers/zod'
import { Eye, EyeOff, Users } from 'lucide-react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { toast } from 'sonner'
import { useAuth } from '../../context/useAuth'
import ThemeToggle from '../../components/layout/ThemeToggle'
import { getApiError } from '../../services/apiClient'

const schema = z.object({ email: z.string().email('Enter a valid email'), password: z.string().min(12, 'Password must be at least 12 characters'), remember: z.boolean().optional() })

export default function LoginPage() {
  const [showPassword, setShowPassword] = useState(false)
  const { login } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const { register, handleSubmit, formState: { errors, isSubmitting } } = useForm({ resolver: zodResolver(schema), defaultValues: { remember: true } })

  async function onSubmit(values) {
    try {
      await login(values.email, values.password, values.remember)
      toast.success('Signed in')
      navigate(location.state?.from?.pathname || '/dashboard', { replace: true })
    } catch (error) {
      toast.error(getApiError(error) || 'Unable to sign in')
    }
  }

  return (
    <div className="min-h-screen bg-slate-50 px-5 py-10"><div className="mx-auto max-w-md"><div className="flex items-center justify-between"><Link to="/" className="flex items-center gap-2 font-bold"><span className="grid h-9 w-9 place-items-center rounded-xl bg-gradient-to-br from-indigo-500 to-violet-700 text-white shadow-md shadow-indigo-200"><Users size={18}/></span>CampusLoop AI</Link><ThemeToggle /></div><div className="mt-8 rounded-2xl border border-slate-200 bg-white p-6 shadow-xl shadow-slate-200/50 md:p-8"><h1 className="text-2xl font-bold">Welcome back</h1><p className="mt-1 text-sm text-slate-500">Sign in to your campus workspace.</p><form onSubmit={handleSubmit(onSubmit)} className="mt-7 space-y-4"><div><label className="mb-1.5 block text-sm font-semibold" htmlFor="email">Email</label><input id="email" type="email" autoComplete="email" className="w-full rounded-xl border border-slate-300 px-3 py-2.5 outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-100" {...register('email')} />{errors.email && <p className="mt-1 text-xs text-red-600">{errors.email.message}</p>}</div><div><label className="mb-1.5 block text-sm font-semibold" htmlFor="password">Password</label><div className="relative"><input id="password" type={showPassword ? 'text' : 'password'} autoComplete="current-password" className="w-full rounded-xl border border-slate-300 px-3 py-2.5 pr-10 outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-100" {...register('password')} /><button type="button" className="absolute right-3 top-2.5 text-slate-400" onClick={() => setShowPassword((value) => !value)} aria-label={showPassword ? 'Hide password' : 'Show password'}>{showPassword ? <EyeOff size={18}/> : <Eye size={18}/>}</button></div>{errors.password && <p className="mt-1 text-xs text-red-600">{errors.password.message}</p>}</div><label className="flex items-center gap-2 text-sm text-slate-600"><input type="checkbox" className="rounded border-slate-300" {...register('remember')} />Keep me signed in</label><button disabled={isSubmitting} className="w-full rounded-xl bg-indigo-600 py-3 text-sm font-semibold text-white shadow-sm shadow-indigo-200 transition hover:bg-indigo-700 disabled:opacity-60">{isSubmitting ? 'Signing in...' : 'Sign in'}</button></form><p className="mt-5 text-center text-sm text-slate-500"><Link to="/reset-password" className="mr-3 font-semibold text-indigo-600">Forgot password?</Link>New to CampusLoop? <Link className="font-semibold text-indigo-600" to="/signup">Create account</Link></p></div></div></div>
  )
}
