/**
 * Browser-side access to the server-only RouteRanker API proxy.
 *
 * The browser never sees ROUTE_RANKER_API_URL. All requests stay same-origin;
 * the route handler adds /api/v1 to the configured backend origin exactly once.
 */

export type QueryValue = string | number | boolean | null | undefined
export type QueryParams = Record<string, QueryValue | QueryValue[]>

export type ApiSuccess<T> = { ok: true; data: T; status: number }
export type ApiFailure = { ok: false; error: string; status: number | null; details: unknown }
export type ApiResult<T> = ApiSuccess<T> | ApiFailure

const PROXY_BASE = '/api/route-ranker'

export function buildQuery(params?: QueryParams): string {
  if (!params) return ''
  const search = new URLSearchParams()
  for (const [key, raw] of Object.entries(params)) {
    if (raw === undefined || raw === null || raw === '') continue
    const values = Array.isArray(raw) ? raw : [raw]
    for (const value of values) {
      if (value === undefined || value === null || value === '') continue
      search.append(key, String(value))
    }
  }
  const query = search.toString()
  return query ? `?${query}` : ''
}

function errorMessage(payload: unknown, status: number): string {
  if (typeof payload === 'string' && payload.trim()) return payload.trim().slice(0, 400)
  if (payload && typeof payload === 'object') {
    const record = payload as Record<string, unknown>
    const detail = record.detail
    if (typeof detail === 'string' && detail.trim()) return detail.trim()
    if (Array.isArray(detail)) {
      const messages = detail
        .map((item) => {
          if (typeof item === 'string') return item
          if (item && typeof item === 'object') {
            const entry = item as Record<string, unknown>
            const location = Array.isArray(entry.loc) ? entry.loc.join('.') : ''
            const message = typeof entry.msg === 'string' ? entry.msg : ''
            return message ? (location ? `${location}: ${message}` : message) : ''
          }
          return ''
        })
        .filter(Boolean)
      if (messages.length) return messages.slice(0, 4).join(' · ')
    }
    if (typeof record.error === 'string' && record.error.trim()) return record.error.trim()
    if (typeof record.message === 'string' && record.message.trim()) return record.message.trim()
  }
  if (status === 530) return 'Backend tunnel is unavailable right now (HTTP 530). Try again shortly.'
  return `Backend request failed (HTTP ${status}).`
}

async function request<T>(method: 'GET' | 'POST', path: string, params?: QueryParams, body?: unknown): Promise<ApiResult<T>> {
  const headers: Record<string, string> = { accept: 'application/json' }
  if (body !== undefined) headers['content-type'] = 'application/json'

  let response: Response
  try {
    response = await fetch(`${PROXY_BASE}${path}${buildQuery(params)}`, {
      method,
      headers,
      cache: 'no-store',
      body: body === undefined ? undefined : JSON.stringify(body),
    })
  } catch (error) {
    return {
      ok: false,
      error: error instanceof Error ? `Cannot reach the RouteRanker API proxy: ${error.message}` : 'Cannot reach the RouteRanker API proxy.',
      status: null,
      details: null,
    }
  }

  const text = await response.text()
  let payload: unknown = null
  if (text) {
    try {
      payload = JSON.parse(text) as unknown
    } catch {
      payload = text
    }
  }

  if (!response.ok) {
    return { ok: false, error: errorMessage(payload, response.status), status: response.status, details: payload }
  }

  return { ok: true, data: payload as T, status: response.status }
}

export function apiGet<T>(path: string, params?: QueryParams): Promise<ApiResult<T>> {
  return request<T>('GET', path, params)
}

export function apiPost<T>(path: string, body: unknown, params?: QueryParams): Promise<ApiResult<T>> {
  return request<T>('POST', path, params, body)
}

export function describeFailure(result: ApiFailure): string {
  return result.error
}

export function asRecord(value: unknown): Record<string, unknown> {
  return value && typeof value === 'object' && !Array.isArray(value) ? (value as Record<string, unknown>) : {}
}
