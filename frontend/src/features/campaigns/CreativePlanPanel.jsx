import { useState } from 'react'
import { creativePlanErrorMessage, formatMs, readCreativePlan } from './creative-plan-model.mjs'

// Feature #2: show the server-built creative plan for the saved day.
// Read-only: nothing here edits, approves, renders or publishes.
export default function CreativePlanPanel({ api, shopId, campaignId, day, ready }) {
  const [plan, setPlan] = useState(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  async function load() {
    if (!api || !ready) return
    setLoading(true)
    setError('')
    try {
      const response = await api.getCreativePlan(campaignId, day.id)
      setPlan(readCreativePlan(response, { shopId, campaignId, dayId: day.id }))
    } catch (failure) {
      setPlan(null)
      setError(failure?.status ? creativePlanErrorMessage(failure) : (failure?.message || creativePlanErrorMessage(failure)))
    } finally {
      setLoading(false)
    }
  }

  return (
    <section className="rg-creative-plan" aria-labelledby="rg-creative-plan-title">
      <div className="rg-inline-title">
        <div>
          <span className="rg-kicker">CREATIVE DIRECTOR</span>
          <h3 id="rg-creative-plan-title">Creative plan</h3>
        </div>
        <button className="rg-button rg-secondary" type="button" disabled={!ready || loading} onClick={load}>
          {loading ? 'Building plan…' : plan ? 'Refresh creative plan' : 'Show creative plan'}
        </button>
      </div>
      {!ready && <p className="rg-subtle">Save this day first. The plan is built from your saved draft.</p>}
      {error && <p className="rg-validation" role="alert">{error}</p>}
      {plan && (
        <div className="rg-plan-grid" data-plan-sha={plan.plan_sha256}>
          <div className="rg-plan-block">
            <h4>Strategy</h4>
            <p><strong>Goal:</strong> {plan.strategy.objective}</p>
            <p><strong>Audience:</strong> {plan.strategy.audience}</p>
            <p><strong>Key message:</strong> {plan.strategy.key_message}</p>
            <p><strong>Call to action:</strong> {plan.strategy.cta}</p>
          </div>
          <div className="rg-plan-block">
            <h4>Voiceover script</h4>
            <ol className="rg-plan-list">
              {plan.voiceover.segments.map(segment => (
                <li key={segment.start_ms}><span className="rg-plan-time">{formatMs(segment.start_ms)}</span> {segment.text}</li>
              ))}
            </ol>
          </div>
          <div className="rg-plan-block">
            <h4>Scenes</h4>
            <ol className="rg-plan-list">
              {plan.storyboard.scenes.map(scene => (
                <li key={scene.scene_id}>
                  <span className="rg-plan-time">{formatMs(scene.start_seconds * 1000)}</span> {scene.overlay_text}
                  <small> · {scene.direction.shot_type}, {scene.direction.camera_movement}, {scene.direction.transition_in}</small>
                </li>
              ))}
            </ol>
          </div>
          <div className="rg-plan-block">
            <h4>Captions</h4>
            <p className="rg-subtle">{plan.captions.cues.length} timed captions, up to {plan.captions.max_chars_per_cue} characters each.</p>
          </div>
          <div className="rg-plan-block">
            <h4>Music</h4>
            <p>{plan.music.brief.mood}, {plan.music.brief.energy} energy, {plan.music.brief.tempo_bpm[0]}–{plan.music.brief.tempo_bpm[1]} BPM: {plan.music.brief.instrumentation}.</p>
            <p className="rg-subtle">No track is attached. Any music needs a separate rights check.</p>
          </div>
          <div className="rg-plan-block">
            <h4>Poster</h4>
            <p><strong>{plan.poster.headline}</strong></p>
            <p>{plan.poster.cta}{plan.poster.offer_text ? ' · ' + plan.poster.offer_text : ''}</p>
          </div>
          <p className="rg-footnote rg-plan-note">Draft for your review. Nothing is published, and no paid AI or GPU was used.</p>
        </div>
      )}
    </section>
  )
}
