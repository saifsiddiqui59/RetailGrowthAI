import { useEffect, useState } from 'react'
import { progressView } from './job-progress.mjs'

const time = seconds => seconds == null ? '—' : Math.floor(seconds / 60) + 'm ' + seconds % 60 + 's'
const duration = seconds => Math.floor(seconds / 60) + ':' + String(seconds % 60).padStart(2,'0')

export default function JobProgress({row, telemetry, eta, disconnected = false}) {
  const [now, setNow] = useState(Date.now())
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(timer)
  }, [])
  const v = progressView(row,telemetry,now)
  if (v.rewriteFailed) return <section className="rg-job-progress" aria-label="Latest rewrite failed">
    <strong role="alert">{String(row.error_code).startsWith('STORY_QUALITY_REJECTED') ? 'Rewrite did not pass quality review' : 'Rewrite unsuccessful'}</strong>
    <p>No replacement script was saved. The earlier draft below is preserved; it is not the result of this attempt.</p>
    <p className="rg-subtle">{row.rewrites_left > 0 ? 'You can edit the earlier draft, request another rewrite, or discard it.' : 'No automatic rewrites remain. You can edit the earlier draft or discard it.'}</p>
  </section>
  if (v.terminal && !v.complete) return <p role="alert">Generation failed. Review the error and use Try again.</p>
  return <section className="rg-job-progress" aria-label={v.render ? 'Video generation progress' : 'Script generation progress'}>
    <div className="rg-job-progress-heading">
      <strong>{v.complete ? (v.render ? 'Video ready' : 'Script ready for approval') : v.queued ? 'Waiting for worker' : v.render ? 'Creating your video' : 'Writing your script'}</strong>
      {v.percent != null && <strong>{v.percent}%{!v.complete && <small> of stage</small>}</strong>}
    </div>
    {v.percent != null ? <progress max={100} value={v.percent} aria-label={v.complete ? 'Completed' : 'Current stage progress'}/>
      : !v.terminal && !v.queued && <progress aria-label="Working; measured percentage not yet available"/>}
    {!v.terminal && !v.queued && v.total>0 && <p>{v.count} of {v.total} {v.unit} completed{v.percent != null ? ' (current stage)' : ''}</p>}
    {v.duration && <p>{v.duration.estimated ? 'Approx. script coverage' : 'Animated footage'}: <strong>{duration(v.duration.done)} / {duration(v.duration.total)}</strong></p>}
    {!v.terminal && <div className="rg-job-progress-metrics">
      <div><small>{v.queued ? 'Waiting time' : 'Elapsed time'}</small><strong>{time(v.elapsed)}</strong></div>
      <div><small>Remaining current stage (estimate)</small><strong>{eta != null && !v.stale && ['animating','writing','reviewing'].includes(v.stage) ? time(eta) : 'Not available yet'}</strong></div>
    </div>}
    <ol className="rg-job-progress-steps">
      <li data-state="done"><span aria-hidden="true">✓</span> Request accepted</li>
      {v.steps.map(s => <li key={s.id} data-state={s.state}><span aria-hidden="true">{s.state==='done'?'✓':s.state==='active'?'●':'○'}</span>{s.label}<small>{s.state==='done'?'Done':s.state==='active'?'In progress':'Pending'}</small></li>)}
      <li data-state={v.complete?'done':'pending'}><span aria-hidden="true">{v.complete?'✓':'○'}</span>{v.render?'Ready to watch and download':'Ready for your review'}</li>
    </ol>
    {!v.terminal && <p className="rg-subtle">{disconnected ? 'Status connection interrupted; reconnecting automatically.' : v.stale ? 'No recent worker update. The job may still be processing; do not submit it again.' : 'Updates automatically. You can leave this page and return later.'}
      {v.updated != null && <> Last update: {new Date(v.updated).toLocaleTimeString()}.</>}</p>}
  </section>
}
