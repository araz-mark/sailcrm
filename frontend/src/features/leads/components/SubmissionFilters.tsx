import { Select } from 'antd'
import { useMemo } from 'react'
import { FilterBar } from '@/components/ui/FilterBar'
import type { FormKey, LeadStage } from '@/features/leads/types'
import { formKeyLabel, formKeys } from '@/features/leads/types'
import { useStageLookup } from '@/features/stages/hooks'

const formOptions: { value: FormKey | 'all'; label: string }[] = [
  { value: 'all', label: 'All forms' },
  ...formKeys.map((key) => ({ value: key, label: formKeyLabel(key) })),
]

interface SubmissionFiltersProps {
  search: string
  onSearchChange: (value: string) => void
  stage: LeadStage | 'all'
  onStageChange: (value: LeadStage | 'all') => void
  formKey: FormKey | 'all'
  onFormKeyChange: (value: FormKey | 'all') => void
  onReset: () => void
  resetDisabled?: boolean
}

export function SubmissionFilters({
  search,
  onSearchChange,
  stage,
  onStageChange,
  formKey,
  onFormKeyChange,
  onReset,
  resetDisabled = false,
}: SubmissionFiltersProps) {
  const { selectable, label, loading } = useStageLookup()

  // The pipeline staff maintain in Settings; a filter already set to a stage
  // that has since been hidden stays selectable so it can be cleared.
  const stageOptions = useMemo(() => {
    const options = [
      { value: 'all', label: 'All stages' },
      ...selectable.map((stage) => ({ value: stage.slug, label: stage.name })),
    ]
    if (stage !== 'all' && !options.some((option) => option.value === stage)) {
      options.push({ value: stage, label: label(stage) })
    }
    return options
  }, [selectable, label, stage])

  return (
    <FilterBar
      searchValue={search}
      onSearchChange={onSearchChange}
      searchPlaceholder="Search by name, email, phone or practice…"
      onReset={onReset}
      resetDisabled={resetDisabled}
    >
      <Select<LeadStage | 'all'>
        value={stage}
        onChange={onStageChange}
        options={stageOptions}
        loading={loading}
        style={{ width: 170 }}
        aria-label="Filter by lead stage"
      />
      <Select<FormKey | 'all'>
        value={formKey}
        onChange={onFormKeyChange}
        options={formOptions}
        style={{ width: 190 }}
        aria-label="Filter by form"
      />
    </FilterBar>
  )
}
