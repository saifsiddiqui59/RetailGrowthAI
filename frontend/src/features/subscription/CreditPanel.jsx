import { useEffect, useRef, useState } from 'react'
import { creditEstimate } from './credit-estimate.mjs'
import CreditReconciliation from './CreditReconciliation.jsx'
import { grantJournalKey, readPendingGrant, submitJournaledGrant, reasonDigest } from './credit-grant-journal.mjs'

export function validateCreditSummary(value, shopId) {
  if (!value || value.shop_id !== shopId || typeof value.enabled !== 'boolean' ||
      typeof value.active !== 'boolean' || !Number.isSafeInteger(value.allowance) ||
      value.allowance < 1 || !Array.isArray(value.history) || value.history.length > 50 ||
      !Array.isArray(value.grants) || value.grants.length > 50 ||
      !value.rates || typeof value.rates !== 'object' || Array.isArray(value.rates) ||
      !Object.values(value.rates).every(n => Number.isSafeInteger(n) && n > 0) ||
      (value.enabled && value.active ? !Number.isSafeInteger(value.balance) || value.balance < 0 : value.balance !== null) ||
      !value.history.every(h => h && typeof h.operation === 'string' && Number.isSafeInteger(h.amount) && h.amount > 0 &&
        ['RESERVED','CHARGED','REFUNDED'].includes(h.state)) ||
      !value.grants.every(g => g && Number.isSafeInteger(g.amount) && g.amount > 0)) throw new Error('Invalid credit response')
  return value
}

