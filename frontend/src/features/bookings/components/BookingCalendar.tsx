import { LeftOutlined, RightOutlined } from '@ant-design/icons'
import { Alert, Button, Flex, Spin, Tooltip, Typography, theme } from 'antd'
import type { ReactNode } from 'react'
import { useEffect, useMemo, useRef, useState } from 'react'
import {
  bookingSectorLabel,
  bookingSourceLabel,
  bookingStatusLabel,
  meetingMethodLabel,
  professionLabel,
} from '@/features/bookings/catalog'
import {
  addDaysToKey,
  formatBookingSlot,
  formatBookingTime,
  formatDateKeyDay,
  formatDateKeyMonth,
  formatDateKeyWeekday,
  formatWeekTitle,
  londonDateKey,
  londonDayStartUtc,
  londonMinutesOfDay,
  londonTodayKey,
  weekDayKeys,
  weekStartKey,
} from '@/features/bookings/dates'
import { useCalendarBookings } from '@/features/bookings/hooks'
import type {
  BookingRangeParams,
  BookingStatusFilter,
  BookingSummary,
  MeetingMethodFilter,
  ProfessionFilter,
} from '@/features/bookings/types'
import { brand } from '@/theme/brand'
import './bookingCalendar.css'

/**
 * The diary as a Google-Calendar-style week grid.
 *
 * Columns are London calendar days (Monday first) and rows are London wall
 * clock hours, matching the times the wizard sold and `dates.ts` formats. A
 * booking card is positioned from its start minute and duration; clicking one
 * opens the same `BookingDrawer` the table row opens.
 */

const HOUR_HEIGHT = 64
const PX_PER_MINUTE = HOUR_HEIGHT / 60
const MIN_CARD_HEIGHT = 26
const GRID_HEIGHT = HOUR_HEIGHT * 24
/** Where the scroll area starts on mount, roughly a working morning. */
const START_HOUR = 7
const HOURS = Array.from({ length: 24 }, (_, hour) => hour)

type AntdToken = ReturnType<typeof theme.useToken>['token']

interface PositionedBooking {
  booking: BookingSummary
  topPx: number
  heightPx: number
  leftPercent: number
  widthPercent: number
}

interface TimedBooking {
  booking: BookingSummary
  startMin: number
  endMin: number
}

interface StatusTone {
  background: string
  border: string
  accent: string
  time: string
}

function statusTone(status: string, token: AntdToken): StatusTone {
  if (status === 'cancelled' || status === 'failed') {
    return {
      background: token.colorErrorBg,
      border: token.colorErrorBorder,
      accent: token.colorError,
      time: token.colorErrorText,
    }
  }
  if (status === 'rescheduled') {
    return {
      background: token.colorWarningBg,
      border: token.colorWarningBorder,
      accent: token.colorWarning,
      time: token.colorWarningText,
    }
  }
  return {
    background: token.colorPrimaryBg,
    border: token.colorPrimaryBorder,
    accent: token.colorPrimary,
    time: token.colorPrimaryText,
  }
}

/**
 * Places one day's appointments on the hour grid.
 *
 * Overlapping calls are split into lanes inside their overlap cluster; a card
 * stretches right across lanes that stay free for its whole duration, the way
 * Google Calendar widens short overlapping events.
 */
function layoutDay(bookings: BookingSummary[]): PositionedBooking[] {
  const items: TimedBooking[] = bookings
    .map((booking) => {
      const startMin = londonMinutesOfDay(booking.startUtc)
      const duration = booking.durationMinutes > 0 ? booking.durationMinutes : 30
      return { booking, startMin, endMin: startMin + duration }
    })
    .sort((left, right) => left.startMin - right.startMin)

  const positioned: PositionedBooking[] = []
  let cluster: TimedBooking[] = []
  let clusterEnd = -1

  const flush = () => {
    if (cluster.length === 0) {
      return
    }

    const laneEnds: number[] = []
    const laneByIndex = new Map<number, number>()

    cluster.forEach((item, index) => {
      let lane = laneEnds.findIndex((end) => end <= item.startMin)
      if (lane === -1) {
        lane = laneEnds.length
        laneEnds.push(item.endMin)
      } else {
        laneEnds[lane] = item.endMin
      }
      laneByIndex.set(index, lane)
    })

    const laneCount = laneEnds.length
    cluster.forEach((item, index) => {
      const lane = laneByIndex.get(index) ?? 0
      let span = 1
      for (let next = lane + 1; next < laneCount; next += 1) {
        const blocked = cluster.some((other, otherIndex) => {
          if (otherIndex === index) return false
          if ((laneByIndex.get(otherIndex) ?? 0) !== next) return false
          return other.startMin < item.endMin && other.endMin > item.startMin
        })
        if (blocked) break
        span += 1
      }

      positioned.push({
        booking: item.booking,
        topPx: item.startMin * PX_PER_MINUTE,
        heightPx: Math.max((item.endMin - item.startMin) * PX_PER_MINUTE, MIN_CARD_HEIGHT),
        leftPercent: (lane / laneCount) * 100,
        widthPercent: (span / laneCount) * 100,
      })
    })

    cluster = []
    clusterEnd = -1
  }

  for (const item of items) {
    if (cluster.length > 0 && item.startMin >= clusterEnd) {
      flush()
    }
    cluster.push(item)
    clusterEnd = Math.max(clusterEnd, item.endMin)
  }
  flush()

  return positioned
}

