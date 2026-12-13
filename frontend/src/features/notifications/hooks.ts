import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  getUnreadCount,
  listNotifications,
  markAllNotificationsRead,
  markNotificationRead,
} from '@/features/notifications/api'
import { useRealtimeStatus } from '@/features/notifications/store'

export const notificationKeys = {
  all: ['notifications'] as const,
  // Both mark-read mutations refresh the list without touching the badge
  // query, which they have already answered.
  lists: ['notifications', 'list'] as const,
  list: (limit: number) => [...notificationKeys.lists, { limit }] as const,
  unread: ['notifications', 'unread'] as const,
}

/** The bell's list. Only fetched once the popover is opened. */
export function useNotifications(enabled: boolean, limit = 20) {
  return useQuery({
    queryKey: notificationKeys.list(limit),
    queryFn: () => listNotifications({ limit }),
    enabled,
    staleTime: 15_000,
  })
}

/**
 * The badge number.
 *
 * While the socket is open a push invalidates this key, so there is nothing to
 * poll. The minute-by-minute poll exists for the other case: a connection that
 * dropped while the tab was asleep must not leave a stale badge on screen.
 */
export function useUnreadCount() {
  const live = useRealtimeStatus((state) => state.status === 'open')

  return useQuery({
    queryKey: notificationKeys.unread,
    queryFn: getUnreadCount,
    staleTime: 20_000,
    refetchInterval: live ? false : 60_000,
    refetchIntervalInBackground: false,
  })
}

export function useMarkNotificationRead() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: (id: string) => markNotificationRead(id),
    // Both routes answer the badge value after the write, so the badge lands
    // instantly while the list refetches in the background.
    onSuccess: (unreadCount) => {
      queryClient.setQueryData(notificationKeys.unread, unreadCount)
      void queryClient.invalidateQueries({ queryKey: notificationKeys.lists })
    },
  })
}

export function useMarkAllNotificationsRead() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: markAllNotificationsRead,
    onSuccess: (unreadCount) => {
      queryClient.setQueryData(notificationKeys.unread, unreadCount)
      void queryClient.invalidateQueries({ queryKey: notificationKeys.lists })
    },
  })
}
