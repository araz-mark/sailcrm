import type {
  BookingAnswer,
  BookingDetail,
  BookingListParams,
  BookingListResult,
  BookingQualification,
  BookingRange,
  BookingRangeParams,
  BookingSummary,
  BookingSyncResult,
  BookingSyncStatus,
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
  source?: string | null
  cancelledAt?: string | null
  cancellationReason?: string | null
  cancelledBy?: string | null
  lastSyncedAt?: string | null
  rescheduledFromId?: string | null
  rescheduledToId?: string | null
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
function windowBounds(
  window: BookingWindow,
  range?: BookingRange,
): { from?: string; to?: string; sort: 'asc' | 'desc' } {
  // The calendar hands explicit week bounds; they supersede "now" so the grid
  // can show a week in the past without the Past tab's descending order.
  if (range) {
    return { from: range.from, to: range.to, sort: 'asc' }
  }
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
    source: wire.source === 'calendly_sync' ? 'calendly_sync' : 'website',
    cancelledAt: wire.cancelledAt ?? null,
    cancellationReason: wire.cancellationReason ?? null,
    cancelledBy: wire.cancelledBy ?? null,
    lastSyncedAt: wire.lastSyncedAt ?? null,
    rescheduledFromId: wire.rescheduledFromId ?? null,
    rescheduledToId: wire.rescheduledToId ?? null,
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
      signals !== null && typeof signals === 'object' ? (signals as Record<string, unknown>) : {},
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
  const { from, to, sort } = windowBounds(params.window, params.range)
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

/** Cancel the appointment in Calendly and mirror the result in the diary. */
export async function cancelBooking(id: string, reason?: string): Promise<BookingDetail> {
  const trimmed = reason?.trim()
  return toDetail(
    await http.post<WireBookingDetail>(
      endpoints.bookings.cancel(id),
      trimmed ? { reason: trimmed } : {},
    ),
  )
}

/** Run one reconciliation sweep against Calendly. */
export async function syncBookings(): Promise<BookingSyncResult> {
  return http.post<BookingSyncResult>(endpoints.bookings.sync)
}

export async function getBookingSyncStatus(): Promise<BookingSyncStatus> {
  return http.get<BookingSyncStatus>(endpoints.bookings.syncStatus)
}

const RANGE_PAGE_SIZE = 100
const RANGE_MAX_PAGES = 5

/**
 * Every appointment inside one calendar window (one week on the grid).
 *
 * The diary endpoint pages at 100, so a normal week fits the first request;
 * the loop only runs if a week holds more calls than that, and stops after
 * five pages so a bad `total` cannot fetch forever.
 */
export async function listBookingsInRange(params: BookingRangeParams): Promise<BookingListResult> {
  const range: BookingRange = { from: params.from, to: params.to }
  const pageParams = {
    window: 'all' as const,
    range,
    search: params.search,
    method: params.method,
    profession: params.profession,
    status: params.status,
  }

  const first = await listBookings({ ...pageParams, page: 1, pageSize: RANGE_PAGE_SIZE })
  if (first.items.length >= first.total) {
    return first
  }

  const items = [...first.items]
  for (let page = 2; page <= RANGE_MAX_PAGES && items.length < first.total; page += 1) {
    const next = await listBookings({ ...pageParams, page, pageSize: RANGE_PAGE_SIZE })
    if (next.items.length === 0) {
      break
    }
    items.push(...next.items)
  }
  return { ...first, items }
}