interface BookingCardProps {
  item: PositionedBooking
  onOpen: (id: string) => void
}

function BookingCard({ item, onOpen }: BookingCardProps) {
  const { token } = theme.useToken()
  const { booking, topPx, heightPx, leftPercent, widthPercent } = item
  const tone = statusTone(booking.status, token)
  const name = [booking.firstName, booking.lastName].filter(Boolean).join(' ') || 'Booking'
  const slot = formatBookingSlot(booking.startUtc, booking.endUtc)

  const tooltip = (
    <Flex vertical gap={2}>
      <span style={{ fontWeight: 600 }}>{name}</span>
      <span>{slot}</span>
      <span>
        {bookingStatusLabel(booking.status)} · {meetingMethodLabel(booking.method)} ·{' '}
        {bookingSourceLabel(booking.source)}
      </span>
      <span>
        {professionLabel(booking.profession)} · {bookingSectorLabel(booking.sector)}
      </span>
      <span>{booking.bookingRef}</span>
    </Flex>
  )

  return (
    <Tooltip title={tooltip} mouseEnterDelay={0.25}>
      <button
        type="button"
        className="booking-cal__card"
        aria-label={`${name}, ${slot}, ${bookingStatusLabel(booking.status)}`}
        onClick={() => onOpen(booking.id)}
        style={{
          top: topPx,
          height: heightPx,
          left: `calc(${leftPercent}% + 2px)`,
          width: `calc(${widthPercent}% - 4px)`,
          background: tone.background,
          borderColor: tone.border,
          borderLeftColor: tone.accent,
        }}
      >
        <span className="booking-cal__card-time" style={{ color: tone.time }}>
          {formatBookingTime(booking.startUtc, booking.endUtc)}
        </span>
        {heightPx >= 32 ? <span className="booking-cal__card-name">{name}</span> : null}
      </button>
    </Tooltip>
  )
}

interface BookingCalendarProps {
  /** Debounced search text, matching the table's query. */
  search?: string
  method: MeetingMethodFilter
  profession: ProfessionFilter
  status: BookingStatusFilter
  /** The shared filter controls, rendered above the grid. */
  toolbar: ReactNode
  onOpenBooking: (id: string) => void
}

