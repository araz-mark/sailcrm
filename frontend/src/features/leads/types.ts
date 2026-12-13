/**
 * Website form intake, as the staff side sees it.
 *
 * Mirrors `backend/services/forms/src/api/schemas.py` (`SubmissionSummary`,
 * `SubmissionDetail`) after `http.ts` has camelCased the wire payload.
 */

/**
 * Pipeline stage slug.
 *
 * The vocabulary lives in the `lead_stages` table and is managed under
 * Settings → Stages, so this is any slug the API returns — not a closed union.
 * Read the options and labels through `features/stages`.
 */
export type LeadStage = string

/**
 * Marketing source slug.
 *
 * The vocabulary lives in the `lead_sources` table and is managed under
 * Settings → Sources, so this is any slug the API returns — not a closed union.
 * A lead carries no source until staff pick one. Read the options and labels
 * through `features/sources`.
 */
export type LeadSourceSlug = string

/** Triage weight — `LeadPriority`. */
export type LeadPriority = 'high' | 'medium' | 'low'

export const leadPriorities: LeadPriority[] = ['high', 'medium', 'low']

/** Whether the lead is still being worked — `LeadOpenStatus`. */
export type LeadOpenStatus = 'active' | 'inactive'

export const leadOpenStatuses: LeadOpenStatus[] = ['active', 'inactive']

export function leadPriorityLabel(priority: string): string {
  return priority.charAt(0).toUpperCase() + priority.slice(1)
}

/** Which form on the marketing site was submitted (`FORM_KEYS` on the backend). */
export type FormKey = 'free_consultation' | 'enquiry_card' | 'contact_enquiry' | 'booking_request'

const formKeyLabels: Record<FormKey, string> = {
  free_consultation: 'Free consultation',
  enquiry_card: 'Enquiry',
  contact_enquiry: 'Contact page',
  // Written by the booking service when a Calendly appointment is confirmed, so
  // the lead keeps the submission evidence every lead row requires.
  booking_request: 'Book a call',
}

export const formKeys: FormKey[] = [
  'free_consultation',
  'enquiry_card',
  'contact_enquiry',
  'booking_request',
]

export function formKeyLabel(key: string): string {
  return (formKeyLabels as Record<string, string>)[key] ?? key
}

/** The `lead` block every submission carries. */
export interface LeadSummary {
  id: string | null
  stage: LeadStage | null
  /** Marketing source slug; null until staff attribute the lead. */
  source: LeadSourceSlug | null
  /** User id of the staff member who owns the lead. */
  owner: string | null
  priority: LeadPriority | null
  followupDate: string | null
  updatedAt?: string | null
}

/** The lead detail response widens the summary with what staff filled in. */
export interface LeadDetail extends LeadSummary {
  businessName: string | null
  streetAddress: string | null
  city: string | null
  postalCode: string | null
  website: string | null
  role: string | null
  tags: string[]
  /** User ids allowed to view and edit the lead alongside the owner. */
  followers: string[]
  openStatus: LeadOpenStatus | null
  closedAt: string | null
  wonAt: string | null
  coldLeadAt: string | null
}

export interface FormSubmission {
  id: string
  formKey: string
  /** Where the form lives on the site, e.g. `/sector/accountants-for-locum-doctors/`. */
  sourcePage: string
  firstName: string
  lastName: string
  email: string
  /** E.164 when the number could be parsed; null otherwise. */
  telephone: string | null
  /**
   * Exactly what the visitor typed. The fallback a phone cell shows when the
   * number could not be normalised (a mobile quoted without its trunk zero, a
   * typo, a foreign format), so a lead never looks like it has no phone.
   */
  telephoneRaw: string | null
  practiceName: string | null
  services: string[]
  /** True when the invisible field a human never fills was filled. */
  honeypotFilled: boolean
  /**
   * Why intake filed this enquiry under the spam stage: `honeypot`,
   * `too-fast`, or the reCAPTCHA reason (`low-score`, `action-mismatch`, …).
   * Empty on a lead that was not flagged.
   */
  spamSignals: string[]
  createdAt: string
  lead: LeadSummary
}

export interface FormSubmissionDetail extends FormSubmission {
  lead: LeadDetail
  pageUrl: string | null
  referrer: string | null
  sector: string | null
  message: string | null
  extra: Record<string, unknown>
  payload: Record<string, unknown>
  submittedInMs: number | null
  userAgent: string | null
  clientIpHash: string | null
  /**
   * Where the visitor was, resolved once at intake from their IP (never the
   * address staff may type on the lead). Null when it could not be resolved —
   * a private address, a throttled provider or a stripped proxy header.
   */
  clientCity: string | null
  clientRegion: string | null
  /** ISO 3166-1 alpha-2, e.g. `GB`. */
  clientCountryCode: string | null
  /** Which source answered: `cloudflare` (proxy headers) or `lookup`. */
  clientGeoSource: string | null
  idempotencyKey: string | null
  /** Google v3 score, 0-1; null when the token was never scored. */
  recaptchaScore: number | null
  /** `null` means unscored (no token, no secret, verifier unreachable). */
  recaptchaVerified: boolean | null
  /** Short slug behind the verdict, e.g. `verified`, `low-score`, `missing-token`. */
  recaptchaReason: string | null
  /** The host Google says the token was solved on. */
  recaptchaHostname: string | null
}

