import { useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { CalendarDays, MapPin, Plus, Users } from 'lucide-react'
import { toast } from 'sonner'
import { eventApi } from '../../services/services'
import { getApiError } from '../../services/apiClient'
import { useAuth } from '../../context/useAuth'

function EventCard({ event, onRegister, onUnregister, isRegistering, isUnregistering, isManager, onEdit, onPublish, onCancel, onComplete, onAttendees }) {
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
      {isManager&&<div className="mt-4 flex flex-wrap gap-2 border-t border-slate-100 pt-4"><button onClick={()=>onAttendees(event.id)} className="text-xs font-semibold text-slate-600">View attendees</button>{event.status==='DRAFT'&&<><button onClick={()=>onEdit(event)} className="text-xs font-semibold text-slate-600">Edit</button><button onClick={()=>onPublish(event.id)} className="text-xs font-semibold text-indigo-600">Publish</button><button onClick={()=>onCancel(event.id)} className="text-xs font-semibold text-red-600">Cancel</button></>}{event.status==='PUBLISHED'&&<><button onClick={()=>onCancel(event.id)} className="text-xs font-semibold text-red-600">Cancel</button><button onClick={()=>onComplete(event.id)} className="text-xs font-semibold text-emerald-700">Complete</button></>}</div>}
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
  const { profile } = useAuth()
  const { eventId } = useParams()
  const navigate = useNavigate()
  const [formOpen,setFormOpen]=useState(false)
  const [editId,setEditId]=useState(null)
  const [attendeeId,setAttendeeId]=useState(null)
  const [form,setForm]=useState({title:'',description:'',category:'OTHER',location:'',starts_at:'',ends_at:'',registration_deadline:'',capacity:'',target_roles:['STUDENT','FACULTY','STAFF']})
  const queryClient=useQueryClient()
  const events=useQuery({queryKey:['events'],queryFn:async()=> (await eventApi.list({limit:100})).data})
  const detail=useQuery({queryKey:['eventDetail',eventId],queryFn:async()=> (await eventApi.get(eventId)).data,enabled:Boolean(eventId)})
  const attendees=useQuery({queryKey:['eventAttendees',attendeeId],queryFn:async()=> (await eventApi.attendees(attendeeId,{limit:100})).data,enabled:Boolean(attendeeId)})
  const register=useMutation({mutationFn:(id)=>eventApi.register(id),onSuccess:(_,id)=>{queryClient.invalidateQueries({queryKey:['events']});queryClient.invalidateQueries({queryKey:['eventRegistration',id]});toast.success('Registration confirmed')},onError:(error)=>toast.error(getApiError(error))})
  const unregister=useMutation({mutationFn:(id)=>eventApi.unregister(id),onSuccess:(_,id)=>{queryClient.invalidateQueries({queryKey:['events']});queryClient.invalidateQueries({queryKey:['eventRegistration',id]});toast.success('Registration cancelled')},onError:(error)=>toast.error(getApiError(error))})
  const create=useMutation({mutationFn:(payload)=>eventApi.create(payload),onSuccess:()=>{queryClient.invalidateQueries({queryKey:['events']});setFormOpen(false);setEditId(null);toast.success('Event created')},onError:(error)=>toast.error(getApiError(error))})
  const update=useMutation({mutationFn:({id,payload})=>eventApi.update(id,payload),onSuccess:()=>{queryClient.invalidateQueries({queryKey:['events']});queryClient.invalidateQueries({queryKey:['eventDetail']});setFormOpen(false);setEditId(null);toast.success('Event updated')},onError:(error)=>toast.error(getApiError(error))})
  const publish=useMutation({mutationFn:(id)=>eventApi.publish(id),onSuccess:()=>{queryClient.invalidateQueries({queryKey:['events']});toast.success('Event published')},onError:(error)=>toast.error(getApiError(error))})
  const cancel=useMutation({mutationFn:(id)=>eventApi.cancel(id),onSuccess:()=>{queryClient.invalidateQueries({queryKey:['events']});toast.success('Event cancelled')},onError:(error)=>toast.error(getApiError(error))})
  const complete=useMutation({mutationFn:(id)=>eventApi.complete(id),onSuccess:()=>{queryClient.invalidateQueries({queryKey:['events']});toast.success('Event completed')},onError:(error)=>toast.error(getApiError(error))})
  const isManager=['ADMIN','FACULTY','STAFF'].includes(profile?.role)
  function startEdit(event){setEditId(event.id);setForm({title:event.title,description:event.description,category:event.category||'OTHER',location:event.location,starts_at:event.starts_at?.slice(0,16)||'',ends_at:event.ends_at?.slice(0,16)||'',registration_deadline:event.registration_deadline?.slice(0,16)||'',capacity:event.capacity?String(event.capacity):'',target_roles:event.target_roles||['STUDENT','FACULTY','STAFF']});setFormOpen(true)}
  function submit(event){event.preventDefault();const payload={...form,capacity:form.capacity?Number(form.capacity):null,starts_at:new Date(form.starts_at).toISOString(),ends_at:new Date(form.ends_at).toISOString(),registration_deadline:form.registration_deadline?new Date(form.registration_deadline).toISOString():null};if(editId)update.mutate({id:editId,payload});else create.mutate(payload)}
  return <div><div className="flex items-end justify-between"><div><p className="text-sm font-semibold text-indigo-600">Campus calendar</p><h1 className="mt-1 text-2xl font-bold md:text-3xl">Events</h1></div>{isManager&&<button onClick={()=>{setEditId(null);setForm({title:'',description:'',category:'OTHER',location:'',starts_at:'',ends_at:'',registration_deadline:'',capacity:'',target_roles:['STUDENT','FACULTY','STAFF']});setFormOpen(true)}} className="flex items-center gap-2 rounded-md bg-indigo-600 px-4 py-2.5 text-sm font-semibold text-white"><Plus size={17}/>Create event</button>}</div>{eventId&&<section className="mt-6 rounded-lg border border-slate-200 bg-white p-5"><div className="flex items-start justify-between gap-3"><div>{detail.isLoading?<p className="text-sm text-slate-500">Loading event...</p>:detail.isError?<p className="text-sm text-red-600">Event unavailable or unauthorized.</p>:<><p className="text-xs font-semibold text-indigo-600">{detail.data?.category} · {detail.data?.status}</p><h2 className="mt-1 text-xl font-bold">{detail.data?.title}</h2><p className="mt-2 text-sm text-slate-600">{detail.data?.description}</p></>}</div><button onClick={()=>navigate('/events')} className="text-sm font-semibold text-slate-500">Close</button></div></section>}{formOpen&&<form onSubmit={submit} className="mt-6 rounded-lg border border-slate-200 bg-white p-5"><div className="grid gap-4 md:grid-cols-2"><label className="text-sm font-semibold md:col-span-2">Title<input required minLength={3} value={form.title} onChange={e=>setForm({...form,title:e.target.value})} className="mt-1.5 h-10 w-full rounded-md border border-slate-300 px-3"/></label><label className="text-sm font-semibold md:col-span-2">Description<textarea required minLength={5} value={form.description} onChange={e=>setForm({...form,description:e.target.value})} className="mt-1.5 min-h-24 w-full rounded-md border border-slate-300 p-3"/></label><label className="text-sm font-semibold">Location<input required value={form.location} onChange={e=>setForm({...form,location:e.target.value})} className="mt-1.5 h-10 w-full rounded-md border border-slate-300 px-3"/></label><label className="text-sm font-semibold">Category<select value={form.category} onChange={e=>setForm({...form,category:e.target.value})} className="mt-1.5 h-10 w-full rounded-md border border-slate-300 px-3">{['ACADEMIC','CULTURAL','SPORTS','TECHNICAL','CAREER','SOCIAL','OTHER'].map(value=><option key={value}>{value}</option>)}</select></label><label className="text-sm font-semibold">Starts at<input required type="datetime-local" value={form.starts_at} onChange={e=>setForm({...form,starts_at:e.target.value})} className="mt-1.5 h-10 w-full rounded-md border border-slate-300 px-3"/></label><label className="text-sm font-semibold">Ends at<input required type="datetime-local" value={form.ends_at} onChange={e=>setForm({...form,ends_at:e.target.value})} className="mt-1.5 h-10 w-full rounded-md border border-slate-300 px-3"/></label><label className="text-sm font-semibold">Registration deadline<input type="datetime-local" value={form.registration_deadline} onChange={e=>setForm({...form,registration_deadline:e.target.value})} className="mt-1.5 h-10 w-full rounded-md border border-slate-300 px-3"/></label><label className="text-sm font-semibold">Capacity<input type="number" min="1" max="100000" value={form.capacity} onChange={e=>setForm({...form,capacity:e.target.value})} className="mt-1.5 h-10 w-full rounded-md border border-slate-300 px-3"/></label></div><div className="mt-5 flex justify-end gap-2"><button type="button" onClick={()=>setFormOpen(false)} className="rounded-md border border-slate-300 px-4 py-2 text-sm font-semibold">Cancel</button><button disabled={create.isPending||update.isPending} className="rounded-md bg-indigo-600 px-4 py-2 text-sm font-semibold text-white">{editId?'Save event':'Create event'}</button></div></form>} {attendeeId&&<section className="mt-6 rounded-lg border border-slate-200 bg-white p-5"><div className="flex items-center justify-between"><h2 className="font-bold">Event attendees</h2><button onClick={()=>setAttendeeId(null)} className="text-sm text-slate-500">Close</button></div>{attendees.isLoading?<p className="mt-3 text-sm text-slate-500">Loading attendees...</p>:attendees.isError?<p className="mt-3 text-sm text-red-600">Attendees unavailable.</p>:<div className="mt-3 space-y-2">{attendees.data?.map(attendee=><p key={attendee.user_id} className="rounded-md border border-slate-200 px-3 py-2 text-sm">{attendee.user_id}</p>)}{!attendees.data?.length&&<p className="text-sm text-slate-500">No registrations yet.</p>}</div>}</section>}<div className="mt-6 grid gap-4 md:grid-cols-2 xl:grid-cols-3">{events.data?.map(event=><EventCard key={event.id} event={event} onRegister={(id)=>register.mutate(id)} onUnregister={(id)=>unregister.mutate(id)} isRegistering={register.isPending} isUnregistering={unregister.isPending} isManager={isManager} onEdit={startEdit} onPublish={(id)=>publish.mutate(id)} onCancel={(id)=>cancel.mutate(id)} onComplete={(id)=>complete.mutate(id)} onAttendees={(id)=>setAttendeeId(id)} /> )}</div>{!events.isLoading&&!events.data?.length&&<div className="mt-6 rounded-lg border border-dashed border-slate-300 bg-white py-12 text-center text-sm text-slate-500">No events are available.</div>}</div>
}
