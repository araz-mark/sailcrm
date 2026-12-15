import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  cancelBooking,
  getBooking,
  getBookingSyncStatus,
  listBookings,
  listBookingsInRange,
  syncBookings,
} from '@/features/bookings/api'
import type {
  BookingDetail,
  BookingListParams,
  BookingRangeParams,
} from '@/features/bookings/types'
import { followupKeys, submissionKeys } from '@/features/leads/hooks'

export const bookingKeys = {
  all: ['bookings'] as const,
  list: (params: BookingListParams) => [...bookingKeys.all, 'list', params] as const,
  range: (params: BookingRangeParams) => [...bookingKeys.all, 'range', params] as const,
  detail: (id: string) => [...bookingKeys.all, 'detail', id] as const,
  syncStatus: () => [...bookingKeys.all, 'sync-status'] as const,
}

export function useBookings(params: BookingListParams, enabled = true) {
  return useQuery({
    queryKey: bookingKeys.list(params),
    queryFn: () => listBookings(params),
    // Changing tab or filter keeps the previous page on screen while the next
    // one loads, so the table does not blink between windows.
    placeholderData: keepPreviousData,
    enabled,
  })
}

/**
 * The diary for one calendar week. Kept separate from `useBookings` because
 * the grid asks for an explicit range rather than the tabs' "now" split, and
 * the previous week's rows would not belong on the new week's dates.
 */
export function useCalendarBookings(params: BookingRangeParams) {
  return useQuery({
    queryKey: bookingKeys.range(params),
    queryFn: () => listBookingsInRange(params),
  })
}

export function useBooking(id: string | null) {
  return useQuery({
    queryKey: bookingKeys.detail(id ?? ''),
    queryFn: () => getBooking(id as string),
    enabled: Boolean(id),
  })
}

/** Configuration and freshness of the Calendly link, for the diary header. */
export function useBookingSyncStatus() {
  return useQuery({
    queryKey: bookingKeys.syncStatus(),
    queryFn: getBookingSyncStatus,
    // The banner only needs to be roughly fresh; a sweep invalidates it.
    staleTime: 60_000,
    retry: false,
  })
}

/**
 * Cancel one appointment: Calendly first, then the local mirror.
 *
 * The response is the fresh detail, so it is written into the drawer's cache
 * before the lists are invalidated to reflect the new status everywhere.
 */
export function useCancelBooking() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ id, reason }: { id: string; reason?: string }) => cancelBooking(id, reason),
    onSuccess: (detail: BookingDetail) => {
      queryClient.setQueryData(bookingKeys.detail(detail.id), detail)
      void queryClient.invalidateQueries({ queryKey: bookingKeys.all })
      void queryClient.invalidateQueries({ queryKey: followupKeys.all })
      void queryClient.invalidateQueries({ queryKey: submissionKeys.all })
    },
  })
}

/** Trigger a Calendly reconciliation sweep on demand. */
export function useSyncBookings() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: syncBookings,
    onSuccess: () => {
      // Imported invitees also create or touch the lead they were filed against.
      void queryClient.invalidateQueries({ queryKey: bookingKeys.all })
      void queryClient.invalidateQueries({ queryKey: followupKeys.all })
      void queryClient.invalidateQueries({ queryKey: submissionKeys.all })
    },
  })
}

/**
 * The calls booked against one lead, newest first.
 *
 * The submission drawer only needs to know whether a lead has a discovery call
 * and what the last one was, so this reads a single small page rather than the
 * whole diary.
 */
export function useLeadBookings(leadId: string | null) {
  const params: BookingListParams = {
    page: 1,
    pageSize: 5,
    window: 'all',
    method: 'all',
    profession: 'all',
    status: 'all',
    leadId: leadId ?? undefined,
  }

  return useQuery({
    queryKey: bookingKeys.list(params),
    queryFn: () => listBookings({ ...params, leadId: leadId as string }),
    enabled: Boolean(leadId),
    staleTime: 30_000,
  })
}
