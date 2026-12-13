import { EyeOutlined } from '@ant-design/icons'
import { Button, Flex, Tabs, Tag, Typography } from 'antd'
import type { TableProps } from 'antd'
import { useCallback, useMemo, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { DataTable } from '@/components/ui/DataTable'
import { EmptyState } from '@/components/ui/EmptyState'
import { StatusTag } from '@/components/ui/StatusTag'
import { BookingDrawer } from '@/features/bookings/components/BookingDrawer'
import { BookingFilters } from '@/features/bookings/components/BookingFilters'
import {
  bookingSectorLabel,
  meetingMethodLabel,
  professionLabel,
} from '@/features/bookings/catalog'
import { formatBookingDay, formatBookingTime, formatBookingZone } from '@/features/bookings/dates'
import { useBookings } from '@/features/bookings/hooks'
import type {
  BookingStatusFilter,
  BookingSummary,
  BookingWindow,
  MeetingMethodFilter,
  ProfessionFilter,
} from '@/features/bookings/types'
import { PageContainer } from '@/layouts/AppLayout/PageContainer'
import { useDebouncedValue } from '@/lib/hooks/useDebouncedValue'
import { formatRelative } from '@/lib/utils/format'

type Columns<T> = NonNullable<TableProps<T>['columns']>

const PAGE_SIZE_DEFAULT = 10

const emptyCopy: Record<BookingWindow, { title: string; description: string }> = {
  upcoming: {
    title: 'No calls booked yet',
    description:
      'Discovery calls booked through the website wizard appear here. Switch to Past to see calls that have already happened.',
  },
  past: {
    title: 'No past calls',
    description: 'Calls move here once their start time has passed.',
  },
  all: {
    title: 'No bookings yet',
    description:
      'A booking appears the moment a visitor confirms a slot on /book-a-call/. Nothing is stored for an abandoned wizard.',
  },
}

export default function BookingsPage() {
  const [searchParams, setSearchParams] = useSearchParams()
  const [search, setSearch] = useState('')
  const [bookingWindow, setWindow] = useState<BookingWindow>('upcoming')
  const [method, setMethod] = useState<MeetingMethodFilter>('all')
  const [profession, setProfession] = useState<ProfessionFilter>('all')
  const [status, setStatus] = useState<BookingStatusFilter>('all')
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(PAGE_SIZE_DEFAULT)

  const debouncedSearch = useDebouncedValue(search)

  // The open drawer lives in the URL so a link from a lead can land straight on
  // the booking it is talking about.
  const openId = searchParams.get('booking')

  const setOpenId = useCallback(
    (id: string | null) => {
      const next = new URLSearchParams(searchParams)
      if (id) {
        next.set('booking', id)
      } else {
        next.delete('booking')
      }
      setSearchParams(next, { replace: true })
    },
    [searchParams, setSearchParams],
  )

  const bookingsQuery = useBookings({
    page,
    pageSize,
    window: bookingWindow,
    search: debouncedSearch || undefined,
    method,
    profession,
    status,
  })

  const rows = bookingsQuery.data?.items ?? []
  const filtersApplied =
    search.length > 0 || method !== 'all' || profession !== 'all' || status !== 'all'

  const handleReset = () => {
    setSearch('')
    setMethod('all')
    setProfession('all')
    setStatus('all')
    setPage(1)
  }

  const columns = useMemo<Columns<BookingSummary>>(
    () => [
      {
        title: 'When',
        dataIndex: 'startUtc',
        key: 'startUtc',
        width: 200,
        render: (_value, record) => (
          <Flex vertical gap={2}>
            <Typography.Text strong>
              {formatBookingDay(record.startUtc)} ·{' '}
              {formatBookingTime(record.startUtc, record.endUtc)}
            </Typography.Text>
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              {formatBookingZone(record.startUtc)} · {formatRelative(record.startUtc)}
            </Typography.Text>
          </Flex>
        ),
      },
      {
        title: 'Who',
        dataIndex: 'firstName',
        key: 'firstName',
        render: (_value, record) => (
          <Flex vertical gap={2} style={{ minWidth: 190 }}>
            <Typography.Text strong>
              {[record.firstName, record.lastName].filter(Boolean).join(' ') || '—'}
            </Typography.Text>
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              {record.email ?? '—'}
            </Typography.Text>
          </Flex>
        ),
      },
      {
        title: 'Sector',
        dataIndex: 'profession',
        key: 'profession',
        width: 200,
        render: (_value, record) => (
          <Flex vertical gap={2}>
            <Typography.Text>{professionLabel(record.profession)}</Typography.Text>
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              {bookingSectorLabel(record.sector)}
            </Typography.Text>
          </Flex>
        ),
      },
      {
        title: 'Method',
        dataIndex: 'method',
        key: 'method',
        width: 170,
        render: (_value, record) => (
          <Flex vertical gap={4} align="flex-start">
            <Typography.Text>{meetingMethodLabel(record.method)}</Typography.Text>
            {record.questionsSkipped ? (
              <Tag color="purple" style={{ marginInlineEnd: 0 }}>
                No answers
              </Tag>
            ) : null}
          </Flex>
        ),
      },
      {
        title: 'Status',
        dataIndex: 'status',
        key: 'status',
        width: 120,
        render: (value: string) => <StatusTag status={value} />,
      },
      {
        title: 'Reference',
        dataIndex: 'bookingRef',
        key: 'bookingRef',
        width: 170,
        render: (value: string) => (
          <Typography.Text code copyable={{ text: value }}>
            {value}
          </Typography.Text>
        ),
      },
      {
        title: '',
        key: 'actions',
        width: 90,
        align: 'right',
        render: (_value, record) => (
          <Button type="text" icon={<EyeOutlined />} onClick={() => setOpenId(record.id)}>
            View
          </Button>
        ),
      },
    ],
    [setOpenId],
  )

  const empty = emptyCopy[bookingWindow]

  return (
    <PageContainer
      title="Bookings"
      subtitle="Discovery calls booked through the website. Times are UK time, as the visitor chose them."
    >
      <Tabs
        activeKey={bookingWindow}
        onChange={(key) => {
          setWindow(key as BookingWindow)
          setPage(1)
        }}
        items={[
          { key: 'upcoming', label: 'Upcoming' },
          { key: 'past', label: 'Past' },
          { key: 'all', label: 'All' },
        ]}
      />

      <DataTable<BookingSummary>
        columns={columns}
        data={rows}
        loading={bookingsQuery.isFetching}
        total={bookingsQuery.data?.total}
        page={page}
        pageSize={pageSize}
        onPageChange={(nextPage, nextPageSize) => {
          setPage(nextPage)
          setPageSize(nextPageSize)
        }}
        rowKey="id"
        toolbar={
          <BookingFilters
            search={search}
            onSearchChange={(value) => {
              setSearch(value)
              setPage(1)
            }}
            method={method}
            onMethodChange={(value) => {
              setMethod(value)
              setPage(1)
            }}
            profession={profession}
            onProfessionChange={(value) => {
              setProfession(value)
              setPage(1)
            }}
            status={status}
            onStatusChange={(value) => {
              setStatus(value)
              setPage(1)
            }}
            onReset={handleReset}
            resetDisabled={!filtersApplied}
          />
        }
        empty={
          <EmptyState
            title={bookingsQuery.isError ? 'Could not load bookings' : empty.title}
            description={
              bookingsQuery.isError
                ? 'The booking service did not answer. Check the API is running, then reload.'
                : filtersApplied
                  ? 'Nothing matches these filters. Reset them to see the whole diary.'
                  : empty.description
            }
          />
        }
      />

      <BookingDrawer bookingId={openId} onClose={() => setOpenId(null)} />
    </PageContainer>
  )
}
