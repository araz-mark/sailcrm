import { lazy } from 'react'
import type { RouteObject } from 'react-router-dom'

const BookingsPage = lazy(() => import('@/features/bookings/pages/BookingsPage'))

export const bookingsRoutes: RouteObject[] = [
  {
    // The discovery-call diary, read from `/api/v1/bookings`.
    path: '/bookings',
    element: <BookingsPage />,
  },
]
