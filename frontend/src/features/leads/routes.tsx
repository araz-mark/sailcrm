import { lazy } from 'react'
import { Navigate } from 'react-router-dom'
import type { RouteObject } from 'react-router-dom'

const LeadsPage = lazy(() => import('@/features/leads/pages/LeadsPage'))

export const leadsRoutes: RouteObject[] = [
  {
    // Website enquiries, read from `/api/v1/forms/submissions`.
    path: '/leads',
    element: <LeadsPage />,
  },
  {
    // `/forms` was the old sidebar slug; keep saved bookmarks working.
    path: '/forms',
    element: <Navigate to="/leads" replace />,
  },
]
