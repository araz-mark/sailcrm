import {
  Alert,
  Button,
  Col,
  Drawer,
  Flex,
  Row,
  Skeleton,
  Tag,
  Typography,
  theme,
} from 'antd'
import { CalendarOutlined, LinkOutlined, ReloadOutlined, StopOutlined } from '@ant-design/icons'
import { useMemo } from 'react'
import {
  bookingSectorLabel,
  meetingMethodLabel,
  professionLabel,
  qualificationTagLabel,
} from '@/features/bookings/catalog'
import { formatBookingSlot } from '@/features/bookings/dates'
import { useBooking } from '@/features/bookings/hooks'
import type { BookingAnswer, BookingDetail, UnansweredQuestion } from '@/features/bookings/types'
import { LeadFact } from '@/features/leads/components/LeadField'
import { LeadSection } from '@/features/leads/components/LeadSection'
import { leadPriorityLabel } from '@/features/leads/types'
import { StatusTag } from '@/components/ui/StatusTag'
import { formatDateTime, formatRelative } from '@/lib/utils/format'

const gutter: [number, number] = [16, 12]

const dash = (value: string | null | undefined) => (value?.trim() ? value : '—')

const priorityColour: Record<string, string> = {
  high: 'volcano',
  medium: 'gold',
  low: 'default',
}

/** One line of the answers list: a question, whatever was chosen, and the note. */
interface AnswerItem {
  id: string
  label: string
  values: string[]
  text: string | null
  answered: boolean
}

interface AnswerGroup {
  section: string
  label: string
  items: AnswerItem[]
}

function answerItem(answer: BookingAnswer): AnswerItem {
  return {
    id: answer.questionId,
    label: answer.questionLabel,
    // The labels are the wording the visitor read; slugs only appear when the
    // questionnaire has since dropped the option we stored.
    values: answer.answerLabels.length > 0 ? answer.answerLabels : answer.answerValues,
    text: answer.answerText,
    answered: true,
  }
}

function unansweredItem(question: UnansweredQuestion): AnswerItem {
  return {
    id: question.questionId,
    label: question.questionLabel,
    values: [],
    text: null,
    answered: false,
  }
}

/**
 * The questionnaire as the drawer reads it: answered questions first, in the
 * order they were stored, then the ones that were put and left blank.
 *
 * The generic section goes first because it is the part every visitor answers,
 * whatever their profession; the rest follow in the order the backend returned
 * them, so the profession's own block stays together.
 */
function groupAnswers(booking: BookingDetail): AnswerGroup[] {
  const groups = new Map<string, AnswerGroup>()

  const groupFor = (section: string, label: string | null): AnswerGroup => {
    const existing = groups.get(section)
    if (existing) {
      return existing
    }
    const created: AnswerGroup = { section, label: label ?? section, items: [] }
    groups.set(section, created)
    return created
  }

  for (const answer of booking.answers) {
    groupFor(answer.section, answer.sectionLabel).items.push(answerItem(answer))
  }
  for (const question of booking.unanswered) {
    groupFor(question.section, question.sectionLabel).items.push(unansweredItem(question))
  }

  return [...groups.values()].sort((left, right) => {
    if (left.section === right.section) {
      return 0
    }
    if (left.section === 'universal') {
      return -1
    }
    if (right.section === 'universal') {
      return 1
    }
    return left.label.localeCompare(right.label)
  })
}

interface BookingDrawerProps {
  bookingId: string | null
  onClose: () => void
}

export function BookingDrawer({ bookingId, onClose }: BookingDrawerProps) {
  const detailQuery = useBooking(bookingId)
  const booking = detailQuery.data

  return (
    <Drawer
      open={Boolean(bookingId)}
      onClose={onClose}
      width={760}
      destroyOnHidden
      styles={{ body: { padding: 0 } }}
      title={
        booking ? (
          <Flex align="center" gap={10} wrap>
            <Typography.Text strong style={{ fontSize: 15 }}>
              {[booking.firstName, booking.lastName].filter(Boolean).join(' ') || 'Booking'}
            </Typography.Text>
            <StatusTag status={booking.status} />
            <Typography.Text code copyable={{ text: booking.bookingRef }}>
              {booking.bookingRef}
            </Typography.Text>
          </Flex>
        ) : (
          'Booking'
        )
      }
    >
      {detailQuery.isLoading ? (
        <div style={{ padding: 24 }}>
          <Skeleton active paragraph={{ rows: 10 }} />
        </div>
      ) : null}

      {detailQuery.isError ? (
        <div style={{ padding: 24 }}>
          <Alert type="error" showIcon message="Could not load this booking." />
        </div>
      ) : null}

      {booking ? <BookingView key={booking.id} booking={booking} /> : null}
    </Drawer>
  )
}

