import { env } from '@/config/env'
import type { SocketStatus, StaffEvent } from '@/features/notifications/types'
import { refreshAccessToken } from '@/lib/api/client'
import { endpoints } from '@/lib/api/endpoints'
import { toCamelCaseDeep } from '@/lib/api/transform'
import { getAccessToken } from '@/lib/auth/tokenStore'

/**
 * The staff event socket, as a plain transport.
 *
 * Nothing in here touches React state: it opens `/ws/events`, forwards frames
 * and reports its own status. Deciding what an event *means* (refetch a table,
 * ring the bell) belongs to `useRealtimeBridge`.
 *
 * Reconnect rules, in order of why they exist:
 *
 * * **Backoff** (1 s → 30 s, jittered) so a restarting API does not get a
 *   connection storm from every open tab.
 * * **Silence watchdog** — the server pings every 25 s, a frame is due well
 *   before 50 s. A laptop that slept, or a proxy that dropped the pipe, leaves
 *   a socket the browser still believes is open; the watchdog closes it.
 * * **Fresh token on every attempt** — the handshake carries the access token
 *   in the query string, and a tab that was idle overnight holds an expired
 *   one. The exp claim is read locally, so the common case costs no request.
 * * **4403 stops retrying fast** — that is the server refusing this origin, and
 *   hammering it every second helps nobody.
 */

/** Two missed heartbeats: the connection is dead even if the browser disagrees. */
const SILENCE_LIMIT_MS = 50_000
const BASE_RETRY_MS = 1_000
const MAX_RETRY_MS = 30_000
/** Rejecting the Origin is a configuration answer, not a blip. */
const FORBIDDEN_RETRY_MS = 60_000
/** Refresh slightly before expiry rather than racing the server's close. */
const TOKEN_MARGIN_MS = 15_000

/** Close code the server uses when the handshake carries a bad token. */
const CLOSE_UNAUTHORIZED = 4401
const CLOSE_FORBIDDEN = 4403

interface StreamHandlers {
  onEvent: (event: StaffEvent) => void
  /** Sent once the server has accepted the socket and counted the badge. */
  onReady: (frame: { unreadCount: number; reconnected: boolean }) => void
  onStatus: (status: SocketStatus) => void
}

export interface StaffEventStream {
  start: () => void
  stop: () => void
}

function socketUrl(token: string): string {
  const base = env.apiBaseUrl.replace(/\/+$/, '')
  // http(s) -> ws(s): the same host, the same route, a different scheme.
  const origin = base.replace(/^http/i, 'ws')
  return `${origin}${endpoints.realtime.events}?token=${encodeURIComponent(token)}`
}

/** The `exp` claim in milliseconds, or `null` when the token is unreadable. */
function tokenExpiry(token: string): number | null {
  const payload = token.split('.')[1]
  if (!payload) {
    return null
  }

  try {
    // JWT uses base64url; `atob` wants base64 with padding.
    const normalised = payload.replace(/-/g, '+').replace(/_/g, '/')
    const padded = normalised.padEnd(
      normalised.length + ((4 - (normalised.length % 4)) % 4),
      '=',
    )
    const claims = JSON.parse(atob(padded)) as { exp?: unknown }
    return typeof claims.exp === 'number' ? claims.exp * 1000 : null
  } catch {
    return null
  }
}

function isFresh(token: string): boolean {
  const expiry = tokenExpiry(token)
  return expiry === null || expiry - Date.now() > TOKEN_MARGIN_MS
}

