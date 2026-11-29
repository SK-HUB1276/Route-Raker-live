import { NextRequest, NextResponse } from 'next/server'

/**
 * Server-only proxy for the FastAPI backend.
 *
 * ROUTE_RANKER_API_URL is read only here. The browser calls this same-origin
 * route handler, which appends /api/v1 to the configured origin exactly once.
 * No credentials or secrets are forwarded from the browser.
 */

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

const API_PREFIX = '/api/v1'

const ALLOWED_ROOTS = [
  'health',
  'ridership',
  'tracker',
  'forecast',
  'analytics',
  'live-analytics',
  'eda',
  'data-coverage',
  'system',
  'replay',
  'optimization',
]

function isAllowedPath(segments: string[]): boolean {
  if (!segments.length) return false
  if (segments.some((segment) => !segment || segment === '.' || segment === '..')) return false
  return ALLOWED_ROOTS.includes(segments[0])
}

function backendUrl(request: NextRequest, segments: string[]): URL {
  const configured = process.env.ROUTE_RANKER_API_URL?.trim()
  if (!configured) {
    throw new Error('ROUTE_RANKER_API_URL is not configured on the server.')
  }
  const origin = configured.replace(/\/+$/, '').replace(/\/api\/v1$/, '')
  const url = new URL(`${origin}${API_PREFIX}/${segments.join('/')}`)
  request.nextUrl.searchParams.forEach((value, key) => url.searchParams.append(key, value))
  return url
}

async function proxy(request: NextRequest, context: { params: Promise<{ path: string[] }> }) {
  const { path } = await context.params

  if (!isAllowedPath(path)) {
    return NextResponse.json({ error: 'Unsupported RouteRanker API path.' }, { status: 400 })
  }

  let upstreamUrl: URL
  try {
    upstreamUrl = backendUrl(request, path)
  } catch (error) {
    const message = error instanceof Error ? error.message : 'ROUTE_RANKER_API_URL is not configured on the server.'
    return NextResponse.json({ error: message, code: 'configuration_error' }, { status: 500 })
  }

  const headers: Record<string, string> = { accept: 'application/json' }
  let body: string | undefined
  if (request.method === 'POST') {
    body = await request.text()
    headers['content-type'] = request.headers.get('content-type') ?? 'application/json'
  }

  let upstream: Response
  try {
    upstream = await fetch(upstreamUrl, {
      method: request.method,
      headers,
      body,
      cache: 'no-store',
      signal: AbortSignal.timeout(150_000),
    })
  } catch (error) {
    const message = error instanceof Error ? error.message : 'Unknown upstream error.'
    return NextResponse.json({ error: `Cannot reach RouteRanker backend: ${message}` }, { status: 502 })
  }

  const text = await upstream.text()
  const contentType = upstream.headers.get('content-type') ?? 'application/json'
  const isJson = contentType.toLowerCase().includes('json')

  if (!isJson) {
    return NextResponse.json(
      { error: `Backend returned a non-JSON response (HTTP ${upstream.status}).`, status: upstream.status },
      { status: upstream.status >= 400 ? upstream.status : 502 },
    )
  }

  return new NextResponse(text || '{}', {
    status: upstream.status,
    headers: {
      'content-type': contentType,
      'cache-control': 'no-store',
    },
  })
}

export async function GET(request: NextRequest, context: { params: Promise<{ path: string[] }> }) {
  return proxy(request, context)
}

export async function POST(request: NextRequest, context: { params: Promise<{ path: string[] }> }) {
  return proxy(request, context)
}
