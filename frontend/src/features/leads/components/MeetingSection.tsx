import { Button, Col, Flex, Row, Tag, Typography } from 'antd'
import { useState } from 'react'
import { meetingMethodLabel } from '@/features/bookings/catalog'
import { formatBookingSlot } from '@/features/bookings/dates'
import { useBooking, useLeadBookings } from '@/features/bookings/hooks'
import type { BookingSummary } from '@/features/bookings/types'
import { AnswersDrawer } from '@/features/leads/components/AnswersDrawer'
import { LeadFact } from '@/features/leads/components/LeadField'
import { LeadSection } from '@/features/leads/components/LeadSection'
import type { FollowupBooking } from '@/features/leads/types'
import { StatusTag } from '@/components/ui/StatusTag'
import { formatDateTime, formatRelative } from '@/lib/utils/format'

const gutter: [number, number] = [16, 12]

/**
 * The appointment as this section reads it.
 *
 * The dashboard's cached row and the diary answer the same question in two
 * shapes — `meetingMethod` against `method`, an answer count against none — so
 * the difference is absorbed here instead of in every fact below.
 */
interface MeetingView {
  id: string
  bookingRef: string
  status: string
  method: string
  startUtc: string
  endUtc: string
  durationMinutes: number
  questionsSkipped: boolean
  locationFallback: boolean
  createdAt: string
  /** Answers stored for the call; null when only a diary row was read. */
  answersCount: number | null
}

function fromPayload(booking: FollowupBooking): MeetingView {
  return {
    id: booking.id,
    bookingRef: booking.bookingRef,
    status: booking.status,
    method: booking.meetingMethod,
    startUtc: booking.startUtc,
    endUtc: booking.endUtc,
    durationMinutes: booking.durationMinutes,
    questionsSkipped: booking.questionsSkipped,
    locationFallback: booking.locationFallback,
    createdAt: booking.createdAt,
    answersCount: booking.answersCount,
  }
}

function fromDiary(booking: BookingSummary): MeetingView {
  return {
    id: booking.id,
    bookingRef: booking.bookingRef,
    status: booking.status,
    method: booking.method,
    startUtc: booking.startUtc,
    endUtc: booking.endUtc,
    durationMinutes: booking.durationMinutes,
    questionsSkipped: booking.questionsSkipped,
    locationFallback: booking.locationFallback,
    createdAt: booking.createdAt,
    answersCount: null,
  }
}

/**
 * Which call to show.
 *
 * A payload row arrives with the appointment the backend already picked (next
 * live call, else the most recent); a diary read answers newest start first, so
 * its first row is the same choice.
 */
function pickMeeting(
  appointments: FollowupBooking[] | undefined,
  booking: FollowupBooking | null | undefined,
  diaryRow: BookingSummary | undefined,
): MeetingView | null {
  if (appointments) {
    const chosen = booking ?? appointments[0]
    return chosen ? fromPayload(chosen) : null
  }
  return diaryRow ? fromDiary(diaryRow) : null
}

interface MeetingSectionProps {
  /** The lead whose diary is being asked about. */
  leadId: string | null
  /**
   * Appointments the dashboard's cached payload already carries. Omitted on
   * the leads page, where this one lead's diary is read instead.
   */
  appointments?: FollowupBooking[]
  /** The call to show, picked by the backend; the first row otherwise. */
  booking?: FollowupBooking | null
}

/**
 * The discovery call this enquiry turned into, shown on every lead.
 *
 * A booking is the point where an enquiry becomes something on the calendar,
 * so it sits at the top of the lead view. The section is always rendered: a
 * lead with no call says so instead of hiding the block. Answers open in their
 * own drawer from here, so reading them never costs the reader their place in
 * the leads table.
 */
export function MeetingSection({ leadId, appointments, booking }: MeetingSectionProps) {
  // A payload row needs no diary read: a null lead id leaves the query idle.
  const diaryQuery = useLeadBookings(appointments ? null : leadId)
  const meeting = pickMeeting(appointments, booking, diaryQuery.data?.items[0])

  // The payload says how many answers exist; only a diary row has to look the
  // count up. The answers drawer shares this detail entry when it opens.
  const detailQuery = useBooking(meeting && meeting.answersCount === null ? meeting.id : null)
  const answerCount = meeting ? (meeting.answersCount ?? detailQuery.data?.answers.length ?? 0) : 0
  const [answersOpen, setAnswersOpen] = useState(false)

  const answersHint = detailQuery.isLoading
    ? 'Loading the answers…'
    : detailQuery.isError
      ? 'The answers could not be loaded.'
      : answerCount === 0
        ? 'The visitor did not answer any questions.'
        : undefined

  // Only a diary read can be pending or fail in this section; a payload row is
  // already in hand.
  const diaryPending = !appointments && diaryQuery.isLoading
  const diaryFailed = !appointments && diaryQuery.isError

  return (
    <>
      <LeadSection
        title="Meeting"
        extra={
          meeting ? (
            <Button
              size="small"
              disabled={answerCount === 0}
              title={answersHint}
              onClick={() => setAnswersOpen(true)}
            >
              Read the answers
            </Button>
          ) : null
        }
      >
        {diaryPending ? (
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            Checking the diary…
          </Typography.Text>
        ) : diaryFailed ? (
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            Could not load this lead's meeting. Reload to try again.
          </Typography.Text>
        ) : !meeting ? (
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            No meeting booked through the website yet.
          </Typography.Text>
        ) : (
          <>
            <Row gutter={gutter}>
              <Col xs={24} sm={12}>
                <LeadFact label="When">
                  <Typography.Text>
                    {formatBookingSlot(meeting.startUtc, meeting.endUtc)}
                  </Typography.Text>
                  <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                    {formatRelative(meeting.startUtc)}
                  </Typography.Text>
                </LeadFact>
              </Col>
              <Col xs={24} sm={12}>
                <LeadFact label="Duration">
                  <Typography.Text>{meeting.durationMinutes} minutes</Typography.Text>
                </LeadFact>
              </Col>
              <Col xs={24} sm={12}>
                <LeadFact label="Method">
                  <Typography.Text>{meetingMethodLabel(meeting.method)}</Typography.Text>
                </LeadFact>
              </Col>
              <Col xs={24} sm={12}>
                <LeadFact label="Reference">
                  <Typography.Text code copyable={{ text: meeting.bookingRef }}>
                    {meeting.bookingRef}
                  </Typography.Text>
                </LeadFact>
              </Col>
              <Col xs={24} sm={12}>
                <LeadFact label="Status">
                  <Flex align="center" gap={6} wrap>
                    <StatusTag status={meeting.status} />
                    {meeting.questionsSkipped ? (
                      <Tag color="purple">Booked without answering</Tag>
                    ) : null}
                  </Flex>
                </LeadFact>
              </Col>
              <Col xs={24} sm={12}>
                <LeadFact label="Booked at">
                  <Typography.Text>{formatDateTime(meeting.createdAt)}</Typography.Text>
                  <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                    {formatRelative(meeting.createdAt)}
                  </Typography.Text>
                </LeadFact>
              </Col>
            </Row>
            {meeting.locationFallback ? (
              <Typography.Text
                type="warning"
                style={{ display: 'block', fontSize: 12, marginTop: 12 }}
              >
                Calendly used the event type's default location, so the invitation may not match the
                method chosen. Ring the lead on the number they gave.
              </Typography.Text>
            ) : null}
          </>
        )}
      </LeadSection>

      <AnswersDrawer
        bookingId={answersOpen ? (meeting?.id ?? null) : null}
        onClose={() => setAnswersOpen(false)}
      />
    </>
  )
}
