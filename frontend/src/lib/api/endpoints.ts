/**
 * Single source of truth for backend routes.
 *
 * Every feature `api.ts` imports from here — no route string is written inline.
 * When the FastAPI backend changes a path, edit it once in this file.
 *
 * Paths are relative to `VITE_API_BASE_URL` (which already ends in `/api`).
 * Every real endpoint the app will call is listed here, even if the mock branch
 * is still active, so the backend contract is visible at a glance.
 */
export const endpoints = {
  auth: {
    login: '/auth/login',
    register: '/auth/register',
    logout: '/auth/logout',
    refresh: '/auth/refresh',
    me: '/auth/me',
  },
  users: {
    list: '/users',
    create: '/users',
    detail: (id: string) => `/users/${id}`,
    update: (id: string) => `/users/${id}`,
    // DELETE deactivates rather than removes; audit rows keep their author.
    deactivate: (id: string) => `/users/${id}`,
    setPassword: (id: string) => `/users/${id}/password`,
  },
  forms: {
    // Website intake is write-only in public; these reads are staff-only.
    submissions: '/forms/submissions',
    submission: (id: string) => `/forms/submissions/${id}`,
    lead: (id: string) => `/forms/leads/${id}`,
  },
  bookings: {
    // Discovery calls booked through the website wizard or imported from
    // Calendly. Times are mirrored from Calendly; cancelling in-app cancels
    // there too, and `sync` triggers a reconciliation sweep on demand.
    list: '/bookings',
    detail: (id: string) => `/bookings/${id}`,
    cancel: (id: string) => `/bookings/${id}/cancel`,
    sync: '/bookings/sync',
    syncStatus: '/bookings/sync-status',
  },
  leadStages: {
    // Settings → Stages: the ordered pipeline the lead form builds its picker
    // from. Reordering sends every id, so positions are rewritten in one call.
    list: '/lead-stages',
    create: '/lead-stages',
    reorder: '/lead-stages/order',
    update: (id: string) => `/lead-stages/${id}`,
    remove: (id: string) => `/lead-stages/${id}`,
  },
  leadSources: {
    // Settings → Sources: the catalogue of where enquiries come from, which the
    // lead form builds its picker from. Reordering sends every id in one call.
    list: '/lead-sources',
    create: '/lead-sources',
    reorder: '/lead-sources/order',
    update: (id: string) => `/lead-sources/${id}`,
    remove: (id: string) => `/lead-sources/${id}`,
  },
  blogs: {
    // Editor-owned articles that the site build publishes under /<slug>/.
    list: '/blogs',
    create: '/blogs',
    detail: (id: string) => `/blogs/${id}`,
    update: (id: string) => `/blogs/${id}`,
    remove: (id: string) => `/blogs/${id}`,
    // Multipart upload; returns { url } for the 980 × 980 cover image.
    images: '/blogs/images',
  },
  dashboard: {
    // One cached read per dashboard load: every lead due a follow-up, shaped
    // as its drawer (submission, pipeline, Calendly appointment, tracking).
    followups: '/dashboard/followups',
  },
  notifications: {
    // The signed-in staff member's own bell. There is deliberately no id
    // parameter anywhere: the recipient is always the bearer of the token.
    list: '/notifications',
    unreadCount: '/notifications/unread-count',
    readAll: '/notifications/read-all',
    read: (id: string) => `/notifications/${id}/read`,
  },
  realtime: {
    // WebSocket, not HTTP. `features/notifications/realtime.ts` rewrites the
    // scheme to ws:// and carries the access token in the query string,
    // because a browser cannot set an Authorization header on a handshake.
    events: '/ws/events',
  },
  chatbots: {
    list: '/chatbots',
    create: '/chatbots',
    detail: (id: string) => `/chatbots/${id}`,
    update: (id: string) => `/chatbots/${id}`,
    remove: (id: string) => `/chatbots/${id}`,
  },
  contacts: {
    list: '/contacts',
    create: '/contacts',
    detail: (id: string) => `/contacts/${id}`,
    update: (id: string) => `/contacts/${id}`,
    remove: (id: string) => `/contacts/${id}`,
  },
  inbox: {
    conversations: '/conversations',
    messages: (id: string) => `/conversations/${id}/messages`,
    send: (id: string) => `/conversations/${id}/messages`,
    read: (id: string) => `/conversations/${id}/read`,
  },
  analytics: {
    summary: '/analytics/summary',
    channels: '/analytics/channels',
    reports: '/analytics/reports',
    report: (id: string) => `/analytics/reports/${id}`,
  },
  settings: {
    overview: '/settings',
    integrations: '/settings/integrations',
    integration: (id: string) => `/settings/integrations/${id}`,
    connect: (id: string) => `/settings/integrations/${id}/connect`,
    disconnect: (id: string) => `/settings/integrations/${id}/disconnect`,
  },
} as const

export type Endpoints = typeof endpoints
