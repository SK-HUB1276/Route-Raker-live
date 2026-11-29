'use client'

import { CalendarDays, GitCompareArrows, Route as RouteIcon } from 'lucide-react'
import { useMemo, useState } from 'react'

import { DashboardPanel, DashboardTable } from '@/components/dashboard-widgets'
import { MultiLinePlot } from '@/components/module-charts'
import {
  ControlBar, DateControl, ErrorState, Limitations, LoadingState, MetaStrip,
  SelectControl, StatusPill, TextControl, ToggleGroup,
} from '@/components/module-ui'
import type { ControlOption } from '@/components/module-ui'
import { useApiQuery, useRouteOptions } from '@/lib/routeranker/hooks'
import { formatDecimal, formatInteger, formatPercent, formatWindow } from '@/lib/routeranker/format'
import type { Granularity, Metric, RouteComparisonResponse } from '@/lib/routeranker/types'

const metricOptions: ControlOption[] = [
  { value: 'avg_daily_rides', label: 'Avg. daily rides' },
  { value: 'total_rides', label: 'Total rides' },
]
const granularityOptions: ControlOption[] = [
  { value: 'day', label: 'Daily' },
  { value: 'week', label: 'Weekly' },
  { value: 'month', label: 'Monthly' },
]

export function RouteComparison() {
  const options = useRouteOptions()
  const [routeText, setRouteText] = useState('3, 4, 20')
  const [metric, setMetric] = useState<Metric>('avg_daily_rides')
  const [granularity, setGranularity] = useState<Granularity>('day')
  const [startDate, setStartDate] = useState('')
  const [endDate, setEndDate] = useState('')
  const [baselineStart, setBaselineStart] = useState('')
  const [baselineEnd, setBaselineEnd] = useState('')

  const routes = useMemo(() => routeText.split(',').map((value) => value.trim()).filter(Boolean).slice(0, 12), [routeText])
  const query = useApiQuery<RouteComparisonResponse>('/analytics/routes/compare', {
    routes,
    dataset: 'frozen_raw',
    metric,
    granularity,
    start_date: startDate || undefined,
    end_date: endDate || undefined,
    baseline_start_date: baselineStart || undefined,
    baseline_end_date: baselineEnd || undefined,
  }, routes.length > 0)

  const { chartData, series } = useMemo(() => {
    const routeNames = Array.from(new Set((query.data?.series ?? []).map((point) => point.route).filter((route): route is string => Boolean(route))))
    const byDate = new Map<string, Record<string, string | number | null>>()
    for (const point of query.data?.series ?? []) {
      const row = byDate.get(point.period_start) ?? { date: point.period_start }
      routeNames.forEach((route, index) => {
        if (point.route === route) row[`route${index}`] = point.rides
      })
      byDate.set(point.period_start, row)
    }
    return {
      chartData: Array.from(byDate.values()),
      series: routeNames.map((route, index) => ({ key: `route${index}`, label: route })),
    }
  }, [query.data])

  return (
    <>
      <DashboardPanel title="Comparison controls" description="Select real CTA routes and optional comparison windows." icon={GitCompareArrows}>
        <ControlBar>
          <TextControl label="Routes" value={routeText} onChange={setRouteText} placeholder="3, 4, 20" list="comparison-route-catalog" />
          <datalist id="comparison-route-catalog">
            {options.routes.map((route) => <option key={route} value={route} />)}
          </datalist>
          <ToggleGroup label="Metric" value={metric} options={metricOptions} onChange={(value) => setMetric(value as Metric)} />
          <SelectControl label="Granularity" value={granularity} options={granularityOptions} onChange={(value) => setGranularity(value as Granularity)} />
          <DateControl label="Current start" value={startDate} onChange={setStartDate} />
          <DateControl label="Current end" value={endDate} onChange={setEndDate} />
          <DateControl label="Baseline start" value={baselineStart} onChange={setBaselineStart} />
          <DateControl label="Baseline end" value={baselineEnd} onChange={setBaselineEnd} />
        </ControlBar>
        {options.error ? <ErrorState error={options.error} onRetry={options.reload} /> : null}
      </DashboardPanel>

      {query.error ? <ErrorState error={query.error} onRetry={query.reload} /> : null}
      {query.loading && !query.data ? <LoadingState label="Loading route comparison…" /> : null}

      {query.data ? (
        <>
          <MetaStrip meta={query.data.meta} />
          <Limitations items={query.data.meta.limitations} />
          <DashboardPanel
            title="Ridership series"
            description={`${metric === 'avg_daily_rides' ? 'Average daily rides' : 'Total rides'} · current ${formatWindow(query.data.current_window.start, query.data.current_window.end)}${query.data.baseline_window ? ` · baseline ${formatWindow(query.data.baseline_window.start, query.data.baseline_window.end)}` : ''}`}
            icon={CalendarDays}
          >
            <MultiLinePlot data={chartData} series={series} emptyTitle="No comparison series" />
          </DashboardPanel>

          <div className="compact-grid compact-grid--two">
            <DashboardPanel title="Window summary" description="Observed ridership for each selected route" icon={RouteIcon} className="route-table-panel">
              <DashboardTable
                label="Route comparison summary"
                columns={[
                  { id: 'route', label: 'Route', render: (row) => row.route },
                  { id: 'days', label: 'Days', numeric: true, render: (row) => formatInteger(row.observed_days) ?? '—' },
                  { id: 'total', label: 'Total rides', numeric: true, render: (row) => formatInteger(row.total_rides) ?? '—' },
                  { id: 'avg', label: 'Avg. daily', numeric: true, render: (row) => formatDecimal(row.avg_daily_rides) ?? '—' },
                  { id: 'coverage', label: 'Coverage', numeric: true, render: (row) => formatPercent(row.coverage_fraction * 100, 0) ?? '—' },
                ]}
                rows={query.data.summary}
                getRowId={(row) => row.route}
                empty={<div className="px-3 py-4 text-xs text-muted-foreground">No route summary returned.</div>}
              />
            </DashboardPanel>

            <DashboardPanel title="Baseline change" description="Aligned growth or decline against the baseline window" icon={GitCompareArrows} className="route-table-panel">
              <DashboardTable
                label="Baseline change"
                columns={[
                  { id: 'route', label: 'Route', render: (row) => row.route },
                  { id: 'baseline', label: 'Baseline', numeric: true, render: (row) => formatDecimal(row.baseline_value) ?? '—' },
                  { id: 'current', label: 'Current', numeric: true, render: (row) => formatDecimal(row.current_value) ?? '—' },
                  { id: 'change', label: 'Change', numeric: true, render: (row) => row.change_pct === null ? '—' : `${formatDecimal(row.change_pct, 2)}%` },
                  { id: 'direction', label: 'Direction', render: (row) => <StatusPill status={row.direction} /> },
                ]}
                rows={query.data.growth}
                getRowId={(row) => row.route}
                empty={<div className="px-3 py-4 text-xs text-muted-foreground">No baseline window was selected.</div>}
              />
            </DashboardPanel>
          </div>

          {query.data.missing_dates.length ? (
            <div className="module-notice" role="note">
              <CalendarDays className="size-4" aria-hidden="true" />
              <div><strong>Missing observed dates</strong><p>{query.data.missing_dates.length} aligned dates had no observation and were not zero-filled.</p></div>
            </div>
          ) : null}
        </>
      ) : null}
    </>
  )
}
