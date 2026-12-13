import { Select } from 'antd'
import { FilterBar } from '@/components/ui/FilterBar'
import {
  bookingStatusOptions,
  meetingMethodOptions,
  professionOptions,
} from '@/features/bookings/catalog'
import type {
  BookingStatusFilter,
  MeetingMethodFilter,
  ProfessionFilter,
} from '@/features/bookings/types'

const methodOptions = [
  { value: 'all', label: 'All methods' },
  ...meetingMethodOptions.map((option) => ({ value: option.value, label: option.label })),
]

const statusOptions = [
  { value: 'all', label: 'All statuses' },
  ...bookingStatusOptions.map((option) => ({ value: option.value, label: option.label })),
]

/**
 * Keep a filter value selectable after the catalogue stops offering it, so a
 * saved filter can still be cleared instead of showing a blank picker.
 */
function withValue(options: { value: string; label: string }[], value: string) {
  if (value === 'all' || options.some((option) => option.value === value)) {
    return options
  }
  return [...options, { value, label: value }]
}

interface BookingFiltersProps {
  search: string
  onSearchChange: (value: string) => void
  method: MeetingMethodFilter
  onMethodChange: (value: MeetingMethodFilter) => void
  profession: ProfessionFilter
  onProfessionChange: (value: ProfessionFilter) => void
  status: BookingStatusFilter
  onStatusChange: (value: BookingStatusFilter) => void
  onReset: () => void
  resetDisabled?: boolean
}

export function BookingFilters({
  search,
  onSearchChange,
  method,
  onMethodChange,
  profession,
  onProfessionChange,
  status,
  onStatusChange,
  onReset,
  resetDisabled = false,
}: BookingFiltersProps) {
  return (
    <FilterBar
      searchValue={search}
      onSearchChange={onSearchChange}
      searchPlaceholder="Search by name, email or reference (SIAL-…)…"
      onReset={onReset}
      resetDisabled={resetDisabled}
    >
      <Select<MeetingMethodFilter>
        value={method}
        onChange={onMethodChange}
        options={withValue(methodOptions, method)}
        style={{ width: 170 }}
        aria-label="Filter by meeting method"
      />
      <Select<ProfessionFilter>
        value={profession}
        onChange={onProfessionChange}
        options={[
          { value: 'all', label: 'All professions' },
          ...professionOptions,
        ]}
        showSearch
        optionFilterProp="label"
        style={{ width: 220 }}
        aria-label="Filter by profession"
      />
      <Select<BookingStatusFilter>
        value={status}
        onChange={onStatusChange}
        options={statusOptions}
        style={{ width: 150 }}
        aria-label="Filter by booking status"
      />
    </FilterBar>
  )
}
