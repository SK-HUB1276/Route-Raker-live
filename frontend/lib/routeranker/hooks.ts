'use client'

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'

import { apiGet, apiPost, type QueryParams } from '@/lib/routeranker/client'
import type { RoutesResponse } from '@/lib/routeranker/types'

export type QueryState<T> = {
  data: T | null
  error: string | null
  loading: boolean
  status: number | null
  details: unknown
}

export function useApiQuery<T>(path: string | null, params?: QueryParams, enabled = true) {
  const paramsKey = useMemo(() => JSON.stringify(params ?? {}), [params])
  const [state, setState] = useState<QueryState<T>>({ data: null, error: null, loading: false, status: null, details: null })
  const [token, setToken] = useState(0)
  const active = Boolean(path && enabled)

  const reload = useCallback(() => setToken((value) => value + 1), [])

  useEffect(() => {
    if (!active || !path) {
      setState({ data: null, error: null, loading: false, status: null, details: null })
      return
    }

    let cancelled = false
    setState((current) => ({ ...current, loading: true, error: null, details: null }))

    apiGet<T>(path, params)
      .then((result) => {
        if (cancelled) return
        if (result.ok) {
          setState({ data: result.data, error: null, loading: false, status: result.status, details: null })
        } else {
          setState({ data: null, error: result.error, loading: false, status: result.status, details: result.details })
        }
      })
      .catch((error: unknown) => {
        if (cancelled) return
        setState({
          data: null,
          error: error instanceof Error ? error.message : 'Unexpected client error.',
          loading: false,
          status: null,
          details: null,
        })
      })

    return () => { cancelled = true }
    // paramsKey is the stable representation of params for effect scheduling.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [active, path, paramsKey, token])

  return { ...state, reload }
}

export function useApiMutation<TResponse>(path: string | null) {
  const [state, setState] = useState<QueryState<TResponse>>({ data: null, error: null, loading: false, status: null, details: null })
  const mounted = useRef(true)

  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false }
  }, [])

  const run = useCallback(async (body: unknown, params?: QueryParams): Promise<TResponse | null> => {
    if (!path) return null
    setState({ data: null, error: null, loading: true, status: null, details: null })
    const result = await apiPost<TResponse>(path, body, params)
    if (!mounted.current) return null
    if (result.ok) {
      setState({ data: result.data, error: null, loading: false, status: result.status, details: null })
      return result.data
    }
    setState({ data: null, error: result.error, loading: false, status: result.status, details: result.details })
    return null
  }, [path])

  const reset = useCallback(() => setState({ data: null, error: null, loading: false, status: null, details: null }), [])

  return { ...state, run, reset }
}

export function useRouteOptions() {
  const query = useApiQuery<RoutesResponse>('/analytics/routes')
  const routes = useMemo(
    () => (query.data?.routes ?? []).map((route) => route.route).filter(Boolean).sort(),
    [query.data],
  )
  return { ...query, routes }
}
