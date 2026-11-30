import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useRetailAuth } from '../../auth/AuthProvider.jsx'
import { discoverPersistedReviews } from './feature7-persisted-review-discovery.mjs'
import { createFeature7ReviewAdapter } from './feature7-review-transport.mjs'
import Feature7ReviewerMount from './Feature7ReviewerMount.jsx'

const ENABLED=import.meta.env?.VITE_FEATURE7_PRIVATE_REVIEW_ENABLED==='true'
export default function Feature7PersistedReviews({shopId,role}){
 const {client,user,configured,recoveryMode}=useRetailAuth()
 const [selected,setSelected]=useState('')
 const ready=ENABLED&&configured&&Boolean(user&&shopId)&&!recoveryMode&&['OWNER','EDITOR'].includes(role)
 const query=useQuery({queryKey:['feature7-persisted-reviews',user?.id,shopId,role],
  enabled:ready,retry:false,staleTime:0,gcTime:0,
  queryFn:({signal})=>discoverPersistedReviews({shopId,actorId:user.id,role,
   supabaseUrl:import.meta.env?.VITE_SUPABASE_URL,publishableKey:import.meta.env?.VITE_SUPABASE_PUBLISHABLE_KEY,
   tokenProvider:()=>client.getAccessToken(),signal})})
 if(!ready)return null
 const items=query.isSuccess?query.data:[]
 const item=items.find(x=>x.id===selected)
 let adapter=null
 if(item)try{adapter=createFeature7ReviewAdapter({enabled:true,review:item.review,binding:item.binding,
  supabaseUrl:import.meta.env?.VITE_SUPABASE_URL,publishableKey:import.meta.env?.VITE_SUPABASE_PUBLISHABLE_KEY,
  tokenProvider:()=>client.getAccessToken()})}catch{}
 return <section className="panel" aria-label="Intelligent Video Editing">
  <h2>Intelligent Video Editing</h2>
  <p>Open an authorized, prepared private review. This does not start a render or spend credits.</p>
  <button type="button" onClick={()=>{setSelected('');query.refetch()}}>Refresh private reviews</button>
  {query.isError&&<p role="alert">Private review history is unavailable.</p>}
  {query.isPending&&<p role="status">Checking authorized reviews…</p>}
  {query.isSuccess&&items.length===0&&<p>No current prepared reviews for this business.</p>}
  {items.map((x,i)=><button key={x.id} type="button" aria-pressed={selected===x.id}
   onClick={()=>setSelected(x.id)}>Open private review {i+1}</button>)}
  {item&&adapter&&<Feature7ReviewerMount key={item.id} enabled shopId={shopId}
   campaignId={item.campaignId} userId={user.id} role={role} review={item.review} adapter={adapter}/>}
 </section>
}
