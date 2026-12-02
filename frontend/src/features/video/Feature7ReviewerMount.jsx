import { useLayoutEffect, useRef, useState } from 'react'
import { mountPrivateReviewHost } from '../../../../video-engine/feature7/private_reviewer_host.mjs'
import '../../../../video-engine/feature7/reviewer_panel.css'

// Only the authenticated workspace may supply a current review and adapter.
// No fallback demo, credential or speculative endpoint. Disabled by default.
export default function Feature7ReviewerMount({
  enabled = false, shopId, campaignId, userId, role, review, adapter,
}) {
  const holder = useRef(null)
  const [notice, setNotice] = useState('')
  const view = review?.reviewer_view
  const scoped = enabled === true && Boolean(shopId && campaignId && userId &&
    ['OWNER', 'EDITOR', 'VIEWER'].includes(role) &&
    review?.draft?.shop_id === shopId && review.draft.campaign_id === campaignId &&
    view?.shop_id === shopId && view.campaign_id === campaignId &&
    view.reviewer_id === userId && view.role === role && view.active_membership === true &&
    adapter && typeof adapter.read_current_review === 'function' &&
    typeof adapter.load_private_video === 'function' &&
    typeof adapter.submit_review_request === 'function' &&
    (review.caption_correction_input == null || typeof adapter.submit_caption_request === 'function'))
  useLayoutEffect(() => {
    if (!scoped || !holder.current) return
    let active = true
    let handle
    const target = holder.current
    setNotice('Verifying private review footage…')
    try {
      handle = mountPrivateReviewHost({target, review,
        read_current_review: (scope, signal) => adapter.read_current_review(scope, signal),
        load_private_video: (scope, signal) => adapter.load_private_video(scope, signal),
        submit_review_request: (packet, scope) => adapter.submit_review_request(packet, scope),
        submit_caption_request: (packet, scope) => adapter.submit_caption_request(packet, scope),
        on_invalidated: () => {
          if (active) setNotice('Private review is no longer available. Reload the authorized revision.')
        },
      })
      handle.ready.then(() => { if (active) setNotice('') },
        () => { if (active) setNotice('Private review could not be verified. No review was submitted.') })
    } catch {
      target.replaceChildren()
      setNotice('Private review could not be verified. No review was submitted.')
    }
    return () => { active = false; handle?.destroy() }
  }, [scoped, shopId, campaignId, userId, role, review, adapter])
  if (!scoped) return null
  return <section className="rg-editing-workbench" aria-label="Private footage review in Video Studio">
    <header className="rg-editing-header"><p>INTELLIGENT EDITING / PRIVATE REVIEW</p><h2>Transcript &amp; footage review</h2></header>
    {notice && <p role="status">{notice}</p>}
    <div ref={holder} />
  </section>
}
