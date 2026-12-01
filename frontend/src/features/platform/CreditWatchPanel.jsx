import {useRef,useState} from 'react'
import {Card} from '../../components/ui/card.jsx'
import {deriveCreditAlerts,validateCreditWatch} from './credit-watch.mjs'
const HOLD_HOURS=24
// Opened on demand so the notification center adds no request on load and
// works unchanged where the credit schema is not installed yet.
export default function CreditWatchPanel({client}){
  const [state,setState]=useState({status:'idle'})
  const seq=useRef(0)
  async function check(){
    const id=++seq.current
    setState({status:'loading'})
    try{
      const v=validateCreditWatch(await client.getCreditWatch(HOLD_HOURS),HOLD_HOURS)
      if(id===seq.current)setState({status:'ready',watch:v,alerts:deriveCreditAlerts(v)})
    }catch{if(id===seq.current)setState({status:'error'})}
  }
  const {watch,alerts}=state
  return <Card className="panel platform-credit-watch" aria-label="Credit ledger watch">
    <div className="platform-credit-watch-head">
      <div><strong>Credit ledger watch</strong>
        <p>Stale credit holds, wallet mismatches and low balances across all shops. Read only.</p></div>
      <button type="button" className="subtle-button" disabled={state.status==='loading'} onClick={check}>
        {state.status==='idle'?'Check credits':'Re-check credits'}</button>
    </div>
    {state.status==='loading'&&<p role="status">Checking credit ledger…</p>}
    {state.status==='error'&&<p className="notice-error" role="alert">Credit ledger could not be verified (credits may not be installed here, or root access failed). This is not an all-clear.</p>}
    {state.status==='ready'&&<>
      <p role="status">{watch.opted_in_shops} shops on credits · checked {new Date(watch.checked_at).toLocaleString('en-IN')}
        {!alerts.length&&' · no stale holds, mismatches or low balances'}</p>
      {alerts.map(a=><article key={a.id} className={'platform-alert-item alert-'+a.level}>
        <div className="platform-alert-indicator" aria-hidden="true">{a.level==='action'?'!':a.level==='attention'?'◷':'i'}</div>
        <div className="platform-alert-body"><small>Credits</small><h2>{a.title}</h2><p>{a.detail}</p></div>
      </article>)}
    </>}
  </Card>
}
