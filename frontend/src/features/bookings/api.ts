import type {
  BookingAnswer,
  BookingDetail,
  BookingListParams,
  BookingListResult,
  BookingQualification,
  BookingSummary,
  BookingWindow,
  UnansweredQuestion,
} from '@/features/bookings/types'
import { leadPriorities } from '@/features/leads/types'
import { endpoints } from '@/lib/api/endpoints'
import { http } from '@/lib/api/http'

/**
 * Transport for `backend/services/booking` (staff reads at `/api/v1/bookings`).
 *
 * Like the forms slice there is deliberately no mock branch: a row only exists
 * because a visitor booked, so a fabricated diary would hide a broken wizard
 * instead of showing an empty one.
 */

/** `BookingSummary`. `http.ts` has already camelCased the payload. */
interface WireBooking {
  id: string
  bookingRef: string
  status: string
  startUtc: string
  endUtc: string
  durationMinutes: number
  method: string
  profession?: string | null
  inviteeTimezone?: string | null
  questionsSkipped?: boolean | null
  locationFallback?: boolean | null
  qualification?: { tags?: string[] | null; priority?: string | null; signals?: unknown } | null
  joinUrl?: string | null
  cancelUrl?: string | null
  rescheduleUrl?: string | null
  leadId: string
  firstName?: string | null
  lastName?: string | null
  email?: string | null
  telephone?: string | null
  sector?: string | null
  sourcePage?: string | null
  createdAt: string
}

interface WireBookingAnswer {
  questionId: string
  section: string
  sectionLabel?: string | null
  questionLabel: string
  answerType: string
  answerValues?: string[] | null
  answerLabels?: string[] | null
  answerText?: string | null
  position?: number | null
}

interface WireBookingDetail extends WireBooking {
  provider?: string | null
  eventTypeUri?: string | null
  locationKind?: string | null
  locationValue?: string | null
  eventUri?: string | null
  inviteeUri?: string | null
  updatedAt?: string | null
  answers?: WireBookingAnswer[] | null
  unanswered?: WireUnansweredQuestion[] | null
}

interface WireUnansweredQuestion {
  questionId: string
  section: string
  sectionLabel?: string | null
  questionLabel: string
}

/** `ListBookingsResponse`: the page plus its `meta` block. */
interface WireBookingPage {
  items: WireBooking[]
  meta: {
    page: number
    pageSize: number
    totalItems: number
  }
}

/**
 * The window each tab asks for.
 *
 * "Now" is resolved here, on the client, because the API takes an explicit
 * window and holds no clock of its own — so the Upcoming tab means "from this
 * moment on" and Past means "everything before it", newest first.
 */
function windowBounds(window: BookingWindow): { from?: string; to?: string; sort: 'asc' | 'desc' } {
  const now = new Date().toISOString()
  if (window === 'upcoming') {
    return { from: now, sort: 'asc' }
  }
  if (window === 'past') {
    return { to: now, sort: 'desc' }
  }
  return { sort: 'desc' }
}

function toSummary(wire: WireBooking): BookingSummary {
  return {
    id: wire.id,
    bookingRef: wire.bookingRef,
    status: wire.status,
    startUtc: wire.startUtc,
    endUtc: wire.endUtc,
    durationMinutes: wire.durationMinutes,
    method: wire.method,
    profession: wire.profession ?? null,
    inviteeTimezone: wire.inviteeTimezone ?? null,
    questionsSkipped: wire.questionsSkipped ?? false,
    locationFallback: wire.locationFallback ?? false,
    qualification: toQualification(wire.qualification),
    joinUrl: wire.joinUrl ?? null,
    cancelUrl: wire.cancelUrl ?? null,
    rescheduleUrl: wire.rescheduleUrl ?? null,
    leadId: wire.leadId,
    firstName: wire.firstName ?? null,
    lastName: wire.lastName ?? null,
    email: wire.email ?? null,
    telephone: wire.telephone ?? null,
    sector: wire.sector ?? null,
    sourcePage: wire.sourcePage ?? null,
    createdAt: wire.createdAt,
  }
}

function toAnswer(wire: WireBookingAnswer): BookingAnswer {
  return {
    questionId: wire.questionId,
    section: wire.section,
    sectionLabel: wire.sectionLabel ?? null,
    questionLabel: wire.questionLabel,
    answerType: wire.answerType,
    answerValues: wire.answerValues ?? [],
    answerLabels: wire.answerLabels ?? wire.answerValues ?? [],
    answerText: wire.answerText ?? null,
    position: wire.position ?? 0,
  }
}

function toUnanswered(wire: WireUnansweredQuestion): UnansweredQuestion {
  return {
    questionId: wire.questionId,
    section: wire.section,
    sectionLabel: wire.sectionLabel ?? null,
    questionLabel: wire.questionLabel,
  }
}

function toQualification(wire: WireBooking['qualification']): BookingQualification {
  const priority = wire?.priority ?? ''
  const signals = wire?.signals
  return {
    tags: wire?.tags ?? [],
    priority: (leadPriorities as readonly string[]).includes(priority)
      ? (priority as BookingQualification['priority'])
      : null,
    signals:
      signals !== null && typeof signals === 'object'
        ? (signals as Record<string, unknown>)
        : {},
  }
}

function toDetail(wire: WireBookingDetail): BookingDetail {
  return {
    ...toSummary(wire),
    provider: wire.provider ?? 'calendly',
    eventTypeUri: wire.eventTypeUri ?? null,
    locationKind: wire.locationKind ?? null,
    locationValue: wire.locationValue ?? null,
    eventUri: wire.eventUri ?? null,
    inviteeUri: wire.inviteeUri ?? null,
    updatedAt: wire.updatedAt ?? null,
    answers: (wire.answers ?? []).map(toAnswer),
    unanswered: (wire.unanswered ?? []).map(toUnanswered),
  }
}

export async function listBookings(params: BookingListParams): Promise<BookingListResult> {
  const { from, to, sort } = windowBounds(params.window)
  const page = await http.get<WireBookingPage>(endpoints.bookings.list, {
    params: {
      page: params.page,
      pageSize: params.pageSize,
      search: params.search || undefined,
      // 'all' is a UI-only value; dropping the parameter leaves the whole
      // diary in place rather than matching a status called "all".
      method: params.method === 'all' ? undefined : params.method,
      profession: params.profession === 'all' ? undefined : params.profession,
      status: params.status === 'all' ? undefined : params.status,
      leadId: params.leadId,
      from,
      to,
      sort,
    },
  })

  return {
    items: page.items.map(toSummary),
    total: page.meta.totalItems,
    page: page.meta.page,
    pageSize: page.meta.pageSize,
  }
}

export async function getBooking(id: string): Promise<BookingDetail> {
  return toDetail(await http.get<WireBookingDetail>(endpoints.bookings.detail(id)))
}
