import test from 'node:test'
import assert from 'node:assert/strict'
import {validateActionCreditEstimate} from '../../frontend/src/features/subscription/action-credit-estimate.mjs'
const shop='fc000000-0000-4000-8000-000000000011'
const good={shop_id:shop,operation:'campaign',enabled:true,active:true,credits:10}
test('action estimate accepts only matched shop and operation with bounded rate',()=>{
 assert.equal(validateActionCreditEstimate(good,shop,'campaign'),good)
 for(const bad of [{...good,shop_id:'foreign'},{...good,operation:'poster'},{...good,credits:0},{...good,credits:1.5},{...good,credits:100001},{...good,enabled:false},{...good,active:'true'}])assert.throws(()=>validateActionCreditEstimate(bad,shop,'campaign'))
 assert.equal(validateActionCreditEstimate({...good,enabled:false,credits:null},shop,'campaign').credits,null)
})
