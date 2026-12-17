import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  deleteLead,
  getFollowupQueue,
  getSubmission,
  listSubmissions,
  updateLead,
} from '@/features/leads/api'
import type { LeadPatch, SubmissionListParams } from '@/features/leads/types'
import { listUsers } from '@/features/users/api'

export const submissionKeys = {
  all: ['leads'] as const,
  list: (params: SubmissionListParams) => [...submissionKeys.all, 'list', params] as const,
  detail: (id: string) => [...submissionKeys.all, 'detail', id] as const,
}

/**
 * The dashboard's follow-up queue.
 *
 * `refreshToken` is bumped by the page's Refresh button. It sits in the key so
 * a refresh always asks the backend for a rebuild (`refresh=true`) and lands
 * in its own cache entry instead of overwriting the copy every other render
 * reads; token `0` is the normal, cache-first load.
 */
export const followupKeys = {
  all: ['dashboard', 'followups'] as const,
  queue: (days: number, includeSpam: boolean, refreshToken: number) =>
    [...followupKeys.all, { days, includeSpam }, refreshToken] as const,
}

export function useFollowupQueue({
  days,
  includeSpam,
  refreshToken = 0,
}: {
  days: number
  includeSpam: boolean
  refreshToken?: number
}) {
  return useQuery({
    queryKey: followupKeys.queue(days, includeSpam, refreshToken),
    queryFn: () => getFollowupQueue({ days, includeSpam, refresh: refreshToken > 0 }),
    // The backend reuses its cached copy for 45 s; asking again inside that
    // window only costs a round trip that returns the same payload.
    staleTime: 45_000,
    // Changing the window keeps the current rows on screen while the next
    // queue loads, so the table does not blink.
    placeholderData: keepPreviousData,
  })
}

export function useSubmissions(params: SubmissionListParams) {
  return useQuery({
    queryKey: submissionKeys.list(params),
    queryFn: () => listSubmissions(params),
    placeholderData: keepPreviousData,
  })
}

/**
 * One submission detail.
 *
 * `live: false` is for a drawer opened from the dashboard queue: that row is
 * already this payload, so the query must not fire on mount. It stays
 * refetchable, which is what `Save` uses to show what the server stored.
 */
export function useSubmission(id: string | null, options?: { live?: boolean }) {
  const live = options?.live ?? true

  return useQuery({
    queryKey: submissionKeys.detail(id ?? ''),
    queryFn: () => getSubmission(id as string),
    enabled: Boolean(id) && live,
  })
}

/**
 * Choices for the owner and follower pickers. The roster route is open to
 * administrators and editors — exactly the roles allowed to edit a lead — so
 * this stays disabled for a viewer instead of firing a request that would be
 * rejected. One page of 100 is the API cap; a longer roster would need paging.
 */
export function useActiveStaff(enabled: boolean) {
  return useQuery({
    queryKey: ['staff-roster', 'active'],
    queryFn: () => listUsers({ page: 1, pageSize: 100, role: 'all', status: 'active' }),
    enabled,
    staleTime: 5 * 60 * 1000,
  })
}

export function useUpdateLead() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: ({ leadId, patch }: { leadId: string; patch: LeadPatch }) =>
      updateLead(leadId, patch),
    // A lead edit touches the row in the list, the open detail drawer and the
    // dashboard queue (a moved follow-up date moves the row or drops it). The
    // backend bumps its own cache revision on the same write.
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: submissionKeys.all })
      queryClient.invalidateQueries({ queryKey: followupKeys.all })
    },
  })
}

export function useDeleteLead() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: (leadId: string) => deleteLead(leadId),
    // A delete touches the same surfaces as an edit: the table row disappears,
    // any cached detail is stale, and the follow-up queue must drop the row.
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: submissionKeys.all })
      queryClient.invalidateQueries({ queryKey: followupKeys.all })
    },
  })
}
