import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useCallback, useMemo } from 'react'
import {
  createLeadSource,
  deleteLeadSource,
  listLeadSources,
  reorderLeadSources,
  updateLeadSource,
} from '@/features/sources/api'
import type {
  CreateLeadSourceInput,
  LeadSource,
  UpdateLeadSourceInput,
} from '@/features/sources/types'
import { sourceLabel } from '@/features/sources/types'

export const sourceKeys = {
  all: ['lead-sources'] as const,
}

/**
 * The catalogue is a handful of rows every picker and the Settings tab share,
 * so it is cached once and only refetched after a write.
 */
export function useLeadSources() {
  return useQuery({
    queryKey: sourceKeys.all,
    queryFn: listLeadSources,
    staleTime: 5 * 60 * 1000,
  })
}

const NO_SOURCES: LeadSource[] = []

export interface SourceLookup {
  /** Every source, retired ones included. */
  sources: LeadSource[]
  /** Sources a lead can be filed under — what the dropdowns offer. */
  selectable: LeadSource[]
  /** Display name for a slug, humanised when the row is gone. */
  label: (slug: string) => string
  /** True on the first load, so a picker can show its spinner. */
  loading: boolean
}

/**
 * Read-only view of the catalogue for the lead form and any tag that shows a
 * source. Keeping the lookup here means a rename in Settings changes every
 * label at once, and a slug with no row still renders as words.
 */
export function useSourceLookup(): SourceLookup {
  const { data, isLoading } = useLeadSources()
  const sources = data ?? NO_SOURCES

  const bySlug = useMemo(() => new Map(sources.map((source) => [source.slug, source])), [sources])
  const selectable = useMemo(() => sources.filter((source) => source.isActive), [sources])
  const label = useCallback((slug: string) => bySlug.get(slug)?.name ?? sourceLabel(slug), [bySlug])

  return { sources, selectable, label, loading: isLoading }
}

export function useCreateLeadSource() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: (input: CreateLeadSourceInput) => createLeadSource(input),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: sourceKeys.all }),
  })
}

export function useUpdateLeadSource() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: ({ id, input }: { id: string; input: UpdateLeadSourceInput }) =>
      updateLeadSource(id, input),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: sourceKeys.all }),
  })
}

export function useDeleteLeadSource() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: (id: string) => deleteLeadSource(id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: sourceKeys.all }),
  })
}

export function useReorderLeadSources() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: (ids: string[]) => reorderLeadSources(ids),
    onSuccess: (sources) => {
      // The response is the rewritten catalogue; seeding it skips a refetch.
      queryClient.setQueryData(sourceKeys.all, sources)
      queryClient.invalidateQueries({ queryKey: sourceKeys.all })
    },
  })
}
