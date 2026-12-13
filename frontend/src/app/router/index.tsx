import { createBrowserRouter, Navigate } from 'react-router-dom'
import { ProtectedRoute } from '@/app/router/ProtectedRoute'
import { ResultPage } from '@/components/feedback/ResultPage'
import { analyticsRoutes } from '@/features/analytics/routes'
import { authRoutes } from '@/features/auth/routes'
import { blogRoutes } from '@/features/blogs/routes'
import { bookingsRoutes } from '@/features/bookings/routes'
import { chatbotRoutes } from '@/features/chatbots/routes'
import { contactsRoutes } from '@/features/contacts/routes'
import { dashboardRoutes } from '@/features/dashboard/routes'
import { leadsRoutes } from '@/features/leads/routes'
import { inboxRoutes } from '@/features/inbox/routes'
import { profileRoutes } from '@/features/profile/routes'
import { settingsRoutes } from '@/features/settings/routes'
import AppLayout from '@/layouts/AppLayout'
import AuthLayout from '@/layouts/AuthLayout'

export const router = createBrowserRouter([
  {
    element: <AuthLayout />,
    children: authRoutes,
  },
  {
    element: <ProtectedRoute />,
    children: [
      {
        element: <AppLayout />,
        children: [
          { index: true, element: <Navigate to="/dashboard" replace /> },
          ...dashboardRoutes,
          ...leadsRoutes,
          ...bookingsRoutes,
          ...contactsRoutes,
          ...inboxRoutes,
          ...analyticsRoutes,
          ...blogRoutes,
          ...settingsRoutes,
          ...chatbotRoutes,
          ...profileRoutes,
          { path: '*', element: <ResultPage status={404} /> },
        ],
      },
    ],
  },
])
