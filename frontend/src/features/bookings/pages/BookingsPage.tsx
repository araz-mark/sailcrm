import { CalendarOutlined, EyeOutlined, SyncOutlined, TableOutlined } from '@ant-design/icons'
import { App, Button, Flex, Segmented, Tabs, Tag, Tooltip, Typography } from 'antd'
import type { TableProps } from 'antd'
import { useCallback, useMemo, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { DataTable } from '@/components/ui/DataTable'
import { EmptyState } from '@/components/ui/EmptyState'
import { StatusTag } from '@/components/ui/StatusTag'
import { BookingCalendar } from '@/features/bookings/components/BookingCalendar'
import { BookingDrawer } from '@/features/bookings/components/BookingDrawer'
import { BookingFilters } from '@/features/bookings/components/BookingFilters'
import {
  bookingSectorLabel,
  meetingMethodLabel,
  professionLabel,
} from '@/features/bookings/catalog'
import { formatBookingDay, formatBookingTime, formatBookingZone } from '@/features/bookings/dates'
import { useBookingSyncStatus, useBookings, useSyncBookings } from '@/features/bookings/hooks'
import type {
  BookingStatusFilter,
  BookingSummary,
  BookingView,
  BookingWindow,
  MeetingMethodFilter,
  ProfessionFilter,
} from '@/features/bookings/types'
import { PageContainer } from '@/layouts/AppLayout/PageContainer'
import { getErrorMessage } from '@/lib/api/errors'
import { useDebouncedValue } from '@/lib/hooks/useDebouncedValue'
import { formatRelative } from '@/lib/utils/format'
import { useAuthStore } from '@/store/authStore'

type Columns<T> = NonNullable<TableProps<T>['columns']>

const PAGE_SIZE_DEFAULT = 10

const emptyCopy: Record<BookingWindow, { title: string; description: string }> = {
  upcoming: {
    title: 'No calls booked yet',
    description:
      'Discovery calls booked through the website wizard or imported from Calendly appear here. Switch to Past to see calls that have already happened.',
  },
  past: {
    title: 'No past calls',
    description: 'Calls move here once their start time has passed.',
  },
  all: {
    title: 'No bookings yet',
    description:
      'A booking appears when a visitor confirms a slot on /book-a-call/, or when the Calendly sync imports one.',
  },
}

export default function BookingsPage() {
  const { message } = App.useApp()
  const role = useAuthStore((state) => state.user?.role)
  const canManage = role === 'admin' || role === 'editor'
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

  // Table and calendar are two presentations of the same diary; the choice
  // lives in the URL beside the open drawer so a refresh keeps it.
  const view: BookingView = searchParams.get('view') === 'calendar' ? 'calendar' : 'table'

  const setView = useCallback(
    (next: BookingView) => {
      const params = new URLSearchParams(searchParams)
      if (next === 'calendar') {
        params.set('view', 'calendar')
      } else {
        params.delete('view')
      }
      setSearchParams(params, { replace: true })
    },
    [searchParams, setSearchParams],
  )

  const bookingsQuery = useBookings(
    {
      page,
      pageSize,
      window: bookingWindow,
      search: debouncedSearch || undefined,
      method,
      profession,
      status,
    },
    view === 'table',
  )

  const syncMutation = useSyncBookings()
  const syncStatus = useBookingSyncStatus().data

  const handleSync = () => {
    syncMutation.mutate(undefined, {
      onSuccess: (result) => {
        const changes = [
          result.imported > 0 ? `${result.imported} imported` : null,
          result.updated > 0 ? `${result.updated} updated` : null,
          result.cancelled > 0 ? `${result.cancelled} cancelled` : null,
          result.rescheduled > 0 ? `${result.rescheduled} rescheduled` : null,
        ].filter((part): part is string => Boolean(part))
        message.success(
          changes.length > 0
            ? `Calendly synced: ${changes.join(', ')}.`
            : 'Calendly synced. Nothing changed.',
        )
      },
      onError: (error) => {
        message.error(getErrorMessage(error))
      },
    })
  }

  const syncButton = canManage ? (
    <Tooltip
      title={
        syncStatus && !syncStatus.syncEnabled
          ? 'Calendly sync is not configured on the server.'
          : undefined
      }
    >
      <Button
        icon={<SyncOutlined spin={syncMutation.isPending} />}
        disabled={syncMutation.isPending || (syncStatus !== undefined && !syncStatus.syncEnabled)}
        onClick={handleSync}
      >
        Sync now
      </Button>
    </Tooltip>
  ) : null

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
        width: 130,
        render: (value: string, record) => (
          <Flex vertical gap={4} align="flex-start">
            <StatusTag status={value} />
            {record.source === 'calendly_sync' ? (
              <Tag color="blue" style={{ marginInlineEnd: 0 }}>
                Calendly
              </Tag>
            ) : null}
          </Flex>
        ),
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

  const filters = (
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
  )

  return (
    <PageContainer
      title="Bookings"
      subtitle={
        syncStatus?.lastSyncedAt
          ? `Discovery calls booked through the website or imported from Calendly. Times are UK time, as the visitor chose them. Last synced ${formatRelative(syncStatus.lastSyncedAt)}.`
          : 'Discovery calls booked through the website or imported from Calendly. Times are UK time, as the visitor chose them.'
      }
      actions={
        <Flex align="center" gap={8} wrap>
          {syncButton}
          <Segmented<BookingView>
            aria-label="Bookings view"
            value={view}
            onChange={setView}
            options={[
              { value: 'table', label: 'Table', icon: <TableOutlined /> },
              { value: 'calendar', label: 'Calendar', icon: <CalendarOutlined /> },
            ]}
          />
        </Flex>
      }
    >
      {view === 'table' ? (
        <>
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
            toolbar={filters}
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
        </>
      ) : (
        <BookingCalendar
          search={debouncedSearch}
          method={method}
          profession={profession}
          status={status}
          toolbar={filters}
          onOpenBooking={setOpenId}
        />
      )}

      <BookingDrawer bookingId={openId} onClose={() => setOpenId(null)} onOpenBooking={setOpenId} />
    </PageContainer>
  )
}
