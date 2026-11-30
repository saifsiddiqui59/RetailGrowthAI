import test from 'node:test'
import assert from 'node:assert/strict'
import { creditEstimate } from '../../frontend/src/features/subscription/credit-estimate.mjs'
const rates={campaign:10,premium_motion_second:15,intelligent_edit:10,feature4_cpu_render:30}
test('server rate card estimates one generation or explicit motion duration',()=>{
  assert.equal(creditEstimate(rates,'campaign',1),10)
  assert.equal(creditEstimate(rates,'premium_motion_second',5),75)
  assert.equal(creditEstimate(rates,'intelligent_edit',1),10)
  assert.equal(creditEstimate(rates,'feature4_cpu_render',1),30)
})
test('invalid rates, unrecognized operations and unsupported quantities fail closed',()=>{
  for(const [r,k,q] of [[rates,'unknown',1],[rates,'campaign',2],[rates,'premium_motion_second',0],[rates,'premium_motion_second',1.5],[rates,'premium_motion_second',1001],[{campaign:-1},'campaign',1],[rates,'constructor',1]]) {
    assert.throws(()=>creditEstimate(r,k,q))
  }
})
