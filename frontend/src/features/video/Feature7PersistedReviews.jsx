import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useRetailAuth } from '../../auth/AuthProvider.jsx'
import { discoverPersistedReviews } from './feature7-persisted-review-discovery.mjs'
import { createFeature7ReviewAdapter } from './feature7-review-transport.mjs'
import Feature7ReviewerMount from './Feature7ReviewerMount.jsx'
import Feature7AutoEdit from './Feature7AutoEdit.jsx'
import { listApprovedReviews, requestEditRender, getFinalOutputLink } from './feature7-render-request.mjs'

const ENABLED=import.meta.env?.VITE_FEATURE7_PRIVATE_REVIEW_ENABLED==='true'
export default function Feature7PersistedReviews({shopId,role}){
 const {client,user,configured,recoveryMode}=useRetailAuth()
 const [selected,setSelected]=useState('')
 const [confirming,setConfirming]=useState('')
 const [renders,setRenders]=useState({})
 const ready=ENABLED&&configured&&Boolean(user&&shopId)&&!recoveryMode&&['OWNER','EDITOR'].includes(role)
 const query=useQuery({queryKey:['feature7-persisted-reviews',user?.id,shopId,role],
  enabled:ready,retry:false,staleTime:0,gcTime:0,
  queryFn:({signal})=>discoverPersistedReviews({shopId,actorId:user.id,role,
   supabaseUrl:import.meta.env?.VITE_SUPABASE_URL,publishableKey:import.meta.env?.VITE_SUPABASE_PUBLISHABLE_KEY,
   tokenProvider:()=>client.getAccessToken(),signal})})
 // Hooks run on every render (before any early return).
 const ctx={supabaseUrl:import.meta.env?.VITE_SUPABASE_URL,publishableKey:import.meta.env?.VITE_SUPABASE_PUBLISHABLE_KEY,
  tokenProvider:()=>client.getAccessToken(),actorId:user?.id}
 const approved=useQuery({queryKey:['feature7-approved-reviews',user?.id,shopId,role],
  enabled:ready,retry:false,staleTime:0,gcTime:0,
  queryFn:({signal})=>listApprovedReviews({shopId,signal,...ctx})})
 if(!ready)return null
 const download=async id=>{
  setRenders(r=>({...r,[id]:{...r[id],link:'busy'}}))
  try{const out=await getFinalOutputLink({reviewId:id,...ctx})
   if(out)window.location.assign(out.url)
   setRenders(r=>({...r,[id]:{...r[id],link:out?'':'pending'}}))}
  catch{setRenders(r=>({...r,[id]:{...r[id],link:'error'}}))}}
 const items=query.isSuccess?query.data:[]
 const item=items.find(x=>x.id===selected)
 let adapter=null
 if(item)try{adapter=createFeature7ReviewAdapter({enabled:true,review:item.review,binding:item.binding,
  supabaseUrl:import.meta.env?.VITE_SUPABASE_URL,publishableKey:import.meta.env?.VITE_SUPABASE_PUBLISHABLE_KEY,
  tokenProvider:()=>client.getAccessToken()})}catch{}
 return <section className="panel rg-editing-library" aria-label="Intelligent Video Editing">
  <header className="rg-editing-header"><p>INTELLIGENT EDITING / REVIEW DESK</p><h2>Intelligent Video Editing</h2></header>
  <p>Open an authorized, prepared private review. This does not start a render or spend credits.</p>
  <div className="rg-editing-library-grid"><div className="rg-editing-prepare"><h3>Prepare an edit</h3><Feature7AutoEdit shopId={shopId} ctx={ctx} onStaged={()=>query.refetch()}/></div>
  <div className="rg-editing-queue"><h3>Review history</h3><button type="button" onClick={()=>{setSelected('');query.refetch()}}>Refresh private reviews</button>
  {query.isError&&<p role="alert">Private review history is unavailable.</p>}
  {query.isPending&&<p role="status">Checking authorized reviews…</p>}
  {query.isSuccess&&items.length===0&&<p>No current prepared reviews for this business.</p>}
  {items.map((x,i)=><button key={x.id} type="button" aria-pressed={selected===x.id}
   onClick={()=>setSelected(x.id)}>Open private review {i+1}</button>)}</div></div>
  {item&&adapter&&<Feature7ReviewerMount key={item.id} enabled shopId={shopId}
   campaignId={item.campaignId} userId={user.id} role={role} review={item.review} adapter={adapter}/>}
  {approved.isSuccess&&approved.data.length>0&&<div aria-label="Approved edits">
   <h3>Approved edits</h3>
   <p>Rendering an approved edit uses 1 credit. The finished video stays private to your business.</p>
   {approved.data.map((x,i)=>{
    const state=renders[x.id]
    return <div key={x.id}>
     <span>Approved edit {i+1}</span>{' '}
     {state?.jobId?<span role="status">Render {state.status.toLowerCase()}</span>
     :confirming===x.id?<>
       <button type="button" disabled={state?.busy} onClick={async()=>{
        setRenders(r=>({...r,[x.id]:{busy:true}}))
        try{const out=await requestEditRender({reviewId:x.id,confirmed:true,...ctx})
         setRenders(r=>({...r,[x.id]:out}))}
        catch{setRenders(r=>({...r,[x.id]:{error:true}}))}
        setConfirming('')}}>Confirm: render and use 1 credit</button>
       <button type="button" onClick={()=>setConfirming('')}>Cancel</button></>
     :<button type="button" onClick={()=>setConfirming(x.id)}>Render approved edit {i+1}</button>}
     {' '}<button type="button" disabled={state?.link==='busy'} onClick={()=>download(x.id)}>Download finished video {i+1}</button>
     {state?.link==='pending'&&<p role="status">The finished video is not ready yet.</p>}
     {state?.link==='error'&&<p role="alert">The finished video could not be opened. Try again.</p>}
     {state?.error&&<p role="alert">The render could not be requested. Check your credits and try again.</p>}
    </div>})}
  </div>}
 </section>
}
