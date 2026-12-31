import { lazy, Suspense } from 'react'
import { BrowserRouter, Route, Routes } from 'react-router-dom'
import AppLayout from './components/layout/AppLayout'
import { ThemeProvider } from './context/ThemeProvider'
import ProtectedRoute from './routes/ProtectedRoute'

const LandingPage = lazy(() => import('./pages/public/LandingPage'))
const LoginPage = lazy(() => import('./pages/auth/LoginPage'))
const SignupPage = lazy(() => import('./pages/auth/SignupPage'))
const ResetPasswordPage = lazy(() => import('./pages/auth/ResetPasswordPage'))
const DashboardPage = lazy(() => import('./pages/dashboard/DashboardPage'))
const QueuesPage = lazy(() => import('./pages/queues/QueuesPage'))
const LostFoundPage = lazy(() => import('./pages/lost-found/LostFoundPage'))
const AnnouncementsPage = lazy(() => import('./pages/announcements/AnnouncementsPage'))
const EventsPage = lazy(() => import('./pages/events/EventsPage'))
const NotificationsPage = lazy(() => import('./pages/notifications/NotificationsPage'))
const ProfilePage = lazy(() => import('./pages/profile/ProfilePage'))
const AdminPage = lazy(() => import('./pages/admin/AdminPage'))

function NotFoundPage() {
  return <div className="grid min-h-screen place-items-center bg-slate-50 px-5 text-center"><div><p className="text-sm font-bold text-indigo-600">404</p><h1 className="mt-2 text-2xl font-bold">Page not found</h1><a className="mt-5 inline-block text-sm font-semibold text-indigo-600" href="/">Return home</a></div></div>
}

export default function App() {
  return (
    <ThemeProvider>
      <BrowserRouter>
        <Suspense
          fallback={
            <main
              className="grid min-h-screen place-items-center bg-slate-50"
              role="status"
              aria-live="polite"
            >
              <span className="text-sm font-medium text-slate-600">
                Loading page...
              </span>
            </main>
          }
        >
          <Routes>
            <Route path="/" element={<LandingPage />} />
            <Route path="/login" element={<LoginPage />} />
            <Route path="/signup" element={<SignupPage />} />
            <Route path="/reset-password" element={<ResetPasswordPage />} />
            <Route element={<ProtectedRoute />}>
              <Route element={<AppLayout />}>
                <Route path="/dashboard" element={<DashboardPage />} />
                <Route path="/queues" element={<QueuesPage />} />
                <Route path="/lost-found" element={<LostFoundPage />} />
                <Route path="/announcements" element={<AnnouncementsPage />} />
                <Route path="/announcements/:announcementId" element={<AnnouncementsPage />} />
                <Route path="/events" element={<EventsPage />} />
                <Route path="/events/:eventId" element={<EventsPage />} />
                <Route path="/notifications" element={<NotificationsPage />} />
                <Route path="/profile" element={<ProfilePage />} />
                <Route element={<ProtectedRoute roles={['ADMIN']} />}>
                  <Route path="/admin" element={<AdminPage />} />
                </Route>
              </Route>
            </Route>
            <Route path="*" element={<NotFoundPage />} />
          </Routes>
        </Suspense>
      </BrowserRouter>
    </ThemeProvider>
  )
}
