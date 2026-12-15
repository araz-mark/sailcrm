import { useQueryClient } from '@tanstack/react-query'
import { App as AntApp } from 'antd'
import { useEffect, useRef } from 'react'
import { useNavigate } from 'react-router-dom'
import { env } from '@/config/env'
import { bookingKeys } from '@/features/bookings/hooks'
import { followupKeys, submissionKeys } from '@/features/leads/hooks'
import { showDesktopNotification } from '@/features/notifications/desktop'
import { notificationKeys } from '@/features/notifications/hooks'
import { createStaffEventStream } from '@/features/notifications/realtime'
import { playNotificationSound, unlockNotificationSound } from '@/features/notifications/sound'
import { useNotificationPrefs, useRealtimeStatus } from '@/features/notifications/store'
import type { StaffEvent } from '@/features/notifications/types'
import { useAuthStore } from '@/store/authStore'

/**
 * The one place a pushed event becomes an effect.
 *
 * Mounted once inside the authenticated shell (see `AppLayout`), so there is
 * exactly one socket per tab no matter how many panels are open — the same
 * event arriving in two tabs is fine, because both ask the API for the truth.
 *
 * Every event does two things, in this order: invalidate what it made stale,
 * then (for the "this is news" kinds) announce it. `lead.updated` and
 * `booking.updated` are refresh-only events on purpose: one person dragging a
 * lead through the pipeline or a background Calendly sweep must not pop a
 * toast on every other screen.
 */

/** Event kinds that have a bell row behind them and deserve an alert. */
const NOTIFYING_EVENTS = new Set([
  'lead.created',
  'lead.assigned',
  'booking.created',
  'booking.cancelled',
])

export function useRealtimeBridge(): void {
  const queryClient = useQueryClient()
  const navigate = useNavigate()
  const { notification } = AntApp.useApp()
  const userId = useAuthStore((state) => state.user?.id ?? null)
  const authStatus = useAuthStore((state) => state.status)

  // `App.useApp()` returns a stable object today, but holding it in a ref
  // guarantees a re-render can never tear the socket down and back up.
  const toast = useRef(notification)
  useEffect(() => {
    toast.current = notification
  }, [notification])

  useEffect(() => {
    if (!userId || authStatus !== 'authenticated' || env.useMockApi) {
      useRealtimeStatus.getState().setStatus('idle')
      return
    }

    const refreshPipeline = () => {
      void queryClient.invalidateQueries({ queryKey: submissionKeys.all })
      void queryClient.invalidateQueries({ queryKey: followupKeys.all })
    }

    const refreshBell = () => {
      void queryClient.invalidateQueries({ queryKey: notificationKeys.unread })
      void queryClient.invalidateQueries({ queryKey: notificationKeys.lists })
    }

    const announce = (event: StaffEvent) => {
      if (!NOTIFYING_EVENTS.has(event.type)) {
        return
      }

      // Assigning a lead to yourself is not news, and the backend already
      // skips that row; this also covers the refresh event of our own edit.
      const actor = event.payload.actorId
      if (typeof actor === 'string' && actor === userId) {
        return
      }

      const prefs = useNotificationPrefs.getState()
      const target = event.link ?? '/leads'

      if (prefs.soundEnabled) {
        playNotificationSound()
      }

      // A hidden tab has no toast to show: hand it to the OS if the user asked
      // for that, and fall back to the in-app toast when it cannot be.
      if (prefs.desktopEnabled && document.visibilityState === 'hidden') {
        const shown = showDesktopNotification({
          title: event.title,
          body: event.body ?? undefined,
          // Collapses repeats about the same record in the OS tray.
          tag: event.entity.id ?? event.eventId,
          onClick: () => navigate(target),
        })
        if (shown) {
          return
        }
      }

      toast.current.open({
        message: event.title,
        description: event.body ?? undefined,
        placement: 'bottomRight',
        duration: 6,
        onClick: () => navigate(target),
      })
    }

    const handleEvent = (event: StaffEvent) => {
      const actor = event.payload.actorId
      const isOwnEdit = typeof actor === 'string' && actor === userId

      switch (event.type) {
        case 'lead.created':
        case 'lead.assigned':
          refreshPipeline()
          refreshBell()
          break
        case 'booking.created':
        case 'booking.cancelled':
          void queryClient.invalidateQueries({ queryKey: bookingKeys.all })
          refreshPipeline()
          refreshBell()
          break
        case 'booking.updated':
          // A sync or reschedule changed the diary without writing a bell row.
          if (!isOwnEdit) {
            void queryClient.invalidateQueries({ queryKey: bookingKeys.all })
            refreshPipeline()
          }
          break
        case 'lead.updated':
          // Our own mutation already invalidated the same keys; reacting to
          // the echo would mean a duplicate round trip.
          if (!isOwnEdit) {
            refreshPipeline()
          }
          break
        default:
          refreshBell()
      }

      announce(event)
    }

    const stream = createStaffEventStream({
      onEvent: handleEvent,
      onReady: ({ reconnected }) => {
        // The badge is authoritative at connect time, so read it; if this was
        // a reconnect, anything that landed while the pipe was down is missing
        // from every realtime-backed view and is refetched once.
        refreshBell()
        if (reconnected) {
          refreshPipeline()
          void queryClient.invalidateQueries({ queryKey: bookingKeys.all })
        }
      },
      onStatus: (status) => useRealtimeStatus.getState().setStatus(status),
    })

    // Audio may not start before the user has interacted with the page; the
    // first click or keypress anywhere unlocks the notification chime.
    const unlock = () => unlockNotificationSound()
    window.addEventListener('pointerdown', unlock, { once: true })
    window.addEventListener('keydown', unlock, { once: true })

    stream.start()

    return () => {
      window.removeEventListener('pointerdown', unlock)
      window.removeEventListener('keydown', unlock)
      stream.stop()
    }
  }, [authStatus, navigate, queryClient, userId])
}
