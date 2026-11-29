// Real private DEV MP4 acceptance adapter. No credentials, network or FFmpeg
// work at import time. No cloud write. The existing signed transport must
// first return the exact shop/job-scoped signed download receipt.
import { mkdtemp, open, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { spawnSync } from 'node:child_process'

const SUPABASE = 'https://jeearzffnjbvghwjjjrf.supabase.co'
const UUID = /^[a-f0-9]{8}-[a-f0-9]{4}-[1-8][a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/
const PREFIX = '/storage/v1/object/sign/retailgrowth-media/'
const MAX_BYTES = 80 * 1024 * 1024
const MIN_BYTES = 10001
function require(ok, code) { if (!ok) throw Error(code) }

export function exactPrivateMp4Url(value, shopId, jobId) {
  require(typeof value === 'string' && value.length <= 16384 && UUID.test(shopId) && UUID.test(jobId), 'INVALID_MP4_SCOPE')
  let url
  try { url = new URL(value) } catch { throw Error('INVALID_MP4_SCOPE') }
  const prefix = PREFIX + shopId + '/renders/' + jobId + '/'
  const leaf = url.pathname.startsWith(prefix) ? url.pathname.slice(prefix.length) : ''
  require(url.origin === SUPABASE && !url.username && !url.password && !url.hash &&
    leaf.endsWith('.mp4') && UUID.test(leaf.slice(0,-4)) &&
    Array.from(url.searchParams.keys()).length === 1 &&
    Boolean(url.searchParams.get('token')), 'INVALID_MP4_SCOPE')
  return url.href
}

export function verifyProbe(probe, seconds) {
  require([15,30,60].includes(seconds) && Array.isArray(probe?.streams), 'INVALID_MP4_PROBE')
  const video = probe.streams.filter(s => s?.codec_type === 'video')
  const audio = probe.streams.filter(s => s?.codec_type === 'audio')
  const duration = Number(probe?.format?.duration)
  require(video.length === 1 && audio.length === 1 &&
    video[0].codec_name === 'h264' && video[0].width === 1080 && video[0].height === 1920 &&
    audio[0].codec_name === 'aac' && Number.isFinite(duration) &&
    Math.abs(duration - seconds) < 1.5, 'INVALID_MP4_PROBE')
  return true
}

// No remote protocols or external MOV data references. Only a private local
// file is passed to ffprobe; no signed URL, token or API key enters argv.
export function probeLocalMp4(file, seconds) {
  const out = spawnSync('ffprobe', ['-v','error','-protocol_whitelist','file',
    '-f','mov','-enable_drefs','0','-use_absolute_path','0',
    '-show_entries','format=duration:stream=codec_type,codec_name,width,height',
    '-of','json',file], {encoding:'utf8',maxBuffer:1024*1024,timeout:30000,windowsHide:true})
  require(!out.error && out.status === 0, 'INVALID_MP4_PROBE')
  let data
  try { data = JSON.parse(out.stdout) } catch { throw Error('INVALID_MP4_PROBE') }
  return verifyProbe(data, seconds)
}

// Fetch once, no Authorization header or redirect, stream to mode-0600 local
// temp storage, enforce size even if Content-Length is missing/incorrect.
// Return only true, never bytes, local path, response body or signed URL.
export async function verifyPrivateMp4(url, seconds, {shopId,jobId},
  {fetchImpl=fetch, probe=probeLocalMp4}={}) {
  const target = exactPrivateMp4Url(url,shopId,jobId)
  require([15,30,60].includes(seconds),'INVALID_MP4_DURATION')
  let root, file, reader
  try {
    const res = await fetchImpl(target,{method:'GET',redirect:'error',cache:'no-store',
      credentials:'omit',signal:AbortSignal.timeout(120000)})
    require(res.status===200 && res.body && !res.redirected, 'PRIVATE_MP4_READ_FAILED')
    const mime = (res.headers.get('content-type')||'').split(';')[0].trim().toLowerCase()
    require(['video/mp4','application/octet-stream'].includes(mime),'PRIVATE_MP4_WRONG_MIME')
    const length = res.headers.get('content-length')
    if(length!==null) require(/^\d+$/.test(length) && Number(length)>=MIN_BYTES && Number(length)<=MAX_BYTES,'PRIVATE_MP4_SIZE')
    root = await mkdtemp(join(tmpdir(),'rgai-f4-accept-'))
    const path = join(root,'private.mp4')
    file = await open(path,'wx',0o600)
    reader = res.body.getReader()
    let size=0
    for (;;) {
      const {done,value}=await reader.read()
      if(done) break
      require(value instanceof Uint8Array && size+value.byteLength<=MAX_BYTES,'PRIVATE_MP4_SIZE')
      // FileHandle.write may write fewer bytes. Advance only confirmed writes.
      let offset=0
      while(offset<value.byteLength){
        const result=await file.write(value,offset,value.byteLength-offset,null)
        require(result.bytesWritten>0,'PRIVATE_MP4_WRITE_FAILED')
        offset+=result.bytesWritten
      }
      size+=value.byteLength
    }
    require(size>=MIN_BYTES && (length===null || size===Number(length)), 'PRIVATE_MP4_SIZE')
    await file.close();file=null
    require(await probe(path,seconds)===true,'INVALID_MP4_PROBE')
    return true
  } catch {
    // Redact fetch and decoder diagnostics (potential URLs and private paths).
    throw Error('PRIVATE_MP4_ACCEPTANCE_FAILED')
  } finally {
    try { if(reader) await reader.cancel() } catch {}
    try { if(file) await file.close() } finally { if(root) await rm(root,{recursive:true,force:true}) }
  }
}
