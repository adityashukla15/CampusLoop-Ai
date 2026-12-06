import { useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { MapPin, PackageSearch, Plus, Search, Upload, X } from 'lucide-react'
import { toast } from 'sonner'
import { lostFoundApi } from '../../services/services'
import { getApiError } from '../../services/apiClient'
import { useAuth } from '../../context/useAuth'

const categories = ['ELECTRONICS','CLOTHING','BOOKS','ACCESSORIES','DOCUMENTS','KEYS','BAGS','WATER_BOTTLES','OTHER']

function LostFoundImages({ reportId, reportTitle, canManage, onRemove }) {
  const imageQuery = useQuery({
    queryKey: ['lostFoundImages', reportId],
    queryFn: async () => (await lostFoundApi.images(reportId)).data.items,
    enabled: Boolean(reportId),
  })
  const refreshAttempts = useRef(new Set())
  const [failedImages, setFailedImages] = useState(new Set())
  const [refreshingImages, setRefreshingImages] = useState(new Set())

  async function refreshAfterImageError(image) {
    if (refreshAttempts.current.has(image.image_id)) {
      setFailedImages((previous) => new Set(previous).add(image.image_id))
      return
    }

    refreshAttempts.current.add(image.image_id)
    setRefreshingImages((previous) => new Set(previous).add(image.image_id))
    const result = await imageQuery.refetch()
    const refreshedImage = result.data?.find(
      (candidate) => candidate.image_id === image.image_id,
    )
    setRefreshingImages((previous) => {
      const next = new Set(previous)
      next.delete(image.image_id)
      return next
    })
    if (
      result.isError
      || !refreshedImage?.signed_url
      || refreshedImage.signed_url === image.signed_url
    ) {
      setFailedImages((previous) => new Set(previous).add(image.image_id))
    }
  }

  if (imageQuery.isLoading) {
    return <p className="mt-3 text-sm text-slate-500">Loading images...</p>
  }
  if (imageQuery.isError) {
    return <p className="mt-3 text-sm text-red-600">Unable to load report images.</p>
  }
  if (!imageQuery.data?.length) {
    return <p className="mt-3 text-sm text-slate-500">No images attached to this report.</p>
  }

  return (
    <div className="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-3">
      {imageQuery.data.map((image) => (
        <div
          key={image.image_id}
          className="relative overflow-hidden rounded-md border border-slate-200"
        >
          {failedImages.has(image.image_id) ? (
            <div
              role="img"
              aria-label={`${reportTitle} image unavailable`}
              className="grid h-28 place-items-center text-sm text-slate-500"
            >
              Image unavailable
            </div>
          ) : (
            <img
              src={image.signed_url}
              alt={reportTitle}
              className="h-28 w-full object-cover"
              onError={() => refreshAfterImageError(image)}
            />
          )}
          {refreshingImages.has(image.image_id) && (
            <span className="absolute inset-x-0 bottom-0 bg-white/90 p-1 text-center text-xs">
              Refreshing image...
            </span>
          )}
          {canManage && (
            <button
              aria-label="Remove image"
              onClick={() => onRemove(image.image_id)}
              className="absolute right-2 top-2 grid h-7 w-7 place-items-center rounded-md bg-white text-red-600 shadow"
            >
              <X size={14} />
            </button>
          )}
        </div>
      ))}
    </div>
  )
}

export default function LostFoundPage() {
  const { profile } = useAuth()
  const [showForm, setShowForm] = useState(false)
  const [search, setSearch] = useState('')
  const [reportType, setReportType] = useState('')
  const [categoryFilter, setCategoryFilter] = useState('')
  const [statusFilter, setStatusFilter] = useState('')
  const [selectedId, setSelectedId] = useState(null)
  const [claimMessage, setClaimMessage] = useState('')
  const [uploadProgress,setUploadProgress]=useState(0)
  const [form, setForm] = useState({ report_type:'LOST', item_title:'', description:'', category:'OTHER', location:'', lost_found_date:new Date().toISOString().slice(0,10), item_characteristics:{} })
  const queryClient = useQueryClient()
  const reports = useQuery({ queryKey:['lostFound',search,reportType,categoryFilter,statusFilter], queryFn:async()=> (await lostFoundApi.list({search:search||undefined,report_type:reportType||undefined,category:categoryFilter||undefined,status:statusFilter||undefined})).data })
  const detail = useQuery({ queryKey:['lostFoundDetail',selectedId], queryFn:async()=> (await lostFoundApi.get(selectedId)).data, enabled:Boolean(selectedId) })
  const matches = useQuery({ queryKey:['lostFoundMatches',selectedId], queryFn:async()=> (await lostFoundApi.matches(selectedId)).data, enabled:Boolean(selectedId) })
  const claims = useQuery({ queryKey:['lostFoundClaims',selectedId], queryFn:async()=> (await lostFoundApi.claims(selectedId)).data, enabled:Boolean(selectedId) })
  const createMutation = useMutation({mutationFn:(payload)=>lostFoundApi.create(payload),onSuccess:(response)=>{queryClient.invalidateQueries({queryKey:['lostFound']});setShowForm(false);setSelectedId(response.data.id);setForm({ report_type:'LOST',item_title:'',description:'',category:'OTHER',location:'',lost_found_date:new Date().toISOString().slice(0,10),item_characteristics:{} });toast.success('Report created')},onError:(error)=>toast.error(getApiError(error))})
  const claimMutation = useMutation({mutationFn:(payload)=>lostFoundApi.claim(selectedId,payload),onSuccess:()=>{setClaimMessage('');queryClient.invalidateQueries({queryKey:['lostFoundClaims',selectedId]});queryClient.invalidateQueries({queryKey:['lostFoundDetail',selectedId]});toast.success('Claim submitted')},onError:(error)=>toast.error(getApiError(error))})
  const reviewMutation = useMutation({mutationFn:({claimId,payload})=>lostFoundApi.reviewClaim(claimId,payload),onSuccess:()=>{queryClient.invalidateQueries({queryKey:['lostFoundClaims',selectedId]});queryClient.invalidateQueries({queryKey:['lostFoundDetail',selectedId]});queryClient.invalidateQueries({queryKey:['lostFound']});toast.success('Claim reviewed')},onError:(error)=>toast.error(getApiError(error))})
  const cancelClaimMutation = useMutation({mutationFn:(claimId)=>lostFoundApi.cancelClaim(claimId),onSuccess:()=>{queryClient.invalidateQueries({queryKey:['lostFoundClaims',selectedId]});queryClient.invalidateQueries({queryKey:['lostFoundDetail',selectedId]});toast.success('Claim cancelled')},onError:(error)=>toast.error(getApiError(error))})
  const uploadMutation = useMutation({mutationFn:(file)=>lostFoundApi.uploadImage(selectedId,file,(event)=>setUploadProgress(event.total?Math.round((event.loaded/event.total)*100):0)),onSuccess:()=>{setUploadProgress(100);queryClient.invalidateQueries({queryKey:['lostFoundImages',selectedId]});queryClient.invalidateQueries({queryKey:['lostFoundDetail',selectedId]});queryClient.invalidateQueries({queryKey:['lostFound']});toast.success('Image uploaded')},onError:(error)=>{setUploadProgress(0);toast.error(getApiError(error))}})
  const deleteImageMutation = useMutation({mutationFn:(imageId)=>lostFoundApi.deleteImage(selectedId,imageId),onSuccess:()=>{queryClient.invalidateQueries({queryKey:['lostFoundImages',selectedId]});queryClient.invalidateQueries({queryKey:['lostFoundDetail',selectedId]});queryClient.invalidateQueries({queryKey:['lostFound']});toast.success('Image removed')},onError:(error)=>toast.error(getApiError(error))})
  const closeMutation = useMutation({mutationFn:()=>lostFoundApi.close(selectedId),onSuccess:()=>{queryClient.invalidateQueries({queryKey:['lostFound']});queryClient.invalidateQueries({queryKey:['lostFoundDetail',selectedId]});toast.success('Report resolved')},onError:(error)=>toast.error(getApiError(error))})

  function submit(event){event.preventDefault();createMutation.mutate(form)}

  return <div><div className="flex items-end justify-between gap-3"><div><p className="text-sm font-semibold text-indigo-600">Campus reports</p><h1 className="mt-1 text-2xl font-bold md:text-3xl">Lost & Found</h1></div><button onClick={()=>setShowForm(true)} className="flex items-center gap-2 rounded-md bg-indigo-600 px-4 py-2.5 text-sm font-semibold text-white"><Plus size={17}/>New report</button></div>
    <div className="mt-6 flex flex-wrap items-center gap-2"><div className="flex min-w-52 flex-1 items-center gap-2 rounded-md border border-slate-200 bg-white px-3"><Search size={17} className="text-slate-400"/><input value={search} onChange={(e)=>setSearch(e.target.value)} placeholder="Search reports" className="h-11 w-full outline-none"/></div><select aria-label="Report type filter" value={reportType} onChange={(e)=>setReportType(e.target.value)} className="h-11 rounded-md border border-slate-200 bg-white px-3 text-sm"><option value="">All types</option><option value="LOST">Lost</option><option value="FOUND">Found</option></select><select aria-label="Category filter" value={categoryFilter} onChange={(e)=>setCategoryFilter(e.target.value)} className="h-11 rounded-md border border-slate-200 bg-white px-3 text-sm"><option value="">All categories</option>{categories.map(category=><option key={category}>{category}</option>)}</select><select aria-label="Status filter" value={statusFilter} onChange={(e)=>setStatusFilter(e.target.value)} className="h-11 rounded-md border border-slate-200 bg-white px-3 text-sm"><option value="">All statuses</option>{['OPEN','MATCHED','CLAIM_PENDING','RESOLVED','CLOSED'].map(status=><option key={status}>{status}</option>)}</select></div>
    {showForm&&<form onSubmit={submit} className="mt-6 rounded-lg border border-slate-200 bg-white p-5"><div className="grid gap-4 md:grid-cols-2"><label className="text-sm font-semibold">Report type<select value={form.report_type} onChange={(e)=>setForm({...form,report_type:e.target.value})} className="mt-1.5 h-10 w-full rounded-md border border-slate-300 px-3"><option value="LOST">Lost</option><option value="FOUND">Found</option></select></label><label className="text-sm font-semibold">Category<select value={form.category} onChange={(e)=>setForm({...form,category:e.target.value})} className="mt-1.5 h-10 w-full rounded-md border border-slate-300 px-3">{categories.map(c=><option key={c}>{c}</option>)}</select></label><label className="text-sm font-semibold md:col-span-2">Item title<input required maxLength={150} value={form.item_title} onChange={(e)=>setForm({...form,item_title:e.target.value})} className="mt-1.5 h-10 w-full rounded-md border border-slate-300 px-3"/></label><label className="text-sm font-semibold md:col-span-2">Description<textarea required maxLength={2000} value={form.description} onChange={(e)=>setForm({...form,description:e.target.value})} className="mt-1.5 min-h-24 w-full rounded-md border border-slate-300 p-3"/></label><label className="text-sm font-semibold">Location<input required value={form.location} onChange={(e)=>setForm({...form,location:e.target.value})} className="mt-1.5 h-10 w-full rounded-md border border-slate-300 px-3"/></label><label className="text-sm font-semibold">Date<input required type="date" max={new Date().toISOString().slice(0,10)} value={form.lost_found_date} onChange={(e)=>setForm({...form,lost_found_date:e.target.value})} className="mt-1.5 h-10 w-full rounded-md border border-slate-300 px-3"/></label></div><div className="mt-5 flex justify-end gap-2"><button type="button" onClick={()=>setShowForm(false)} className="rounded-md border border-slate-300 px-4 py-2 text-sm font-semibold">Cancel</button><button disabled={createMutation.isPending} className="rounded-md bg-indigo-600 px-4 py-2 text-sm font-semibold text-white">{createMutation.isPending?'Creating...':'Create report'}</button></div></form>}
    {selectedId && (
      <section className="mt-6 rounded-lg border border-slate-200 bg-white p-5">
        <div className="flex items-start justify-between gap-3">
          <div>
            {detail.isLoading ? (
              <p className="text-sm text-slate-500">Loading report details...</p>
            ) : detail.isError ? (
              <p className="text-sm text-red-600">Unable to load report details.</p>
            ) : (
              <>
                <p className="text-xs font-semibold text-indigo-600">
                  {detail.data?.report_type} · {detail.data?.status}
                </p>
                <h2 className="mt-1 text-xl font-bold">{detail.data?.item_title}</h2>
                <p className="mt-2 max-w-3xl text-sm leading-6 text-slate-600">
                  {detail.data?.description}
                </p>
                <p className="mt-3 text-xs text-slate-500">
                  {detail.data?.location} · {detail.data?.lost_found_date}
                </p>
              </>
            )}
          </div>
          <button
            aria-label="Close report details"
            onClick={() => setSelectedId(null)}
            className="grid h-9 w-9 place-items-center rounded-md border border-slate-200"
          >
            <X size={16} />
          </button>
        </div>
        {detail.data && (
          <div className="mt-5 grid gap-5 lg:grid-cols-2">
            <div>
              <h3 className="font-bold">Images</h3>
              <LostFoundImages
                key={selectedId}
                reportId={selectedId}
                reportTitle={detail.data.item_title}
                canManage={
                  detail.data.reporter_uid === profile?.uid
                  || ['STAFF', 'ADMIN'].includes(profile?.role)
                }
                onRemove={(imageId) => deleteImageMutation.mutate(imageId)}
              />
              {(detail.data.reporter_uid === profile?.uid
                || ['STAFF', 'ADMIN'].includes(profile?.role)) && (
                <label className="mt-3 flex cursor-pointer items-center gap-2 text-sm font-semibold text-indigo-600">
                  <Upload size={16} />
                  {uploadMutation.isPending
                    ? `Uploading ${uploadProgress}%`
                    : 'Upload image'}
                  <input
                    type="file"
                    accept="image/jpeg,image/png,image/webp,image/gif"
                    disabled={uploadMutation.isPending}
                    className="sr-only"
                    onChange={(event) => {
                      const file = event.target.files?.[0]
                      event.target.value = ''
                      if (file) {
                        if (!['image/jpeg', 'image/png', 'image/webp', 'image/gif'].includes(file.type)) {
                          toast.error('Choose a JPEG, PNG, WebP, or GIF image')
                          return
                        }
                        if (file.size > 5 * 1024 * 1024) {
                          toast.error('Image must be 5 MB or smaller')
                          return
                        }
                        setUploadProgress(0)
                        uploadMutation.mutate(file)
                      }
                    }}
                  />
                </label>
              )}
            </div>
            <div>
              <h3 className="font-bold">Possible matches</h3>
              {matches.isLoading ? (
                <p className="mt-2 text-sm text-slate-500">Checking matches...</p>
              ) : matches.isError ? (
                <p className="mt-2 text-sm text-red-600">Matches unavailable.</p>
              ) : (
                <div className="mt-3 space-y-2">
                  {matches.data?.map((match) => (
                    <div
                      key={match.candidate_report_id}
                      className="rounded-md border border-slate-200 p-3"
                    >
                      <div className="flex justify-between gap-3">
                        <span className="text-sm font-semibold">
                          {Math.round(match.confidence_score * 100)}% confidence
                        </span>
                        <span className="text-xs text-slate-500">
                          {match.candidate_report_id}
                        </span>
                      </div>
                      <p className="mt-1 text-xs text-slate-500">{match.explanation}</p>
                    </div>
                  ))}
                  {!matches.data?.length && (
                    <p className="text-sm text-slate-500">No potential matches found.</p>
                  )}
                </div>
              )}
            </div>
          </div>
        )}
        <div className="mt-5 grid gap-5 lg:grid-cols-2">
          <div>
            <h3 className="font-bold">Claims</h3>
            {claims.isLoading ? (
              <p className="mt-2 text-sm text-slate-500">Loading claims...</p>
            ) : claims.isError ? (
              <p className="mt-2 text-sm text-slate-500">
                Claims are not available for this report.
              </p>
            ) : (
              <div className="mt-3 space-y-2">
                {claims.data?.map((claim) => (
                  <div key={claim.id} className="rounded-md border border-slate-200 p-3">
                    <div className="flex items-center justify-between gap-3">
                      <span className="text-sm font-semibold">{claim.status}</span>
                      {claim.claimant_uid === profile?.uid && claim.status === 'PENDING' && (
                        <button
                          onClick={() => cancelClaimMutation.mutate(claim.id)}
                          className="text-xs font-semibold text-red-600"
                        >
                          Cancel claim
                        </button>
                      )}
                    </div>
                    <p className="mt-1 text-sm text-slate-600">{claim.message}</p>
                    {['STAFF', 'ADMIN'].includes(profile?.role) && claim.status === 'PENDING' && (
                      <div className="mt-3 flex gap-2">
                        <button
                          onClick={() => reviewMutation.mutate({
                            claimId: claim.id,
                            payload: { decision: 'APPROVED' },
                          })}
                          className="rounded-md bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white"
                        >
                          Approve
                        </button>
                        <button
                          onClick={() => reviewMutation.mutate({
                            claimId: claim.id,
                            payload: { decision: 'REJECTED' },
                          })}
                          className="rounded-md border border-red-200 px-3 py-1.5 text-xs font-semibold text-red-600"
                        >
                          Reject
                        </button>
                        <button
                          onClick={() => reviewMutation.mutate({
                            claimId: claim.id,
                            payload: { decision: 'DISPUTED' },
                          })}
                          className="rounded-md border border-slate-300 px-3 py-1.5 text-xs font-semibold"
                        >
                          Dispute
                        </button>
                      </div>
                    )}
                  </div>
                ))}
                {!claims.data?.length && (
                  <p className="text-sm text-slate-500">No claims submitted.</p>
                )}
              </div>
            )}
          </div>
          {detail.data?.report_type === 'FOUND'
            && detail.data.reporter_uid !== profile?.uid
            && !['RESOLVED', 'CLOSED'].includes(detail.data.status) && (
              <form
                onSubmit={(event) => {
                  event.preventDefault()
                  claimMutation.mutate({ message: claimMessage, evidence: {} })
                }}
                className="rounded-md border border-slate-200 p-4"
              >
                <h3 className="font-bold">Submit a claim</h3>
                <label className="mt-3 block text-sm font-semibold">
                  Claim description
                  <textarea
                    required
                    minLength={1}
                    maxLength={1000}
                    value={claimMessage}
                    onChange={(event) => setClaimMessage(event.target.value)}
                    className="mt-1.5 min-h-24 w-full rounded-md border border-slate-300 p-3"
                  />
                </label>
                <button
                  disabled={claimMutation.isPending || !claimMessage.trim()}
                  className="mt-3 rounded-md bg-indigo-600 px-4 py-2 text-sm font-semibold text-white disabled:opacity-60"
                >
                  {claimMutation.isPending ? 'Submitting...' : 'Submit claim'}
                </button>
              </form>
            )}
        </div>
        {detail.data
          && (detail.data.reporter_uid === profile?.uid
            || ['STAFF', 'ADMIN'].includes(profile?.role))
          && !['RESOLVED', 'CLOSED'].includes(detail.data.status) && (
            <button
              onClick={() => closeMutation.mutate()}
              disabled={closeMutation.isPending}
              className="mt-5 rounded-md border border-slate-300 px-4 py-2 text-sm font-semibold"
            >
              Resolve report
            </button>
          )}
      </section>
    )}
    <div className="mt-6 grid gap-4 md:grid-cols-2 xl:grid-cols-3">{reports.data?.map(report=><button type="button" key={report.id} onClick={()=>setSelectedId(report.id)} className="overflow-hidden rounded-lg border border-slate-200 bg-white text-left hover:border-indigo-300"><div className="grid h-36 place-items-center bg-slate-100 text-slate-400">{report.images?.[0]?.signed_url?<img src={report.images[0].signed_url} alt={report.item_title} className="h-full w-full object-cover"/>:<PackageSearch size={30}/>}</div><div className="p-5"><div className="flex items-center justify-between gap-2"><span className={`rounded-full px-2 py-1 text-xs font-bold ${report.report_type==='LOST'?'bg-amber-50 text-amber-700':'bg-emerald-50 text-emerald-700'}`}>{report.report_type}</span><span className="text-xs text-slate-500">{report.status}</span></div><h2 className="mt-3 font-bold">{report.item_title}</h2><p className="mt-1 line-clamp-2 text-sm text-slate-500">{report.description}</p><div className="mt-4 flex items-center gap-1 text-xs text-slate-500"><MapPin size={13}/>{report.location}</div></div></button>)}</div>
    {!reports.isLoading&&!reports.data?.length&&<div className="mt-6 rounded-lg border border-dashed border-slate-300 bg-white py-12 text-center text-sm text-slate-500">No matching Lost & Found reports.</div>}
  </div>
}
