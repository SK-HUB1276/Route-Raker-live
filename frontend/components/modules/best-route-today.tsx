'use client'

import { Activity, BusFront, Radio, Route as RouteIcon, Timer } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'

import { DashboardPanel, DashboardTable, MetricCard } from '@/components/dashboard-widgets'
import { ErrorState, InfoList, Limitations, LoadingState, StatusPill, TextControl, NumberControl, ControlBar } from '@/components/module-ui'
import { asRecord } from '@/lib/routeranker/client'
import { Button } from '@/components/ui/button'
import { formatDateTime, formatDecimal, formatInteger } from '@/lib/routeranker/format'
import { useApiQuery, useRouteOptions } from '@/lib/routeranker/hooks'
import type { LiveBestRouteResponse, LiveFeedStatusResponse, LiveOverviewResponse } from '@/lib/routeranker/types'

export function BestRouteToday() {
  const options = useRouteOptions()
  const [routeText, setRouteText] = useState('')
  const [minFresh, setMinFresh] = useState('1')

  useEffect(() => {
    if (!routeText && options.routes.length) {
      const preferred = options.routes.includes('22') ? ['22'] : options.routes.slice(0, 1)
      setRouteText(preferred.join(', '))
    }
  }, [options.routes, routeText])

  const routes = useMemo(
    () => routeText.split(',').map((value) => value.trim()).filter(Boolean).slice(0, 25),
    [routeText],
  )
  const enabled = routes.length > 0
  const minFreshNumber = Math.max(1, Number(minFresh) || 1)

  const ranking = useApiQuery<LiveBestRouteResponse>(
    '/live-analytics/best-route',
    { route: routes, min_fresh_vehicles: minFreshNumber },
    enabled,
  )
  const overview = useApiQuery<LiveOverviewResponse>('/live-analytics/overview', { route: routes }, enabled)
  const feed = useApiQuery<LiveFeedStatusResponse>('/live-analytics/status', { route: routes }, enabled)

  const reloadAll = () => {
    options.reload()
    ranking.reload()
    overview.reload()
    feed.reload()
  }

  const totals = overview.data?.totals
  const lead = ranking.data?.ranked_routes.find((item) => item.rank === 1) ?? null
  const rankingErrorCode = typeof asRecord(ranking.details).code === 'string' ? String(asRecord(ranking.details).code) : ''
  const rankingNoData = rankingErrorCode === 'cta_no_data' || /no data/i.test(ranking.error ?? '')

  return (
    <>
      <div className="module-notice" role="note">
        <Radio className="size-4" aria-hidden="true" />
        <div>
          <strong>Evidence-only ranking</strong>
          <p>Vehicle counts and freshness come from CTA Bus Tracker. They are not passenger counts, ridership, or an operational recommendation.</p>
        </div>
      </div>

      <DashboardPanel title="Live route controls" description="Choose real CTA routes and the minimum fresh-vehicle threshold." icon={RouteIcon}>
        <ControlBar>
          <TextControl
            label="Routes"
            value={routeText}
            onChange={setRouteText}
            placeholder="3, 4, 20"
            list="best-route-catalog"
          />
          <datalist id="best-route-catalog">
            {options.routes.map((route) => <option key={route} value={route} />)}
          </datalist>
          <NumberControl label="Min fresh vehicles" value={minFresh} onChange={setMinFresh} min={1} max={50} />
          <Button type="button" variant="outline" size="sm" onClick={reloadAll}>Refresh live evidence</Button>
        </ControlBar>
        {options.error ? <ErrorState error={options.error} onRetry={options.reload} /> : null}
      </DashboardPanel>

      {ranking.error ? (
        rankingNoData ? (
          <div className="module-notice" role="note">
            <Radio className="size-4" aria-hidden="true" />
            <div><strong>CTA returned no live data</strong><p>{ranking.error} Select different routes or retry when CTA has active vehicles.</p></div>
          </div>
        ) : <ErrorState error={ranking.error} onRetry={ranking.reload} />
      ) : null}
      {!rankingNoData && overview.error ? <ErrorState error={overview.error} onRetry={overview.reload} /> : null}
      {!rankingNoData && feed.error ? <ErrorState error={feed.error} onRetry={feed.reload} /> : null}
      {(ranking.loading || overview.loading || feed.loading) && !ranking.data ? <LoadingState label="Loading live CTA evidence…" /> : null}

      {ranking.data ? (
        <>
          <div className="metric-grid">
            <MetricCard label="Leading evidence route" value={ranking.data.leading_route} caption={ranking.data.leading_route_reason ?? 'No route met the evidence threshold'} icon={Radio} />
            <MetricCard label="Observed routes" value={formatInteger(totals?.observed_route_count ?? null)} caption={`${formatInteger(totals?.requested_route_count ?? routes.length)} requested`} icon={RouteIcon} />
            <MetricCard label="CTA vehicles" value={formatInteger(totals?.vehicle_count ?? null)} caption="Returned vehicle rows, not riders" icon={BusFront} />
            <MetricCard label="Fresh locations" value={formatInteger(totals?.fresh_location_count ?? null)} caption={`${formatInteger(totals?.delayed_vehicle_count ?? 0)} delayed`} icon={Timer} />
          </div>
          {(!ranking.data.meta.is_live || ranking.data.meta.freshness.status !== 'fresh' || ranking.data.meta.status !== 'ok') ? (
            <div className="module-notice" role="note">
              <Timer className="size-4" aria-hidden="true" />
              <div>
                <strong>Live feed is not fully fresh</strong>
                <p>Status: {ranking.data.meta.status}. Freshness: {ranking.data.meta.freshness.status}. Source timestamp: {formatDateTime(ranking.data.meta.source_timestamp) ?? 'unavailable'}. Stale or unknown CTA rows are shown as evidence state, never as live passenger counts.</p>
              </div>
            </div>
          ) : null}

          <DashboardPanel title="Evidence ranking" description={ranking.data.ranking_method} icon={Activity}>
            <InfoList items={[
              { label: 'Source', value: ranking.data.meta.source },
              { label: 'Feed status', value: <StatusPill status={ranking.data.meta.status} /> },
              { label: 'Live', value: <StatusPill status={ranking.data.meta.is_live ? 'live' : 'stale'} /> },
              { label: 'Freshness', value: <StatusPill status={ranking.data.meta.freshness.status} /> },
              { label: 'Fetched', value: formatDateTime(ranking.data.meta.fetched_at) ?? '—' },
              { label: 'Source timestamp', value: formatDateTime(ranking.data.meta.source_timestamp) ?? '—' },
              { label: 'Cache', value: `${ranking.data.meta.served_from_cache ? 'Cached' : 'Not cached'} · ${formatDecimal(ranking.data.meta.cache_age_seconds)}s old` },
              { label: 'Criteria', value: ranking.data.criteria.join(' · ') || 'None reported' },
            ]} />
            <DashboardTable
              label="Live route evidence ranking"
              columns={[
                { id: 'rank', label: 'Rank', numeric: true, render: (row) => row.rank === null ? '—' : String(row.rank) },
                { id: 'route', label: 'Route', render: (row) => row.route },
                { id: 'evidence', label: 'Evidence', render: (row) => <StatusPill status={row.evidence_status} /> },
                { id: 'vehicles', label: 'Vehicles', numeric: true, render: (row) => formatInteger(row.vehicle_count) ?? '—' },
                { id: 'active', label: 'Active', numeric: true, render: (row) => formatInteger(row.active_vehicle_count) ?? '—' },
                { id: 'fresh', label: 'Fresh', numeric: true, render: (row) => formatInteger(row.fresh_location_count) ?? '—' },
                { id: 'stale', label: 'Stale', numeric: true, render: (row) => formatInteger(row.stale_location_count) ?? '—' },
                { id: 'delayed', label: 'Delayed', numeric: true, render: (row) => formatInteger(row.delayed_vehicle_count) ?? '—' },
                { id: 'timestamp', label: 'Source timestamp', render: (row) => formatDateTime(row.latest_source_timestamp) ?? '—' },
                { id: 'reason', label: 'Reason', render: (row) => row.reason ?? '—' },
              ]}
              rows={ranking.data.ranked_routes}
              getRowId={(row) => row.route}
              empty={<div className="px-3 py-4 text-xs text-muted-foreground">No live CTA vehicle evidence was returned for the selected routes.</div>}
            />
            <Limitations items={ranking.data.limitations} />
          </DashboardPanel>
        </>
      ) : null}

      {lead ? null : ranking.data ? (
        <div className="module-notice" role="note">
          <Radio className="size-4" aria-hidden="true" />
          <div><strong>No leading route</strong><p>{ranking.data.leading_route_reason ?? 'No route met the configured evidence threshold.'}</p></div>
        </div>
      ) : null}

      {feed.data ? (
        <DashboardPanel title="CTA feed status" description={`Overall ${feed.data.overall_status} · generated ${formatDateTime(feed.data.generated_at) ?? '—'}`} icon={Timer}>
          <DashboardTable
            label="CTA feed status"
            columns={[
              { id: 'feed', label: 'Feed', render: (row) => row.feed },
              { id: 'status', label: 'Status', render: (row) => <StatusPill status={row.live_status} /> },
              { id: 'items', label: 'Items', numeric: true, render: (row) => formatInteger(row.item_count) ?? '—' },
              { id: 'age', label: 'Age', numeric: true, render: (row) => row.freshness.age_seconds === null ? '—' : `${formatInteger(row.freshness.age_seconds)}s` },
              { id: 'reason', label: 'Reason', render: (row) => row.reason ?? '—' },
            ]}
            rows={feed.data.checks}
            getRowId={(row) => row.feed}
            empty={<div className="px-3 py-4 text-xs text-muted-foreground">No feed checks returned.</div>}
          />
          <Limitations items={feed.data.limitations} />
        </DashboardPanel>
      ) : null}
    </>
  )
}
