import { useQuery } from '@tanstack/react-query'
import { ArrowRight, Bell, CalendarDays, Megaphone, TicketCheck } from 'lucide-react'
import { Link } from 'react-router-dom'
import { useAuth } from '../../context/useAuth'
import { adminApi, announcementApi, campusApi, eventApi, lostFoundApi, notificationApi, queueApi } from '../../services/services'

export default function DashboardPage() {
  const { profile } = useAuth()
  const queues = useQuery({ queryKey: ['queues'], queryFn: async () => (await queueApi.list()).data })
  const announcements = useQuery({ queryKey: ['announcements'], queryFn: async () => (await announcementApi.list()).data })
  const events = useQuery({ queryKey: ['events'], queryFn: async () => (await eventApi.list()).data })
  const notifications = useQuery({ queryKey: ['notifications'], queryFn: async () => (await notificationApi.list()).data })
  const entries = useQuery({ queryKey:['queueEntries'],queryFn:async()=> (await queueApi.entries()).data,enabled:profile?.role==='STUDENT',refetchInterval:15000 })
  const lostFound = useQuery({ queryKey:['lostFoundDashboard'],queryFn:async()=> (await lostFoundApi.list({limit:100})).data })
  const users = useQuery({ queryKey:['adminUsersDashboard'],queryFn:async()=> (await adminApi.listUsers({limit:100})).data,enabled:profile?.role==='ADMIN' })
  const assignedCampus = useQuery({ queryKey: ['assignedCampus', profile?.campus_id], queryFn: async () => (await campusApi.get(profile.campus_id)).data, enabled: Boolean(profile?.campus_id) })
  const isStudent = profile?.role === 'STUDENT'
  const cards = isStudent ? [
    { label: 'Active queue entries', value: entries.isLoading?'—':entries.isError?'!':entries.data?.length ?? 0, icon: TicketCheck, to: '/queues' },
    { label: 'Announcements', value: announcements.data?.length ?? '—', icon: Megaphone, to: '/announcements' },
    { label: 'Upcoming events', value: events.data?.length ?? '—', icon: CalendarDays, to: '/events' },
    { label: 'Unread notifications', value: notifications.isLoading?'—':notifications.isError?'!':notifications.data?.unread_count ?? 0, icon: Bell, to: '/notifications' },
  ] : [
    { label: 'Users', value: users.isLoading?'—':users.isError?'!':users.data?.length ?? 0, icon: TicketCheck, to: '/admin' },
    { label: 'Active queues', value: queues.isLoading?'—':queues.isError?'!':queues.data?.filter((q)=>q.is_active&&!q.is_paused).length ?? 0, icon: TicketCheck, to: '/queues' },
    { label: 'Open Lost & Found', value: lostFound.isLoading?'—':lostFound.isError?'!':lostFound.data?.filter((report)=>!['RESOLVED','CLOSED'].includes(report.status)).length ?? 0, icon: Megaphone, to: '/lost-found' },
    { label: 'Unread notifications', value: notifications.isLoading?'—':notifications.isError?'!':notifications.data?.unread_count ?? 0, icon: Bell, to: '/notifications' },
  ]

  return (
    <div><div className="flex flex-wrap items-end justify-between gap-3"><div><p className="text-sm font-semibold text-indigo-600">{profile?.role} dashboard</p><h1 className="mt-1 text-2xl font-bold md:text-3xl">Good day, {profile?.display_name || 'Campus user'}</h1></div>{profile?.campus_id ? <span className="rounded-md border border-emerald-200 bg-emerald-50 px-3 py-2 text-sm text-emerald-800">Campus: {profile.campus_name||assignedCampus.data?.name||profile.campus_id}</span> : <span className="rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-800">Campus assignment is pending</span>}</div>
      <div className="mt-7 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">{cards.map(({ label, value, icon: Icon, to }) => <Link to={to} key={label} className="rounded-lg border border-slate-200 bg-white p-5 hover:border-indigo-200"><div className="flex items-center justify-between"><span className="grid h-9 w-9 place-items-center rounded-md bg-indigo-50 text-indigo-600"><Icon size={18}/></span><ArrowRight size={16} className="text-slate-300"/></div><p className="mt-5 text-sm text-slate-500">{label}</p><p className="mt-1 text-2xl font-bold">{value}</p></Link>)}</div>
      {isStudent&&<section className="mt-6 rounded-lg border border-slate-200 bg-white"><div className="border-b border-slate-100 px-5 py-4"><h2 className="font-bold">My active queue entries</h2></div>{entries.isLoading?<p className="px-5 py-8 text-sm text-slate-500">Loading queue status...</p>:entries.isError?<p className="px-5 py-8 text-sm text-red-600">Queue status unavailable.</p>:entries.data?.length?<div className="divide-y divide-slate-100">{entries.data.map(entry=><Link key={entry.id} to="/queues" className="flex items-center justify-between px-5 py-4"><div><p className="font-semibold">Token #{entry.token_number}</p><p className="mt-1 text-xs text-slate-500">{entry.status} · Source: {entry.prediction_source ?? 'fallback'}</p></div><p className="text-sm font-semibold text-indigo-600">{entry.estimated_wait_minutes} min</p></Link>)}</div>:<p className="px-5 py-8 text-sm text-slate-500">You have no active queue entries.</p>}</section>}
      <div className="mt-6 grid gap-6 lg:grid-cols-2"><section className="rounded-lg border border-slate-200 bg-white"><div className="flex items-center justify-between border-b border-slate-100 px-5 py-4"><h2 className="font-bold">Recent announcements</h2><Link to="/announcements" className="text-sm font-semibold text-indigo-600">View all</Link></div><div className="divide-y divide-slate-100">{(announcements.data || []).slice(0,4).map((item)=><Link key={item.id} to={`/announcements/${item.id}`} className="block px-5 py-4 hover:bg-slate-50"><p className="font-semibold">{item.title}</p><p className="mt-1 line-clamp-1 text-sm text-slate-500">{item.body}</p></Link>)}{!announcements.isLoading && !announcements.data?.length && <p className="px-5 py-8 text-sm text-slate-500">No announcements are available.</p>}</div></section>
      <section className="rounded-lg border border-slate-200 bg-white"><div className="flex items-center justify-between border-b border-slate-100 px-5 py-4"><h2 className="font-bold">Upcoming events</h2><Link to="/events" className="text-sm font-semibold text-indigo-600">View all</Link></div><div className="divide-y divide-slate-100">{(events.data || []).slice(0,4).map((item)=><Link key={item.id} to={`/events/${item.id}`} className="block px-5 py-4 hover:bg-slate-50"><div className="flex justify-between gap-3"><p className="font-semibold">{item.title}</p><span className="text-xs text-slate-500">{item.status}</span></div><p className="mt-1 text-sm text-slate-500">{item.location}</p></Link>)}{!events.isLoading && !events.data?.length && <p className="px-5 py-8 text-sm text-slate-500">No events are available.</p>}</div></section></div>
    </div>
  )
}