export function BookingCalendar({
  search,
  method,
  profession,
  status,
  toolbar,
  onOpenBooking,
}: BookingCalendarProps) {
  const { token } = theme.useToken()
  const [anchorKey, setAnchorKey] = useState(() => londonTodayKey())
  const [now, setNow] = useState(() => new Date())
  const scrollRef = useRef<HTMLDivElement>(null)

  const weekStart = useMemo(() => weekStartKey(anchorKey), [anchorKey])
  const weekEnd = useMemo(() => addDaysToKey(weekStart, 6), [weekStart])
  const days = useMemo(() => weekDayKeys(weekStart), [weekStart])

  const rangeParams = useMemo<BookingRangeParams>(() => {
    const from = londonDayStartUtc(weekStart)
    const to = londonDayStartUtc(addDaysToKey(weekStart, 7))
    return {
      from: from.toISOString(),
      to: to.toISOString(),
      search: search || undefined,
      method,
      profession,
      status,
    }
  }, [weekStart, search, method, profession, status])

  const calendarQuery = useCalendarBookings(rangeParams)
  const bookings = useMemo(() => calendarQuery.data?.items ?? [], [calendarQuery.data])

  const positionedByDay = useMemo(() => {
    const grouped = new Map<string, BookingSummary[]>()
    for (const booking of bookings) {
      const key = londonDateKey(booking.startUtc)
      const bucket = grouped.get(key)
      if (bucket) {
        bucket.push(booking)
      } else {
        grouped.set(key, [booking])
      }
    }

    const result = new Map<string, PositionedBooking[]>()
    for (const day of days) {
      result.set(day, layoutDay(grouped.get(day) ?? []))
    }
    return result
  }, [bookings, days])

  // Open on a working morning rather than 00:00, like Google Calendar does.
  useEffect(() => {
    const node = scrollRef.current
    if (node) {
      node.scrollTop = Math.max(0, START_HOUR * HOUR_HEIGHT - 12)
    }
  }, [])

  // The red "now" line only needs minute precision.
  useEffect(() => {
    const timer = window.setInterval(() => setNow(new Date()), 60_000)
    return () => window.clearInterval(timer)
  }, [])

  const todayKey = londonDateKey(now)
  const nowTop = londonMinutesOfDay(now) * PX_PER_MINUTE
  const hourLines = `repeating-linear-gradient(to bottom, ${token.colorBorderSecondary} 0px, ${token.colorBorderSecondary} 1px, transparent 1px, transparent ${HOUR_HEIGHT}px)`
  const total = bookings.length

  const goWeek = (delta: number) => {
    setAnchorKey((current) => addDaysToKey(current, delta * 7))
  }

  return (
    <div>
      <Flex justify="space-between" align="center" wrap gap={12} style={{ marginBottom: 12 }}>
        <Flex align="center" gap={8} wrap>
          <Button icon={<LeftOutlined />} onClick={() => goWeek(-1)} aria-label="Previous week" />
          <Button onClick={() => setAnchorKey(londonTodayKey())}>Today</Button>
          <Button icon={<RightOutlined />} onClick={() => goWeek(1)} aria-label="Next week" />
          <Typography.Text strong style={{ fontSize: 15, marginLeft: 4 }}>
            {formatWeekTitle(weekStart, weekEnd)}
          </Typography.Text>
        </Flex>
        <Typography.Text type="secondary">
          {total === 0
            ? 'No calls this week'
            : `${total} ${total === 1 ? 'call' : 'calls'} this week`}
        </Typography.Text>
      </Flex>

      {toolbar}

      {calendarQuery.isError ? (
        <Alert
          type="error"
          showIcon
          style={{ marginBottom: 12 }}
          message="Could not load bookings for this week"
          description="The booking service did not answer. Check the API is running, then try again."
        />
      ) : null}

      <Spin spinning={calendarQuery.isFetching}>
        <div className="booking-cal">
          <div className="booking-cal__scroll" ref={scrollRef}>
            <div className="booking-cal__inner">
              <div className="booking-cal__head">
                <div className="booking-cal__head-gutter" aria-hidden />
                {days.map((day) => {
                  const isToday = day === todayKey
                  const dayCount = positionedByDay.get(day)?.length ?? 0
                  const showMonth = day === weekStart || formatDateKeyDay(day) === '1'
                  return (
                    <div
                      key={day}
                      className={`booking-cal__day-head${isToday ? ' booking-cal__day-head--today' : ''}`}
                    >
                      <Typography.Text
                        type="secondary"
                        style={{
                          fontSize: 11,
                          textTransform: 'uppercase',
                          letterSpacing: '.06em',
                          display: 'block',
                        }}
                      >
                        {formatDateKeyWeekday(day)}
                      </Typography.Text>
                      <span className="booking-cal__day-number">
                        <span
                          className="booking-cal__day-number-value"
                          style={
                            isToday
                              ? { background: token.colorPrimary, color: brand.onPrimaryColor }
                              : undefined
                          }
                        >
                          {formatDateKeyDay(day)}
                        </span>
                        {showMonth ? (
                          <Typography.Text type="secondary" style={{ fontSize: 11 }}>
                            {formatDateKeyMonth(day)}
                          </Typography.Text>
                        ) : null}
                        {dayCount > 0 ? (
                          <span className="booking-cal__day-count">{dayCount}</span>
                        ) : null}
                      </span>
                    </div>
                  )
                })}
              </div>

              <div className="booking-cal__body">
                <div className="booking-cal__gutter" style={{ height: GRID_HEIGHT }}>
                  {HOURS.map((hour) => (
                    <span
                      key={hour}
                      className="booking-cal__time-label"
                      style={{
                        top: hour * HOUR_HEIGHT,
                        transform: hour === 0 ? 'translateY(2px)' : 'translateY(-50%)',
                      }}
                    >
                      {`${String(hour).padStart(2, '0')}:00`}
                    </span>
                  ))}
                </div>

                {days.map((day) => {
                  const isToday = day === todayKey
                  const items = positionedByDay.get(day) ?? []
                  return (
                    <div
                      key={day}
                      className="booking-cal__day"
                      style={{
                        height: GRID_HEIGHT,
                        backgroundImage: hourLines,
                        backgroundColor: isToday ? token.colorPrimaryBg : undefined,
                      }}
                    >
                      {isToday ? (
                        <div
                          className="booking-cal__now"
                          aria-hidden
                          style={{ top: nowTop, background: token.colorError }}
                        >
                          <span style={{ background: token.colorError }} />
                        </div>
                      ) : null}
                      {items.map((item) => (
                        <BookingCard key={item.booking.id} item={item} onOpen={onOpenBooking} />
                      ))}
                    </div>
                  )
                })}
              </div>
            </div>
          </div>
        </div>
      </Spin>
    </div>
  )
}
