import { useEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { useRetailAuth } from '../../auth/AuthProvider.jsx'
import { useAuthorizedShops } from '../dashboard/useAuthorizedShops.js'
import { authorizedShopId, readShopPreference } from '../dashboard/tenant-shop-selection.mjs'
import { createLongVideoApi } from './long-video-api.mjs'

const messages = {SCRIPT_READY:'Your script is ready for review.',SCRIPT_FAILED:'Your script needs attention.',VIDEO_READY:'Your video is ready to watch and download.',VIDEO_FAILED:'Your video needs attention.'}
const storage = () => { try { return sessionStorage } catch { return null } }
const key = (user,shop,event) => 'rgai-lv-notice:'+user+':'+shop+':'+event.video_id+':'+event.event+':'+event.updated_at

export default function LongVideoNotifications() {
  const {client,user,configured} = useRetailAuth()
  const shops = useAuthorizedShops({client,user,configured})
  const [notice,setNotice] = useState(null)
  const dismissed = useRef(new Set())
  const api = useMemo(() => {
    try { return createLongVideoApi({origin:import.meta.env.VITE_SUPABASE_URL,publishableKey:import.meta.env.VITE_SUPABASE_PUBLISHABLE_KEY,tokenProvider:()=>client.getAccessToken()}) }
    catch { return null }
  },[client])
  const authorized = shops.isError ? null : shops.data
  const uid = user?.id
  useEffect(() => {
    let cancelled=false,timer
    setNotice(null)
    if (!uid || !configured || !api || !authorized) return
    function currentShop() { return authorizedShopId(authorized,readShopPreference(uid,storage())) }
    async function check() {
      const shop=currentShop()
      try {
        if (!shop) { setNotice(null); return }
        const events=await api.recentEvents(shop)
        if (cancelled || currentShop()!==shop) return
        const event=events.find(e=>{
          const k=key(uid,shop,e)
          try { return !dismissed.current.has(k) && !storage()?.getItem(k) } catch { return !dismissed.current.has(k) }
        })
        setNotice(event ? {uid,shop,event,k:key(uid,shop,event)} : null)
      } catch { if (!cancelled) setNotice(null) }
      finally { if (!cancelled) timer=setTimeout(check,30000) }
    }
    check()
    return ()=>{cancelled=true;clearTimeout(timer)}
  },[uid,configured,api,authorized])
  // Prevent old principal or business from showing during a transition.
  if (!notice || notice.uid!==uid || notice.shop!==authorizedShopId(authorized,readShopPreference(uid,storage()))) return null
  function dismiss() {
    dismissed.current.add(notice.k)
    try { storage()?.setItem(notice.k,'1') } catch {}
    setNotice(null)
  }
  return <aside role="status" aria-label="Long video notification" style={{padding:'10px 16px',borderBottom:'1px solid currentColor',display:'flex',gap:12,alignItems:'center',flexWrap:'wrap'}}>
    <strong>{messages[notice.event.event]}</strong><Link to="/long-video" onClick={dismiss}>Open Long video</Link>
    <button type="button" onClick={dismiss} aria-label="Dismiss long video notification" style={{marginLeft:'auto'}}>Dismiss</button>
  </aside>
}
