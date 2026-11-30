import { useEffect, useRef, useState } from 'react'
import { validateActionCreditEstimate } from './action-credit-estimate.mjs'

// Mounted with a shop/actor/operation key by each existing generation surface.
// Explicit read only: no additional request on page load, no generation block.
export default function ActionCreditEstimate({client,shopId,operation,label}) {
  const [result,setResult]=useState(null)
  const [pending,setPending]=useState(false)
  const [failed,setFailed]=useState(false)
  const seq=useRef(0)
  useEffect(()=>()=>{seq.current++},[])
  async function read(){
    const request=++seq.current
    setResult(null);setFailed(false);setPending(true)
    try{
      const value=validateActionCreditEstimate(await client.getCreditEstimate(shopId,operation),shopId,operation)
      if(request===seq.current)setResult(value)
    }catch{
      if(request===seq.current)setFailed(true)
    }finally{
      if(request===seq.current)setPending(false)
    }
  }
  if(!shopId||typeof client?.getCreditEstimate!=='function')return null
  return <div className="rg-subtle" aria-label={label+' credit estimate'}>
    <button type="button" className="subtle-button" onClick={read} disabled={pending}>
      {pending?'Checking credits…':'Check '+label+' credit estimate'}
    </button>
    {failed&&<p role="status">Credit estimate unavailable. Existing plan and server checks still apply.</p>}
    {result&&<p role="status">{!result.enabled?'Credit spending is not enabled for this operation.':!result.active?'Subscription inactive.':result.credits+' estimated credits per new job. Existing job retries do not create a new charge.'}
      {' '}Estimate only; the server checks the current rate and entitlement at submission.</p>}
  </div>
}
