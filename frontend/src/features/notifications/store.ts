import { create } from 'zustand'
import { persist } from 'zustand/middleware'
import type { SocketStatus } from '@/features/notifications/types'

interface NotificationPrefsState {
  soundEnabled: boolean
  desktopEnabled: boolean
  setSoundEnabled: (enabled: boolean) => void
  setDesktopEnabled: (enabled: boolean) => void
}

/**
 * The two alert switches, remembered per browser.
 *
 * The in-app toast is not a preference: it is the notification. These switches
 * only add the loud (sound) and out-of-tab (desktop) copies of it.
 */
export const useNotificationPrefs = create<NotificationPrefsState>()(
  persist(
    (set) => ({
      soundEnabled: true,
      // Off until the user asks for it: `Notification.requestPermission` needs
      // a gesture, so the toggle in the bell is the only place it can turn on.
      desktopEnabled: false,
      setSoundEnabled: (soundEnabled) => set({ soundEnabled }),
      setDesktopEnabled: (desktopEnabled) => set({ desktopEnabled }),
    }),
    { name: 'sial-notifications' },
  ),
)

interface RealtimeStatusState {
  status: SocketStatus
  setStatus: (status: SocketStatus) => void
}

/**
 * Live socket state, shared by the bridge (which writes it) and the bell
 * (which reads it to decide whether to show "Live" or to fall back to polling).
 * Deliberately not persisted: a reload always starts at `idle`.
 */
export const useRealtimeStatus = create<RealtimeStatusState>((set) => ({
  status: 'idle',
  setStatus: (status) => set({ status }),
}))
