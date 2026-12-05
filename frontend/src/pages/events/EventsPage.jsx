import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { CalendarDays, MapPin, Users } from 'lucide-react'
import { toast } from 'sonner'
import { eventApi } from '../../services/services'
import { getApiError } from '../../services/apiClient'

function EventCard({ event, onRegister, onUnregister, isRegistering, isUnregistering }) {
  const registration = useQuery({
    queryKey: ['eventRegistration', event.id],
    queryFn: async () => (await eventApi.registration(event.id)).data,
    enabled: event.status === 'PUBLISHED',
  })

  function formatDate(value) {
    return new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(value))
  }

  return (
    <article className="rounded-lg border border-slate-200 bg-white p-5">
      <div className="flex items-start justify-between gap-3">
        <span className="grid h-10 w-10 place-items-center rounded-md bg-indigo-50 text-indigo-600"><CalendarDays size={18}/></span>
        <span className="rounded-full bg-slate-100 px-2 py-1 text-xs font-semibold">{event.status}</span>
      </div>
      <h2 className="mt-4 font-bold">{event.title}</h2>
      <p className="mt-2 line-clamp-2 text-sm leading-6 text-slate-500">{event.description}</p>
      <div className="mt-4 space-y-2 text-xs text-slate-500">
        <p>{formatDate(event.starts_at)}</p>
        <p className="flex items-center gap-1"><MapPin size={13}/>{event.location}</p>
        <p className="flex items-center gap-1"><Users size={13}/>{event.registered_count}{event.capacity ? ` / ${event.capacity}` : ''} registered</p>
      </div>
      <div className="mt-5">
        {event.status !== 'PUBLISHED' ? <span className="text-xs text-slate-400">Registration unavailable</span>
          : registration.isLoading ? <span className="text-xs text-slate-500">Checking registration...</span>
            : registration.isError ? <span role="alert" className="text-xs text-red-600">Registration status unavailable</span>
              : registration.data?.registered
                ? <button onClick={() => onUnregister(event.id)} disabled={isUnregistering} className="rounded-md border border-slate-300 px-3 py-2 text-sm font-semibold">{isUnregistering ? 'Cancelling...' : 'Cancel registration'}</button>
                : <button onClick={() => onRegister(event.id)} disabled={isRegistering} className="rounded-md bg-indigo-600 px-4 py-2 text-sm font-semibold text-white">{isRegistering ? 'Registering...' : 'Register'}</button>}
      </div>
    </article>
  )
}

export default function EventsPage() {
  const queryClient=useQueryClient()
  const events=useQuery({queryKey:['events'],queryFn:async()=> (await eventApi.list()).data})
  const register=useMutation({mutationFn:(id)=>eventApi.register(id),onSuccess:(_,id)=>{queryClient.invalidateQueries({queryKey:['events']});queryClient.invalidateQueries({queryKey:['eventRegistration',id]});toast.success('Registration confirmed')},onError:(error)=>toast.error(getApiError(error))})
  const unregister=useMutation({mutationFn:(id)=>eventApi.unregister(id),onSuccess:(_,id)=>{queryClient.invalidateQueries({queryKey:['events']});queryClient.invalidateQueries({queryKey:['eventRegistration',id]});toast.success('Registration cancelled')},onError:(error)=>toast.error(getApiError(error))})
  return <div><p className="text-sm font-semibold text-indigo-600">Campus calendar</p><h1 className="mt-1 text-2xl font-bold md:text-3xl">Events</h1><div className="mt-6 grid gap-4 md:grid-cols-2 xl:grid-cols-3">{events.data?.map(event=><EventCard key={event.id} event={event} onRegister={(id)=>register.mutate(id)} onUnregister={(id)=>unregister.mutate(id)} isRegistering={register.isPending} isUnregistering={unregister.isPending}/>)}</div>{!events.isLoading&&!events.data?.length&&<div className="mt-6 rounded-lg border border-dashed border-slate-300 bg-white py-12 text-center text-sm text-slate-500">No events are available.</div>}</div>
}
