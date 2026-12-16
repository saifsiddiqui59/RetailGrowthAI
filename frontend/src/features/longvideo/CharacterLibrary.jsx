import { useState } from 'react'
import { CHARACTER_CATALOG } from './character-catalog.mjs'
import { artworkLabel, inspectCast, searchCharacters } from './character-availability.mjs'

export function CharacterLibrary() {
  const [query, setQuery] = useState('')
  const matches = searchCharacters(query)
  return <details className="rg-job-progress" aria-label="Reusable story character library">
    <summary><strong>Character library · {CHARACTER_CATALOG.length} profiles</strong></summary>
    <p className="rg-subtle">Browse original characters by name, role or appearance. A profile is not a finished cartoon asset. No custom puppet is approved for rendering yet.</p>
    <label className="rg-field">Search characters
      <input type="search" value={query} maxLength={100} onChange={e => setQuery(e.target.value)} placeholder="Raju, teacher, cat, राजू…" />
    </label>
    <p role="status">{matches.length} matching profiles</p>
    <ul className="rg-long-video-cast" style={{ maxHeight: '24rem', overflowY: 'auto' }}>
      {matches.map(c => <li key={c.id}>
        <strong>{c.name} · {c.name_hi}</strong> — {c.role}
        <p>{c.description}</p><p className="rg-subtle">{c.personality} · {c.voice_type || 'Voice not assigned'} · {artworkLabel(c)}</p>
      </li>)}
    </ul>
  </details>
}

export function CastAvailability({ cast }) {
  const rows = inspectCast(cast)
  if (!rows.length) return <section className="rg-job-progress" aria-label="Character availability"><strong>Character availability</strong><p>No cast to check yet.</p></section>
  const matched = rows.filter(r => r.nameMatch).length
  return <section className="rg-job-progress" aria-label="Character availability">
    <h4>Character availability before video creation</h4>
    <p role="status">{matched}/{rows.length} named characters match library profiles. {rows.filter(r => r.customReady).length}/{rows.length} custom puppets are render-ready.</p>
    <p className="rg-subtle">Catalog snapshot only (not a live storage probe). A name match is not identity or visual approval. The current renderer uses generic human/cat rigs; custom painted assets are not connected yet.</p>
    <ul className="rg-long-video-cast">
      {rows.map(r => <li key={r.slot}>
        <strong>{r.name}</strong> — {artworkLabel(r.profile)}
        {r.profile && <p className="rg-subtle">{r.profile.name} · {r.profile.role} · {r.profile.description}. Missing artwork: {r.profile.artwork.missing_parts.join(', ') || 'none'}.</p>}
        {r.profile && !r.speciesMatch && <p className="rg-subtle">Catalog species and script species do not match or are not supported; do not assume the same character.</p>}
        <p className="rg-subtle">{r.renderer === 'generic_supported' ? 'Generic rig type supported; exact library appearance is not guaranteed.' : 'Renderer compatibility unverified; check this character before approval.'}</p>
      </li>)}
    </ul>
    <p>Review the cast before approving. If you want the exact catalog artwork, keep the draft and wait for its puppet assets to be approved. No extra images or paid generation are triggered by this check.</p>
  </section>
}