export default function CreditPanel({client, shopId, admin=false, actorId}) {
  const [open,setOpen]=useState(false)
  const [summary,setSummary]=useState(null)
  const [error,setError]=useState('')
  const [pending,setPending]=useState(false)
  const [version,setVersion]=useState(0)
  const [amount,setAmount]=useState('')
  const [reason,setReason]=useState('')
  const [operation,setOperation]=useState('')
  const [rate,setRate]=useState('')
  const [quoteOperation,setQuoteOperation]=useState('campaign')
  const [seconds,setSeconds]=useState('5')
  const [saving,setSaving]=useState(false)
  const grant=useRef(null)
  const busy=useRef(false)
  const [journalBlocked,setJournalBlocked]=useState(false)
  useEffect(()=>{
    if(!open||!admin)return
    try{
      const saved=readPendingGrant(localStorage,grantJournalKey(actorId,shopId))
      grant.current=saved;setJournalBlocked(false)
      if(saved){setAmount(String(saved.amount));setReason('')}
    }catch{setJournalBlocked(true)}
  },[open,admin,actorId,shopId])
  useEffect(()=>{
    let live=true
    if(!open) return ()=>{live=false}
    setSummary(null); setError(''); setPending(true)
    Promise.resolve().then(()=>client.getCreditSummary(shopId,admin))
      .then(v=>{if(live)setSummary(validateCreditSummary(v,shopId))})
      .catch(()=>{if(live)setError('AI credit information is unavailable. Existing quotas are unchanged.')})
      .finally(()=>{if(live)setPending(false)})
    return ()=>{live=false}
  },[client,shopId,admin,open,version])
  async function submitGrant(){
    if(busy.current || !admin || (!grant.current && (!summary?.enabled || !summary.active))) return
    const n=Number(amount), why=reason.trim()
    if(!Number.isSafeInteger(n)||n<1||n>100000||why.length<10||why.length>300)return
    if(journalBlocked)return
    busy.current=true;setSaving(true);setError('')
    try{
      await submitJournaledGrant({storage:localStorage,locks:navigator.locks,
        key:grantJournalKey(actorId,shopId),amount:n,reason:why,period:summary.period_start,
        digest:reasonDigest,uuid:()=>crypto.randomUUID(),
        onPending:v=>{grant.current=v},
        send:(v,reason)=>client.grantShopCredits(shopId,v.id,v.amount,reason,v.period)})
      setAmount('');setReason('');setVersion(v=>v+1)
    }catch(e){
      if(e?.message?.startsWith('A grant outcome is uncertain'))setError(e.message)
      else if(grant.current)setError('Grant not confirmed. Keep this request reference: '+grant.current.id+'. Retry the identical request only; do not create a new grant.')
      else setError('Grant not sent or not confirmed. Safe browser journal unavailable; reconcile before another grant.')
    }
    finally{busy.current=false;setSaving(false)}
  }
  async function submitRate(){
    const n=Number(rate), why=reason.trim(), expected=summary?.rates[operation]
    if(busy.current||grant.current||!admin||!Number.isSafeInteger(expected)||!Number.isSafeInteger(n)||n<1||n>100000||why.length<10||why.length>300)return
    busy.current=true;setSaving(true);setError('')
    try{
      if(await client.setCreditRate(operation,expected,n,why)!==true)throw Error('No confirmation')
      setRate('');setReason('');setVersion(v=>v+1)
    }catch{setError('Rate update not confirmed. Refresh before making another change.');setSummary(null)}
    finally{busy.current=false;setSaving(false)}
  }
  let estimate=null
  try { if(summary) estimate=creditEstimate(summary.rates,quoteOperation,quoteOperation==='premium_motion_second'?Number(seconds):1) } catch { /* No estimated cost on invalid input. */ }
  return <section aria-label="AI credit pilot" className="panel">
    <button type="button" className="subtle-button" disabled={saving} onClick={()=>setOpen(v=>!v)} aria-expanded={open}>{open?'Hide AI credits':'View AI credits'}</button>
    {open&&<>
      <h3>AI credits · pilot</h3>
      <button type="button" disabled={pending||saving} onClick={()=>setVersion(v=>v+1)}>Refresh credit information</button>
      {pending&&<p role="status">Verifying credits…</p>}
      {error&&<p role="alert">{error}</p>}
      {summary&&<>
        <p>{summary.enabled&&summary.active ? summary.balance+' available credits' : 'Credit spending is not active for this shop. Existing quotas remain in force.'}</p>
        <p>Candidate period allowance: {summary.allowance}. No payments enabled.</p>
        <h4>Candidate credit rate card</h4>
        <ul>{Object.entries(summary.rates).map(([key,n])=><li key={key}>{key.replaceAll('_',' ')}: {n} credits</li>)}</ul>
        <h4>Estimate credits before generation</h4>
        <label>AI operation <select value={quoteOperation} onChange={e=>setQuoteOperation(e.target.value)}>
          {Object.keys(summary.rates).map(k=><option key={k} value={k}>{k.replaceAll('_',' ')}</option>)}
        </select></label>
        {quoteOperation==='premium_motion_second'&&<label>Motion duration (seconds) <input type="number" min="1" max="1000" value={seconds} onChange={e=>setSeconds(e.target.value)}/></label>}
        <p role="status">{estimate===null?'Estimate unavailable':estimate+' estimated credits'}{estimate!==null&&summary.enabled&&summary.active&&estimate>summary.balance?' · insufficient balance':''}</p>
        <p>Estimate only. Rates are applied by the server when a supported job is admitted; not all operations are activated.</p>
        <h4>Recent reservations</h4>
        {summary.history.length===0?<p>No reservations in this period.</p>:<ul>{summary.history.map(h=><li key={h.operation+':'+h.job_id}>{h.operation}: {h.amount} · {h.state}</li>)}</ul>}
        <h4>Recent additional grants</h4><ul>{summary.grants.map((g,i)=><li key={i}>{g.amount} credits · {g.created_at}{admin&&g.request_id?' · '+g.request_id:''}</li>)}</ul>
        {admin&&<>
          <label>Credit audit reason <input value={reason} maxLength={300} onChange={e=>setReason(e.target.value)} disabled={saving}/></label>
          {journalBlocked&&<p role="alert">Safe grant recovery is unavailable. Manual grants are disabled.</p>}
          {grant.current&&<p role="status">Unresolved grant {grant.current.id}. Re-enter the original audit reason and retry the identical request.</p>}
          {(grant.current||summary.enabled&&summary.active)&&<>
            <label>Manual credit grant <input type="number" min="1" max="100000" value={amount} onChange={e=>setAmount(e.target.value)} disabled={saving}/></label>
            <button type="button" onClick={submitGrant} disabled={saving||journalBlocked||!amount||reason.trim().length<10}>Grant credits</button>
          </>}
          <CreditReconciliation key={shopId+':'+summary.period_start} client={client} shopId={shopId} periodStart={summary.period_start}/>
          <p>Rate changes affect future reservations globally, not existing holds.</p>
          <label>Rate operation <select value={operation} onChange={e=>{setOperation(e.target.value);setRate('')}} disabled={saving}>
            <option value="">Choose operation</option>{Object.keys(summary.rates).map(k=><option key={k} value={k}>{k}</option>)}
          </select></label>
          <label>New credit rate <input type="number" min="1" max="100000" value={rate} onChange={e=>setRate(e.target.value)} disabled={saving}/></label>
          <button type="button" onClick={submitRate} disabled={saving||!!grant.current||!operation||!rate||reason.trim().length<10}>Update rate</button>
        </>}
      </>}
    </>}
  </section>
}
