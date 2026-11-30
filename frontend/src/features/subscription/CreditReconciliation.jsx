import {useEffect,useRef,useState} from 'react'
import {validateGrantReceipt,validatePeriodAudit} from './credit-reconciliation.mjs'
export default function CreditReconciliation({client,shopId,periodStart}){
 const [reference,setReference]=useState('')
 const [receipt,setReceipt]=useState(null)
 const [audit,setAudit]=useState(null)
 const [pending,setPending]=useState(false)
 const [error,setError]=useState('')
 const sequence=useRef(0)
 useEffect(()=>()=>{sequence.current++},[])
 async function read(kind){
  const seq=++sequence.current
  setPending(true);setError('')
  if(kind==='grant')setReceipt(null);else setAudit(null)
  try{
   if(kind==='grant'){
    const id=reference.trim()
    const value=validateGrantReceipt(await client.getCreditGrantReceipt(shopId,id),shopId,id)
    if(seq===sequence.current)setReceipt(value)
   }else{
    const value=validatePeriodAudit(await client.getCreditPeriodAudit(shopId,periodStart),shopId,periodStart)
    if(seq===sequence.current)setAudit(value)
   }
  }catch{if(seq===sequence.current)setError('Unable to verify credit records. Do not assume a grant, refund or retry is safe.')}
  finally{if(seq===sequence.current)setPending(false)}
 }
 return <section aria-label="Credit reconciliation">
  <h4>Credit reconciliation</h4>
  <label>Grant request reference <input value={reference} maxLength={36} onChange={e=>{setReference(e.target.value);setReceipt(null)}} disabled={pending}/></label>
  <button type="button" disabled={pending||!reference.trim()} onClick={()=>read('grant')}>Find grant receipt</button>
  {receipt&&<p role="status">{receipt.found?'Recorded grant: '+receipt.amount+' credits, period '+receipt.period_start:'No committed receipt found. Do not create a replacement grant while the original outcome is uncertain.'}</p>}
  <button type="button" disabled={pending||!periodStart} onClick={()=>read('audit')}>Reconcile current credit period</button>
  {audit&&<p role="status">{!audit.found?'No wallet allocated for this period.':(audit.consistent?'Wallet totals reconcile.':'Wallet discrepancy: investigate before further grants.')+' Balance '+audit.balance+'; held '+audit.held+'; charged '+audit.charged+'; refunded '+audit.refunded+'; pending jobs '+audit.pending_count+'.'}</p>}
  {error&&<p role="alert">{error}</p>}
  <p>Read only. No reconciliation action releases a reservation or creates a grant.</p>
 </section>
}
