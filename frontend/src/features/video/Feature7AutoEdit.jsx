import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import Feature7Shorts from './Feature7Shorts.jsx'
import { listAutoEditCampaigns, listMyAutoEdits, requestAutoEdit, autoEditMessage } from './feature7-auto-edit.mjs'

const SHORTS=import.meta.env?.VITE_FEATURE7_SHORTS_ENABLED==='true'
const LABEL={QUEUED:'Waiting to start',RUNNING:'Listening and editing…',STAGED:'Ready to review below',FAILED:'Could not finish'}

/** "Auto-edit this video": upload a spoken MP4 and get a private review with
 * captions and pause trims. Nothing is rendered or charged here. */
export default function Feature7AutoEdit({shopId,ctx,onStaged}){
 const [campaign,setCampaign]=useState('')
 const [file,setFile]=useState(null)
 const [rights,setRights]=useState(false)
 const [busy,setBusy]=useState(false)
 const [message,setMessage]=useState(null)
 const campaigns=useQuery({queryKey:['feature7-auto-edit-campaigns',ctx.actorId,shopId],retry:false,
  queryFn:()=>listAutoEditCampaigns({shopId,...ctx})})
 const mine=useQuery({queryKey:['feature7-my-auto-edits',ctx.actorId,shopId],retry:false,staleTime:0,
  refetchInterval:q=>(q.state.data||[]).some(r=>r.state==='QUEUED'||r.state==='RUNNING')?20000:false,
  queryFn:async()=>{const rows=await listMyAutoEdits({shopId,...ctx})
   if(rows.some(r=>r.state==='STAGED'))onStaged?.()
   return rows}})
 const options=campaigns.isSuccess?campaigns.data:[]
 const chosen=campaign||options[0]||''
 const submit=async()=>{
  setBusy(true);setMessage(null)
  try{const out=await requestAutoEdit({shopId,campaignId:chosen,file,confirmedRights:rights,...ctx})
   if(out.error)setMessage({alert:true,text:autoEditMessage(out.error)})
   else{setMessage({alert:false,text:'Video uploaded. We will prepare captions and pause trims in a few minutes.'})
    setFile(null);mine.refetch()}}
  catch{setMessage({alert:true,text:'The video could not be uploaded. Try again.'})}
  setBusy(false)}
 return <div aria-label="Auto-edit this video">
  <h3>Auto-edit this video</h3>
  <p>Upload a spoken MP4 (15 to 120 seconds, up to 25 MB). We transcribe it privately,
   add captions and suggest where to trim pauses. You review everything before any render.</p>
  {campaigns.isError&&<p role="alert">Approved video plans are unavailable.</p>}
  {campaigns.isSuccess&&options.length===0&&<p>Approve a video plan for a campaign first.</p>}
  {options.length>1&&<label>Campaign{' '}
   <select value={chosen} onChange={e=>setCampaign(e.target.value)}>
    {options.map((c,i)=><option key={c} value={c}>Approved plan {i+1}</option>)}
   </select></label>}
  {options.length>0&&<>
   <input type="file" accept="video/mp4" aria-label="Video file"
    onChange={e=>setFile(e.target.files?.[0]||null)}/>
   <label><input type="checkbox" checked={rights} onChange={e=>setRights(e.target.checked)}/>
    {' '}I own this video and may use it for my business.</label>
   <button type="button" disabled={busy||!file||!rights||!chosen} onClick={submit}>
    {busy?'Uploading…':'Auto-edit this video'}</button></>}
  {message&&<p role={message.alert?'alert':'status'}>{message.text}</p>}
  {mine.isSuccess&&mine.data.length>0&&<ul aria-label="Your auto-edits">
   {mine.data.map((r,i)=><li key={r.requestId}>Video {i+1}: {LABEL[r.state]}
    {r.state==='FAILED'&&<> ({autoEditMessage(r.failure)})</>}</li>)}
  </ul>}
  {SHORTS&&<Feature7Shorts shopId={shopId} ctx={ctx}/>}
 </div>
}
