import test from 'node:test'
import assert from 'node:assert/strict'
import { validateCreditWatch, deriveCreditAlerts } from '../../frontend/src/features/platform/credit-watch.mjs'
const A='fc000000-0000-4000-8000-000000000011', B='fc000000-0000-4000-8000-000000000012'
const clean={checked_at:'2026-12-01T09:00:00Z',hold_hours:24,opted_in_shops:2,aged_hold_count:0,aged_hold_credits:0,
  oldest_hold_at:null,aged_shops:[],drift_count:0,drift:[],low_balance_count:0,low_balance:[]}
const issues={...clean,aged_hold_count:3,aged_hold_credits:41,oldest_hold_at:'2026-11-29T09:00:00Z',
  aged_shops:[{shop_id:A,name:'Shop A',holds:1,credits:11,oldest_hold_at:'2026-11-29T09:00:00Z'}],
  drift_count:1,drift:[{shop_id:A,name:'Shop A',period_start:'2026-12-01T00:00:00Z',balance:40,expected_balance:489}],
  low_balance_count:2,low_balance:[{shop_id:B,name:'Shop B',period_start:'2026-12-01T00:00:00Z',balance:9,allocated:500}]}
test('clean ledger produces no credit alerts', () => {
  assert.deepEqual(deriveCreditAlerts(validateCreditWatch(clean,24)),[])
})
test('drift is an action, stale holds attention, low balance info, truncation is disclosed', () => {
  const a=deriveCreditAlerts(validateCreditWatch(issues,24))
  assert.equal(a.find(x=>x.id==='drift:'+A).level,'action')
  assert.match(a.find(x=>x.id==='drift:'+A).detail,/expects 489/)
  assert.equal(a.find(x=>x.id==='aged:'+A).level,'attention')
  assert.ok(a.some(x=>x.id==='aged:more'))
  assert.equal(a.find(x=>x.id==='low:'+B).level,'info')
  assert.ok(a.some(x=>x.id==='low:more'))
})
test('malformed, mismatched or inconsistent responses fail closed', () => {
  assert.throws(()=>validateCreditWatch(null,24))
  assert.throws(()=>validateCreditWatch(clean,48))
  assert.throws(()=>validateCreditWatch({...clean,aged_hold_count:1},24))
  assert.throws(()=>validateCreditWatch({...clean,drift_count:1},24))
  assert.throws(()=>validateCreditWatch({...issues,drift:[{...issues.drift[0],expected_balance:40}]},24))
  assert.throws(()=>validateCreditWatch({...issues,low_balance:[{...issues.low_balance[0],balance:400}]},24))
  assert.throws(()=>validateCreditWatch({...issues,aged_shops:[{...issues.aged_shops[0],shop_id:'x'}]},24))
})
