import type { LeadPriority } from '@/features/leads/types'

/**
 * Discovery calls booked through the website wizard.
 *
 * Mirrors `backend/services/booking/src/api/schemas.py` (`BookingSummary`,
 * `BookingDetail`, `BookingAnswer`) after `http.ts` has camelCased the wire
 * payload. The appointment is stored on our side and mirrored to Calendly, so
 * every row carries the Calendly links staff follow instead of opening the
 * vendor dashboard.
 */

/** `bookings.status`. Webhooks and the sync keep cancelled/rescheduled rows in step. */
export type BookingStatus = 'booked' | 'cancelled' | 'rescheduled' | 'failed'

/** `bookings.source`: booked through the wizard, or imported by the Calendly sync. */
export type BookingSource = 'website' | 'calendly_sync'

/** How the call happens. One Calendly event type, so this is a location choice. */
export type MeetingMethod = 'phone' | 'teams' | 'zoom'

/** Filter value; `'all'` omits the parameter rather than matching nothing. */
export type BookingStatusFilter = BookingStatus | 'all'
export type MeetingMethodFilter = MeetingMethod | 'all'

/** Any profession slug from `booking.json`; the API owns the vocabulary. */
export type ProfessionSlug = string
export type ProfessionFilter = ProfessionSlug | 'all'

/**
 * The three views of the diary.
 *
 * `upcoming` and `past` are the same query with a different side of "now" and
 * its own sort direction, because the backend deliberately holds no notion of
 * now: a page left open keeps answering the window it asked for.
 */
export type BookingWindow = 'upcoming' | 'past' | 'all'

/** Which presentation the Bookings page is showing. */
export type BookingView = 'table' | 'calendar'

/**
 * An explicit range on `startUtc`, used by the calendar week instead of the
 * tabs' "now" split. `from` is inclusive, `to` exclusive — mirroring the API.
 */
export interface BookingRange {
  from: string
  to: string
}

/** One row of the diary. */
export interface BookingSummary {
  id: string
  /** `SIAL-YYMMDD-XXXXXX`, read over the phone and used in staff search. */
  bookingRef: string
  status: string
  startUtc: string
  endUtc: string
  durationMinutes: number
  method: string
  profession: ProfessionSlug | null
  inviteeTimezone: string | null
  /** True when the visitor booked through "book without answering". */
  questionsSkipped: boolean
  /**
   * True when Calendly used the event type's default location because the
   * requested kind is not configured. Staff must know before dialling.
   */
  locationFallback: boolean
  /** Derived triage; the lead carries the same tags with a `booking:` prefix. */
  qualification: BookingQualification
  joinUrl: string | null
  cancelUrl: string | null
  rescheduleUrl: string | null
  leadId: string
  firstName: string | null
  lastName: string | null
  email: string | null
  telephone: string | null
  sector: string | null
  sourcePage: string | null
  /** Where the appointment entered the diary. */
  source: BookingSource
  cancelledAt: string | null
  cancellationReason: string | null
  /** Who ended the appointment: `invitee`, `host` (Calendly) or `staff`. */
  cancelledBy: string | null
  /** Last time the Calendly sync or a webhook touched this row. */
  lastSyncedAt: string | null
  /** The appointment this one replaced, or became, after a reschedule. */
  rescheduledFromId: string | null
  rescheduledToId: string | null
  createdAt: string
}

/** One stored answer, in slugs and in the words the visitor read. */
export interface BookingAnswer {
  questionId: string
  section: string
  sectionLabel: string | null
  questionLabel: string
  answerType: string
  answerValues: string[]
  answerLabels: string[]
  answerText: string | null
  position: number
}

/** A question the visitor was asked and left blank. */
export interface UnansweredQuestion {
  questionId: string
  section: string
  sectionLabel: string | null
  questionLabel: string
}

/**
 * Derived triage, written by the booker and mirrored onto the lead.
 *
 * Never shown to the visitor (it would be a scoring rubric in their face), so
 * the drawer is the only place staff see why a call was rated high.
 */
export interface BookingQualification {
  tags: string[]
  priority: LeadPriority | null
  signals: Record<string, unknown>
}

export interface BookingDetail extends BookingSummary {
  provider: string
  eventTypeUri: string | null
  locationKind: string | null
  locationValue: string | null
  eventUri: string | null
  inviteeUri: string | null
  updatedAt: string | null
  answers: BookingAnswer[]
  unanswered: UnansweredQuestion[]
}

export interface BookingListParams {
  page: number
  pageSize: number
  window: BookingWindow
  search?: string
  method: MeetingMethodFilter
  profession: ProfessionFilter
  status: BookingStatusFilter
  /** Narrow the diary to one lead; used by the submission drawer. */
  leadId?: string
  /**
   * Explicit bounds for the calendar week. When present they supersede the
   * window's "now" split, and the API is asked for the range ascending.
   */
  range?: BookingRange
}

/** What the calendar grid asks for: one week's range plus the shared filters. */
export interface BookingRangeParams {
  from: string
  to: string
  search?: string
  method: MeetingMethodFilter
  profession: ProfessionFilter
  status: BookingStatusFilter
}

export interface BookingListResult {
  items: BookingSummary[]
  total: number
  page: number
  pageSize: number
}

/** Outcome of `POST /bookings/sync` (one reconciliation sweep). */
export interface BookingSyncResult {
  imported: number
  updated: number
  cancelled: number
  rescheduled: number
  unchanged: number
  skipped: number
  scannedEvents: number
  scannedInvitees: number
  pendingWebhooks: number
  lastSyncedAt: string
}

/** `GET /bookings/sync-status`: configuration and freshness of the Calendly link. */
export interface BookingSyncStatus {
  configured: boolean
  syncConfigured: boolean
  syncEnabled: boolean
  webhookConfigured: boolean
  lastSyncedAt: string | null
  lastWebhookAt: string | null
  pendingWebhooks: number
}
