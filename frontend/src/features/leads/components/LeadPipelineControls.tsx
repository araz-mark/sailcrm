import { DatePicker, Flex, Select, Typography } from 'antd'
import dayjs from 'dayjs'
import { useMemo } from 'react'
import type {
  LeadDetail,
  LeadOpenStatus,
  LeadPatch,
  LeadPriority,
  LeadStage,
} from '@/features/leads/types'
import { leadOpenStatuses, leadPriorities, leadPriorityLabel } from '@/features/leads/types'
import { useSourceLookup } from '@/features/sources/hooks'
import { useStageLookup } from '@/features/stages/hooks'

const priorityOptions = leadPriorities.map((value) => ({
  value,
  label: leadPriorityLabel(value),
}))

const openStatusOptions = leadOpenStatuses.map((value) => ({
  value,
  label: value === 'active' ? 'Active' : 'Inactive',
}))

const labelStyle = { fontSize: 12 } as const

interface LeadPipelineControlsProps {
  lead: LeadDetail
  saving: boolean
  onChange: (patch: LeadPatch) => void
}

/**
 * The fields staff set after intake, edited in place on the lead.
 *
 * Milestones are not here: the service stamps `won_at`, `cold_lead_at` and
 * `closed_at` when the stage or open status changes, so they can never be
 * typed in by hand.
 */
export function LeadPipelineControls({ lead, saving, onChange }: LeadPipelineControlsProps) {
  const { selectable, label, loading } = useStageLookup()
  // Sources are a staff-managed catalogue too, and it may be empty: the picker
  // then simply says nothing has been added yet.
  const {
    selectable: selectableSources,
    label: labelSource,
    loading: sourcesLoading,
  } = useSourceLookup()

  // The picker follows the pipeline staff maintain in Settings; a lead filed
  // under a stage that has since been hidden keeps that stage visible.
  const stageOptions = useMemo(() => {
    const options = selectable.map((stage) => ({ value: stage.slug, label: stage.name }))
    if (lead.stage && !options.some((option) => option.value === lead.stage)) {
      options.unshift({ value: lead.stage, label: `${label(lead.stage)} (hidden)` })
    }
    return options
  }, [selectable, label, lead.stage])

  // Same rule for sources: a lead attributed before the source was hidden keeps
  // showing it, labelled as hidden rather than blank.
  const sourceOptions = useMemo(() => {
    const options = selectableSources.map((source) => ({
      value: source.slug,
      label: source.name,
    }))
    if (lead.source && !options.some((option) => option.value === lead.source)) {
      options.unshift({ value: lead.source, label: `${labelSource(lead.source)} (hidden)` })
    }
    return options
  }, [selectableSources, labelSource, lead.source])

  return (
    <Flex wrap gap={12}>
      <Flex vertical gap={2}>
        <Typography.Text type="secondary" style={labelStyle}>
          Stage
        </Typography.Text>
        <Select<LeadStage>
          value={lead.stage ?? undefined}
          placeholder="Not set"
          options={stageOptions}
          loading={loading}
          onChange={(value) => onChange({ stage: value })}
          disabled={saving}
          style={{ width: 150 }}
          aria-label="Lead stage"
        />
      </Flex>

      <Flex vertical gap={2}>
        <Typography.Text type="secondary" style={labelStyle}>
          Source
        </Typography.Text>
        <Select<string>
          value={lead.source ?? undefined}
          placeholder={selectableSources.length ? 'Not set' : 'No sources yet'}
          options={sourceOptions}
          loading={sourcesLoading}
          onChange={(value) => onChange({ source: value ?? null })}
          disabled={saving}
          allowClear
          style={{ width: 160 }}
          aria-label="Lead source"
        />
      </Flex>

      <Flex vertical gap={2}>
        <Typography.Text type="secondary" style={labelStyle}>
          Priority
        </Typography.Text>
        <Select<LeadPriority>
          value={lead.priority ?? undefined}
          placeholder="Not set"
          options={priorityOptions}
          onChange={(value) => onChange({ priority: value })}
          disabled={saving}
          style={{ width: 130 }}
          aria-label="Lead priority"
        />
      </Flex>

      <Flex vertical gap={2}>
        <Typography.Text type="secondary" style={labelStyle}>
          Open status
        </Typography.Text>
        <Select<LeadOpenStatus>
          value={lead.openStatus ?? undefined}
          placeholder="Not set"
          options={openStatusOptions}
          onChange={(value) => onChange({ openStatus: value })}
          disabled={saving}
          style={{ width: 130 }}
          aria-label="Lead open status"
        />
      </Flex>

      <Flex vertical gap={2}>
        <Typography.Text type="secondary" style={labelStyle}>
          Follow-up
        </Typography.Text>
        <DatePicker
          showTime={{ format: 'HH:mm' }}
          format="DD/MM/YYYY HH:mm"
          value={lead.followupDate ? dayjs(lead.followupDate) : null}
          onChange={(value) => onChange({ followupDate: value ? value.toISOString() : null })}
          disabled={saving}
          style={{ width: 200 }}
          aria-label="Follow-up date"
        />
      </Flex>

      <Flex vertical gap={2} style={{ minWidth: 260 }}>
        <Typography.Text type="secondary" style={labelStyle}>
          Tags
        </Typography.Text>
        <Select<string[]>
          mode="tags"
          value={lead.tags}
          placeholder="Add a tag and press enter"
          onChange={(value) => onChange({ tags: value })}
          disabled={saving}
          tokenSeparators={[',']}
          maxCount={20}
          aria-label="Lead tags"
        />
      </Flex>
    </Flex>
  )
}
