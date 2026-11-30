import test from 'node:test'
import assert from 'node:assert/strict'
import {validateGrantReceipt,validatePeriodAudit} from '../../frontend/src/features/subscription/credit-reconciliation.mjs'
const shop='fc000000-0000-4000-8000-000000000011',request='fc000000-0000-4000-8000-000000000081',period='2026-11-01T00:00:00Z'
test('only exact grant scope and complete positive receipt is accepted',()=>{
 const v={shop_id:shop,request_id:request,found:true,amount:20,period_start:period,created_at:period}
 assert.equal(validateGrantReceipt(v,shop,request),v)
 for(const bad of [{...v,shop_id:'foreign'},{...v,request_id:'other'},{...v,amount:0},{...v,period_start:'invalid'}])assert.throws(()=>validateGrantReceipt(bad,shop,request))
 assert.equal(validateGrantReceipt({shop_id:shop,request_id:request,found:false},shop,request).found,false)
})
test('period reconciliation recomputes invariant and displays actual discrepancy',()=>{
 const v={shop_id:shop,period_start:period,found:true,allowance:100,grants:20,held:10,charged:20,refunded:15,pending_count:1,balance:90,expected_balance:90,consistent:true}
 assert.equal(validatePeriodAudit(v,shop,period),v)
 assert.equal(validatePeriodAudit({...v,balance:89,consistent:false},shop,period).consistent,false)
 for(const bad of [{...v,shop_id:'foreign'},{...v,expected_balance:91},{...v,held:-1},{...v,consistent:false}])assert.throws(()=>validatePeriodAudit(bad,shop,period))
})
