import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useCallback, useMemo } from 'react'
import {
  createLeadStage,
  deleteLeadStage,
  listLeadStages,
  reorderLeadStages,
  updateLeadStage,
} from '@/features/stages/api'
import type { CreateLeadStageInput, LeadStage, UpdateLeadStageInput } from '@/features/stages/types'
import { stageLabel } from '@/features/stages/types'

export const stageKeys = {
  all: ['lead-stages'] as const,
}

/**
 * The pipeline is a handful of rows every picker and the Settings tab share, so
 * it is cached once and only refetched after a write.
 */
export function useLeadStages() {
  return useQuery({
    queryKey: stageKeys.all,
    queryFn: listLeadStages,
    staleTime: 5 * 60 * 1000,
  })
}

const NO_STAGES: LeadStage[] = []

export interface StageLookup {
  /** Every stage, retired ones included. */
  stages: LeadStage[]
  /** Stages a lead can be filed under — what the dropdowns offer. */
  selectable: LeadStage[]
  /** Display name for a slug, humanised when the row is gone. */
  label: (slug: string) => string
  /** True on the first load, so a picker can show its spinner. */
  loading: boolean
}

/**
 * Read-only view of the pipeline for the lead form, filters and tags.
 *
 * Keeping the lookup here means a rename in Settings changes every label at
 * once, and a slug with no row still renders as words rather than `email_sent`.
 */
export function useStageLookup(): StageLookup {
  const { data, isLoading } = useLeadStages()
  const stages = data ?? NO_STAGES

  const bySlug = useMemo(() => new Map(stages.map((stage) => [stage.slug, stage])), [stages])
  const selectable = useMemo(() => stages.filter((stage) => stage.isActive), [stages])
  const label = useCallback((slug: string) => bySlug.get(slug)?.name ?? stageLabel(slug), [bySlug])

  return { stages, selectable, label, loading: isLoading }
}

export function useCreateLeadStage() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: (input: CreateLeadStageInput) => createLeadStage(input),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: stageKeys.all }),
  })
}

export function useUpdateLeadStage() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: ({ id, input }: { id: string; input: UpdateLeadStageInput }) =>
      updateLeadStage(id, input),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: stageKeys.all }),
  })
}

export function useDeleteLeadStage() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: (id: string) => deleteLeadStage(id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: stageKeys.all }),
  })
}

export function useReorderLeadStages() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: (ids: string[]) => reorderLeadStages(ids),
    onSuccess: (stages) => {
      // The response is the rewritten pipeline; seeding it skips a refetch.
      queryClient.setQueryData(stageKeys.all, stages)
      queryClient.invalidateQueries({ queryKey: stageKeys.all })
    },
  })
}
