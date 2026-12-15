/**
 * Appointment times, always in the zone the wizard sold them in.
 *
 * A booking is stored as a UTC instant and the visitor agreed to a *London*
 * time, so the CRM renders it through `Intl` with an explicit zone instead of
 * the browser's. Staff booking a call from a laptop abroad then read the same
 * clock the confirmation email used, and GMT/BST follows from the date rather
 * than from a daylight-saving rule we would have to maintain.
 */

const DISPLAY_ZONE = 'Europe/London'

const dateFormat = new Intl.DateTimeFormat('en-GB', {
  timeZone: DISPLAY_ZONE,
  weekday: 'short',
  day: '2-digit',
  month: 'short',
  year: 'numeric',
})

const shortDateFormat = new Intl.DateTimeFormat('en-GB', {
  timeZone: DISPLAY_ZONE,
  weekday: 'short',
  day: '2-digit',
  month: 'short',
})

const timeFormat = new Intl.DateTimeFormat('en-GB', {
  timeZone: DISPLAY_ZONE,
  hour: '2-digit',
  minute: '2-digit',
  hour12: false,
})

const zoneFormat = new Intl.DateTimeFormat('en-GB', {
  timeZone: DISPLAY_ZONE,
  hour: '2-digit',
  timeZoneName: 'short',
})

/** `Tue 15 Dec 2026`. */
export function formatBookingDate(value: string): string {
  return dateFormat.format(new Date(value))
}

/** `Tue 15 Dec` — for rows where the year is not in doubt. */
export function formatBookingDay(value: string): string {
  return shortDateFormat.format(new Date(value))
}

/** `14:30`, or the range `14:30–15:00` when an end is given. */
export function formatBookingTime(startUtc: string, endUtc?: string | null): string {
  const start = timeFormat.format(new Date(startUtc))
  if (!endUtc) {
    return start
  }
  return `${start}–${timeFormat.format(new Date(endUtc))}`
}

/** `GMT` / `BST`, taken from the date rather than from the current clock. */
export function formatBookingZone(startUtc: string): string {
  const parts = zoneFormat.formatToParts(new Date(startUtc))
  return parts.find((part) => part.type === 'timeZoneName')?.value ?? ''
}

/** `Tue 15 Dec 2026, 14:30–15:00 GMT` — the whole appointment in one line. */
export function formatBookingSlot(startUtc: string, endUtc?: string | null): string {
  return [
    formatBookingDate(startUtc),
    `${formatBookingTime(startUtc, endUtc)} ${formatBookingZone(startUtc)}`.trim(),
  ].join(', ')
}

/** True when the appointment has not started yet, against the local clock. */
export function isUpcoming(startUtc: string): boolean {
  return new Date(startUtc).getTime() > Date.now()
}

// ===========================================
// CALENDAR WEEK HELPERS
// ===========================================

/**
 * The week grid works in London calendar dates (`YYYY-MM-DD`), never in the
 * browser's zone, so a staff member abroad sees the same columns and hour
 * labels the confirmation email quoted.
 */
export interface DateKeyParts {
  year: number
  /** 1–12, as written in the key. */
  month: number
  day: number
}

const wallPartsFormat = new Intl.DateTimeFormat('en-GB', {
  timeZone: DISPLAY_ZONE,
  year: 'numeric',
  month: '2-digit',
  day: '2-digit',
  hour: '2-digit',
  minute: '2-digit',
  second: '2-digit',
  hourCycle: 'h23',
})

const weekdayKeyFormat = new Intl.DateTimeFormat('en-GB', {
  timeZone: 'UTC',
  weekday: 'short',
})

const dayKeyFormat = new Intl.DateTimeFormat('en-GB', {
  timeZone: 'UTC',
  day: 'numeric',
})

const monthKeyFormat = new Intl.DateTimeFormat('en-GB', {
  timeZone: 'UTC',
  month: 'short',
})

function wallParts(date: Date) {
  const parts = wallPartsFormat.formatToParts(date)
  const value = (type: Intl.DateTimeFormatPartTypes) =>
    Number(parts.find((part) => part.type === type)?.value ?? 0)
  return {
    year: value('year'),
    month: value('month'),
    day: value('day'),
    hour: value('hour'),
    minute: value('minute'),
    second: value('second'),
  }
}

