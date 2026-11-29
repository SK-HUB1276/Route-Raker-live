'use client'

import { CalendarDays, Database, Route as RouteIcon, SlidersHorizontal, TrendingUp } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'

import { DashboardPanel, DashboardTable, MetricCard } from '@/components/dashboard-widgets'
import { HorizontalBarPlot } from '@/components/module-charts'
import {
  ControlBar, DateControl, ErrorState, InfoList, JsonBlock, Limitations, LoadingState,
  MetaStrip, NumberControl, SelectControl, StatusPill,
} from '@/components/module-ui'
import type { ControlOption } from '@/components/module-ui'
import { formatDecimal, formatInteger, formatPercent, formatWindow } from '@/lib/routeranker/format'
import { useApiQuery, useRouteOptions } from '@/lib/routeranker/hooks'
import type { DemandBandsResponse, Metric, OptimizationOpportunitiesResponse, OptimizationSummaryResponse } from '@/lib/routeranker/types'

const metricOptions: ControlOption[] = [
  { value: 'avg_daily_rides', label: 'Avg. daily rides' },
  { value: 'total_rides', label: 'Total rides' },
]

export function OptimisationActions() {
  const routeOptions = useRouteOptions()
  const [metric, setMetric] = useState<Metric>('avg_daily_rides')
  const [startDate, setStartDate] = useState('')
  const [endDate, setEndDate] = useState('')
  const [limit, setLimit] = useState('20')
  const [route, setRoute] = useState('')

  useEffect(() => {
    if (!route && routeOptions.routes.length) setRoute(routeOptions.routes[0])
  }, [routeOptions.routes, route])

  const shared = useMemo(() => ({
    dataset: 'frozen_raw' as const,
    metric,
    start_date: startDate || undefined,
    end_date: endDate || undefined,
  }), [metric, startDate, endDate])

  const bands = useApiQuery<DemandBandsResponse>('/optimization/demand-bands', shared)
  const opportunities = useApiQuery<OptimizationOpportunitiesResponse>('/optimization/opportunities', {
    ...shared, limit: Math.max(1, Math.min(50, Number(limit) || 20)),
  })
  const summary = useApiQuery<OptimizationSummaryResponse>(
    route ? `/optimization/routes/${encodeURIComponent(route)}/summary` : null,
    shared,
    Boolean(route),
  )

  const bandRows = [
    ...(bands.data?.high_demand ?? []).map((item) => ({ ...item, band: 'High demand' })),
    ...(bands.data?.typical ?? []).map((item) => ({ ...item, band: 'Typical' })),
    ...(bands.data?.low_demand ?? []).map((item) => ({ ...item, band: 'Low demand' })),
  ]

  return (
    <>
      <div className="module-notice" role="note">
        <SlidersHorizontal className="size-4" aria-hidden="true" />
        <div>
          <strong>Descriptive optimisation signals</strong>
          <p>Demand bands and service-gap signals are computed from real ridership and verified GTFS-derived schedule data. They do not prescribe service changes or estimate passenger impact.</p>
        </div>
      </div>

      <DashboardPanel title="Optimisation controls" description="Select the observed window, ranking metric, and a real CTA route for detail." icon={CalendarDays}>
        <ControlBar>
          <SelectControl label="Metric" value={metric} options={metricOptions} onChange={(value) => setMetric(value as Metric)} />
          <DateControl label="Start date" value={startDate} onChange={setStartDate} />
          <DateControl label="End date" value={endDate} onChange={setEndDate} />
          <NumberControl label="Opportunity limit" value={limit} onChange={setLimit} min={1} max={50} />
          <label className="control-field">
            <span>Route detail</span>
            <select className="control-input" value={route} onChange={(event) => setRoute(event.target.value)}>
              <option value="">Select route</option>
              {routeOptions.routes.map((item) => <option key={item} value={item}>{item}</option>)}
            </select>
          </label>
        </ControlBar>
        {routeOptions.error ? <ErrorState error={routeOptions.error} onRetry={routeOptions.reload} /> : null}
      </DashboardPanel>

      {bands.error ? <ErrorState error={bands.error} onRetry={bands.reload} /> : null}
      {opportunities.error ? <ErrorState error={opportunities.error} onRetry={opportunities.reload} /> : null}
      {summary.error ? <ErrorState error={summary.error} onRetry={summary.reload} /> : null}
      {(bands.loading || opportunities.loading) && !bands.data ? <LoadingState label="Loading optimisation signals…" /> : null}

      {bands.data ? (
        <>
          <MetaStrip meta={bands.data.meta} />
          <Limitations items={bands.data.limitations} />
          <div className="metric-grid">
            <MetricCard label="High-demand routes" value={formatInteger(bands.data.high_demand.length)} caption="Observed demand band" icon={TrendingUp} />
            <MetricCard label="Low-demand routes" value={formatInteger(bands.data.low_demand.length)} caption="Observed demand band" icon={RouteIcon} />
            <MetricCard label="Opportunities" value={formatInteger(opportunities.data?.opportunities.length ?? null)} caption="Descriptive candidates" icon={SlidersHorizontal} />
            <MetricCard label="Window" value={formatWindow(bands.data.window.start, bands.data.window.end)} caption="Observed CTA dates" icon={CalendarDays} />
          </div>

          <DashboardPanel title="Demand bands" description="Percentiles computed from observed ridership" icon={TrendingUp}>
            <HorizontalBarPlot
              data={bandRows.slice(0, 12).map((item) => ({ route: item.route, score: item.demand_score }))}
              labelKey="route"
              valueKey="score"
              name="Demand percentile"
            />
            <DashboardTable
              label="Demand bands"
              columns={[
                { id: 'route', label: 'Route', render: (row) => row.route },
                { id: 'band', label: 'Band', render: (row) => row.band },
                { id: 'score', label: 'Demand percentile', numeric: true, render: (row) => formatDecimal(row.demand_score, 2) ?? '—' },
                { id: 'avg', label: 'Avg. daily rides', numeric: true, render: (row) => formatDecimal(row.avg_daily_rides) ?? '—' },
                { id: 'days', label: 'Observed days', numeric: true, render: (row) => formatInteger(row.observed_days) ?? '—' },
              ]}
              rows={bandRows}
              getRowId={(row) => `${row.band}-${row.route}`}
              empty={<div className="px-3 py-4 text-xs text-muted-foreground">No demand bands returned.</div>}
            />
            <Limitations items={bands.data.assumptions} title="Assumptions" />
          </DashboardPanel>
        </>
      ) : null}

      {opportunities.data ? (
        <DashboardPanel title="Ranked opportunities" description="Service-gap signals from aligned ridership and schedule dates" icon={SlidersHorizontal} className="route-table-panel">
          <DashboardTable
            label="Optimisation opportunities"
            columns={[
              { id: 'rank', label: 'Rank', numeric: true, render: (row) => String(row.rank) },
              { id: 'route', label: 'Route', render: (row) => row.route },
              { id: 'band', label: 'Demand band', render: (row) => <StatusPill status={row.demand_band} /> },
              { id: 'score', label: 'Opportunity score', numeric: true, render: (row) => formatDecimal(row.opportunity_score, 2) ?? '—' },
              { id: 'rides', label: 'Avg. daily rides', numeric: true, render: (row) => formatDecimal(row.avg_daily_rides) ?? '—' },
              { id: 'trips', label: 'Scheduled trips', numeric: true, render: (row) => formatDecimal(row.avg_scheduled_trips) ?? '—' },
              { id: 'ratio', label: 'Rides/trip', numeric: true, render: (row) => formatDecimal(row.rides_per_scheduled_trip) ?? '—' },
              { id: 'signal', label: 'Signal', render: (row) => <StatusPill status={row.service_gap_signal} /> },
              { id: 'reason', label: 'Reason', render: (row) => row.reason },
            ]}
            rows={opportunities.data.opportunities}
            getRowId={(row) => row.route}
            empty={<div className="px-3 py-4 text-xs text-muted-foreground">No opportunity candidates returned.</div>}
          />
          <Limitations items={opportunities.data.assumptions} title="Assumptions" />
          <JsonBlock value={opportunities.data.schedule_provenance} label="Schedule provenance" />
        </DashboardPanel>
      ) : null}

      {summary.data ? (
        <DashboardPanel title={`Route detail · ${summary.data.route}`} description={`Window ${formatWindow(summary.data.window.start, summary.data.window.end)}`} icon={RouteIcon}>
          <InfoList items={[
            { label: 'Status', value: <StatusPill status={summary.data.status} /> },
            { label: 'Demand band', value: <StatusPill status={summary.data.demand_band} /> },
            { label: 'Demand percentile', value: formatDecimal(summary.data.demand_score, 2) ?? '—' },
            { label: 'Avg. daily rides', value: formatDecimal(summary.data.demand?.avg_daily_rides) ?? '—' },
            { label: 'Scheduled trips', value: formatDecimal(summary.data.schedule.avg_scheduled_trips) ?? '—' },
            { label: 'Service hours', value: formatDecimal(summary.data.schedule.avg_scheduled_service_hours) ?? '—' },
            { label: 'Rides per trip', value: formatDecimal(summary.data.service_comparison.rides_per_scheduled_trip) ?? '—' },
            { label: 'Schedule coverage', value: formatPercent(summary.data.schedule.observation_days / Math.max(1, summary.data.schedule.expected_days) * 100, 0) ?? '—' },
            { label: 'Service gap signal', value: <StatusPill status={summary.data.service_gap_signal} /> },
          ]} />
          <Limitations items={summary.data.limitations} />
          <JsonBlock value={summary.data.schedule_provenance} label="Schedule provenance" />
        </DashboardPanel>
      ) : null}

      {opportunities.data?.limitations?.length ? (
        <Limitations items={opportunities.data.limitations} />
      ) : null}
      {opportunities.data?.meta ? <MetaStrip meta={opportunities.data.meta} /> : null}
      <div className="module-notice" role="note">
        <Database className="size-4" aria-hidden="true" />
        <div><strong>Verified schedule source</strong><p>Schedule metrics come from the backend’s hash-verified GTFS-derived source. Unavailable metrics remain blank instead of being estimated.</p></div>
      </div>
    </>
  )
}
