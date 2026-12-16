import { CHARACTER_CATALOG } from './character-catalog.mjs'

export const normalizeCharacterName = value => typeof value === 'string'
  ? value.normalize('NFKC').trim().toLowerCase().replace(/[\s_-]+/gu, ' ')
  : ''

const indexes = new Map()
for (const profile of CHARACTER_CATALOG) {
  for (const alias of new Set([profile.id, profile.name, profile.name_hi, ...profile.aliases].map(normalizeCharacterName))) {
    const matches = indexes.get(alias) || []
    matches.push(profile)
    indexes.set(alias, matches)
  }
}

export function findCharacter(name) {
  const matches = indexes.get(normalizeCharacterName(name)) || []
  return matches.length === 1 ? matches[0] : null
}

export function searchCharacters(query) {
  const term = normalizeCharacterName(query)
  return CHARACTER_CATALOG.filter(c => !term ||
    [c.id, c.name, c.name_hi, c.kind, c.age, c.role, c.description, c.personality, ...c.aliases]
      .some(v => normalizeCharacterName(v).includes(term)))
}

export function artworkLabel(profile) {
  if (!profile) return 'No catalog profile'
  if (profile.artwork.status === 'partial_candidate') return 'Partial artwork (not rig-approved)'
  return 'Artwork planned (not generated)'
}

// Exact name lookup is advisory only: a writer can invent another character
// with the same name. Never infer custom puppet compatibility from a name or
// allow a browser-side check to grant storage or render authorization.
export function inspectCast(cast) {
  if (!cast || typeof cast !== 'object' || Array.isArray(cast)) return []
  return Object.entries(cast).filter(([slot]) => slot !== 'narrator').map(([slot, value]) => {
    const actor = value && typeof value === 'object' ? value : {}
    const profile = findCharacter(actor.name)
    const species = actor.appearance?.species
    const compatible = profile && ((profile.kind === 'human' && species === 'human') ||
      (profile.kind === 'cat' && species === 'cat'))
    return {
      slot, name: typeof actor.name === 'string' && actor.name.trim() ? actor.name : slot,
      profile, nameMatch: Boolean(profile),
      renderer: species === 'human' || species === 'cat' ? 'generic_supported' : 'unverified',
      speciesMatch: Boolean(compatible),
      // #1445 assets are not wired into the deployed renderer; no custom rig is
      // approved today, even if the catalog name and appearance match.
      customReady: false,
    }
  })
}
