import type {
  FollowupBooking,
  FollowupLead,
  FollowupQueueMeta,
  FollowupQueueParams,
  FollowupQueueResult,
  FormSubmission,
  FormSubmissionDetail,
  LeadDetail,
  LeadOpenStatus,
  LeadPatch,
  LeadPriority,
  LeadRelated,
  LeadStage,
  LeadTracking,
  MarketingTouch,
  SubmissionListParams,
  SubmissionListResult,
} from '@/features/leads/types'
import { leadOpenStatuses, leadPriorities } from '@/features/leads/types'
import { endpoints } from '@/lib/api/endpoints'
import { http } from '@/lib/api/http'

/**
 * Transport for `backend/services/forms` (mounted at `/api/v1/forms`).
 *
 * There is deliberately no mock branch, unlike the other slices: these rows
 * only exist because a visitor submitted one, so a fabricated list would hide a
 * broken intake instead of surfacing it.
 */

interface WireLead {
  id: string | null
  stage: string | null
  source?: string | null
  owner: string | null
  priority: string | null
  followupDate: string | null
  updatedAt?: string | null
}

interface WireLeadDetail extends WireLead {
  businessName?: string | null
  streetAddress?: string | null
  city?: string | null
  postalCode?: string | null
  website?: string | null
  role?: string | null
  tags?: string[] | null
  followers?: string[] | null
  openStatus?: string | null
  closedAt?: string | null
  wonAt?: string | null
  coldLeadAt?: string | null
}

interface WireSubmission {
  id: string
  formKey: string
  sourcePage: string
  firstName: string
  lastName: string
  email: string
  telephone?: string | null
  telephoneRaw?: string | null
  practiceName?: string | null
  services?: string[] | null
  honeypotFilled?: boolean | null
  spamSignals?: string[] | null
  createdAt: string
  lead?: WireLead | null
}

interface WireSubmissionDetail extends WireSubmission {
  lead?: WireLeadDetail | null
  pageUrl?: string | null
  referrer?: string | null
  sector?: string | null
  message?: string | null
  extra?: Record<string, unknown> | null
  payload?: Record<string, unknown> | null
  submittedInMs?: number | null
  userAgent?: string | null
  clientIpHash?: string | null
  clientCity?: string | null
  clientRegion?: string | null
  clientCountryCode?: string | null
  clientGeoSource?: string | null
  idempotencyKey?: string | null
  recaptchaScore?: number | null
  recaptchaVerified?: boolean | null
  recaptchaReason?: string | null
  recaptchaHostname?: string | null
}

/** `ListSubmissionsResponse`: the page plus its `meta` block. */
interface WireSubmissionPage {
  items: WireSubmission[]
  meta: {
    page: number
    pageSize: number
    totalItems: number
  }
}

/** `BookingBrief` inside a follow-up row. */
interface WireFollowupBooking {
  id: string
  bookingRef: string
  status: string
  meetingMethod: string
  profession?: string | null
  startUtc: string
  endUtc: string
  durationMinutes: number
  inviteeTimezone: string
  locationKind?: string | null
  locationValue?: string | null
  locationFallback?: boolean | null
  joinUrl?: string | null
  cancelUrl?: string | null
  rescheduleUrl?: string | null
  questionsSkipped?: boolean | null
  answersCount?: number | null
  createdAt: string
}

interface WireMarketingTouch {
  source?: string | null
  channel?: string | null
  utmSource?: string | null
  utmMedium?: string | null
  utmCampaign?: string | null
  gclid?: string | null
  fbclid?: string | null
  landingUrl?: string | null
  occurredAt?: string | null
}

interface WireLeadTracking {
  pageUrl?: string | null
  referrer?: string | null
  sourcePage: string
  formKey: string
  website?: string | null
  visitorId?: string | null
  sessionId?: string | null
  firstTouch?: WireMarketingTouch | null
  lastTouch?: WireMarketingTouch | null
}

interface WireLeadRelated {
  notes?: Record<string, unknown>[] | null
  proposals?: Record<string, unknown>[] | null
  documents?: Record<string, unknown>[] | null
  workflows?: Record<string, unknown>[] | null
}

/** `FollowupLead`: a submission detail plus the queue's own facts. */
interface WireFollowupLead extends WireSubmissionDetail {
  bucket: 'overdue' | 'upcoming'
  daysFromNow?: number | null
  booking?: WireFollowupBooking | null
  bookings?: WireFollowupBooking[] | null
  tracking?: WireLeadTracking | null
  related?: WireLeadRelated | null
}

/** `FollowupQueueResponse`. */
interface WireFollowupQueue {
  items: WireFollowupLead[]
  meta: {
    windowDays: number
    includeSpam: boolean
    limit: number
    totalItems: number
    overdueItems: number
    upcomingItems: number
    generatedAt: string
    ttlSeconds: number
    cached: boolean
  }
}

