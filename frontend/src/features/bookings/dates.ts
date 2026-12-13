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
