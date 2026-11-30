// Browser journal is not authority: the DB owns the idempotency and period fence.
// Persist only request identity, amount, period and a reason digest; no JWT or reason text.
const UUID=/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i
export function grantJournalKey(actor,shop) {
  if(!UUID.test(actor||'')||!UUID.test(shop||'')) throw Error('Invalid grant scope')
  return 'rgai-credit-grant-v1:'+actor+':'+shop
}
export function readPendingGrant(storage,key) {
  const raw=storage.getItem(key)
  if(raw===null)return null
  const v=JSON.parse(raw)
  if(!v||!UUID.test(v.id||'')||!Number.isSafeInteger(v.amount)||v.amount<1||v.amount>100000||
     typeof v.period!=='string'||!Number.isFinite(Date.parse(v.period))||
     typeof v.digest!=='string'||!/^[0-9a-f]{64}$/.test(v.digest))throw Error('Invalid pending grant journal')
  return v
}
export async function submitJournaledGrant({storage,locks,key,amount,reason,period,digest,uuid,send,onPending}) {
  if(!locks||typeof locks.request!=='function')throw Error('Safe browser grant locking is unavailable')
  if(!Number.isSafeInteger(amount)||amount<1||amount>100000||typeof reason!=='string'||
      reason.length<10||reason.length>300||!Number.isFinite(Date.parse(period)))throw Error('Invalid grant')
  const fingerprint=await digest(reason)
  return locks.request(key,{mode:'exclusive'},async()=>{
    let pending=readPendingGrant(storage,key)
    if(pending&&(pending.amount!==amount||pending.digest!==fingerprint)){
      onPending(pending)
      throw Error('A grant outcome is uncertain. Retry the identical grant or reconcile with the server first.')
    }
    if(!pending){
      pending={id:uuid(),amount,period,digest:fingerprint}
      storage.setItem(key,JSON.stringify(pending))
      const saved=readPendingGrant(storage,key)
      if(!saved||saved.id!==pending.id)throw Error('Grant journal could not be persisted')
    }
    onPending(pending)
    if(await send(pending,reason)!==true)throw Error('No confirmation')
    storage.removeItem(key)
    if(readPendingGrant(storage,key)!==null)throw Error('Grant confirmation journal not cleared')
    onPending(null)
    return true
  })
}
export async function reasonDigest(reason){
  const bytes=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(reason))
  return Array.from(new Uint8Array(bytes),b=>b.toString(16).padStart(2,'0')).join('')
}