export function createStaffEventStream(handlers: StreamHandlers): StaffEventStream {
  let socket: WebSocket | null = null
  let stopped = true
  let attempts = 0
  let connectedBefore = false
  let retryTimer: ReturnType<typeof setTimeout> | null = null
  let silenceTimer: ReturnType<typeof setTimeout> | null = null

  function clearSilenceTimer(): void {
    if (silenceTimer !== null) {
      clearTimeout(silenceTimer)
      silenceTimer = null
    }
  }

  function scheduleRetry(delay: number): void {
    if (stopped) {
      return
    }
    if (retryTimer !== null) {
      clearTimeout(retryTimer)
    }
    retryTimer = setTimeout(() => {
      retryTimer = null
      void connect()
    }, delay)
  }

  function nextDelay(): number {
    const exponential = Math.min(MAX_RETRY_MS, BASE_RETRY_MS * 2 ** attempts)
    attempts += 1
    // Jitter keeps reconnecting tabs from arriving in lockstep.
    return exponential + Math.floor(Math.random() * 400)
  }

  function armSilenceTimer(): void {
    clearSilenceTimer()
    silenceTimer = setTimeout(() => {
      silenceTimer = null
      // Closing is enough: `onclose` owns the retry.
      socket?.close()
    }, SILENCE_LIMIT_MS)
  }

  function handleFrame(raw: string): void {
    let frame: unknown
    try {
      frame = JSON.parse(raw)
    } catch {
      return
    }

    if (frame === null || typeof frame !== 'object') {
      return
    }

    const record = frame as Record<string, unknown>
    const type = typeof record.type === 'string' ? record.type : ''

    if (type === 'ping') {
      return
    }

    if (type === 'auth.expired') {
      // The token died while the socket sat idle. Reconnect at once on a
      // refreshed one instead of waiting out the backoff.
      void refreshAccessToken()
      socket?.close()
      return
    }

    if (type === 'ready') {
      const reconnected = connectedBefore
      connectedBefore = true
      handlers.onReady({
        unreadCount: typeof record.unread_count === 'number' ? record.unread_count : 0,
        reconnected,
      })
      return
    }

    // Control frames have no `event_id`; anything that does is a real event.
    if (!('event_id' in record)) {
      return
    }
    handlers.onEvent(toCamelCaseDeep<StaffEvent>(record))
  }

  async function connect(): Promise<void> {
    if (stopped) {
      return
    }

    handlers.onStatus(connectedBefore ? 'reconnecting' : 'connecting')

    let token = getAccessToken()
    if (!token || !isFresh(token)) {
      token = await refreshAccessToken()
    }
    if (stopped) {
      return
    }
    if (!token) {
      // No usable credentials. The login screen owns this state; a slow retry
      // covers the case where a refresh becomes possible again.
      handlers.onStatus('offline')
      scheduleRetry(MAX_RETRY_MS)
      return
    }

    let ws: WebSocket
    try {
      ws = new WebSocket(socketUrl(token))
    } catch {
      scheduleRetry(nextDelay())
      return
    }
    socket = ws

    ws.onopen = () => {
      attempts = 0
      handlers.onStatus('open')
      armSilenceTimer()
    }

    ws.onmessage = (message) => {
      armSilenceTimer()
      if (typeof message.data === 'string') {
        handleFrame(message.data)
      }
    }

    ws.onerror = () => {
      // Always followed by `onclose`, which owns reconnecting.
    }

    ws.onclose = (event) => {
      if (socket === ws) {
        socket = null
      }
      clearSilenceTimer()
      if (stopped) {
        return
      }

      if (event.code === CLOSE_UNAUTHORIZED) {
        // Drop the rejected token so the next attempt refreshes instead of
        // replaying it.
        void refreshAccessToken()
      }

      handlers.onStatus(event.code === CLOSE_FORBIDDEN ? 'offline' : 'reconnecting')
      scheduleRetry(event.code === CLOSE_FORBIDDEN ? FORBIDDEN_RETRY_MS : nextDelay())
    }
  }

  return {
    start: () => {
      if (!stopped) {
        return
      }
      stopped = false
      attempts = 0
      void connect()
    },
    stop: () => {
      stopped = true
      clearSilenceTimer()
      if (retryTimer !== null) {
        clearTimeout(retryTimer)
        retryTimer = null
      }
      const ws = socket
      socket = null
      ws?.close()
      handlers.onStatus('idle')
    },
  }
}
