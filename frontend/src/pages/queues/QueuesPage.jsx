import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Clock3, Pause, Play, RefreshCw, Users } from 'lucide-react'
import { toast } from 'sonner'
import { useAuth } from '../../context/useAuth'
import { queueApi } from '../../services/services'
import { getApiError } from '../../services/apiClient'

export default function QueuesPage() {
  const { profile } = useAuth()
  const queryClient = useQueryClient()
  const queues = useQuery({ queryKey: ['queues'], queryFn: async () => (await queueApi.list()).data, refetchInterval: 30_000 })
  const entries = useQuery({ queryKey: ['queueEntries'], queryFn: async () => (await queueApi.entries()).data, enabled: profile?.role === 'STUDENT', refetchInterval: 15_000 })

  const pauseMutation = useMutation({ mutationFn: ({ id, paused }) => queueApi.pause(id, paused), onSuccess: () => { queryClient.invalidateQueries({ queryKey: ['queues'] }); toast.success('Queue status updated') }, onError: (error) => toast.error(getApiError(error)) })
  const cancelMutation = useMutation({ mutationFn: (id) => queueApi.cancelEntry(id), onSuccess: () => { queryClient.invalidateQueries({ queryKey: ['queueEntries'] }); toast.success('Queue entry cancelled') }, onError: (error) => toast.error(getApiError(error)) })

  return (
    <div><div className="flex items-end justify-between"><div><p className="text-sm font-semibold text-indigo-600">Queue operations</p><h1 className="mt-1 text-2xl font-bold md:text-3xl">Campus queues</h1></div><button onClick={() => queues.refetch()} className="grid h-9 w-9 place-items-center rounded-md border border-slate-200 bg-white text-slate-500"><RefreshCw size={16}/></button></div>
      {profile?.role === 'STUDENT' && <section className="mt-6 rounded-lg border border-slate-200 bg-white"><div className="border-b border-slate-100 px-5 py-4"><h2 className="font-bold">My active entries</h2></div>{entries.data?.length ? <div className="divide-y divide-slate-100">{entries.data.map((entry)=><div key={entry.id} className="flex flex-wrap items-center justify-between gap-4 px-5 py-4"><div><p className="font-bold">Token #{entry.token_number}</p><p className="mt-1 text-sm text-slate-500">Status: {entry.status} · Estimated wait: {entry.estimated_wait_minutes} min</p></div>{entry.status==='WAITING'&&<button onClick={()=>cancelMutation.mutate(entry.id)} className="rounded-md border border-red-200 px-3 py-2 text-sm font-semibold text-red-600">Cancel entry</button>}</div>)}</div>:<p className="px-5 py-8 text-sm text-slate-500">You have no active queue entries.</p>} </section>}
      <div className="mt-6 grid gap-4 md:grid-cols-2">{queues.data?.map((queue)=><article key={queue.id} className="rounded-lg border border-slate-200 bg-white p-5"><div className="flex items-start justify-between gap-3"><div><div className="flex items-center gap-2"><span className="grid h-9 w-9 place-items-center rounded-md bg-indigo-50 text-indigo-600"><Users size={17}/></span><h2 className="font-bold">{queue.name}</h2></div><p className="mt-3 min-h-10 text-sm text-slate-500">{queue.description || 'No description provided.'}</p></div><span className={`rounded-full px-2.5 py-1 text-xs font-semibold ${queue.is_active ? 'bg-emerald-50 text-emerald-700' : 'bg-slate-100 text-slate-600'}`}>{queue.is_paused?'Paused':queue.is_active?'Active':'Inactive'}</span></div><div className="mt-5 grid grid-cols-2 gap-3 border-t border-slate-100 pt-4"><div><p className="text-xs text-slate-500">Service time</p><p className="mt-1 font-semibold"><Clock3 size={14} className="mr-1 inline" />{queue.estimated_service_minutes} min</p></div><div><p className="text-xs text-slate-500">Capacity</p><p className="mt-1 font-semibold">{queue.max_capacity ?? 'Unbounded'}</p></div></div>{(profile?.role==='STAFF'||profile?.role==='ADMIN')&&<button onClick={()=>pauseMutation.mutate({id:queue.id,paused:!queue.is_paused})} className="mt-4 flex w-full items-center justify-center gap-2 rounded-md border border-slate-200 py-2 text-sm font-semibold hover:bg-slate-50">{queue.is_paused?<><Play size={15}/>Resume queue</>:<><Pause size={15}/>Pause queue</>}</button>} </article>)}</div>
      {!queues.isLoading&&!queues.data?.length&&<div className="mt-6 rounded-lg border border-dashed border-slate-300 bg-white py-12 text-center text-sm text-slate-500">No queues are available for this campus.</div>}
      {profile?.role==='STUDENT'&&<p className="mt-5 rounded-md border border-slate-200 bg-slate-100 px-4 py-3 text-sm text-slate-600">Joining a queue requires a public backend join endpoint, which is not currently exposed. Existing entries can be viewed and cancelled here.</p>}
    </div>
  )
}
