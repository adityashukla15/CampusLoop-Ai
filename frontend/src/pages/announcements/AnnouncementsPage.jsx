import { useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Megaphone, Plus } from 'lucide-react'
import { toast } from 'sonner'
import { useAuth } from '../../context/useAuth'
import { announcementApi } from '../../services/services'
import { getApiError } from '../../services/apiClient'

const announcementCategories = [
  'GENERAL',
  'ACADEMIC',
  'EXAMINATION',
  'PLACEMENT',
  'HOLIDAY',
  'EMERGENCY',
  'OTHER',
  'EXAM',
  'EVENT',
  'SAFETY',
  'MAINTENANCE',
]

function toLocalDateTime(value) {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return ''
  return new Date(date.getTime() - date.getTimezoneOffset() * 60_000)
    .toISOString()
    .slice(0, 16)
}

export default function AnnouncementsPage() {
  const { profile } = useAuth()
  const { announcementId } = useParams()
  const navigate = useNavigate()
  const [formOpen,setFormOpen]=useState(false)
  const [editId,setEditId]=useState(null)
  const [categoryFilter,setCategoryFilter]=useState('')
  const [statusFilter,setStatusFilter]=useState('')
  const [form,setForm]=useState({title:'',body:'',category:'GENERAL',priority:'NORMAL',target_roles:['STUDENT','FACULTY','STAFF'],expires_at:''})
  const queryClient=useQueryClient()
  const query=useQuery({queryKey:['announcements'],queryFn:async()=> (await announcementApi.list({limit:100})).data})
  const detail=useQuery({queryKey:['announcementDetail',announcementId],queryFn:async()=> (await announcementApi.get(announcementId)).data,enabled:Boolean(announcementId)})
  const create=useMutation({mutationFn:(payload)=>announcementApi.create(payload),onSuccess:()=>{queryClient.invalidateQueries({queryKey:['announcements']});setFormOpen(false);setEditId(null);setForm({title:'',body:'',category:'GENERAL',priority:'NORMAL',target_roles:['STUDENT','FACULTY','STAFF'],expires_at:''});toast.success('Announcement created')},onError:(error)=>toast.error(getApiError(error))})
  const publish=useMutation({mutationFn:(id)=>announcementApi.publish(id),onSuccess:()=>{queryClient.invalidateQueries({queryKey:['announcements']});queryClient.invalidateQueries({queryKey:['announcementDetail']});toast.success('Announcement published')},onError:(error)=>toast.error(getApiError(error))})
  const archive=useMutation({mutationFn:(id)=>announcementApi.archive(id),onSuccess:()=>{queryClient.invalidateQueries({queryKey:['announcements']});queryClient.invalidateQueries({queryKey:['announcementDetail']});toast.success('Announcement archived')},onError:(error)=>toast.error(getApiError(error))})
  const update=useMutation({mutationFn:({id,payload})=>announcementApi.update(id,payload),onSuccess:()=>{queryClient.invalidateQueries({queryKey:['announcements']});queryClient.invalidateQueries({queryKey:['announcementDetail']});setFormOpen(false);setEditId(null);toast.success('Draft updated')},onError:(error)=>toast.error(getApiError(error))})
  const isManager=['ADMIN','FACULTY','STAFF'].includes(profile?.role)
  function submit(e){e.preventDefault();const payload={...form};if(!payload.expires_at)delete payload.expires_at;else payload.expires_at=new Date(payload.expires_at).toISOString();if(editId)update.mutate({id:editId,payload});else create.mutate(payload)}
  function startEdit(item){setEditId(item.id);setForm({title:item.title,body:item.body,category:item.category,priority:item.priority,target_roles:item.target_roles,expires_at:item.expires_at?toLocalDateTime(item.expires_at):''});setFormOpen(true)}
  return <div><div className="flex items-end justify-between"><div><p className="text-sm font-semibold text-indigo-600">Campus updates</p><h1 className="mt-1 text-2xl font-bold md:text-3xl">Announcements</h1></div>{isManager&&<button onClick={()=>setFormOpen(true)} className="flex items-center gap-2 rounded-md bg-indigo-600 px-4 py-2.5 text-sm font-semibold text-white"><Plus size={17}/>Create</button>}</div>
  <div className="mt-6 flex flex-wrap gap-2"><select aria-label="Announcement category filter" value={categoryFilter} onChange={event=>setCategoryFilter(event.target.value)} className="h-10 rounded-md border border-slate-200 bg-white px-3 text-sm"><option value="">All categories</option>{announcementCategories.map(value=><option key={value}>{value}</option>)}</select><select aria-label="Announcement status filter" value={statusFilter} onChange={event=>setStatusFilter(event.target.value)} className="h-10 rounded-md border border-slate-200 bg-white px-3 text-sm"><option value="">All statuses</option>{['DRAFT','PUBLISHED','ARCHIVED'].map(value=><option key={value}>{value}</option>)}</select></div>{announcementId&&<section className="mt-6 rounded-lg border border-slate-200 bg-white p-5"><div className="flex items-start justify-between gap-3"><div>{detail.isLoading?<p className="text-sm text-slate-500">Loading announcement...</p>:detail.isError?<p className="text-sm text-red-600">Announcement unavailable or unauthorized.</p>:<><p className="text-xs font-semibold text-indigo-600">{detail.data?.category} · {detail.data?.status}</p><h2 className="mt-1 text-xl font-bold">{detail.data?.title}</h2><p className="mt-2 text-sm leading-6 text-slate-600">{detail.data?.body}</p></>}</div><button onClick={()=>navigate('/announcements')} className="text-sm font-semibold text-slate-500">Close</button></div></section>}
  {formOpen&&<form onSubmit={submit} className="mt-6 rounded-lg border border-slate-200 bg-white p-5"><div className="grid gap-4 md:grid-cols-2"><label className="text-sm font-semibold md:col-span-2">Title<input required minLength={3} value={form.title} onChange={e=>setForm({...form,title:e.target.value})} className="mt-1.5 h-10 w-full rounded-md border border-slate-300 px-3"/></label><label className="text-sm font-semibold md:col-span-2">Body<textarea required minLength={5} value={form.body} onChange={e=>setForm({...form,body:e.target.value})} className="mt-1.5 min-h-28 w-full rounded-md border border-slate-300 p-3"/></label><label className="text-sm font-semibold">Category<select value={form.category} onChange={e=>setForm({...form,category:e.target.value})} className="mt-1.5 h-10 w-full rounded-md border border-slate-300 px-3">{announcementCategories.map(v=><option key={v}>{v}</option>)}</select></label><label className="text-sm font-semibold">Priority<select value={form.priority} onChange={e=>setForm({...form,priority:e.target.value})} className="mt-1.5 h-10 w-full rounded-md border border-slate-300 px-3">{['LOW','NORMAL','HIGH','URGENT'].map(v=><option key={v}>{v}</option>)}</select></label><label className="text-sm font-semibold">Expires at <span className="text-slate-400">(optional)</span><input type="datetime-local" value={form.expires_at} onChange={e=>setForm({...form,expires_at:e.target.value})} className="mt-1.5 h-10 w-full rounded-md border border-slate-300 px-3"/></label></div><div className="mt-5 flex justify-end gap-2"><button type="button" onClick={()=>setFormOpen(false)} className="rounded-md border border-slate-300 px-4 py-2 text-sm font-semibold">Cancel</button><button disabled={create.isPending||update.isPending} className="rounded-md bg-indigo-600 px-4 py-2 text-sm font-semibold text-white">{editId?(update.isPending?'Saving...':'Save draft'):(create.isPending?'Creating...':'Create')}</button></div></form>}
  <div className="mt-6 space-y-3">{query.data?.filter(item=>(!categoryFilter||item.category===categoryFilter)&&(!statusFilter||item.status===statusFilter)).map(item=><article key={item.id} className="rounded-lg border border-slate-200 bg-white p-5"><div className="flex items-start gap-3"><span className="grid h-9 w-9 shrink-0 place-items-center rounded-md bg-indigo-50 text-indigo-600"><Megaphone size={17}/></span><div className="min-w-0 flex-1"><div className="flex flex-wrap items-center justify-between gap-2"><button type="button" onClick={()=>navigate(`/announcements/${item.id}`)} className="text-left font-bold hover:text-indigo-600">{item.title}</button><span className="rounded-full bg-slate-100 px-2 py-1 text-xs font-semibold text-slate-600">{item.status}</span></div><p className="mt-2 text-sm leading-6 text-slate-600">{item.body}</p><div className="mt-3 flex items-center justify-between"><span className="text-xs text-slate-400">{item.category} · {item.priority}</span>{isManager&&item.status==='DRAFT'&&<span className="flex gap-3"><button onClick={()=>startEdit(item)} className="text-sm font-semibold text-slate-600">Edit draft</button><button onClick={()=>publish.mutate(item.id)} className="text-sm font-semibold text-indigo-600">Publish</button></span>}{isManager&&item.status==='PUBLISHED'&&<button onClick={()=>archive.mutate(item.id)} className="text-sm font-semibold text-red-600">Archive</button>}</div></div></div></article>)}</div>{!query.isLoading&&!query.data?.length&&<div className="mt-6 rounded-lg border border-dashed border-slate-300 bg-white py-12 text-center text-sm text-slate-500">No announcements are available.</div>}</div>
}
