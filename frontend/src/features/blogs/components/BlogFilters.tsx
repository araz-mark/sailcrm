import { Select } from 'antd'
import type { ReactNode } from 'react'
import { FilterBar } from '@/components/ui/FilterBar'
import { blogSectorOptions, blogStatusOptions } from '@/features/blogs/catalog'
import type { BlogSector, BlogStatus } from '@/features/blogs/types'

const statusFilterOptions: { value: BlogStatus | 'all'; label: string }[] = [
  { value: 'all', label: 'All statuses' },
  ...blogStatusOptions,
]

const sectorFilterOptions: { value: BlogSector | 'all'; label: string }[] = [
  { value: 'all', label: 'All sectors' },
  ...blogSectorOptions,
]

interface BlogFiltersProps {
  search: string
  onSearchChange: (value: string) => void
  status: BlogStatus | 'all'
  onStatusChange: (value: BlogStatus | 'all') => void
  sector: BlogSector | 'all'
  onSectorChange: (value: BlogSector | 'all') => void
  onReset: () => void
  resetDisabled?: boolean
  extra?: ReactNode
}

export function BlogFilters({
  search,
  onSearchChange,
  status,
  onStatusChange,
  sector,
  onSectorChange,
  onReset,
  resetDisabled = false,
  extra,
}: BlogFiltersProps) {
  return (
    <FilterBar
      searchValue={search}
      onSearchChange={onSearchChange}
      searchPlaceholder="Search posts by title, slug or author…"
      onReset={onReset}
      resetDisabled={resetDisabled}
      extra={extra}
    >
      <Select<BlogStatus | 'all'>
        value={status}
        onChange={onStatusChange}
        options={statusFilterOptions}
        style={{ width: 160 }}
        aria-label="Filter by post status"
      />
      <Select<BlogSector | 'all'>
        value={sector}
        onChange={onSectorChange}
        options={sectorFilterOptions}
        style={{ width: 190 }}
        aria-label="Filter by sector"
      />
    </FilterBar>
  )
}