/**
 * Stage slugs come from the `lead_stages` table, so anything the API sends is
 * valid here — an unknown value simply has no name until the list loads.
 */
function toLeadStage(value: string | null | undefined): LeadStage | null {
  const slug = value?.trim()
  return slug ? slug : null
}

function toLeadPriority(value: string | null | undefined): LeadPriority | null {
  return leadPriorities.includes(value as LeadPriority) ? (value as LeadPriority) : null
}

function toLeadOpenStatus(value: string | null | undefined): LeadOpenStatus | null {
  return leadOpenStatuses.includes(value as LeadOpenStatus) ? (value as LeadOpenStatus) : null
}

function toLeadDetail(wire: WireLeadDetail | null | undefined): LeadDetail {
  return {
    id: wire?.id ?? null,
    stage: toLeadStage(wire?.stage),
    owner: wire?.owner ?? null,
    priority: toLeadPriority(wire?.priority),
    followupDate: wire?.followupDate ?? null,
    updatedAt: wire?.updatedAt ?? null,
    source: wire?.source?.trim() || null,
    businessName: wire?.businessName ?? null,
    streetAddress: wire?.streetAddress ?? null,
    city: wire?.city ?? null,
    postalCode: wire?.postalCode ?? null,
    website: wire?.website ?? null,
    role: wire?.role ?? null,
    tags: wire?.tags ?? [],
    followers: wire?.followers ?? [],
    openStatus: toLeadOpenStatus(wire?.openStatus),
    closedAt: wire?.closedAt ?? null,
    wonAt: wire?.wonAt ?? null,
    coldLeadAt: wire?.coldLeadAt ?? null,
  }
}

function toSubmission(wire: WireSubmission): FormSubmission {
  return {
    id: wire.id,
    formKey: wire.formKey,
    sourcePage: wire.sourcePage,
    firstName: wire.firstName,
    lastName: wire.lastName,
    email: wire.email,
    telephone: wire.telephone ?? null,
    telephoneRaw: wire.telephoneRaw?.trim() || null,
    practiceName: wire.practiceName?.trim() || null,
    services: wire.services ?? [],
    honeypotFilled: wire.honeypotFilled ?? false,
    spamSignals: wire.spamSignals ?? [],
    createdAt: wire.createdAt,
    lead: {
      id: wire.lead?.id ?? null,
      stage: toLeadStage(wire.lead?.stage),
      source: wire.lead?.source?.trim() || null,
      owner: wire.lead?.owner ?? null,
      priority: toLeadPriority(wire.lead?.priority),
      followupDate: wire.lead?.followupDate ?? null,
      updatedAt: wire.lead?.updatedAt ?? null,
    },
  }
}

export async function listSubmissions(params: SubmissionListParams): Promise<SubmissionListResult> {
  const page = await http.get<WireSubmissionPage>(endpoints.forms.submissions, {
    params: {
      page: params.page,
      pageSize: params.pageSize,
      search: params.search,
      // 'all' is a UI-only value; dropping the param leaves the backend's
      // default in place, which excludes spam.
      stage: params.stage === 'all' ? undefined : params.stage,
      formKey: params.formKey === 'all' ? undefined : params.formKey,
    },
  })

  return {
    items: page.items.map(toSubmission),
    total: page.meta.totalItems,
    page: page.meta.page,
    pageSize: page.meta.pageSize,
  }
}

export async function getSubmission(id: string): Promise<FormSubmissionDetail> {
  return toSubmissionDetail(await http.get<WireSubmissionDetail>(endpoints.forms.submission(id)))
}

function toSubmissionDetail(wire: WireSubmissionDetail): FormSubmissionDetail {
  return {
    ...toSubmission(wire),
    lead: toLeadDetail(wire.lead),
    pageUrl: wire.pageUrl ?? null,
    referrer: wire.referrer ?? null,
    sector: wire.sector ?? null,
    message: wire.message ?? null,
    extra: wire.extra ?? {},
    payload: wire.payload ?? {},
    submittedInMs: wire.submittedInMs ?? null,
    userAgent: wire.userAgent ?? null,
    clientIpHash: wire.clientIpHash ?? null,
    clientCity: wire.clientCity ?? null,
    clientRegion: wire.clientRegion ?? null,
    clientCountryCode: wire.clientCountryCode ?? null,
    clientGeoSource: wire.clientGeoSource ?? null,
    idempotencyKey: wire.idempotencyKey ?? null,
    recaptchaScore: wire.recaptchaScore ?? null,
    recaptchaVerified: wire.recaptchaVerified ?? null,
    recaptchaReason: wire.recaptchaReason?.trim() || null,
    recaptchaHostname: wire.recaptchaHostname?.trim() || null,
  }
}

/** `PATCH /forms/leads/{id}`. The submission itself is immutable. */
export async function updateLead(leadId: string, patch: LeadPatch): Promise<void> {
  await http.patch<void>(endpoints.forms.lead(leadId), patch)
}

