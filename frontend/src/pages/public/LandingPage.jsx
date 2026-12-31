import { motion } from 'framer-motion'
import { ArrowRight, BarChart3, Bell, CalendarDays, Clock3, MapPinned, PackageSearch, ShieldCheck, Users } from 'lucide-react'
import { Link } from 'react-router-dom'
import ThemeToggle from '../../components/layout/ThemeToggle'

const features = [
  [TicketIcon, 'Smart Queue Management', 'Join organized campus queues and track live entry status.'],
  [Clock3, 'AI Wait-Time Prediction', 'View backend-generated estimates for queue waiting time.'],
  [PackageSearch, 'Lost & Found', 'Report belongings and use real matching suggestions.'],
  [Bell, 'Campus Notifications', 'Receive queue, claim, and system updates in one place.'],
  [CalendarDays, 'Events & Registrations', 'Discover campus events and manage registrations.'],
  [MegaphoneIcon, 'Announcements', 'Stay informed through role-appropriate campus updates.'],
  [ShieldCheck, 'Role-Based Access', 'Purpose-built experiences for students, faculty, staff, and admins.'],
  [BarChart3, 'Campus Analytics', 'Review authorized queue analytics and operational insights.'],
]

function TicketIcon(props) { return <Clock3 {...props} /> }
function MegaphoneIcon(props) { return <Bell {...props} /> }

