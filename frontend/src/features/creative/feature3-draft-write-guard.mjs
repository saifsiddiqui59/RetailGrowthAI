/** Component-local guard for uncertain Feature3 draft POSTs.
 * A day/shop switch never proves an outstanding write failed. Retain each
 * unresolved operation under its original signed API and day until the
 * result settles and (if uncertain) fresh history + a deliberate choice
 * resolve it. No automatic retry, persisted browser data or rights grant.
 */
export function createFeature3DraftWriteGuard() {
  const byProvider=new WeakMap()
  let selected=null
  const valid=(scope,api)=>typeof scope==='string' && scope.length>0 &&
    api!==null && (typeof api==='object' || typeof api==='function')
  const entry=(scope,api,create=false)=>{
    if (!valid(scope,api)) return null
    let entries=byProvider.get(api)
    if (!entries && create) { entries=new Map(); byProvider.set(api,entries) }
    if (!entries) return null
    let state=entries.get(scope)
    if (!state && create) {
      state={pending:null,uncertain:false,historyChecked:false}
      entries.set(scope,state)
    }
    return state || null
  }
  const selectedIs=(scope,api)=>selected?.scope===scope && selected.api===api
  const select=(scope,api)=>{
    if (!valid(scope,api)) return false
    if (!selectedIs(scope,api)) {
      if (selected) {
        const old=entry(selected.scope,selected.api)
        if (old) old.historyChecked=false
      }
      selected={scope,api}
    }
    return true
  }
  const settle=(ticket,unknown)=>{
    if (!ticket) return false
    const state=entry(ticket.scope,ticket.api)
    if (!state || state.pending!==ticket) return false
    state.pending=null
    state.uncertain=unknown
    state.historyChecked=false
    if (!unknown) byProvider.get(ticket.api).delete(ticket.scope)
    return true
  }
  return Object.freeze({
    select,
    begin(scope,api) {
      if (!select(scope,api)) return null
      const state=entry(scope,api,true)
      if (state.pending || state.uncertain) return null
      const ticket=Object.freeze({scope,api})
      state.pending=ticket
      return ticket
    },
    complete(ticket) { return settle(ticket,false) },
    abortBeforePost(ticket) { return settle(ticket,false) },
    unknownAfterPost(ticket) { return settle(ticket,true) },
    invalidateHistory(scope,api) {
      const state=entry(scope,api)
      if (!selectedIs(scope,api) || !state?.uncertain) return false
      state.historyChecked=false
      return true
    },
    verifiedHistory(scope,api) {
      const state=entry(scope,api)
      if (!selectedIs(scope,api) || !state?.uncertain || state.pending) return false
      state.historyChecked=true
      return true
    },
    resolveDeliberately(scope,api) {
      const state=entry(scope,api)
      if (!selectedIs(scope,api) || !state?.uncertain || !state.historyChecked || state.pending) return false
      byProvider.get(api).delete(scope)
      return true
    },
    status(scope,api) {
      const state=entry(scope,api)
      return Object.freeze({
        busy: Boolean(state?.pending),
        uncertain: Boolean(state?.uncertain),
        historyChecked: Boolean(selectedIs(scope,api) && state?.uncertain && state.historyChecked),
      })
    },
  })
}
