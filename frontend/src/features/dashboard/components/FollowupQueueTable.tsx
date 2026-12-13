import { EyeOutlined } from '@ant-design/icons'
import { Button, Flex, Tag, Typography } from 'antd'
import type { TableProps } from 'antd'
import type { ReactNode } from 'react'
import { DataTable } from '@/components/ui/DataTable'
import { StatusTag } from '@/components/ui/StatusTag'
import { formatBookingDay, formatBookingTime } from '@/features/bookings/dates'
import { SpamTag } from '@/features/leads/components/SpamTag'
import { isSpamLead } from '@/features/leads/spam'
import type { FollowupLead } from '@/features/leads/types'
import { StageTag } from '@/features/stages/components/StageTag'
import { formatDate, formatDateTime } from '@/lib/utils/format'

type Columns<T> = NonNullable<TableProps<T>['columns']>

/**
 * How the follow-up reads at a glance: the date, the time, and whether that
 * date is behind or ahead.
 *
 * The wording is driven by `daysFromNow`, which the backend computes against
 * the database clock — the same clock the date was written with. Counting days
 * here instead would put a boundary lead on the wrong side of midnight for
 * anyone whose laptop is in another zone.
 */
function FollowUpCell({ lead }: { lead: FollowupLead }) {
  const overdue = lead.bucket === 'overdue'
  const days = lead.daysFromNow
  const relative = overdue
    ? days === null
      ? 'Overdue'
      : `Overdue by ${Math.abs(days)} ${Math.abs(days) === 1 ? 'day' : 'days'}`
    : days === null || days <= 0
      ? 'Today'
      : days === 1
        ? 'Tomorrow'
        : `In ${days} days`

  return (
    <Flex vertical gap={4}>
      <Typography.Text title={formatDateTime(lead.lead.followupDate)}>
        {lead.lead.followupDate ? formatDate(lead.lead.followupDate, 'DD MMM YYYY') : '—'}
      </Typography.Text>
      <Typography.Text type="secondary" style={{ fontSize: 12 }}>
        {lead.lead.followupDate ? formatDate(lead.lead.followupDate, 'HH:mm') : ''}
      </Typography.Text>
      <Tag
        color={overdue ? 'error' : days !== null && days <= 1 ? 'warning' : 'processing'}
        style={{ marginInlineEnd: 0, width: 'fit-content' }}
      >
        {relative}
      </Tag>
    </Flex>
  )
}

/** The call this lead already has, or the fact that there is none. */
function MeetingCell({ lead }: { lead: FollowupLead }) {
  const booking = lead.booking
  if (!booking) {
    return (
      <Typography.Text type="secondary" style={{ fontSize: 12 }}>
        No meeting booked
      </Typography.Text>
    )
  }

  return (
    <Flex vertical gap={2}>
      <Typography.Text>
        {formatBookingDay(booking.startUtc)}, {formatBookingTime(booking.startUtc, booking.endUtc)}
      </Typography.Text>
      <Flex align="center" gap={6} wrap>
        <Typography.Text code copyable={{ text: booking.bookingRef }}>
          {booking.bookingRef}
        </Typography.Text>
        <StatusTag status={booking.status} />
      </Flex>
    </Flex>
  )
}

/** Where the enquiry came from, as tracking recorded it (or as intake saw it). */
function SourceCell({ lead }: { lead: FollowupLead }) {
  // The last touch is what the visitor clicked most recently; the first touch
  // is the campaign that actually found them. Show the last, name the first.
  const last = lead.tracking.lastTouch
  const first = lead.tracking.firstTouch
  const lastLabel = last?.source ?? last?.utmSource
  const firstLabel = first?.source ?? first?.utmSource

  if (!lastLabel && !firstLabel) {
    return (
      <Typography.Text type="secondary" style={{ fontSize: 12 }}>
        Direct
      </Typography.Text>
    )
  }

  return (
    <Flex vertical gap={2}>
      <Typography.Text>{lastLabel ?? firstLabel}</Typography.Text>
      {firstLabel && lastLabel && firstLabel !== lastLabel ? (
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          First: {firstLabel}
        </Typography.Text>
      ) : null}
    </Flex>
  )
}

const columns = (onOpen: (lead: FollowupLead) => void): Columns<FollowupLead> => [
  {
    title: 'Lead',
    key: 'lead',
    render: (_value, lead) => (
      <Flex vertical gap={2} style={{ minWidth: 200 }}>
        <Flex gap={6} align="center">
          <Typography.Text strong>
            {lead.firstName} {lead.lastName}
          </Typography.Text>
          {isSpamLead(lead) ? <SpamTag signals={lead.spamSignals} /> : null}
        </Flex>
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          {lead.email}
        </Typography.Text>
      </Flex>
    ),
  },
  {
    title: 'Follow up',
    key: 'followup',
    width: 160,
    render: (_value, lead) => <FollowUpCell lead={lead} />,
  },
  {
    title: 'Stage',
    key: 'stage',
    width: 130,
    render: (_value, lead) => (lead.lead.stage ? <StageTag slug={lead.lead.stage} /> : '—'),
  },
  {
    title: 'Meeting',
    key: 'meeting',
    width: 190,
    render: (_value, lead) => <MeetingCell lead={lead} />,
  },
  {
    title: 'Source',
    key: 'source',
    width: 150,
    render: (_value, lead) => <SourceCell lead={lead} />,
  },
  {
    title: '',
    key: 'actions',
    width: 90,
    align: 'right',
    render: (_value, lead) => (
      <Button type="text" icon={<EyeOutlined />} onClick={() => onOpen(lead)}>
        View
      </Button>
    ),
  },
]

interface FollowupQueueTableProps {
  items: FollowupLead[] | undefined
  loading?: boolean
  /** Opens the lead's drawer from the row the table already holds. */
  onOpen: (lead: FollowupLead) => void
  toolbar?: ReactNode
  empty?: ReactNode
}

/**
 * The dashboard's work queue.
 *
 * Rows are whole drawer payloads, so `onOpen` hands the row straight to the
 * drawer instead of an id it would have to fetch again.
 */
export function FollowupQueueTable({
  items,
  loading = false,
  onOpen,
  toolbar,
  empty,
}: FollowupQueueTableProps) {
  return (
    <DataTable<FollowupLead>
      columns={columns(onOpen)}
      data={items}
      loading={loading}
      rowKey="id"
      scrollX={1100}
      toolbar={toolbar}
      empty={empty}
    />
  )
}
