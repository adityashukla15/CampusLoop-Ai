import { useState } from 'react'
import { Link, NavLink, Outlet, useNavigate } from 'react-router-dom'
import { Bell, CalendarDays, LayoutDashboard, LogOut, Megaphone, Menu, PackageSearch, Settings, TicketCheck, Users, X } from 'lucide-react'
import { useAuth } from '../../context/useAuth'
import ThemeToggle from './ThemeToggle'

const navItems = [
  { to: '/dashboard', label: 'Dashboard', icon: LayoutDashboard },
  { to: '/queues', label: 'Queues', icon: TicketCheck },
  { to: '/lost-found', label: 'Lost & Found', icon: PackageSearch },
  { to: '/announcements', label: 'Announcements', icon: Megaphone },
  { to: '/events', label: 'Events', icon: CalendarDays },
  { to: '/notifications', label: 'Notifications', icon: Bell },
]

export default function AppLayout() {
  const [open, setOpen] = useState(false)
  const { profile, logout } = useAuth()
  const navigate = useNavigate()

  async function handleLogout() {
    await logout()
    navigate('/')
  }

  const role = profile?.role

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900">
      <aside className={`fixed inset-y-0 left-0 z-40 flex w-64 transform flex-col border-r border-slate-200 bg-white shadow-sm transition-transform lg:translate-x-0 ${open ? 'translate-x-0' : '-translate-x-full'}`}>
        <div className="flex h-18 items-center justify-between border-b border-slate-100 px-5">
          <Link to="/dashboard" className="flex items-center gap-2 font-bold text-slate-950">
            <span className="grid h-10 w-10 place-items-center rounded-xl bg-gradient-to-br from-indigo-500 to-violet-700 text-white shadow-md shadow-indigo-200"><Users size={19} /></span>
            <span>CampusLoop<span className="ml-1 text-indigo-600">AI</span></span>
          </Link>
          <button className="rounded-lg p-2 text-slate-500 transition hover:bg-slate-100 lg:hidden" onClick={() => setOpen(false)} aria-label="Close navigation"><X size={20} /></button>
        </div>
        <nav className="flex-1 space-y-1 p-4">
          <p className="mb-3 px-3 text-[11px] font-bold uppercase tracking-[0.16em] text-slate-400">Workspace</p>
          {navItems.map(({ to, label, icon: Icon }) => (
            <NavLink key={to} to={to} onClick={() => setOpen(false)} className={({ isActive }) => `group flex items-center gap-3 rounded-xl px-3 py-3 text-sm font-semibold transition ${isActive ? 'bg-indigo-50 text-indigo-700 shadow-sm shadow-indigo-100' : 'text-slate-600 hover:bg-slate-50 hover:text-slate-950'}`}>
              <Icon size={18} className="transition group-hover:scale-105" />{label}
            </NavLink>
          ))}
          {role === 'ADMIN' && (
            <NavLink to="/admin" onClick={() => setOpen(false)} className={({ isActive }) => `flex items-center gap-3 rounded-xl px-3 py-3 text-sm font-semibold transition ${isActive ? 'bg-indigo-50 text-indigo-700 shadow-sm shadow-indigo-100' : 'text-slate-600 hover:bg-slate-50'}`}>
              <Settings size={18} />Management
            </NavLink>
          )}
        </nav>
        <div className="m-4 rounded-2xl border border-indigo-100 bg-gradient-to-br from-indigo-50 to-violet-50 p-4 dark-panel">
          <p className="text-xs font-bold uppercase tracking-wide text-indigo-700">Campus workspace</p>
          <p className="mt-1 text-xs leading-5 text-slate-600">Everything happening on campus, in one loop.</p>
        </div>
      </aside>

      {open && <button className="fixed inset-0 z-30 bg-slate-950/30 lg:hidden" aria-label="Close navigation" onClick={() => setOpen(false)} />}

      <div className="lg:pl-64">
        <header className="sticky top-0 z-20 flex h-16 items-center justify-between border-b border-slate-200 bg-white/95 px-4 shadow-sm shadow-slate-200/40 backdrop-blur md:px-7">
          <button className="rounded-xl p-2 text-slate-600 transition hover:bg-slate-100 lg:hidden" onClick={() => setOpen(true)} aria-label="Open navigation"><Menu size={20} /></button>
          <div className="ml-auto flex items-center gap-3">
            <ThemeToggle />
            <Link to="/notifications" aria-label="Notifications" className="relative grid h-10 w-10 place-items-center rounded-xl border border-slate-200 bg-white text-slate-600 shadow-sm transition hover:border-indigo-200 hover:bg-indigo-50 hover:text-indigo-700"><Bell size={17} /></Link>
            <Link to="/profile" className="flex items-center gap-2 rounded-xl px-2 py-1.5 transition hover:bg-slate-50">
              <span className="grid h-9 w-9 place-items-center rounded-full bg-gradient-to-br from-indigo-100 to-violet-200 text-xs font-bold uppercase text-indigo-800 ring-2 ring-white">{profile?.display_name?.[0] || profile?.email?.[0] || 'U'}</span>
              <span className="hidden text-left md:block"><span className="block text-sm font-semibold">{profile?.display_name || 'Campus user'}</span><span className="block text-xs text-slate-500">{role}</span></span>
            </Link>
            <button onClick={handleLogout} className="grid h-10 w-10 place-items-center rounded-xl text-slate-500 transition hover:bg-red-50 hover:text-red-600" aria-label="Sign out"><LogOut size={17} /></button>
          </div>
        </header>
        <main className="mx-auto min-h-[calc(100vh-4rem)] max-w-7xl bg-gradient-to-b from-slate-50 to-slate-100/70 p-4 md:p-7"><Outlet /></main>
      </div>
    </div>
  )
}
