import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { listMyShorts, decideShort, shortLink, shortCropLabel } from './feature7-auto-edit.mjs'

/** "Shorts from my video": private 9:16 previews made from the retailer's own
 * auto-edit upload. Watch, then Keep or Discard; only kept Shorts download.
 * Nothing is published or charged here. */
export default function Feature7Shorts({shopId,ctx}){
 const [playing,setPlaying]=useState(null)
 const [message,setMessage]=useState(null)
 const [busy,setBusy]=useState(null)
 const shorts=useQuery({queryKey:['feature7-my-shorts',ctx.actorId,shopId],retry:false,staleTime:0,
  refetchInterval:20000,queryFn:()=>listMyShorts({shopId,...ctx})})
 const act=async(s,fn,failText)=>{
  setBusy(s.shortId);setMessage(null)
  try{await fn()}catch{setMessage(failText)}
  setBusy(null)}
 const watch=s=>act(s,async()=>setPlaying({id:s.shortId,url:await shortLink({shopId,assetId:s.assetId,...ctx})}),
  'This Short could not be opened. Try again.')
 const download=s=>act(s,async()=>{window.location.assign(await shortLink({shopId,assetId:s.assetId,download:true,...ctx}))},
  'This Short could not be downloaded. Try again.')
 const decide=(s,keep)=>act(s,async()=>{
  if(!await decideShort({shopId,shortId:s.shortId,keep,...ctx}))throw Error('denied')
  if(playing?.id===s.shortId&&!keep)setPlaying(null)
  await shorts.refetch()},'Your choice could not be saved. Try again.')
 if(!shorts.isSuccess||shorts.data.length===0)return null
 return <div aria-label="Shorts from my video">
  <h3>Shorts from my video</h3>
  <p>We picked the best moments of your video and made short vertical clips with captions.
   Watch each one, then keep it or discard it. Only kept Shorts can be downloaded.</p>
  {message&&<p role="alert">{message}</p>}
  <ul>
   {shorts.data.map(s=><li key={s.shortId}>
    Short {s.index}: {s.seconds} s · {shortCropLabel(s.cropMode)}{s.captionsBurned?' · captions':''}
    {s.state==='DISCARDED'&&<> · discarded</>}
    {s.state!=='DISCARDED'&&<>{' '}
     <button type="button" disabled={busy===s.shortId} onClick={()=>watch(s)}>Watch</button>
     {s.state==='PREVIEW'&&<>{' '}
      <button type="button" disabled={busy===s.shortId} onClick={()=>decide(s,true)}>Keep</button>{' '}
      <button type="button" disabled={busy===s.shortId} onClick={()=>decide(s,false)}>Discard</button></>}
     {s.state==='KEPT'&&<>{' '}
      <button type="button" disabled={busy===s.shortId} onClick={()=>download(s)}>Download</button></>}</>}
    {playing?.id===s.shortId&&<div><video src={playing.url} controls playsInline width={216} height={384}
     aria-label={'Short '+s.index+' preview'}/></div>}
   </li>)}
  </ul>
 </div>
}
