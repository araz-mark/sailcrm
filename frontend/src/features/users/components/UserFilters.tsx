import { Select } from 'antd'
import type { ReactNode } from 'react'
import { FilterBar } from '@/components/ui/FilterBar'
import type { UserRole, UserStatus } from '@/features/users/types'

const roleOptions: { value: UserRole | 'all'; label: string }[] = [
  { value: 'all', label: 'All roles' },
  { value: 'admin', label: 'Admin' },
  { value: 'editor', label: 'Editor' },
  { value: 'viewer', label: 'Viewer' },
]

const statusOptions: { value: UserStatus | 'all'; label: string }[] = [
  { value: 'all', label: 'All statuses' },
  { value: 'active', label: 'Active' },
  { value: 'inactive', label: 'Inactive' },
]

interface UserFiltersProps {
  search: string
  onSearchChange: (value: string) => void
  role: UserRole | 'all'
  onRoleChange: (value: UserRole | 'all') => void
  status: UserStatus | 'all'
  onStatusChange: (value: UserStatus | 'all') => void
  onReset: () => void
  resetDisabled?: boolean
  extra?: ReactNode
}

export function UserFilters({
  search,
  onSearchChange,
  role,
  onRoleChange,
  status,
  onStatusChange,
  onReset,
  resetDisabled = false,
  extra,
}: UserFiltersProps) {
  return (
    <FilterBar
      searchValue={search}
      onSearchChange={onSearchChange}
      searchPlaceholder="Search staff by name or email…"
      onReset={onReset}
      resetDisabled={resetDisabled}
      extra={extra}
    >
      <Select<UserRole | 'all'>
        value={role}
        onChange={onRoleChange}
        options={roleOptions}
        style={{ width: 150 }}
        aria-label="Filter by role"
      />
      <Select<UserStatus | 'all'>
        value={status}
        onChange={onStatusChange}
        options={statusOptions}
        style={{ width: 150 }}
        aria-label="Filter by status"
      />
    </FilterBar>
  )
}
