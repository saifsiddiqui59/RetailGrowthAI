// OpenTelemetry W3C trace context + baggage for calls to the campaign API.
// Every API request carries a random per-tab session id and a per-campaign
// thread id, so one retailer flow (brief -> plan -> poster -> reel -> edit ->
// download) can be followed end to end in Application Insights.
// Only random hex ids leave the browser: never user, shop, email or tokens.
const HEX32 = /^[0-9a-f]{32}$/
const CAMPAIGN = /\/campaigns\/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})(?:\/|$)/i
const MAX_THREADS = 50

export function randomHex(bytes, cryptoImpl = globalThis.crypto) {
  const buf = new Uint8Array(bytes)
  cryptoImpl.getRandomValues(buf)
  return Array.from(buf, b => b.toString(16).padStart(2, '0')).join('')
}

function safeStorage(storage) {
  return {
    get(key) { try { return storage?.getItem(key) ?? null } catch { return null } },
    set(key, value) { try { storage?.setItem(key, value) } catch { /* private mode */ } },
  }
}

export function createFlowContext({ storage = globalThis.sessionStorage, cryptoImpl = globalThis.crypto } = {}) {
  const store = safeStorage(storage)
  const fresh = () => randomHex(16, cryptoImpl)
  let session = store.get('rgai.otel.session')
  if (!HEX32.test(session || '')) { session = fresh(); store.set('rgai.otel.session', session) }
  let current = store.get('rgai.otel.thread')
  if (!HEX32.test(current || '')) { current = fresh(); store.set('rgai.otel.thread', current) }
  let byCampaign = {}
  try {
    const parsed = JSON.parse(store.get('rgai.otel.campaigns') || '{}')
    if (parsed && typeof parsed === 'object') byCampaign = parsed
  } catch { byCampaign = {} }

  function threadFor(method, path) {
    const verb = String(method || 'GET').toUpperCase()
    if (verb === 'POST' && /\/campaigns\/?$/.test(path)) {
      // A new brief starts a new thread.
      current = fresh(); store.set('rgai.otel.thread', current)
      return current
    }
    const match = CAMPAIGN.exec(path)
    if (match) {
      const id = match[1].toLowerCase()
      const known = byCampaign[id]
      if (HEX32.test(known || '')) { current = known; store.set('rgai.otel.thread', current); return known }
      byCampaign[id] = current
      const keys = Object.keys(byCampaign)
      if (keys.length > MAX_THREADS) delete byCampaign[keys[0]]
      store.set('rgai.otel.campaigns', JSON.stringify(byCampaign))
    }
    return current
  }

  function headersFor(method, path) {
    const thread = threadFor(method, path)
    return {
      traceparent: `00-${thread}-${randomHex(8, cryptoImpl)}-01`,
      baggage: `rgai.session_id=${session},rgai.thread_id=${thread}`,
    }
  }
  return { headersFor, get session() { return session } }
}

function requestParts(input, init) {
  const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input?.url
  const method = init?.method || (typeof input === 'object' && input?.method) || 'GET'
  return { url, method }
}

// Wrap fetch so only requests to the campaign API origin get the headers.
export function withOtelPropagation(fetchImpl, { apiOrigin, context }) {
  let origin = ''
  try { origin = apiOrigin ? new URL(apiOrigin).origin : '' } catch { origin = '' }
  if (!origin || typeof fetchImpl !== 'function') return fetchImpl
  return function otelFetch(input, init) {
    try {
      const { url, method } = requestParts(input, init)
      const target = new URL(url, globalThis.location?.href || origin)
      if (target.origin !== origin) return fetchImpl(input, init)
      const headers = new Headers(init?.headers || (typeof input === 'object' ? input?.headers : undefined))
      const extra = context.headersFor(method, target.pathname)
      for (const [k, v] of Object.entries(extra)) if (!headers.has(k)) headers.set(k, v)
      return fetchImpl(input, { ...init, headers })
    } catch {
      return fetchImpl(input, init)
    }
  }
}

export function installOtelPropagation(apiOrigin, target = globalThis) {
  if (!apiOrigin || typeof target?.fetch !== 'function' || target.fetch.rgaiOtel) return false
  const wrapped = withOtelPropagation(target.fetch.bind(target), { apiOrigin, context: createFlowContext() })
  wrapped.rgaiOtel = true
  target.fetch = wrapped
  return true
}
