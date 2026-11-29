// Test-only actual React mount of the existing F7 wrapper. No live Auth.
import React from 'react'
import { createRoot } from 'react-dom/client'
import { flushSync } from 'react-dom'
import Feature7ReviewerMount from '../../src/features/video/Feature7ReviewerMount.jsx'

export function mountReactReview({review,read_current_review,load_private_video,
  submit_review_request,submit_caption_request}) {
  const root=createRoot(document.getElementById('review'))
  const adapter={read_current_review,load_private_video,submit_review_request,submit_caption_request}
  let props={review,adapter,shopId:review.draft.shop_id,campaignId:review.draft.campaign_id,
    userId:review.reviewer_view.reviewer_id,role:review.reviewer_view.role}
  function changeScope(change){
    props={...props,...change}
    flushSync(()=>root.render(<Feature7ReviewerMount {...props}/>))
  }
  changeScope({})
  return {ready:Promise.resolve(true),destroy:()=>root.unmount(),changeScope}
}
