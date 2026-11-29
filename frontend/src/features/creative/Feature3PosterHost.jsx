/** Feature3 opt-in authenticated host. No paid AI, public image loading or
 * cross-shop persistence. A late image fetch must never populate a new shop.
 */
import { cloneElement, useEffect, useMemo, useRef, useState } from 'react'
import { createFeature3Api } from './feature3-api.mjs'
import { scopedFeature3Preview, createFeature3PrivateModelUrlLedger, currentFeature3ModelCatalog, modelPreviewsStillCurrent } from './feature3-private-preview.mjs'
import Feature3GeneratedHistory from './Feature3GeneratedHistory.jsx'
import Feature3ProductPreviewHost from './Feature3ProductPreviewHost.jsx'
import {createFeature3PrivatePNGClient} from './feature3-private-png-client.mjs'

const enabled = import.meta.env?.VITE_FEATURE3_V2_ENABLED === 'true'
const MAX_MODEL_PREVIEWS = 5
const IMAGE_TYPES = new Set(['image/png', 'image/jpeg', 'image/webp'])
const empty = scope => ({scope, models:[], imageMap:{}, busy:false, message:''})

function decodeObjectUrl(url) {
  return new Promise((resolve, reject) => {
    const picture = new Image()
    picture.onload = () => picture.naturalWidth > 0 && picture.naturalHeight > 0
      ? resolve(picture) : reject(Error('Invalid private image dimensions'))
    picture.onerror = () => reject(Error('Private image decode failed'))
    picture.src = url
  })
}

