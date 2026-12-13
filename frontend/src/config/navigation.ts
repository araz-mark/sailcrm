import { createElement } from 'react'
import type { ReactNode } from 'react'
import {
  BarChartOutlined,
  CalendarOutlined,
  DashboardOutlined,
  InboxOutlined,
  ReadOutlined,
  SettingOutlined,
  TeamOutlined,
  UserOutlined,
} from '@ant-design/icons'
import { brand } from '@/theme/brand'

export interface NavItem {
  key: string
  label: string
  path: string
  /** Top-level items only — submenu entries are text-only. */
  icon?: ReactNode
  children?: NavItem[]
  hidden?: boolean
}

export const navigation: NavItem[] = [
  {
    key: 'dashboard',
    label: 'Dashboard',
    path: '/dashboard',
    icon: createElement(DashboardOutlined),
  },
  {
    key: 'leads',
    label: 'Leads',
    path: '/leads',
    icon: createElement(TeamOutlined),
  },
  {
    // Discovery calls booked through the website wizard, beside the enquiries
    // they came from.
    key: 'bookings',
    label: 'Bookings',
    path: '/bookings',
    icon: createElement(CalendarOutlined),
  },
  {
    key: 'inbox',
    label: 'Inbox',
    path: '/inbox',
    icon: createElement(InboxOutlined),
  },
  {
    key: 'analytics',
    label: 'Analytics',
    path: '/analytics',
    icon: createElement(BarChartOutlined),
  },
  {
    key: 'blogs',
    label: 'Blog',
    path: '/blogs',
    icon: createElement(ReadOutlined),
  },
  {
    key: 'settings',
    label: 'Settings',
    path: '/settings',
    icon: createElement(SettingOutlined),
  },
  {
    // Reached from the profile menu, so it is not part of the sidebar itself.
    key: 'profile',
    label: 'My profile',
    path: '/profile',
    icon: createElement(UserOutlined),
    hidden: true,
  },
]

/** Breadcrumb trail for a path, based on the navigation tree. */
export function getNavTrail(pathname: string): NavItem[] {
  const matches = (candidate: string) =>
    pathname === candidate || pathname.startsWith(`${candidate}/`)

  for (const item of navigation) {
    if (matches(item.path)) {
      return [item]
    }
    const child = item.children?.find((candidate) => matches(candidate.path))
    if (child) {
      return [item, child]
    }
  }
  return []
}

export function getPageTitle(pathname: string): string {
  const trail = getNavTrail(pathname)
  return trail.length > 0 ? (trail[trail.length - 1]?.label ?? brand.appName) : brand.appName
}

export const homePath = navigation[0]?.path ?? '/'