/** Milliseconds London wall time runs ahead of UTC at an instant (+0 or +1h). */
function londonOffsetMs(utcMs: number): number {
  const parts = wallParts(new Date(utcMs))
  const wallAsUtc = Date.UTC(
    parts.year,
    parts.month - 1,
    parts.day,
    parts.hour,
    parts.minute,
    parts.second,
  )
  return wallAsUtc - utcMs
}

/** `2026-12-15` for an instant, read on the London clock. */
export function londonDateKey(value: Date | string): string {
  const date = typeof value === 'string' ? new Date(value) : value
  const { year, month, day } = wallParts(date)
  return `${year}-${String(month).padStart(2, '0')}-${String(day).padStart(2, '0')}`
}

/** Today's London calendar date as a key. */
export function londonTodayKey(): string {
  return londonDateKey(new Date())
}

/** Minutes since midnight on the London clock, where the day grid places a card. */
export function londonMinutesOfDay(value: Date | string): number {
  const date = typeof value === 'string' ? new Date(value) : value
  const { hour, minute } = wallParts(date)
  return hour * 60 + minute
}

export function parseDateKey(key: string): DateKeyParts {
  const [year, month, day] = key.split('-')
  return { year: Number(year ?? 0), month: Number(month ?? 1), day: Number(day ?? 1) }
}

/** Midday UTC of a date key: safe to shift by days without touching DST. */
function keyAsUtcDate(key: string): Date {
  const { year, month, day } = parseDateKey(key)
  return new Date(Date.UTC(year, month - 1, day, 12))
}

function toDateKey(date: Date): string {
  const year = date.getUTCFullYear()
  const month = String(date.getUTCMonth() + 1).padStart(2, '0')
  const day = String(date.getUTCDate()).padStart(2, '0')
  return `${year}-${month}-${day}`
}

export function addDaysToKey(key: string, days: number): string {
  const date = keyAsUtcDate(key)
  date.setUTCDate(date.getUTCDate() + days)
  return toDateKey(date)
}

/** The UTC instant a London calendar day begins at (00:00 London). */
export function londonDayStartUtc(key: string): Date {
  const { year, month, day } = parseDateKey(key)
  const wallAsUtc = Date.UTC(year, month - 1, day)
  // Two passes settle the offset across the spring/autumn switch; midnight
  // itself is never skipped in the UK.
  const firstPass = wallAsUtc - londonOffsetMs(wallAsUtc)
  const secondPass = wallAsUtc - londonOffsetMs(firstPass)
  return new Date(secondPass)
}

/** Monday of the week containing `key`; weeks run Monday to Sunday. */
export function weekStartKey(key: string): string {
  const weekday = keyAsUtcDate(key).getUTCDay()
  const offset = weekday === 0 ? -6 : 1 - weekday
  return addDaysToKey(key, offset)
}

/** The seven date keys of the week, Monday first. */
export function weekDayKeys(key: string): string[] {
  const start = weekStartKey(key)
  return Array.from({ length: 7 }, (_, index) => addDaysToKey(start, index))
}

/** `Mon` for a date key. */
export function formatDateKeyWeekday(key: string): string {
  return weekdayKeyFormat.format(keyAsUtcDate(key))
}

/** `15` for a date key. */
export function formatDateKeyDay(key: string): string {
  return dayKeyFormat.format(keyAsUtcDate(key))
}

/** `Dec` for a date key. */
export function formatDateKeyMonth(key: string): string {
  return monthKeyFormat.format(keyAsUtcDate(key))
}

/** `8 – 14 Dec 2026`, widening only as far as the span needs. */
export function formatWeekTitle(startKey: string, endKey: string): string {
  const start = keyAsUtcDate(startKey)
  const end = keyAsUtcDate(endKey)
  const startMonth = monthKeyFormat.format(start)
  const endMonth = monthKeyFormat.format(end)
  const startYear = start.getUTCFullYear()
  const endYear = end.getUTCFullYear()

  if (startYear !== endYear) {
    return `${start.getUTCDate()} ${startMonth} ${startYear} – ${end.getUTCDate()} ${endMonth} ${endYear}`
  }
  if (startMonth !== endMonth) {
    return `${start.getUTCDate()} ${startMonth} – ${end.getUTCDate()} ${endMonth} ${endYear}`
  }
  return `${start.getUTCDate()} – ${end.getUTCDate()} ${endMonth} ${endYear}`
}