export default function Feature3PosterHost({ client, shopId, children }) {
  const api = useMemo(() => enabled && client?.configured &&
    import.meta.env?.VITE_CAMPAIGN_API_BASE_URL
    ? createFeature3Api({
        baseUrl: import.meta.env.VITE_CAMPAIGN_API_BASE_URL,
        signedStorageOrigin: import.meta.env.VITE_SUPABASE_URL,
        tokenProvider: () => client.getAccessToken(),
      }) : null, [client])
  // Existing signed Storage URLs cannot be instantly revoked. New binary
  // preview is separately gated OFF until the reviewed current-rights
  // private PNG backend endpoint is actually live and accepted.
  const binaryClient=useMemo(()=>enabled &&
    import.meta.env?.VITE_FEATURE3_PRIVATE_BINARY_ENABLED==='true' &&
    client?.configured && import.meta.env?.VITE_CAMPAIGN_API_BASE_URL
    ? createFeature3PrivatePNGClient({
        baseUrl:import.meta.env.VITE_CAMPAIGN_API_BASE_URL,
        tokenProvider:()=>client.getAccessToken(),
      }):null,[client])
  const [preview, setPreview] = useState(() => empty(shopId))
  // Guard on RENDER too: useEffect cleanup happens after the first paint.
  const scoped = scopedFeature3Preview(preview, shopId, api)
  const nonce = useRef(0)
  const current = useRef({shopId, api})
  current.current = {shopId, api}
  const previewLedger=useRef(null)
  if(!previewLedger.current)previewLedger.current=createFeature3PrivateModelUrlLedger()
  // A synchronous lease prevents two model GETs before React busy state paints.
  const modelReadTicket=useRef(null)
  const release=()=>previewLedger.current.releaseAll()
  useEffect(() => {
    setPreview(empty(shopId))
    return () => {
      nonce.current+=1
      modelReadTicket.current=null
      // A failed browser revoke retains the URL in the private ledger for
      // retry, but scoped render state hides old images immediately.
      try {release()} catch {}
    }
  }, [shopId, api])

  async function loadPrivateModels() {
    if (!api || !shopId || scoped.busy || modelReadTicket.current!==null) return
    const readTicket=Symbol('private-model-library-read')
    modelReadTicket.current=readTicket
    const scope = shopId
    const provider = api
    const request = ++nonce.current
    const isCurrent = () => request === nonce.current &&
      current.current.shopId === scope && current.current.api === provider
    // Hide all old decoded pixels BEFORE any browser Blob revocation attempt.
    setPreview({...empty(scope), api:provider, busy:true})
    const opened = []
    try {
      // Never load more models while a previously owned URL cannot be revoked.
      release()
      const rows = await api.listModels(scope)
      if (!isCurrent()) return
      const catalog = currentFeature3ModelCatalog(rows, scope)
      if (!catalog) throw Error('Untrusted private model catalog')
      const accepted = []
      const loaded = {}
      for (const model of rows.slice(0, MAX_MODEL_PREVIEWS)) {
        if (!isCurrent()) break
        // Track each candidate separately: a failed image decode must not
        // leave an unused private object URL alive until the next shop reload.
        let candidateURL = null
        try {
          const result = await client.downloadPrivateImage(scope, model.media_asset_id)
          if (!isCurrent()) break
          if (!result?.blob || !IMAGE_TYPES.has(result.blob.type) ||
              result.blob.size < 100 || result.blob.size > 25*1024*1024) continue
          if (!globalThis.crypto?.subtle || !/^[a-f0-9]{64}$/.test(model.image_sha256)) continue
          const digest = await globalThis.crypto.subtle.digest('SHA-256', await result.blob.arrayBuffer())
          if (!isCurrent()) break
          const fingerprint = Array.from(new Uint8Array(digest), byte =>
            byte.toString(16).padStart(2, '0')).join('')
          if (fingerprint !== model.image_sha256) continue
          candidateURL = URL.createObjectURL(result.blob)
          previewLedger.current.track(candidateURL)
          opened.push(candidateURL)
          const picture = await decodeObjectUrl(candidateURL)
          if (!isCurrent()) break
          loaded[model.media_asset_id] = picture
          accepted.push(model)
        } catch {
          // Absent, corrupt, revoked or non-owned private media is never
          // displayed. Revoke even if decoding failed after URL allocation.
          if (candidateURL !== null) {
            // A revoke failure throws into the outer fail-closed path. The
            // pending URL remains owned and new private GETs are denied.
            previewLedger.current.release(candidateURL)
          }
        }
      }
      if (!isCurrent()) return
      // Rights or media metadata may have changed during the bounded download
      // batch. Read the signed catalog again before exposing any decoded pixels.
      if (accepted.length) {
        const fresh = await api.listModels(scope)
        if (!isCurrent()) return
        if (!modelPreviewsStillCurrent(catalog, accepted, fresh, scope)) {
          throw Error('Private model approval changed during preview')
        }
      }
      // Registry continues to own every surviving preview URL until cleanup.
      setPreview({scope, api:provider, models:accepted, imageMap:loaded, busy:false,
        message:accepted.length
          ? 'Private shop models loaded. Rights are checked again on save.'
          : 'No accessible approved shop models. Other shops’ media remains private.'})
    } catch {
      if (isCurrent()) {
        try {previewLedger.current.releaseMany(opened)} catch {}
        setPreview({...empty(scope), api:provider,
          message:previewLedger.current.pendingCount()>0
            ? 'Private previews hidden; browser cleanup pending. Retry loading after recovery.'
            : 'Private model library unavailable; existing poster tools remain usable.'})
      }
    } finally {
      if (!isCurrent()) {
        try {previewLedger.current.releaseMany(opened)} catch {}
      }
      if(modelReadTicket.current===readTicket)modelReadTicket.current=null
    }
  }

  if (!api || !shopId) return children
  return <section aria-label="Feature3 private poster workspace">
    <div style={{display:'flex',flexWrap:'wrap',alignItems:'center',gap:8}}>
      <button type="button" disabled={scoped.busy} onClick={loadPrivateModels}>
        {scoped.busy ? 'Loading private models…' : 'Load my approved AI model library'}
      </button>
      <small>No paid AI or background downloads. Limited to five private previews.</small>
    </div>
    {scoped.message && <p role="status">{scoped.message}</p>}
    <Feature3GeneratedHistory key={shopId} shopId={shopId} api={api}
      binaryClient={binaryClient} />
    <Feature3ProductPreviewHost shopId={shopId} api={api} client={client}
      day={children.props.day} campaignId={children.props.campaignId}
      persisted={children.props.persisted} assets={children.props.authorizedAssets}
      modelImages={scoped.imageMap}>
      {cloneElement(children, {feature3Api:api, approvedModels:scoped.models,
        authenticatedModelImageMap:scoped.imageMap})}
    </Feature3ProductPreviewHost>
  </section>
}
