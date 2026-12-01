// Validates the ROOT-only read-only credit watch and turns it into operator
// alerts. A malformed or missing response is an error, never "all clear".
const UUID=/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/
const count=v=>Number.isSafeInteger(v)&&v>=0
const time=v=>typeof v==='string'&&Number.isFinite(Date.parse(v))
const name=v=>typeof v==='string'&&v.length<=120
function list(v,total,check){
  if(!Array.isArray(v)||v.length>25||v.length>total||(total>0&&v.length===0))throw Error('Invalid credit watch')
  for(const row of v)if(!row||!UUID.test(row.shop_id)||!name(row.name)||!check(row))throw Error('Invalid credit watch')
  return v
}
export function validateCreditWatch(v,holdHours){
  if(!v||v.hold_hours!==holdHours||!time(v.checked_at))throw Error('Invalid credit watch')
  for(const k of ['opted_in_shops','aged_hold_count','aged_hold_credits','drift_count','low_balance_count'])if(!count(v[k]))throw Error('Invalid credit watch')
  if((v.aged_hold_count===0)!==(v.oldest_hold_at===null)||(v.oldest_hold_at!==null&&!time(v.oldest_hold_at)))throw Error('Invalid credit watch')
  if((v.aged_hold_count===0)!==(v.aged_hold_credits===0))throw Error('Invalid credit watch')
  list(v.aged_shops,v.aged_hold_count,r=>count(r.holds)&&r.holds>0&&count(r.credits)&&r.credits>0&&time(r.oldest_hold_at))
  list(v.drift,v.drift_count,r=>time(r.period_start)&&count(r.balance)&&Number.isSafeInteger(r.expected_balance)&&r.balance!==r.expected_balance)
  list(v.low_balance,v.low_balance_count,r=>time(r.period_start)&&count(r.balance)&&count(r.allocated)&&r.balance*10<r.allocated)
  return v
}
export function deriveCreditAlerts(v){
  const items=[]
  for(const r of v.drift)items.push({id:'drift:'+r.shop_id,level:'action',title:'Wallet does not reconcile',
    detail:r.name+': balance '+r.balance+', ledger expects '+r.expected_balance+'. Pause grants and investigate; do not edit balances by hand.'})
  if(v.drift_count>v.drift.length)items.push({id:'drift:more',level:'action',title:'More wallet mismatches',detail:(v.drift_count-v.drift.length)+' more shops not shown.'})
  for(const r of v.aged_shops)items.push({id:'aged:'+r.shop_id,level:'attention',title:'Credits held longer than '+v.hold_hours+'h',
    detail:r.name+': '+r.holds+' hold(s), '+r.credits+' credits since '+new Date(r.oldest_hold_at).toLocaleString('en-IN')+'. Confirm the job outcome before any refund.'})
  if(v.aged_hold_count>v.aged_shops.reduce((n,r)=>n+r.holds,0))items.push({id:'aged:more',level:'attention',title:'More stale holds',detail:'Only the 25 oldest shops are listed.'})
  for(const r of v.low_balance)items.push({id:'low:'+r.shop_id,level:'info',title:'Low credit balance',
    detail:r.name+': '+r.balance+' of '+r.allocated+' credits left this period.'})
  if(v.low_balance_count>v.low_balance.length)items.push({id:'low:more',level:'info',title:'More low balances',detail:(v.low_balance_count-v.low_balance.length)+' more shops not shown.'})
  return items
}
