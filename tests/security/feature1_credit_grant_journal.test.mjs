import test from 'node:test'
import assert from 'node:assert/strict'
import {grantJournalKey,readPendingGrant,submitJournaledGrant} from '../../frontend/src/features/subscription/credit-grant-journal.mjs'
const id='fc000000-0000-4000-8000-000000000001',shop='fc000000-0000-4000-8000-000000000011'
test('journal persists same ID and original period across retry; never stores raw reason',async()=>{
 const map=new Map(),storage={getItem:k=>map.get(k)??null,setItem:(k,v)=>map.set(k,v),removeItem:k=>map.delete(k)}
 const key=grantJournalKey(id,shop),calls=[],reason='Verified original reason'
 const input={storage,key,locks:{request:async(k,o,f)=>f()},amount:20,reason,period:'2026-11-01T00:00:00Z',digest:async r=>r===reason?'a'.repeat(64):'b'.repeat(64),uuid:()=>id,onPending:()=>{},send:async(v,r)=>{calls.push([v,r]);return calls.length>1}}
 await assert.rejects(submitJournaledGrant(input))
 assert.equal(readPendingGrant(storage,key).id,id)
 assert.ok(!map.get(key).includes(reason))
 await assert.rejects(submitJournaledGrant({...input,reason:'Different reason here'}),/uncertain/)
 await submitJournaledGrant({...input,period:'2026-12-01T00:00:00Z'})
 assert.deepEqual(calls[0],calls[1])
 assert.equal(readPendingGrant(storage,key),null)
})
test('missing safe lock or failed storage never issues a grant',async()=>{
 let calls=0
 const input={key:'fixture',amount:20,reason:'Verified original reason',period:'2026-11-01T00:00:00Z',digest:async()=>'a'.repeat(64),uuid:()=>id,onPending:()=>{},send:async()=>{calls++;return true},storage:{getItem:()=>null,setItem:()=>{throw Error('blocked')}}}
 await assert.rejects(submitJournaledGrant(input))
 await assert.rejects(submitJournaledGrant({...input,locks:{request:async(k,o,f)=>f()}}))
 assert.equal(calls,0)
})
