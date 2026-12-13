import axios from 'axios'
import type { AxiosError, InternalAxiosRequestConfig } from 'axios'
import { env } from '@/config/env'
import { endpoints } from '@/lib/api/endpoints'
import { clearAccessToken, getAccessToken, setAccessToken } from '@/lib/auth/tokenStore'
import { toApiError } from '@/lib/api/errors'
import { useAuthStore } from '@/store/authStore'

interface RetryableRequestConfig extends InternalAxiosRequestConfig {
  _retry?: boolean
}

interface RefreshTokenResponse {
  access_token?: string
  data?: { access_token?: string }
}

export const apiClient = axios.create({
  baseURL: env.apiBaseUrl,
  withCredentials: true,
  timeout: 15_000,
  headers: { 'Content-Type': 'application/json' },
})

let refreshPromise: Promise<string | null> | null = null

/**
 * Single-flight refresh so concurrent 401s trigger exactly one refresh call.
 *
 * Exported for the realtime socket: a WebSocket handshake cannot carry the
 * bearer header the interceptor adds, so the socket has to fetch a live token
 * itself before (re)connecting.
 */
export function refreshAccessToken(): Promise<string | null> {
  refreshPromise ??= axios
    .post<RefreshTokenResponse>(`${env.apiBaseUrl}${endpoints.auth.refresh}`, null, {
      withCredentials: true,
    })
    .then((response) => {
      // The gateway answers with a flat snake_case payload (raw axios — the
      // casing transform in `http.ts` is bypassed here), but accept the
      // `{ data: ... }` envelope too so a proxy cannot break token rotation.
      const body = response.data ?? {}
      const token = body.access_token ?? body.data?.access_token
      if (!token) {
        clearAccessToken()
        return null
      }
      setAccessToken(token)
      return token
    })
    .catch(() => {
      clearAccessToken()
      return null
    })
    .finally(() => {
      refreshPromise = null
    })

  return refreshPromise
}

function redirectToLogin(): void {
  if (typeof window === 'undefined' || window.location.pathname.startsWith('/login')) {
    return
  }
  useAuthStore.getState().clearSession()
  window.location.assign('/login')
}

apiClient.interceptors.request.use((config) => {
  const token = getAccessToken()
  if (token) {
    config.headers.Authorization = `Bearer ${token}`
  }
  return config
})

apiClient.interceptors.response.use(
  (response) => response,
  async (error: AxiosError) => {
    const original = error.config as RetryableRequestConfig | undefined
    const isUnauthorized = error.response?.status === 401
    const isAuthCall =
      original?.url?.includes(endpoints.auth.refresh) ||
      original?.url?.includes(endpoints.auth.login) ||
      original?.url?.includes(endpoints.auth.register)

    if (isUnauthorized && original && !original._retry && !isAuthCall) {
      original._retry = true
      const token = await refreshAccessToken()

      if (token) {
        original.headers.Authorization = `Bearer ${token}`
        return apiClient.request(original)
      }

      redirectToLogin()
    }

    return Promise.reject(toApiError(error))
  },
)
