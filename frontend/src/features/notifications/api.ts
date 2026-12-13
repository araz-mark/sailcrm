import { endpoints } from '@/lib/api/endpoints'
import { http } from '@/lib/api/http'
import type { NotificationPage } from '@/features/notifications/types'

/**
 * Transport for `backend/services/notifications` (mounted at `/api/v1/notifications`).
 *
 * No mock branch, like the leads slice: a fabricated bell would hide a broken
 * realtime path instead of surfacing it.
 */

interface UnreadCountWire {
  unreadCount: number
}

export async function listNotifications(params: {
  limit?: number
  before?: string | null
  unreadOnly?: boolean
}): Promise<NotificationPage> {
  return http.get<NotificationPage>(endpoints.notifications.list, {
    params: {
      limit: params.limit,
      before: params.before ?? undefined,
      // Only sent when narrowing: the default page is the common case.
      unreadOnly: params.unreadOnly || undefined,
    },
  })
}

export async function getUnreadCount(): Promise<number> {
  const response = await http.get<UnreadCountWire>(endpoints.notifications.unreadCount)
  return response?.unreadCount ?? 0
}

/** Both mark-read routes answer the badge value *after* the write. */
export async function markNotificationRead(id: string): Promise<number> {
  const response = await http.post<UnreadCountWire>(endpoints.notifications.read(id))
  return response?.unreadCount ?? 0
}

export async function markAllNotificationsRead(): Promise<number> {
  const response = await http.post<UnreadCountWire>(endpoints.notifications.readAll)
  return response?.unreadCount ?? 0
}
