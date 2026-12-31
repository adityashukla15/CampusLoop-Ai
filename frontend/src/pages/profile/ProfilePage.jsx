import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { useAuth } from '../../context/useAuth'
import { getApiError } from '../../services/apiClient'
import { campusApi } from '../../services/services'

export default function ProfilePage() {
 const { profile, refreshProfile, updateProfile }=useAuth()
 const campus=useQuery({queryKey:['assignedCampus',profile?.campus_id],queryFn:async()=> (await campusApi.get(profile.campus_id)).data,enabled:Boolean(profile?.campus_id)})
 const [displayName,setDisplayName]=useState(profile?.display_name||'')
 const [department,setDepartment]=useState(profile?.department||'')
 const [year,setYear]=useState(profile?.year||'')
 const queryClient=useQueryClient()
 const mutation=useMutation({mutationFn:(payload)=>updateProfile(payload),onSuccess:async()=>{await refreshProfile();queryClient.invalidateQueries();toast.success('Profile updated')},onError:(error)=>toast.error(getApiError(error))})
 function submit(e){e.preventDefault();mutation.mutate({display_name:displayName||undefined,department:department||undefined,year:year?Number(year):undefined})}
 return <div className="max-w-2xl"><p className="text-sm font-semibold text-indigo-600">Account settings</p><h1 className="mt-1 text-2xl font-bold md:text-3xl">Profile</h1><div className="mt-6 rounded-lg border border-slate-200 bg-white p-5"><div className="flex items-center gap-4 border-b border-slate-100 pb-5"><span className="grid h-14 w-14 place-items-center rounded-full bg-indigo-100 text-lg font-bold text-indigo-700">{profile?.display_name?.[0]||profile?.email?.[0]||'U'}</span><div><p className="font-bold">{profile?.display_name||'Campus user'}</p><p className="text-sm text-slate-500">{profile?.email}</p><p className="mt-1 text-xs font-semibold text-indigo-600">{profile?.role} · {profile?.status}</p></div></div><form onSubmit={submit} className="mt-5 grid gap-4 md:grid-cols-2"><label className="text-sm font-semibold">Display name<input value={displayName} onChange={e=>setDisplayName(e.target.value)} className="mt-1.5 h-10 w-full rounded-md border border-slate-300 px-3"/></label><label className="text-sm font-semibold">Department<input value={department} onChange={e=>setDepartment(e.target.value)} className="mt-1.5 h-10 w-full rounded-md border border-slate-300 px-3"/></label><label className="text-sm font-semibold">Year<input type="number" min={1} max={10} value={year} onChange={e=>setYear(e.target.value)} className="mt-1.5 h-10 w-full rounded-md border border-slate-300 px-3"/></label><div className="md:col-span-2"><p className="text-xs text-slate-500">Campus: {profile?.campus_name||campus.data?.name||'Not assigned'}{profile?.campus_id&&!profile?.campus_name&&!campus.data?.name?` (${profile.campus_id})`:''}</p>{profile?.campus_id&&<p className="mt-1 text-xs text-slate-500">Status: {profile.campus_is_active?'Active':'Inactive'}</p>}</div><button disabled={mutation.isPending} className="rounded-md bg-indigo-600 px-4 py-2 text-sm font-semibold text-white md:w-fit">Save profile</button></form></div></div>
}
