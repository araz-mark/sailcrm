/**
 * The marketing source catalogue — the `lead_sources` table behind
 * Settings → Sources and the Source picker on every lead.
 *
 * Mirrors `LeadSourceResponse` in `backend/services/forms/src/api/schemas.py`
 * after `http.ts` has camelCased the wire payload. A source is data, not an
 * enum: `slug` is derived once from `name` and never changes (every lead stores
 * the slug), so renaming a source is safe while reordering changes `position`.
 *
 * Nothing is seeded — the company decides which channels it buys — so an empty
 * catalogue is the normal starting state.
 */
export interface LeadSource {
  id: string
  /** Immutable identifier stored on leads, e.g. `google_ads`. */
  slug: string
  /** Label staff see, e.g. `Google Ads`. */
  name: string
  /** 0-based order; the backend renumbers the list 0..n-1 after every write. */
  position: number
  /** Inactive sources stay on stored leads but leave the dropdowns. */
  isActive: boolean
  createdAt: string
  updatedAt: string
}

export interface CreateLeadSourceInput {
  name: string
}

export interface UpdateLeadSourceInput {
  name?: string
  isActive?: boolean
}

/**
 * Fallback label for a slug the catalogue has no row for — a lead carrying a
 * source that was deleted, or the moment before the list loads.
 */
export function sourceLabel(slug: string): string {
  return slug
    .split('_')
    .filter(Boolean)
    .map((word) => word.charAt(0).toUpperCase() + word.slice(1))
    .join(' ')
}
