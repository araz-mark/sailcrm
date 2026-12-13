import { brand } from '@/theme/brand'

/**
 * OS-level notifications, for the case the tab is hidden.
 *
 * Everything here fails soft: an insecure origin, a browser without the API or
 * a denied permission all return "not shown", and the caller falls back to the
 * in-app toast. Nothing throws, because this runs inside a socket callback.
 */

export type DesktopPermission = NotificationPermission | 'unsupported'

const SUPPORTED = typeof window !== 'undefined' && 'Notification' in window

export function desktopPermission(): DesktopPermission {
  if (!SUPPORTED) {
    return 'unsupported'
  }
  return Notification.permission
}

/** Must be called from a click: browsers ignore a permission prompt otherwise. */
export async function requestDesktopPermission(): Promise<DesktopPermission> {
  if (!SUPPORTED) {
    return 'unsupported'
  }
  try {
    return await Notification.requestPermission()
  } catch {
    return Notification.permission
  }
}

/**
 * Show one OS notification. Returns whether it was handed to the OS, so the
 * caller knows whether it still owes the user an in-app toast.
 */
export function showDesktopNotification(options: {
  title: string
  body?: string
  /** Collapses repeats about the same record (a second lead edit, say). */
  tag?: string
  onClick?: () => void
}): boolean {
  if (!SUPPORTED || Notification.permission !== 'granted') {
    return false
  }

  try {
    const notification = new Notification(options.title, {
      body: options.body,
      tag: options.tag,
      icon: brand.favicon,
      badge: brand.favicon,
    })

    notification.onclick = () => {
      window.focus()
      options.onClick?.()
      notification.close()
    }

    return true
  } catch {
    // Some platforms throw for `new Notification` (Android Chrome, mostly).
    return false
  }
}
