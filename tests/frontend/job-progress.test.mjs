import test from 'node:test'
import assert from 'node:assert/strict'
import { progressView, remainingSeconds, validateProgress } from '../../frontend/src/components/job-progress.mjs'

const id='9c000000-0000-4000-8000-000000000001', timestamp='2026-12-11T00:00:00Z'
const row={id,status:'WRITING',created_at:timestamp,updated_at:timestamp,length_seconds:360}
const p={video_id:id,phase:'script',stage:'writing',completed:3,total:6,seconds_done:0,seconds_total:0,queued_at:timestamp,started_at:timestamp,updated_at:timestamp}
test('scene progress is measured; duration is labelled approximate',()=>{
  const v=progressView(row,validateProgress(p,id),Date.parse(timestamp)+60000)
  assert.equal(v.percent,50)
  assert.deepEqual(v.duration,{done:180,total:360,estimated:true})
  assert.equal(v.elapsed,60)
  assert.equal(v.steps.find(s=>s.id==='reviewing').state,'pending')
})
test('queued and missing telemetry do not invent completion',()=>{
  assert.equal(progressView({...row,status:'QUEUED'},p).percent,null)
  assert.equal(progressView(row,null).percent,null)
  assert.equal(progressView({...row,status:'READY'},null).percent,100)
  assert.equal(progressView({...row,status:'FAILED'},null).percent,null)
  assert.equal(validateProgress({...p,completed:7},id),null)
  assert.equal(validateProgress({...p,video_id:'foreign'},id),null)
})
test('rendered duration and remaining estimate depend on two real samples',()=>{
  const a={...p,phase:'render',stage:'animating',completed:3000,total:10800,seconds_done:100,seconds_total:360}
  const b={...a,completed:3600,seconds_done:120,updated_at:'2026-12-11T00:00:20Z'}
  const v=progressView({...row,status:'APPROVED',reel:{status:'RUNNING'}},b,Date.parse(b.updated_at))
  assert.equal(v.percent,33)
  assert.deepEqual(v.duration,{done:120,total:360,estimated:false})
  assert.equal(remainingSeconds(a,b),240)
  assert.equal(remainingSeconds(b,b),null)
  assert.equal(progressView({...row,status:'APPROVED',reel:{status:'RUNNING'}},b,Date.parse(b.updated_at)+181000).stale,true)
})

test('rewrite queue starts at latest enqueue, not original creation or stale claim',()=>{
  const queued='2026-12-11T10:12:00Z'
  const v=progressView({...row,status:'QUEUED',updated_at:queued},{...p,started_at:timestamp,queued_at:timestamp,updated_at:queued},Date.parse(queued)+20000)
  assert.equal(v.elapsed,20)
  assert.equal(v.percent,null)
  assert.equal(v.stale,false)
})

test('failed rewrite preserves earlier READY draft without reporting success',()=>{
  for (const error_code of ['STORY_QUALITY_REJECTED','WORKER_LOST','SCRIPT_FAILED']) {
    const v=progressView({...row,status:'READY',error_code,rewrites_left:1},p)
    assert.equal(v.rewriteFailed,true)
    assert.equal(v.terminal,true)
    assert.equal(v.complete,false)
    assert.equal(v.percent,null)
    assert.ok(v.steps.every(s=>s.state==='pending'))
  }
  const ok=progressView({...row,status:'READY',error_code:null},null)
  assert.equal(ok.rewriteFailed,false)
  assert.equal(ok.percent,100)
})
