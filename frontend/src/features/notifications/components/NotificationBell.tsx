import {
  BellOutlined,
  CheckOutlined,
  DesktopOutlined,
  SoundOutlined,
} from '@ant-design/icons'
import {
  App as AntApp,
  Badge,
  Button,
  Divider,
  Empty,
  Flex,
  Popover,
  Spin,
  Switch,
  Tooltip,
  Typography,
  theme,
} from 'antd'
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import {
  desktopPermission,
  requestDesktopPermission,
} from '@/features/notifications/desktop'
import {
  useMarkAllNotificationsRead,
  useMarkNotificationRead,
  useNotifications,
  useUnreadCount,
} from '@/features/notifications/hooks'
import { useNotificationPrefs, useRealtimeStatus } from '@/features/notifications/store'
import type { StaffNotification } from '@/features/notifications/types'
import { formatRelative } from '@/lib/utils/format'

/**
 * The header bell: a live badge, the last few notifications, and the two
 * alert switches.
 *
 * The badge is server truth (see `useUnreadCount`), not a client-side counter:
 * a push invalidates it, and while the socket is down it is polled, so opening
 * a second tab or letting this one sleep cannot leave a wrong number on screen.
 */
export function NotificationBell() {
  const [open, setOpen] = useState(false)
  const navigate = useNavigate()
  const live = useRealtimeStatus((state) => state.status === 'open')
  const { data: unreadCount = 0 } = useUnreadCount()

  return (
    <Popover
      open={open}
      onOpenChange={setOpen}
      trigger="click"
      placement="bottomRight"
      arrow={false}
      content={
        <NotificationPanel
          live={live}
          onNavigate={(link) => {
            setOpen(false)
            navigate(link)
          }}
        />
      }
      styles={{ content: { padding: 0 } }}
    >
      {/* Popover needs a child that forwards refs and clicks; Badge does not. */}
      <span style={{ display: 'inline-flex' }}>
        <Badge count={unreadCount} size="small" offset={[-2, 2]} overflowCount={99}>
          <Button
            type="text"
            icon={<BellOutlined />}
            aria-label={
              unreadCount > 0 ? `Notifications, ${unreadCount} unread` : 'Notifications'
            }
          />
        </Badge>
      </span>
    </Popover>
  )
}

function NotificationPanel({
  live,
  onNavigate,
}: {
  live: boolean
  onNavigate: (link: string) => void
}) {
  const { token } = theme.useToken()
  const { message } = AntApp.useApp()
  const { data, isLoading } = useNotifications(true)
  const markRead = useMarkNotificationRead()
  const markAllRead = useMarkAllNotificationsRead()

  const soundEnabled = useNotificationPrefs((state) => state.soundEnabled)
  const setSoundEnabled = useNotificationPrefs((state) => state.setSoundEnabled)
  const desktopEnabled = useNotificationPrefs((state) => state.desktopEnabled)
  const setDesktopEnabled = useNotificationPrefs((state) => state.setDesktopEnabled)
  const permission = desktopPermission()

  const items = data?.items ?? []
  const unread = data?.unreadCount ?? 0

  const openItem = (item: StaffNotification) => {
    if (!item.readAt) {
      void markRead.mutateAsync(item.id)
    }
    onNavigate(item.link ?? '/leads')
  }

  const toggleDesktop = async (next: boolean) => {
    if (!next) {
      setDesktopEnabled(false)
      return
    }

    // The permission prompt only appears in response to this click.
    const result = await requestDesktopPermission()
    if (result === 'granted') {
      setDesktopEnabled(true)
      return
    }

    setDesktopEnabled(false)
    message.info(
      result === 'unsupported'
        ? 'This browser cannot show desktop notifications.'
        : 'Desktop alerts stay off until this site is allowed to send notifications.',
    )
  }

  return (
    <div style={{ width: 360 }}>
      <Flex align="center" justify="space-between" style={{ padding: '10px 12px 6px 16px' }}>
        <Flex align="center" gap={8}>
          <Typography.Text strong>Notifications</Typography.Text>
          <Badge
            status={live ? 'success' : 'default'}
            text={
              <Typography.Text type="secondary" style={{ fontSize: 11 }}>
                {live ? 'Live' : 'Polling'}
              </Typography.Text>
            }
          />
        </Flex>
        <Tooltip title="Mark all as read">
          <Button
            size="small"
            type="text"
            icon={<CheckOutlined />}
            disabled={unread === 0}
            loading={markAllRead.isPending}
            onClick={() => markAllRead.mutate()}
            aria-label="Mark all notifications as read"
          />
        </Tooltip>
      </Flex>

      <div style={{ maxHeight: 380, overflowY: 'auto' }}>
        {isLoading ? (
          <Flex align="center" justify="center" style={{ padding: 28 }}>
            <Spin size="small" />
          </Flex>
        ) : items.length === 0 ? (
          <div style={{ padding: '24px 16px' }}>
            <Empty
              image={Empty.PRESENTED_IMAGE_SIMPLE}
              description="You're all caught up"
            />
          </div>
        ) : (
          items.map((item) => {
            const unreadItem = !item.readAt
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => openItem(item)}
                style={{
                  display: 'flex',
                  alignItems: 'flex-start',
                  gap: 10,
                  width: '100%',
                  padding: '10px 16px',
                  border: 'none',
                  borderTop: `1px solid ${token.colorBorderSecondary}`,
                  background: 'none',
                  textAlign: 'left',
                  cursor: 'pointer',
                }}
              >
                <span
                  aria-hidden
                  style={{
                    width: 8,
                    height: 8,
                    marginTop: 6,
                    flexShrink: 0,
                    borderRadius: '50%',
                    background: unreadItem ? token.colorPrimary : token.colorBorder,
                  }}
                />
                <span style={{ minWidth: 0, flex: 1 }}>
                  <Typography.Text
                    strong={unreadItem}
                    style={{ display: 'block', fontSize: 13 }}
                    ellipsis={{ tooltip: item.title }}
                  >
                    {item.title}
                  </Typography.Text>
                  {item.body ? (
                    <Typography.Text
                      type="secondary"
                      style={{ display: 'block', fontSize: 12 }}
                      ellipsis={{ tooltip: item.body }}
                    >
                      {item.body}
                    </Typography.Text>
                  ) : null}
                  <Typography.Text type="secondary" style={{ fontSize: 11 }}>
                    {formatRelative(item.createdAt)}
                  </Typography.Text>
                </span>
              </button>
            )
          })
        )}
      </div>

      <Divider style={{ margin: 0 }} />
      <Flex vertical gap={10} style={{ padding: '12px 16px' }}>
        <Flex align="center" justify="space-between">
          <Flex align="center" gap={8}>
            <SoundOutlined />
            <Typography.Text style={{ fontSize: 12 }}>Alert sound</Typography.Text>
          </Flex>
          <Switch
            size="small"
            checked={soundEnabled}
            onChange={setSoundEnabled}
            aria-label="Play a sound for new alerts"
          />
        </Flex>
        <Flex align="center" justify="space-between">
          <Flex align="center" gap={8}>
            <DesktopOutlined />
            <Typography.Text style={{ fontSize: 12 }}>Desktop pop-up</Typography.Text>
          </Flex>
          <Switch
            size="small"
            checked={desktopEnabled && permission === 'granted'}
            disabled={permission === 'unsupported'}
            onChange={(next) => void toggleDesktop(next)}
            aria-label="Show a desktop notification while this tab is hidden"
          />
        </Flex>
      </Flex>
    </div>
  )
}