export interface SubmissionListParams {
  page: number
  pageSize: number
  search?: string
  /** `'all'` omits the filter, which is what makes the backend hide spam. */
  stage: LeadStage | 'all'
  formKey: FormKey | 'all'
}

/**
 * Fields staff can edit on a lead; milestones are stamped server-side.
 *
 * The lead view is one record even though it is stored on two tables: the
 * contact block (`firstName` … `message`) and the attribution facts
 * (`formKey`, `sourcePage`, `pageUrl`, `referrer`) are the normalised
 * projection of the enquiry on `form_submissions`, and the backend never
 * rewrites the raw payload those columns came from.
 */
export interface LeadPatch {
  // Pipeline
  stage?: LeadStage
  source?: LeadSourceSlug | null
  owner?: string | null
  priority?: LeadPriority
  openStatus?: LeadOpenStatus
  followupDate?: string | null
  tags?: string[]
  followers?: string[]

  // Lead record
  role?: string | null
  businessName?: string | null
  streetAddress?: string | null
  city?: string | null
  postalCode?: string | null
  website?: string | null

  // Enquiry corrections
  firstName?: string
  lastName?: string
  email?: string
  telephone?: string | null
  message?: string | null
  sector?: string | null
  services?: string[]
  formKey?: string
  sourcePage?: string
  pageUrl?: string | null
  referrer?: string | null
}

export interface SubmissionListResult {
  items: FormSubmission[]
  total: number
  page: number
  pageSize: number
}

/**
 * The dashboard's follow-up queue.
 *
 * Mirrors `FollowupLead` and its parts in
 * `backend/services/forms/src/api/schemas.py` after `http.ts` has camelCased
 * the wire payload. A row *is* a `FormSubmissionDetail` — that is what makes a
 * drawer open without a request — plus the queue's own facts: which side of
 * today the date falls on, the Calendly appointment(s), the attribution, and
 * the sections the drawer will grow into.
 */
export type FollowupBucket = 'overdue' | 'upcoming'

/** One appointment behind a lead (`BookingBrief`), trimmed for the queue. */
export interface FollowupBooking {
  id: string
  /** `SIAL-YYMMDD-XXXXXX`, read over the phone and used in staff search. */
  bookingRef: string
  status: string
  /** How the call happens; the queue names it `meetingMethod`, the diary `method`. */
  meetingMethod: string
  profession: string | null
  startUtc: string
  endUtc: string
  durationMinutes: number
  inviteeTimezone: string
  locationKind: string | null
  locationValue: string | null
  /** True when Calendly fell back to the event type's default location. */
  locationFallback: boolean
  joinUrl: string | null
  cancelUrl: string | null
  rescheduleUrl: string | null
  questionsSkipped: boolean
  /** How many answers exist; the questionnaire itself stays on the booking detail. */
  answersCount: number
  createdAt: string
}

/** One marketing touch (`MarketingTouchBrief`), flattened for the drawer. */
export interface MarketingTouch {
  source: string | null
  channel: string | null
  utmSource: string | null
  utmMedium: string | null
  utmCampaign: string | null
  gclid: string | null
  fbclid: string | null
  landingUrl: string | null
  occurredAt: string | null
}

/**
 * How the enquiry arrived (`LeadTracking`): the columns intake captured, plus
 * the first and last touch tracking wrote. Every campaign field is empty when
 * the visitor refused analytics consent — that is a normal lead, not an error.
 */
export interface LeadTracking {
  pageUrl: string | null
  referrer: string | null
  sourcePage: string
  formKey: string
  website: string | null
  visitorId: string | null
  sessionId: string | null
  firstTouch: MarketingTouch | null
  lastTouch: MarketingTouch | null
}

/**
 * Reserved drawer sections (`LeadRelatedStub`).
 *
 * The payload carries them from day one so adding notes (or proposals,
 * documents, workflows) is a backend loader and no contract change. Empty
 * means "nothing recorded", never "not supported".
 */
export interface LeadRelated {
  notes: Record<string, unknown>[]
  proposals: Record<string, unknown>[]
  documents: Record<string, unknown>[]
  workflows: Record<string, unknown>[]
}

/** One lead due a follow-up, with everything its drawer renders. */
export interface FollowupLead extends FormSubmissionDetail {
  bucket: FollowupBucket
  /** Whole days until the follow-up; negative once the date has passed. */
  daysFromNow: number | null
  /** The call staff care about next: the next live one, else the most recent. */
  booking: FollowupBooking | null
  /** Every appointment for the lead, newest start first. */
  bookings: FollowupBooking[]
  tracking: LeadTracking
  related: LeadRelated
}

/** How the queue was built, so the page can show its freshness. */
export interface FollowupQueueMeta {
  windowDays: number
  includeSpam: boolean
  limit: number
  totalItems: number
  overdueItems: number
  upcomingItems: number
  generatedAt: string
  /** How long the backend reuses its cached copy. */
  ttlSeconds: number
  /** True when the backend answered from Redis. */
  cached: boolean
}

export interface FollowupQueueParams {
  days: number
  includeSpam: boolean
  limit?: number
  /** Skip the backend's cached copy and rebuild it. */
  refresh?: boolean
}

export interface FollowupQueueResult {
  items: FollowupLead[]
  meta: FollowupQueueMeta
}
