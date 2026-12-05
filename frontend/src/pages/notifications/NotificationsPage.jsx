import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Bell, CheckCheck } from 'lucide-react'
import { toast } from 'sonner'
import { notificationApi } from '../../services/services'
import { getApiError } from '../../services/apiClient'

export default function NotificationsPage() {
 const queryClient=useQueryClient()
 const list=useQuery({queryKey:['notifications'],queryFn:async()=> (await notificationApi.list()).data,refetchInterval:30_000})
 const markAll=useMutation({mutationFn:()=>notificationApi.markAllRead(),onSuccess:()=>{queryClient.invalidateQueries({queryKey:['notifications']});toast.success('Notifications marked as read')},onError:(error)=>toast.error(getApiError(error))})
 const mark=useMutation({mutationFn:(id)=>notificationApi.markRead(id),onSuccess:()=>queryClient.invalidateQueries({queryKey:['notifications']}),onError:(error)=>toast.error(getApiError(error))})
 return <div><div className="flex items-end justify-between"><div><p className="text-sm font-semibold text-indigo-600">Updates</p><h1 className="mt-1 text-2xl font-bold md:text-3xl">Notifications</h1></div>{list.data?.unread_count>0&&<button onClick={()=>markAll.mutate()} className="flex items-center gap-2 rounded-md border border-slate-200 bg-white px-3 py-2 text-sm font-semibold"><CheckCheck size={16}/>Mark all read</button>}</div><div className="mt-6 overflow-hidden rounded-lg border border-slate-200 bg-white">{list.data?.items?.map(item=><button key={item.id} onClick={()=>!item.is_read&&mark.mutate(item.id)} className={`flex w-full gap-3 border-b border-slate-100 px-5 py-4 text-left last:border-0 ${item.is_read?'':'bg-indigo-50/50'}`}><span className="grid h-9 w-9 shrink-0 place-items-center rounded-md bg-white text-indigo-600 shadow-sm"><Bell size={16}/></span><span className="min-w-0 flex-1"><span className="flex justify-between gap-3"><span className="font-semibold">{item.title}</span>{!item.is_read&&<span className="h-2 w-2 shrink-0 rounded-full bg-indigo-600"/>}</span><span className="mt-1 block text-sm text-slate-600">{item.body}</span><span className="mt-2 block text-xs text-slate-400">{item.type.replaceAll('_',' ')} · {new Date(item.created_at).toLocaleString()}</span></span></button>)}</div>{!list.isLoading&&!list.data?.items?.length&&<div className="mt-6 rounded-lg border border-dashed border-slate-300 bg-white py-12 text-center text-sm text-slate-500">No notifications yet.</div>}</div>
}
