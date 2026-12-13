import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { getBooking, listBookings } from '@/features/bookings/api'
import type { BookingListParams } from '@/features/bookings/types'

export const bookingKeys = {
  all: ['bookings'] as const,
  list: (params: BookingListParams) => [...bookingKeys.all, 'list', params] as const,
  detail: (id: string) => [...bookingKeys.all, 'detail', id] as const,
}

export function useBookings(params: BookingListParams) {
  return useQuery({
    queryKey: bookingKeys.list(params),
    queryFn: () => listBookings(params),
    // Changing tab or filter keeps the previous page on screen while the next
    // one loads, so the table does not blink between windows.
    placeholderData: keepPreviousData,
  })
}

export function useBooking(id: string | null) {
  return useQuery({
    queryKey: bookingKeys.detail(id ?? ''),
    queryFn: () => getBooking(id as string),
    enabled: Boolean(id),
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