function BookingView({ booking }: { booking: BookingDetail }) {
  const { token } = theme.useToken()
  const groups = useMemo(() => groupAnswers(booking), [booking])
  const priority = booking.qualification.priority

  return (
    <div style={{ padding: 24 }}>
      <Flex vertical gap={24}>
        {booking.locationFallback ? (
          <Alert
            type="warning"
            showIcon
            message={`Booked as a ${meetingMethodLabel(booking.method).toLowerCase()}, confirmed without that location`}
            description="Calendly could not apply the requested location, so the invitation carries the event type's default. Call the lead on the number below rather than opening a video room."
          />
        ) : null}

        <LeadSection title="Meeting">
          <Row gutter={gutter}>
            <Col xs={24} sm={12}>
              <LeadFact label="When">
                <Typography.Text>{formatBookingSlot(booking.startUtc, booking.endUtc)}</Typography.Text>
                <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                  {formatRelative(booking.startUtc)}
                </Typography.Text>
              </LeadFact>
            </Col>
            <Col xs={24} sm={12}>
              <LeadFact label="Duration">
                <Typography.Text>{booking.durationMinutes} minutes</Typography.Text>
              </LeadFact>
            </Col>
            <Col xs={24} sm={12}>
              <LeadFact label="Method">
                <Typography.Text>{meetingMethodLabel(booking.method)}</Typography.Text>
                {booking.locationValue ? (
                  <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                    {booking.locationValue}
                  </Typography.Text>
                ) : null}
              </LeadFact>
            </Col>
            <Col xs={24} sm={12}>
              <LeadFact label="Reference">
                <Typography.Text code copyable>
                  {booking.bookingRef}
                </Typography.Text>
              </LeadFact>
            </Col>
            <Col xs={24} sm={12}>
              <LeadFact label="Status">
                <Flex align="center" gap={6} wrap>
                  <StatusTag status={booking.status} />
                  {booking.questionsSkipped ? (
                    <Tag color="purple">Booked without answering</Tag>
                  ) : null}
                </Flex>
              </LeadFact>
            </Col>
            <Col xs={24} sm={12}>
              <LeadFact label="Booked at">
                <Typography.Text>{formatDateTime(booking.createdAt)}</Typography.Text>
                <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                  {formatRelative(booking.createdAt)}
                </Typography.Text>
              </LeadFact>
            </Col>
          </Row>
        </LeadSection>

        <LeadSection
          title="Calendly"
          description="The appointment lives in Calendly. Join, cancel or reschedule there; this page is a read-only copy."
        >
          <Flex gap={8} wrap>
            {booking.joinUrl ? (
              <Button
                type="primary"
                icon={<LinkOutlined />}
                href={booking.joinUrl}
                target="_blank"
                rel="noreferrer noopener"
              >
                Join meeting
              </Button>
            ) : null}
            {booking.rescheduleUrl ? (
              <Button
                icon={<CalendarOutlined />}
                href={booking.rescheduleUrl}
                target="_blank"
                rel="noreferrer noopener"
              >
                Reschedule
              </Button>
            ) : null}
            {booking.cancelUrl ? (
              <Button
                danger
                icon={<StopOutlined />}
                href={booking.cancelUrl}
                target="_blank"
                rel="noreferrer noopener"
              >
                Cancel
              </Button>
            ) : null}
            {booking.eventUri ? (
              <Button
                icon={<ReloadOutlined />}
                href={booking.eventUri}
                target="_blank"
                rel="noreferrer noopener"
              >
                Event in Calendly
              </Button>
            ) : null}
          </Flex>
          {booking.eventTypeUri ? (
            <Typography.Text
              type="secondary"
              style={{ fontSize: 12, marginTop: 12, display: 'block', wordBreak: 'break-all' }}
            >
              Event type: {booking.eventTypeUri}
            </Typography.Text>
          ) : null}
        </LeadSection>

        <LeadSection title="Who">
          <Row gutter={gutter}>
            <Col xs={24} sm={12}>
              <LeadFact label="Name">
                <Typography.Text>
                  {[booking.firstName, booking.lastName].filter(Boolean).join(' ') || '—'}
                </Typography.Text>
              </LeadFact>
            </Col>
            <Col xs={24} sm={12}>
              <LeadFact label="Email">
                {booking.email ? (
                  <Typography.Link href={`mailto:${booking.email}`}>{booking.email}</Typography.Link>
                ) : (
                  <Typography.Text type="secondary">—</Typography.Text>
                )}
              </LeadFact>
            </Col>
            <Col xs={24} sm={12}>
              <LeadFact label="Telephone">
                {booking.telephone ? (
                  <Typography.Link href={`tel:${booking.telephone}`}>
                    {booking.telephone}
                  </Typography.Link>
                ) : (
                  <Typography.Text type="secondary">—</Typography.Text>
                )}
              </LeadFact>
            </Col>
            <Col xs={24} sm={12}>
              <LeadFact label="Profession">
                <Typography.Text>{professionLabel(booking.profession)}</Typography.Text>
              </LeadFact>
            </Col>
            <Col xs={24} sm={12}>
              <LeadFact label="Sector">
                <Typography.Text>{bookingSectorLabel(booking.sector)}</Typography.Text>
              </LeadFact>
            </Col>
            <Col xs={24} sm={12}>
              <LeadFact label="Booked from">
                <Typography.Text>{dash(booking.sourcePage)}</Typography.Text>
              </LeadFact>
            </Col>
            <Col xs={24} sm={12}>
              <LeadFact label="Invitee timezone">
                <Typography.Text>{dash(booking.inviteeTimezone)}</Typography.Text>
              </LeadFact>
            </Col>
            <Col xs={24} sm={12}>
              <LeadFact label="Lead">
                <Typography.Text code copyable={{ text: booking.leadId }}>
                  {booking.leadId}
                </Typography.Text>
              </LeadFact>
            </Col>
          </Row>
        </LeadSection>

        <LeadSection
          title="Qualification"
          description="Derived from the answers when the call was booked; the lead carries the same tags."
        >
          <Row gutter={gutter}>
            <Col xs={24} sm={8}>
              <LeadFact label="Priority">
                {priority ? (
                  <Tag color={priorityColour[priority] ?? 'default'}>
                    {leadPriorityLabel(priority)}
                  </Tag>
                ) : (
                  <Typography.Text type="secondary">—</Typography.Text>
                )}
              </LeadFact>
            </Col>
            <Col xs={24} sm={16}>
              <LeadFact label="Tags">
                {booking.qualification.tags.length > 0 ? (
                  <Flex gap={6} wrap>
                    {booking.qualification.tags.map((tag) => (
                      <Tag key={tag}>{qualificationTagLabel(tag)}</Tag>
                    ))}
                  </Flex>
                ) : (
                  <Typography.Text type="secondary">No tags</Typography.Text>
                )}
              </LeadFact>
            </Col>
          </Row>
        </LeadSection>

        {booking.questionsSkipped ? (
          <LeadSection title="Answers">
            <Alert
              type="info"
              showIcon
              message="Booked without answering the questions"
              description="The visitor closed the wizard and chose to book anyway, so there is nothing to read here. The qualification above was derived from what little was known."
            />
          </LeadSection>
        ) : groups.length === 0 ? (
          <LeadSection title="Answers">
            <Typography.Text type="secondary">No answers were recorded.</Typography.Text>
          </LeadSection>
        ) : (
          groups.map((group) => (
            <LeadSection key={group.section} title={group.label}>
              <Flex vertical gap={14}>
                {group.items.map((item) => (
                  <AnswerRow key={item.id} item={item} />
                ))}
              </Flex>
            </LeadSection>
          ))
        )}
      </Flex>

      <Typography.Text
        type="secondary"
        style={{
          display: 'block',
          marginTop: 24,
          paddingTop: 12,
          borderTop: `1px solid ${token.colorBorderSecondary}`,
          fontSize: 12,
        }}
      >
        Last updated {formatDateTime(booking.updatedAt ?? booking.createdAt)}
      </Typography.Text>
    </div>
  )
}

function AnswerRow({ item }: { item: AnswerItem }) {
  return (
    <div>
      <Typography.Text type="secondary" style={{ fontSize: 12, display: 'block' }}>
        {item.label}
      </Typography.Text>
      {item.answered ? (
        <>
          <Typography.Text>{item.values.join(', ') || '—'}</Typography.Text>
          {item.text ? (
            <Typography.Text
              type="secondary"
              style={{ display: 'block', whiteSpace: 'pre-wrap', marginTop: 2 }}
            >
              {item.text}
            </Typography.Text>
          ) : null}
        </>
      ) : (
        <Typography.Text type="secondary" italic>
          Not answered
        </Typography.Text>
      )}
    </div>
  )
}
