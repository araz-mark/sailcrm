import { lazy } from 'react'
import type { RouteObject } from 'react-router-dom'

const ContactsPage = lazy(() => import('@/features/contacts/pages/ContactsPage'))

export const contactsRoutes: RouteObject[] = [
  {
    // Not in the sidebar: `/leads` is served by the leads slice, which reads the
    // real intake rows. This page stays reachable for manual lead entry.
    path: '/contacts',
    element: <ContactsPage />,
  },
]
