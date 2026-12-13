import { Tag } from 'antd'
import type { UserRole } from '@/features/users/types'

const roleMeta: Record<UserRole, { label: string; color: string }> = {
  admin: { label: 'Admin', color: 'geekblue' },
  editor: { label: 'Editor', color: 'purple' },
  viewer: { label: 'Viewer', color: 'default' },
}

interface RoleTagProps {
  role: UserRole | (string & {})
}

/** Single place where a staff role becomes a label and colour. */
export function RoleTag({ role }: RoleTagProps) {
  const meta = roleMeta[role as UserRole] ?? { label: role, color: 'default' }

  return <Tag color={meta.color}>{meta.label}</Tag>
}
