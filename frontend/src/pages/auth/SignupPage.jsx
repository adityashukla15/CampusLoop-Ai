import { useState } from 'react'
import { useForm } from 'react-hook-form'
import { z } from 'zod'
import { zodResolver } from '@hookform/resolvers/zod'
import { Eye, EyeOff, Users } from 'lucide-react'
import { Link, useNavigate } from 'react-router-dom'
import { toast } from 'sonner'
import { useAuth } from '../../context/useAuth'
import ThemeToggle from '../../components/layout/ThemeToggle'
import { getApiError } from '../../services/apiClient'

const schema = z.object({ name: z.string().trim().min(2, 'Enter your name'), email: z.string().email('Enter a valid email'), password: z.string().min(12, 'Password must be at least 12 characters'), confirm: z.string() }).refine((values) => values.password === values.confirm, { path: ['confirm'], message: 'Passwords do not match' })

export default function SignupPage() {
  const [showPassword, setShowPassword] = useState(false)
  const { signup } = useAuth()
  const navigate = useNavigate()
  const { register, handleSubmit, formState: { errors, isSubmitting } } = useForm({ resolver: zodResolver(schema) })

  async function onSubmit(values) {
    try {
      await signup({ name: values.name, email: values.email, password: values.password })
      toast.success('Account created')
      navigate('/dashboard', { replace: true })
    } catch (error) {
      toast.error(getApiError(error) || 'Unable to create account')
    }
  }

  return (
    <div className="min-h-screen bg-slate-50 px-5 py-10"><div className="mx-auto max-w-md"><div className="flex items-center justify-between"><Link to="/" className="flex items-center gap-2 font-bold"><span className="grid h-9 w-9 place-items-center rounded-xl bg-gradient-to-br from-indigo-500 to-violet-700 text-white shadow-md shadow-indigo-200"><Users size={18}/></span>CampusLoop AI</Link><ThemeToggle /></div><div className="mt-8 rounded-2xl border border-slate-200 bg-white p-6 shadow-xl shadow-slate-200/50 md:p-8"><h1 className="text-2xl font-bold">Create your account</h1><p className="mt-1 text-sm text-slate-500">New profiles start with the STUDENT role. Admins assign campus access.</p><form onSubmit={handleSubmit(onSubmit)} className="mt-7 space-y-4">{[['name','Full name','text','name'],['email','Email','email','email'],['password','Password','password','new-password'],['confirm','Confirm password','password','new-password']].map(([field,label,type,autocomplete])=>{const displayType=field==='password'&&showPassword?'text':type;return <div key={field}><label className="mb-1.5 block text-sm font-semibold" htmlFor={field}>{label}</label><div className="relative"><input id={field} type={displayType} autoComplete={autocomplete} className="w-full rounded-xl border border-slate-300 px-3 py-2.5 pr-10 outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-100" {...register(field)} />{field==='password'&&<button type="button" className="absolute right-3 top-2.5 text-slate-400" onClick={()=>setShowPassword(v=>!v)} aria-label="Toggle password visibility">{showPassword?<EyeOff size={18}/>:<Eye size={18}/>}</button>}</div>{errors[field]&&<p className="mt-1 text-xs text-red-600">{errors[field].message}</p>}</div>})}<button disabled={isSubmitting} className="w-full rounded-xl bg-indigo-600 py-3 text-sm font-semibold text-white shadow-sm shadow-indigo-200 transition hover:bg-indigo-700 disabled:opacity-60">{isSubmitting?'Creating account...':'Create account'}</button></form><p className="mt-5 text-center text-sm text-slate-500">Already have an account? <Link className="font-semibold text-indigo-600" to="/login">Sign in</Link></p></div></div></div>
  )
}
