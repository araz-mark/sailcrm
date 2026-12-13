/**
 * The lead pipeline vocabulary — the `lead_stages` table behind Settings → Stages.
 *
 * Mirrors `LeadStageResponse` in `backend/services/forms/src/api/schemas.py`
 * after `http.ts` has camelCased the wire payload. A stage is data, not an
 * enum: `slug` is derived once from `name` and never changes (every lead stores
 * the slug), so renaming a stage is safe while reordering changes `position`.
 */
export interface LeadStage {
  id: string
  /** Immutable identifier stored on leads, e.g. `email_sent`. */
  slug: string
  /** Label staff see, e.g. `Email sent`. */
  name: string
  /** 0-based order; the backend renumbers the pipeline 0..n-1 after every write. */
  position: number
  /** Inactive stages stay on stored leads but leave the dropdowns. */
  isActive: boolean
  createdAt: string
  updatedAt: string
}

export interface CreateLeadStageInput {
  name: string
}

export interface UpdateLeadStageInput {
  name?: string
  isActive?: boolean
}

/**
 * The slugs the platform writes itself, mirroring `LeadStage` in
 * `libs/contracts/models/lead.py`: intake files enquiries under `new` and bot
 * signals under `spam`, while `won`/`cold_lead` stamp milestones.
 *
 * They are seeded rows, not protected ones — staff can hide or delete them. The
 * tag only tells them which steps the website fills in automatically.
 */
export const builtInStageSlugs = [
  'new',
  'contacted',
  'qualified',
  'won',
  'lost',
  'cold_lead',
  'spam',
]

export function isBuiltInStage(slug: string): boolean {
  return builtInStageSlugs.includes(slug)
}

/**
 * Fallback label for a slug the stage list has no row for — a lead filed under
 * a stage that was deleted, or the moment before the list loads.
 */
export function stageLabel(slug: string): string {
  if (slug === 'cold_lead') {
    return 'Cold lead'
  }
  return slug.charAt(0).toUpperCase() + slug.slice(1)
}
