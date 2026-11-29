/** Explicit, bounded, signed product preview; no new upload or paid request. */
import {cloneElement,useEffect,useMemo,useRef,useState} from 'react'
import {feature3ProductScope,loadFeature3Product,recheckFeature3Products} from './feature3-product-preview.mjs'
import {createFeature3PrivateModelUrlLedger} from './feature3-private-preview.mjs'
const EMPTY=Object.freeze({})
function decode(url){
  return new Promise((resolve,reject)=>{
    const image=new Image()
    image.onload=()=>resolve(image)
    image.onerror=()=>reject(Error('Product image decode failed'))
    image.src=url
  })
}
export default function Feature3ProductPreviewHost({shopId,api,client,day,campaignId,persisted,assets,modelImages,children}){
  const {key,ids}=feature3ProductScope({shopId,campaignId,day,persisted,assets})
  const visit=useMemo(()=>({key,api,client}),[key,api,client])
  const current=useRef(visit)
  current.current=visit
  const alive=useRef(false)
  const ledger=useRef(null)
  if(!ledger.current)ledger.current=createFeature3PrivateModelUrlLedger()
  const active=useRef(null)
  const [state,setState]=useState(null)
  useEffect(()=>{
    alive.current=true
    setState(null)
    return ()=>{
      alive.current=false
      active.current=null
      try{ledger.current.releaseAll()}catch{}
    }
  },[visit])
  const scoped=state?.visit===visit?state:null
  const productImages=scoped?.images||EMPTY
  const merged=useMemo(()=>({...productImages,...modelImages}),[productImages,modelImages])
  const load=async()=>{
    if(!key||!ids.length||active.current||!alive.current)return
    const ticket={}
    active.current=ticket
    const isCurrent=()=>alive.current&&current.current===visit&&active.current===ticket
    setState({visit,images:EMPTY,busy:true,message:''})
    const opened=[]
    const accepted=[]
    const images={}
    try{
      ledger.current.releaseAll()
      for(const assetId of ids){
        if(!isCurrent())break
        try{
          const result=await loadFeature3Product({api,client,shopId,assetId,isCurrent,decode,
            open:blob=>ledger.current.track(URL.createObjectURL(blob)),
            release:url=>ledger.current.release(url)})
          if(result){opened.push(result.url);if(isCurrent()){accepted.push(result);images[assetId]=result.image}}
        }catch{
          // Fail closed on a candidate; a retained cleanup failure stops the batch.
          if(ledger.current.pendingCount()>opened.length)throw Error('Preview cleanup pending')
        }
      }
      if(!isCurrent())return
      // Earlier products may have been revoked while later candidates loaded.
      if(!await recheckFeature3Products({api,shopId,accepted,isCurrent}))
        throw Error('Private product registration changed during preview batch')
      if(isCurrent())setState({visit,images,busy:false,message:Object.keys(images).length
        ? 'Registered private campaign product photos loaded for local poster editing.'
        : 'No current registered campaign product photos could be read.'})
    }catch{
      try{ledger.current.releaseMany(opened)}catch{}
      if(isCurrent())setState({visit,images:EMPTY,busy:false,message:'Private product preview unavailable; retry explicitly.'})
    }finally{
      if(!isCurrent())try{ledger.current.releaseMany(opened)}catch{}
      if(active.current===ticket)active.current=null
    }
  }
  return <>
    {key&&ids.length>0&&<div>
      <button type="button" disabled={scoped?.busy===true} onClick={load}>
        {scoped?.busy?'Loading private product photos…':'Load registered campaign product photos'}
      </button>
      {scoped?.message&&<p role="status">{scoped.message}</p>}
    </div>}
    {cloneElement(children,{authenticatedModelImageMap:merged})}
  </>
}