export default function LandingPage() {
  return (
    <div className="min-h-screen bg-[#f7f8fc] text-slate-900">
      <header className="sticky top-0 z-30 border-b border-slate-200/80 bg-white/90 backdrop-blur">
        <div className="mx-auto flex h-16 max-w-7xl items-center justify-between px-5">
          <Link to="/" className="flex items-center gap-2 font-bold"><span className="grid h-9 w-9 place-items-center rounded-lg bg-indigo-600 text-white"><Users size={18} /></span>CampusLoop AI</Link>
          <nav className="hidden items-center gap-7 text-sm font-medium text-slate-600 md:flex">
            <a href="#features">Features</a><a href="#how">How it works</a><a href="#benefits">Benefits</a>
          </nav>
          <div className="flex items-center gap-2"><ThemeToggle /><Link to="/login" className="hidden rounded-lg px-3 py-2 text-sm font-semibold transition hover:bg-slate-100 md:block">Log in</Link><Link to="/signup" className="rounded-xl bg-indigo-600 px-4 py-2.5 text-sm font-semibold text-white shadow-sm shadow-indigo-200 transition hover:-translate-y-0.5 hover:bg-indigo-700">Get started</Link></div>
        </div>
      </header>

      <main>
        <section className="mx-auto grid max-w-7xl items-center gap-12 px-5 py-16 md:grid-cols-[1fr_.95fr] md:py-24">
          <motion.div initial={{ opacity: 0, y: 18 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.5 }}>
            <div className="mb-5 inline-flex items-center gap-2 rounded-full border border-indigo-200 bg-indigo-50 px-3 py-1 text-xs font-semibold text-indigo-700"><span className="h-1.5 w-1.5 rounded-full bg-indigo-600" />Campus operations, connected</div>
            <h1 className="text-5xl font-bold leading-[1.05] tracking-tight text-slate-950 md:text-7xl">Your Campus.<br /><span className="text-indigo-600">Connected. Smarter.</span></h1>
            <p className="mt-6 max-w-xl text-lg leading-8 text-slate-600">Manage campus queues, discover lost belongings, stay updated with announcements, and participate in campus events from one intelligent platform.</p>
            <div className="mt-8 flex flex-wrap gap-3"><Link to="/signup" className="inline-flex items-center gap-2 rounded-md bg-indigo-600 px-5 py-3 text-sm font-semibold text-white shadow-sm hover:bg-indigo-700">Get Started <ArrowRight size={17} /></Link><a href="#features" className="rounded-md border border-slate-300 bg-white px-5 py-3 text-sm font-semibold hover:bg-slate-50">Explore Features</a></div>
          </motion.div>
          <motion.div initial={{ opacity: 0, scale: 0.97 }} animate={{ opacity: 1, scale: 1 }} transition={{ delay: 0.12, duration: 0.55 }} className="overflow-hidden rounded-lg border border-slate-200 bg-white shadow-[0_24px_70px_-30px_rgba(30,41,59,.35)]">
            <div className="flex h-11 items-center gap-1.5 border-b border-slate-200 px-4"><span className="h-2.5 w-2.5 rounded-full bg-slate-300" /><span className="h-2.5 w-2.5 rounded-full bg-slate-300" /><span className="h-2.5 w-2.5 rounded-full bg-slate-300" /></div>
            <div className="grid grid-cols-[46px_1fr]">
              <div className="flex flex-col items-center gap-5 border-r border-slate-100 py-5"><span className="h-7 w-7 rounded-md bg-indigo-600" /><Clock3 size={17} className="text-slate-400" /><PackageSearch size={17} className="text-slate-400" /><CalendarDays size={17} className="text-slate-400" /></div>
              <div className="p-5"><div className="mb-5 flex items-end justify-between"><div><p className="text-xs font-semibold uppercase text-slate-400">Overview</p><h2 className="mt-1 text-xl font-bold">Good morning</h2></div><span className="rounded-md bg-emerald-50 px-2.5 py-1 text-xs font-semibold text-emerald-700">Campus live</span></div><div className="grid grid-cols-3 gap-3"><div className="rounded-md border border-slate-200 p-3"><Clock3 size={16} className="text-indigo-600" /><p className="mt-3 text-xs text-slate-500">Active queues</p><p className="mt-1 text-xl font-bold">Live</p></div><div className="rounded-md border border-slate-200 p-3"><CalendarDays size={16} className="text-indigo-600" /><p className="mt-3 text-xs text-slate-500">Events</p><p className="mt-1 text-xl font-bold">Today</p></div><div className="rounded-md border border-slate-200 p-3"><Bell size={16} className="text-indigo-600" /><p className="mt-3 text-xs text-slate-500">Updates</p><p className="mt-1 text-xl font-bold">Current</p></div></div><div className="mt-4 rounded-md bg-slate-950 p-4 text-white"><div className="flex justify-between text-xs"><span>Campus activity</span><span>Live status</span></div><div className="mt-5 flex h-16 items-end gap-2">{[38,52,44,68,56,78,62,84].map((height,i)=><motion.span key={i} initial={{height:0}} animate={{height:`${height}%`}} transition={{delay:.25+i*.04}} className="flex-1 rounded-t-sm bg-indigo-400" />)}</div></div></div>
            </div>
          </motion.div>
        </section>

        <section id="features" className="border-y border-slate-200 bg-white py-20"><div className="mx-auto max-w-7xl px-5"><div className="max-w-xl"><p className="text-sm font-bold text-indigo-600">One campus workspace</p><h2 className="mt-2 text-3xl font-bold tracking-tight md:text-4xl">Everything your campus needs</h2></div><div className="mt-10 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">{features.map(([Icon,title,description])=><motion.article whileHover={{y:-4}} key={title} className="rounded-lg border border-slate-200 bg-white p-5"><span className="grid h-10 w-10 place-items-center rounded-md bg-indigo-50 text-indigo-600"><Icon size={20}/></span><h3 className="mt-5 font-bold">{title}</h3><p className="mt-2 text-sm leading-6 text-slate-500">{description}</p></motion.article>)}</div></div></section>

        <section id="how" className="mx-auto max-w-7xl px-5 py-20"><p className="text-sm font-bold text-indigo-600">How it works</p><h2 className="mt-2 text-3xl font-bold">From campus update to action</h2><div className="mt-9 grid gap-5 md:grid-cols-3">{[['01','Sign in','Sign in with CampusLoop authentication and connected campus profile.'],['02','Choose a service','Use queues, lost reports, announcements, and events.'],['03','Stay updated','Track live status and receive notification-center updates.']].map(([n,title,text])=><div key={n} className="border-t-2 border-slate-200 pt-5"><span className="text-sm font-bold text-indigo-600">{n}</span><h3 className="mt-3 font-bold">{title}</h3><p className="mt-2 text-sm leading-6 text-slate-500">{text}</p></div>)}</div></section>

        <section id="benefits" className="border-t border-slate-200 bg-slate-950 py-16 text-white"><div className="mx-auto grid max-w-7xl gap-8 px-5 md:grid-cols-5">{['Less waiting','Better communication','Faster item discovery','Centralized information','Intelligent operations'].map((text)=><div key={text} className="border-l border-white/20 pl-4"><MapPinned size={18} className="text-indigo-400"/><p className="mt-3 font-semibold">{text}</p></div>)}</div></section>
      </main>

      <footer className="bg-white"><div className="mx-auto flex max-w-7xl flex-col gap-4 px-5 py-8 text-sm text-slate-500 md:flex-row md:items-center md:justify-between"><span className="font-bold text-slate-950">CampusLoop AI</span><div className="flex gap-5"><a href="#features">Features</a><Link to="/login">Login</Link><Link to="/signup">Get Started</Link></div><span>© 2026 CampusLoop AI</span></div></footer>
    </div>
  )
}
