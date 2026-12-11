// Shared, read-only progress projection. Never invent completed work from the clock.
const SCRIPT = [['planning','Understand story and plan characters/scenes'],['writing','Write scenes'],['reviewing','Review dialogue and continuity'],['saving','Save script for approval']]
const RENDER = [['preparing','Prepare approved script and characters'],['voices','Generate character voices'],['music','Mix music and sound effects'],['animating','Animate video frames'],['assembling','Assemble final video'],['checking','Verify video/audio streams'],['uploading','Save private video']]
const stages = [...SCRIPT, ...RENDER].map(x => x[0])
const int = x => Number.isInteger(x) && x >= 0
const timestamp = x => typeof x === 'string' && Number.isFinite(Date.parse(x))

export function validateProgress(raw, id) {
  if (!raw || raw.video_id !== id || !timestamp(raw.queued_at) || !timestamp(raw.updated_at)) return null
  if (raw.started_at != null && !timestamp(raw.started_at)) return null
  if (raw.stage == null) return { ...raw, stage: null }
  if (!stages.includes(raw.stage) || !['script','render'].includes(raw.phase) ||
      !(raw.phase === 'script' ? SCRIPT : RENDER).some(x => x[0] === raw.stage) ||
      ![raw.completed,raw.total,raw.seconds_done,raw.seconds_total].every(int) ||
      raw.completed > raw.total || raw.total > 1000000 ||
      raw.seconds_done > raw.seconds_total || raw.seconds_total > 3600) return null
  return raw
}

export function progressView(row, telemetry, now = Date.now()) {
  const render = row.status === 'APPROVED'
  const rewriteFailed = !render && row.status === 'READY' && Boolean(row.error_code)
  const status = render ? row.reel?.status || 'QUEUED' : rewriteFailed ? 'FAILED' : row.status
  const terminal = ['READY','FAILED','SUCCEEDED'].includes(status)
  const complete = ['READY','SUCCEEDED'].includes(status)
  const queued = status === 'QUEUED'
  const p = telemetry?.phase === (render ? 'render' : 'script') ? telemetry : null
  const stage = p?.stage || (render ? ({SCRIPT:'preparing',VOICE:'voices',MUSIC:'music',RENDER:'animating'}[row.reel?.step]) : null)
  const list = render ? RENDER : SCRIPT
  const index = list.findIndex(x => x[0] === stage)
  const count = p?.completed ?? 0, total = p?.total ?? 0
  // Writing and reviewing alternate for every scene, so only mark both done at save.
  let steps = list.map(([id,label], i) => ({id,label,state:complete ? 'done' : queued || index < 0 ? 'pending'
    : (!render && ['writing','reviewing'].includes(stage) && ['writing','reviewing'].includes(id))
      ? (id === stage ? 'active' : 'pending') : i < index ? 'done' : i === index ? 'active' : 'pending'}))
  if (status === 'FAILED') steps = steps.map(x => ({...x,state:'pending'}))
  const measurable = !terminal && !queued && total > 0 && ['writing','reviewing','voices','animating'].includes(stage)
  const percent = complete ? 100 : measurable ? Math.floor(count / total * 100) : null
  // A rewrite reuses the row ID. Its queue clock is the latest enqueue, not original creation.
  const started = Date.parse(queued
    ? (render ? telemetry?.queued_at || row.reel?.created_at : row.updated_at || telemetry?.updated_at || telemetry?.queued_at || row.created_at) || ''
    : telemetry?.started_at || (render ? telemetry?.queued_at : row.updated_at || telemetry?.updated_at || row.created_at) || '')
  const updated = Date.parse(telemetry?.updated_at || row.updated_at || '')
  const elapsed = Number.isFinite(started) ? Math.max(0,Math.floor((now - started)/1000)) : null
  // Rate-based estimate of current animation phase only; use two samples in the UI, not wall-clock animation.
  let duration = null
  if (!queued && !terminal && p && p.seconds_total > 0) duration = {done:p.seconds_done,total:p.seconds_total,estimated:!render}
  else if (!render && measurable && ['writing','reviewing'].includes(stage) && row.length_seconds > 0)
    duration = {done:Math.floor(row.length_seconds * count / total),total:row.length_seconds,estimated:true}
  return {render,status,terminal,complete,rewriteFailed,queued,stage,steps,count,total,percent,duration,elapsed,
    updated:Number.isFinite(updated) ? updated : null,stale:!terminal && Number.isFinite(updated) && now-updated>180000,
    unit:stage==='voices'?'voice lines':stage==='animating'?(row.options?.video_type==='cartoon_story'?'frames':'parts'):'scenes/parts'}
}

export function remainingSeconds(previous, current) {
  if (!previous || !current || previous.stage !== current.stage || previous.total !== current.total ||
      !['animating','writing','reviewing'].includes(current.stage) || current.completed <= previous.completed || current.completed >= current.total) return null
  const dt = (Date.parse(current.updated_at)-Date.parse(previous.updated_at))/1000
  if (!(dt > 0 && dt <= 180)) return null
  return Math.ceil((current.total-current.completed)*dt/(current.completed-previous.completed))
}
