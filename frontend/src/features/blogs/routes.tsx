import { lazy } from 'react'
import type { RouteObject } from 'react-router-dom'

const BlogsPage = lazy(() => import('@/features/blogs/pages/BlogsPage'))
const BlogEditorPage = lazy(() => import('@/features/blogs/pages/BlogEditorPage'))

export const blogRoutes: RouteObject[] = [
  {
    // List of every article, draft or published, mirroring the Insights page.
    path: '/blogs',
    element: <BlogsPage />,
  },
  {
    // A full page rather than a drawer: the article body, table editor and
    // live preview do not fit in a 480px panel.
    path: '/blogs/new',
    element: <BlogEditorPage />,
  },
  {
    path: '/blogs/:id/edit',
    element: <BlogEditorPage />,
  },
]
