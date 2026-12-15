/**
 * The bell's data, and the events that keep it (and the tables) live.
 *
 * `kind` on a notification and `type` on a realtime event share one vocabulary
 * (`lead.created`, `lead.assigned`, `lead.updated`, `booking.created`,
 * `booking.updated`, `booking.cancelled`), so the client can switch on a single
 * set of strings — see `backend/libs/realtime/events.py`.
 */

/** One row of the caller's bell. `readAt` null means unread. */
export interface StaffNotification {
  id: string
  recipientId: string
  kind: string
  title: string
  body: string | null
  link: string | null
  entityType: string | null
  entityId: string | null
  payload: Record<string, unknown>
  readAt: string | null
  createdAt: string
}

/** `GET /notifications`: one newest-first page plus the badge number. */
export interface NotificationPage {
  items: StaffNotification[]
  unreadCount: number
  nextBefore: string | null
}

/**
 * One frame pushed over `/ws/events`, camelCased on arrival.
 *
 * The envelope mixes two jobs on purpose: `lead.created`, `lead.assigned`,
 * `booking.created` and `booking.cancelled` have already written bell rows (so
 * the client pops them up), while `lead.updated` and `booking.updated` write
 * nothing and only mean "this table moved" (so the client refetches).
 */
export interface StaffEvent {
  eventId: string
  type: string
  occurredAt: string
  title: string
  body: string | null
  link: string | null
  entity: { type: string | null; id: string | null }
  payload: Record<string, unknown>
  targetUserIds: string[]
  targetRoles: string[]
}

/** What the socket is doing right now, for the bell's "Live" hint. */
export type SocketStatus = 'idle' | 'connecting' | 'open' | 'reconnecting' | 'offline'
