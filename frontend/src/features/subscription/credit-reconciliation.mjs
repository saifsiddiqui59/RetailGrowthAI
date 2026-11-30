export function validateGrantReceipt(v,shop,request){
 if(!v||v.shop_id!==shop||v.request_id!==request||typeof v.found!=='boolean')throw Error('Invalid grant receipt')
 if(v.found&&(!Number.isSafeInteger(v.amount)||v.amount<1||v.amount>100000||!Number.isFinite(Date.parse(v.period_start))||!Number.isFinite(Date.parse(v.created_at))))throw Error('Invalid grant receipt')
 return v
}
export function validatePeriodAudit(v,shop,period){
 if(!v||v.shop_id!==shop||!Number.isFinite(Date.parse(v.period_start))||Date.parse(v.period_start)!==Date.parse(period)||typeof v.found!=='boolean')throw Error('Invalid period audit')
 if(v.found){
  for(const k of ['allowance','grants','held','charged','refunded','pending_count','balance'])if(!Number.isSafeInteger(v[k])||v[k]<0)throw Error('Invalid audit totals')
  const expected=v.allowance+v.grants-v.held-v.charged
  if(!Number.isSafeInteger(expected)||v.expected_balance!==expected||v.consistent!==(v.balance===expected))throw Error('Invalid audit reconciliation')
 }
 return v
}
