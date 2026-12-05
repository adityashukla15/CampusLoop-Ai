import { useState } from 'react'
import { Link, NavLink, Outlet, useNavigate } from 'react-router-dom'
import { Bell, CalendarDays, LayoutDashboard, LogOut, Megaphone, Menu, PackageSearch, Settings, TicketCheck, Users, X } from 'lucide-react'
import { useAuth } from '../../context/useAuth'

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
      <aside className={`fixed inset-y-0 left-0 z-40 w-64 transform border-r border-slate-200 bg-white transition-transform lg:translate-x-0 ${open ? 'translate-x-0' : '-translate-x-full'}`}>
        <div className="flex h-16 items-center justify-between border-b border-slate-100 px-5">
          <Link to="/dashboard" className="flex items-center gap-2 font-bold text-slate-950">
            <span className="grid h-9 w-9 place-items-center rounded-lg bg-indigo-600 text-white"><Users size={18} /></span>
            CampusLoop
          </Link>
          <button className="lg:hidden" onClick={() => setOpen(false)} aria-label="Close navigation"><X size={20} /></button>
        </div>
        <nav className="space-y-1 p-3">
          {navItems.map(({ to, label, icon: Icon }) => (
            <NavLink key={to} to={to} onClick={() => setOpen(false)} className={({ isActive }) => `flex items-center gap-3 rounded-md px-3 py-2.5 text-sm font-medium ${isActive ? 'bg-indigo-50 text-indigo-700' : 'text-slate-600 hover:bg-slate-50 hover:text-slate-950'}`}>
              <Icon size={18} />{label}
            </NavLink>
          ))}
          {role === 'ADMIN' && (
            <NavLink to="/admin" onClick={() => setOpen(false)} className={({ isActive }) => `flex items-center gap-3 rounded-md px-3 py-2.5 text-sm font-medium ${isActive ? 'bg-indigo-50 text-indigo-700' : 'text-slate-600 hover:bg-slate-50'}`}>
              <Settings size={18} />Management
            </NavLink>
          )}
        </nav>
      </aside>

      {open && <button className="fixed inset-0 z-30 bg-slate-950/30 lg:hidden" aria-label="Close navigation" onClick={() => setOpen(false)} />}

      <div className="lg:pl-64">
        <header className="sticky top-0 z-20 flex h-16 items-center justify-between border-b border-slate-200 bg-white/95 px-4 backdrop-blur md:px-7">
          <button className="rounded-md p-2 hover:bg-slate-100 lg:hidden" onClick={() => setOpen(true)} aria-label="Open navigation"><Menu size={20} /></button>
          <div className="ml-auto flex items-center gap-3">
            <Link to="/notifications" className="grid h-9 w-9 place-items-center rounded-md border border-slate-200 text-slate-600 hover:bg-slate-50"><Bell size={17} /></Link>
            <Link to="/profile" className="flex items-center gap-2 rounded-md px-2 py-1.5 hover:bg-slate-50">
              <span className="grid h-8 w-8 place-items-center rounded-full bg-indigo-100 text-xs font-bold text-indigo-700">{profile?.display_name?.[0] || profile?.email?.[0] || 'U'}</span>
              <span className="hidden text-left md:block"><span className="block text-sm font-semibold">{profile?.display_name || 'Campus user'}</span><span className="block text-xs text-slate-500">{role}</span></span>
            </Link>
            <button onClick={handleLogout} className="grid h-9 w-9 place-items-center rounded-md text-slate-500 hover:bg-red-50 hover:text-red-600" aria-label="Sign out"><LogOut size={17} /></button>
          </div>
        </header>
        <main className="mx-auto max-w-7xl p-4 md:p-7"><Outlet /></main>
      </div>
    </div>
  )
}
