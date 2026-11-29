// Immutable identity token for a local editor operation; a switch back to an
// earlier shop/day or rights map must never revive a stale asynchronous read.
export function advanceEditorScope(previous, next) {
  if (previous && previous.contextKey === next.contextKey &&
      previous.design === next.design && previous.imageMap === next.imageMap &&
      previous.disabled === next.disabled) return previous
  return Object.freeze({ ...next })
}

export function isEditorScopeCurrent(snapshot, current, currentDesign) {
  return Boolean(snapshot && snapshot === current && snapshot.contextKey &&
    snapshot.disabled === false && snapshot.design === currentDesign)
}
