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

/** `bookings.status`. Only `booked` is produced today; webhooks add the rest. */
export type BookingStatus = 'booked' | 'cancelled' | 'rescheduled' | 'failed'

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
}

export interface BookingListResult {
  items: BookingSummary[]
  total: number
  page: number
  pageSize: number
}
