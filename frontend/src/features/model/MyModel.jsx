import { useEffect, useMemo, useRef, useState } from 'react'
import { useRetailAuth } from '../../auth/AuthProvider.jsx'
import { useAuthorizedShops } from '../dashboard/useAuthorizedShops.js'
import { useSelectedShop } from '../dashboard/useSelectedShop.js'
import { Button } from '../../components/ui/button.jsx'
import { Card } from '../../components/ui/card.jsx'
import {
  SELF_MODEL_LABEL_MAX, SELF_MODEL_MAX_PHOTOS, SELF_MODEL_ROLES, SELF_MODEL_UPLOAD_NOTE,
  createSelfModelApi, selfModelError, selfModelProblem,
} from './self-model-api.mjs'
import TryOnMe from './TryOnMe.jsx'

const env = import.meta.env || {}
export const SELF_MODEL_ENABLED = env.VITE_SELF_MODEL_ENABLED === 'true'
const IMAGE_TYPES = ['image/png', 'image/jpeg', 'image/webp']
const USES = Object.freeze({ try_on: 'try-on', video_reference: 'videos', poster: 'posters' })

// "My model": the business owner adds photos of themself, marks each as face,
// full body or hand, ticks the consent statement and saves. The newest model
// becomes this business's default model for try-on. Photos stay private.
export default function MyModel() {
  const { client, user, configured } = useRetailAuth()
  const shopsQuery = useAuthorizedShops({ client, user, configured })
  const shops = (shopsQuery.data || []).filter(shop => ['OWNER', 'EDITOR'].includes(shop.membership?.role))
  const { shopId, selectShop } = useSelectedShop({ user, shops })
  const isOwner = shops.find(shop => shop.id === shopId)?.membership?.role === 'OWNER'
  const [models, setModels] = useState([])
  const [statement, setStatement] = useState(null)
  const [photos, setPhotos] = useState([]) // {asset, role, name, url}
  const [label, setLabel] = useState('Me')
  const [consent, setConsent] = useState(false)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const urls = useRef([])

  const api = useMemo(() => {
    if (!SELF_MODEL_ENABLED) return null
    try {
      return createSelfModelApi({ origin: env.VITE_SUPABASE_URL, publishableKey: env.VITE_SUPABASE_PUBLISHABLE_KEY,
        tokenProvider: () => client.getAccessToken() })
    } catch { return null }
  }, [client])

  useEffect(() => () => urls.current.forEach(url => URL.revokeObjectURL(url)), [])

  useEffect(() => {
    setModels([]); setPhotos([]); setConsent(false); setError(''); setNotice('')
    if (!api || !shopId) return
    let cancelled = false
    api.list(shopId).then(rows => { if (!cancelled) setModels(rows) })
      .catch(cause => { if (!cancelled) setError(selfModelError(cause)) })
    if (isOwner) api.consent().then(c => { if (!cancelled) setStatement(c) }).catch(() => {})
    return () => { cancelled = true }
  }, [api, shopId, isOwner])

  async function addFiles(fileList) {
    const files = Array.from(fileList || []).filter(file => IMAGE_TYPES.includes(file.type))
    if (!files.length) { setError('Choose PNG, JPEG or WebP photos.'); return }
    if (photos.length + files.length > SELF_MODEL_MAX_PHOTOS) { setError('Use at most 10 photos.'); return }
    setBusy('upload'); setError('')
    try {
      for (const file of files) {
        // The normal private upload path; "owned" because these are photos of you.
        const asset = await client.uploadImageAsset(shopId, {
          file, licenseName: 'owned', attribution: SELF_MODEL_UPLOAD_NOTE, confirmedRights: true,
        })
        const url = URL.createObjectURL(file)
        urls.current.push(url)
        setPhotos(prev => [...prev, { asset: asset.id, role: prev.some(p => p.role === 'face') ? 'body' : 'face', name: file.name, url }])
      }
    } catch (cause) {
      setError(cause?.message || 'A photo could not be uploaded.')
    } finally {
      setBusy('')
    }
  }

  async function save() {
    const problem = selfModelProblem({ label, photos, consent })
    if (problem) { setError(problem); return }
    setBusy('save'); setError(''); setNotice('')
    try {
      await api.save(shopId, { label, photos, consent, consentVersion: statement?.version })
      setModels(await api.list(shopId))
      setPhotos([]); setConsent(false)
      setNotice('Saved. Your model is now the default model for try-on in this business.')
    } catch (cause) {
      setError(selfModelError(cause))
    } finally {
      setBusy('')
    }
  }

  async function act(kind, model) {
    setBusy(kind + model.id); setError(''); setNotice('')
    try {
      if (kind === 'revoke') await api.revoke(shopId, model.id)
      else await api.makeDefault(shopId, model.id)
      setModels(await api.list(shopId))
    } catch (cause) {
      setError(selfModelError(cause))
    } finally {
      setBusy('')
    }
  }

  if (!SELF_MODEL_ENABLED) return <section className="panel"><h1>My model</h1><p role="status">My model is not switched on yet.</p></section>
  const active = models.filter(m => m.status === 'ACTIVE')
  const problem = selfModelProblem({ label, photos, consent })

  return <section className="rg-my-model" aria-label="My model">
    <h1>My model</h1>
    <p className="rg-subtle">Use your own face and body as the model in try-on pictures and videos of your clothes.
      Your photos stay private to this business, and you can remove your model at any time.</p>
    {shops.length > 1 && <label>Business{' '}
      <select value={shopId || ''} onChange={event => selectShop(event.target.value)}>
        {shops.map(shop => <option key={shop.id} value={shop.id}>{shop.name}</option>)}
      </select></label>}
    {error && <p role="alert">{error}</p>}
    {notice && <p role="status">{notice}</p>}

    <Card className="panel" aria-label="Your saved models">
      <h2>Your saved models</h2>
      {active.length === 0
        ? <p role="status">No model saved yet.</p>
        : <ul className="rg-my-model-list">
          {active.map(model => <li key={model.id}>
            <strong>{model.label}</strong>{model.is_default && <span className="rg-badge"> Default</span>}
            <span className="rg-subtle"> · {model.photos.length} photo{model.photos.length === 1 ? '' : 's'}
              {' '}({model.photos.map(p => p.role).join(', ')}) · used for {model.approved_uses.map(u => USES[u] || u).join(', ')}</span>
            {isOwner && <span className="rg-my-model-actions">
              {!model.is_default && <Button type="button" variant="outline" disabled={Boolean(busy)}
                onClick={() => act('default', model)}>Make default</Button>}
              <Button type="button" variant="outline" disabled={Boolean(busy)}
                onClick={() => act('revoke', model)}>Remove</Button>
            </span>}
          </li>)}
        </ul>}
    </Card>

    {isOwner ? <Card className="panel" aria-label="Add my model">
      <h2>Add my model</h2>
      <p className="rg-subtle">Add 1 to 10 photos of yourself. Best results: 2 to 3 clear face photos in daylight
        (no phone or sunglasses over your face), 1 to 2 full-body photos, and a hand photo if you sell rings or watches.</p>
      <label className="rg-upload">Add photos{' '}
        <input type="file" accept={IMAGE_TYPES.join(',')} multiple disabled={Boolean(busy) || !shopId}
          onChange={event => { addFiles(event.target.files); event.target.value = '' }} />
      </label>
      {busy === 'upload' && <p role="status">Uploading privately…</p>}
      {photos.length > 0 && <ul className="rg-my-model-photos" aria-label="Photos for this model">
        {photos.map((photo, index) => <li key={photo.asset}>
          <img src={photo.url} alt={'Photo ' + (index + 1)} width="96" height="96" style={{ objectFit: 'cover' }} />
          <select aria-label={'What photo ' + (index + 1) + ' shows'} value={photo.role} disabled={Boolean(busy)}
            onChange={event => setPhotos(prev => prev.map(p => p.asset === photo.asset ? { ...p, role: event.target.value } : p))}>
            {SELF_MODEL_ROLES.map(role => <option key={role.id} value={role.id}>{role.label}</option>)}
          </select>
          <Button type="button" variant="ghost" disabled={Boolean(busy)}
            onClick={() => setPhotos(prev => prev.filter(p => p.asset !== photo.asset))}>Leave out</Button>
        </li>)}
      </ul>}
      <label>Model name{' '}
        <input type="text" value={label} maxLength={SELF_MODEL_LABEL_MAX} onChange={event => setLabel(event.target.value)} />
      </label>
      <label className="rg-consent">
        <input type="checkbox" checked={consent} disabled={!statement} onChange={event => setConsent(event.target.checked)} />
        {' '}This is my own face. {statement ? statement.text : 'Loading the consent statement…'}
      </label>
      <Button type="button" disabled={Boolean(busy) || Boolean(problem) || !statement} onClick={save}>
        {busy === 'save' ? 'Saving…' : 'Save my model'}</Button>
      {problem && photos.length > 0 && <p className="rg-subtle">{problem}</p>}
    </Card>
      : shopId && <p role="status">Only the business owner can add their own model.</p>}

    {isOwner && shopId && <TryOnMe client={client} shopId={shopId} hasModel={active.some(m => m.is_default)} />}
  </section>
}
