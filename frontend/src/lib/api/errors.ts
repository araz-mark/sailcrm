import axios from 'axios'

export interface ApiError {
  status: number | null
  code: string
  message: string
  details?: unknown
}

const FALLBACK_MESSAGE = 'Something went wrong. Please try again.'

export function isApiError(error: unknown): error is ApiError {
  return (
    typeof error === 'object' &&
    error !== null &&
    // AxiosError also carries `code`, `status` and `message`, so it is ruled
    // out here — `toApiError` reads the backend body out of it instead.
    !axios.isAxiosError(error) &&
    'code' in error &&
    'message' in error &&
    typeof (error as ApiError).message === 'string'
  )
}

/**
 * FastAPI answers 422 with `detail: [{ loc, msg, type }, ...]`; flatten it so the
 * caller sees the field that failed instead of a generic fallback.
 */
function formatValidationErrors(detail: unknown[]): string | undefined {
  const messages = detail
    .map((item) => {
      if (typeof item !== 'object' || item === null) {
        return undefined
      }

      const entry = item as Record<string, unknown>
      const message = typeof entry.msg === 'string' ? entry.msg.trim() : ''
      if (!message) {
        return undefined
      }

      const loc = Array.isArray(entry.loc) ? entry.loc.filter((part) => part !== 'body') : []
      const field = loc.length > 0 ? String(loc[loc.length - 1]) : undefined
      return field && field !== 'undefined' ? `${field}: ${message}` : message
    })
    .filter((message): message is string => typeof message === 'string')

  return messages.length > 0 ? messages.join(' ') : undefined
}

function extractMessage(payload: unknown): string | undefined {
  if (typeof payload === 'string' && payload.trim().length > 0) {
    return payload
  }

  if (typeof payload === 'object' && payload !== null) {
    const record = payload as Record<string, unknown>
    // `message` for wrapped responses; `error` is the field the FastAPI
    // exception handlers actually send (`HUPlatformException.to_dict`).
    for (const key of ['message', 'error', 'detail'] as const) {
      const value = record[key]
      if (typeof value === 'string' && value.trim().length > 0) {
        return value
      }
      if (key === 'detail' && Array.isArray(value)) {
        const formatted = formatValidationErrors(value)
        if (formatted) {
          return formatted
        }
      }
    }
  }

  return undefined
}

function extractCode(payload: unknown): string | undefined {
  if (typeof payload === 'object' && payload !== null) {
    const record = payload as Record<string, unknown>
    for (const key of ['code', 'error_code'] as const) {
      const value = record[key]
      if (typeof value === 'string' && value.length > 0) {
        return value
      }
    }
  }

  return undefined
}

/** Normalizes anything thrown by the API layer into a user-safe shape. */
export function toApiError(error: unknown): ApiError {
  // AxiosError is also `{ code, message }`, so it must be inspected before the
  // ApiError guard — otherwise the raw "Request failed with status code 409"
  // is returned and the backend's `{ error, error_code }` body is never read.
  if (axios.isAxiosError(error)) {
    const payload = error.response?.data
    return {
      status: error.response?.status ?? null,
      code: extractCode(payload) ?? 'request_failed',
      message: extractMessage(payload) ?? FALLBACK_MESSAGE,
      details: payload,
    }
  }

  if (isApiError(error)) {
    return error
  }

  if (error instanceof Error) {
    return {
      status: null,
      code: 'unexpected_error',
      message: error.message || FALLBACK_MESSAGE,
    }
  }

  return { status: null, code: 'unexpected_error', message: FALLBACK_MESSAGE }
}

export function getErrorMessage(error: unknown): string {
  return toApiError(error).message
}
