'use client'

import { ArrowDown, ArrowUp, BarChart3, CalendarDays, Route as RouteIcon } from 'lucide-react'
import { useMemo, useState } from 'react'

import { DashboardPanel, DashboardTable, MetricCard } from '@/components/dashboard-widgets'
import { HorizontalBarPlot } from '@/components/module-charts'
import {
  ControlBar, DateControl, ErrorState, Limitations, LoadingState, MetaStrip, NumberControl,
  SelectControl, TextControl, ToggleGroup,
} from '@/components/module-ui'
import type { ControlOption } from '@/components/module-ui'
import { useApiQuery } from '@/lib/routeranker/hooks'
import { formatDecimal, formatInteger, formatPercent } from '@/lib/routeranker/format'
import type { Metric, RouteRankingResponse } from '@/lib/routeranker/types'

const metricOptions: ControlOption[] = [
  { value: 'avg_daily_rides', label: 'Avg. daily rides' },
  { value: 'total_rides', label: 'Total rides' },
]
const directionOptions: ControlOption[] = [
  { value: 'desc', label: 'Highest first' },
  { value: 'asc', label: 'Lowest first' },
]

export function ProductivityRanking() {
  const [metric, setMetric] = useState<Metric>('avg_daily_rides')
  const [direction, setDirection] = useState<'asc' | 'desc'>('desc')
  const [routeText, setRouteText] = useState('')
  const [startDate, setStartDate] = useState('')
  const [endDate, setEndDate] = useState('')
  const [minDays, setMinDays] = useState('')
  const [limit, setLimit] = useState('20')

  const routes = useMemo(() => routeText.split(',').map((value) => value.trim()).filter(Boolean), [routeText])
  const query = useApiQuery<RouteRankingResponse>('/analytics/routes/ranking', {
    dataset: 'frozen_raw',
    metric,
    direction,
    routes: routes.length ? routes : undefined,
    start_date: startDate || undefined,
    end_date: endDate || undefined,
    min_observation_days: minDays ? Number(minDays) : undefined,
    limit: Math.max(1, Math.min(100, Number(limit) || 20)),
  })

  const ranked = query.data?.ranked ?? []
  const top = ranked[0]
  const chartRows = ranked.slice(0, 12).map((row) => ({ route: row.route, value: row.value }))

  return (
    <>
      <div className="module-notice" role="note">
        <BarChart3 className="size-4" aria-hidden="true" />
        <div>
          <strong>Ridership-based ranking</strong>
          <p>Routes are ranked from published daily CTA rides. Riders per service hour is not reported because verified service-hour exposure is not part of this ridership dataset.</p>
        </div>
      </div>

      <DashboardPanel title="Ranking controls" description="Filter by real CTA routes, observed window, and ranking metric." icon={CalendarDays}>
        <ControlBar>
          <ToggleGroup label="Metric" value={metric} options={metricOptions} onChange={(value) => setMetric(value as Metric)} />
          <SelectControl label="Direction" value={direction} options={directionOptions} onChange={(value) => setDirection(value as 'asc' | 'desc')} />
          <TextControl label="Routes" value={routeText} onChange={setRouteText} placeholder="All routes" />
          <DateControl label="Start date" value={startDate} onChange={setStartDate} />
          <DateControl label="End date" value={endDate} onChange={setEndDate} />
          <NumberControl label="Min observed days" value={minDays} onChange={setMinDays} min={1} placeholder="Any" />
          <NumberControl label="Limit" value={limit} onChange={setLimit} min={1} max={100} />
        </ControlBar>
      </DashboardPanel>

      {query.error ? <ErrorState error={query.error} onRetry={query.reload} /> : null}
      {query.loading && !query.data ? <LoadingState label="Loading productivity ranking…" /> : null}

      {query.data ? (
        <>
          <MetaStrip meta={query.data.meta} />
          <Limitations items={query.data.meta.limitations} />
          <div className="metric-grid">
            <MetricCard label="Routes ranked" value={formatInteger(ranked.length)} caption="Returned in this ranking" icon={RouteIcon} />
            <MetricCard label={metric === 'avg_daily_rides' ? 'Top avg. daily rides' : 'Top total rides'} value={top ? formatDecimal(top.value) : null} caption={top ? `Route ${top.route}` : 'No ranked routes'} icon={direction === 'desc' ? ArrowUp : ArrowDown} />
            <MetricCard label="Rows in scope" value={formatInteger(query.data.meta.row_count)} caption="Published observations" icon={BarChart3} />
            <MetricCard label="Routes in dataset" value={formatInteger(query.data.meta.route_count)} caption={`${query.data.meta.frozen ? 'Frozen' : 'Provisional'} CTA scope`} icon={CalendarDays} />
          </div>

          <DashboardPanel title="Ranking chart" description={`${metric === 'avg_daily_rides' ? 'Average daily rides' : 'Total rides'} by route`} icon={BarChart3}>
            <HorizontalBarPlot data={chartRows} labelKey="route" valueKey="value" name={metric === 'avg_daily_rides' ? 'Avg. daily rides' : 'Total rides'} />
          </DashboardPanel>

          <DashboardPanel title="Ranked routes" description={`${query.data.direction === 'desc' ? 'Highest' : 'Lowest'} first · ${ranked.length} rows`} icon={RouteIcon} className="route-table-panel">
            <DashboardTable
              label="Productivity ranking"
              columns={[
                { id: 'rank', label: 'Rank', numeric: true, render: (row) => String(row.rank) },
                { id: 'route', label: 'Route', render: (row) => row.route },
                { id: 'value', label: metric === 'avg_daily_rides' ? 'Avg. daily rides' : 'Total rides', numeric: true, render: (row) => formatDecimal(row.value) ?? '—' },
                { id: 'days', label: 'Observed days', numeric: true, render: (row) => formatInteger(row.observed_days) ?? '—' },
                { id: 'coverage', label: 'Coverage', numeric: true, render: (row) => formatPercent(row.coverage_fraction * 100, 0) ?? '—' },
              ]}
              rows={ranked}
              getRowId={(row) => row.route}
              empty={<div className="px-3 py-4 text-xs text-muted-foreground">No routes matched this selection.</div>}
            />
          </DashboardPanel>
        </>
      ) : null}
    </>
  )
}