/** `DELETE /forms/leads/{id}`. Administrator-only; removes the lead and its enquiry. */
export async function deleteLead(leadId: string): Promise<void> {
  await http.delete<void>(endpoints.forms.lead(leadId))
}

/**
 * The dashboard's follow-up queue (`GET /dashboard/followups`).
 *
 * Every row already *is* the drawer's payload — submission detail, pipeline
 * state, the appointment(s), the attribution and the reserved `related`
 * sections — so opening a row costs no request of its own.
 */
export async function getFollowupQueue(params: FollowupQueueParams): Promise<FollowupQueueResult> {
  const page = await http.get<WireFollowupQueue>(endpoints.dashboard.followups, {
    params: {
      days: params.days,
      includeSpam: params.includeSpam,
      limit: params.limit,
      // Only asked for on demand: the backend's cached copy is the fast path
      // and stays the default.
      refresh: params.refresh || undefined,
    },
  })

  return {
    items: page.items.map(toFollowupLead),
    meta: toFollowupMeta(page.meta),
  }
}

function toFollowupBooking(wire: WireFollowupBooking): FollowupBooking {
  return {
    id: wire.id,
    bookingRef: wire.bookingRef,
    status: wire.status,
    meetingMethod: wire.meetingMethod,
    profession: wire.profession ?? null,
    startUtc: wire.startUtc,
    endUtc: wire.endUtc,
    durationMinutes: wire.durationMinutes,
    inviteeTimezone: wire.inviteeTimezone,
    locationKind: wire.locationKind ?? null,
    locationValue: wire.locationValue ?? null,
    locationFallback: wire.locationFallback ?? false,
    joinUrl: wire.joinUrl ?? null,
    cancelUrl: wire.cancelUrl ?? null,
    rescheduleUrl: wire.rescheduleUrl ?? null,
    questionsSkipped: wire.questionsSkipped ?? false,
    answersCount: wire.answersCount ?? 0,
    createdAt: wire.createdAt,
  }
}

/** A touch the visitor never produced (no consent, no campaign) stays null. */
function toTouch(wire: WireMarketingTouch | null | undefined): MarketingTouch | null {
  if (!wire) {
    return null
  }
  return {
    source: wire.source ?? null,
    channel: wire.channel ?? null,
    utmSource: wire.utmSource ?? null,
    utmMedium: wire.utmMedium ?? null,
    utmCampaign: wire.utmCampaign ?? null,
    gclid: wire.gclid ?? null,
    fbclid: wire.fbclid ?? null,
    landingUrl: wire.landingUrl ?? null,
    occurredAt: wire.occurredAt ?? null,
  }
}

/**
 * Tracking as the drawer reads it.
 *
 * The submission columns are the fallback rather than the alternative: an
 * older API build (or a row whose attribution never landed) still renders the
 * page, referrer and form that intake captured.
 */
function toTracking(
  wire: WireLeadTracking | null | undefined,
  submission: FormSubmissionDetail,
): LeadTracking {
  return {
    pageUrl: wire?.pageUrl ?? submission.pageUrl,
    referrer: wire?.referrer ?? submission.referrer,
    sourcePage: wire?.sourcePage ?? submission.sourcePage,
    formKey: wire?.formKey ?? submission.formKey,
    website: wire?.website ?? submission.lead.website,
    visitorId: wire?.visitorId ?? null,
    sessionId: wire?.sessionId ?? null,
    firstTouch: toTouch(wire?.firstTouch),
    lastTouch: toTouch(wire?.lastTouch),
  }
}

function toRelated(wire: WireLeadRelated | null | undefined): LeadRelated {
  return {
    notes: wire?.notes ?? [],
    proposals: wire?.proposals ?? [],
    documents: wire?.documents ?? [],
    workflows: wire?.workflows ?? [],
  }
}

function toFollowupLead(wire: WireFollowupLead): FollowupLead {
  const submission = toSubmissionDetail(wire)

  return {
    ...submission,
    bucket: wire.bucket,
    daysFromNow: wire.daysFromNow ?? null,
    booking: wire.booking ? toFollowupBooking(wire.booking) : null,
    bookings: (wire.bookings ?? []).map(toFollowupBooking),
    tracking: toTracking(wire.tracking, submission),
    related: toRelated(wire.related),
  }
}

function toFollowupMeta(wire: WireFollowupQueue['meta']): FollowupQueueMeta {
  return {
    windowDays: wire.windowDays,
    includeSpam: wire.includeSpam,
    limit: wire.limit,
    totalItems: wire.totalItems,
    overdueItems: wire.overdueItems,
    upcomingItems: wire.upcomingItems,
    generatedAt: wire.generatedAt,
    ttlSeconds: wire.ttlSeconds,
    cached: wire.cached,
  }
}
