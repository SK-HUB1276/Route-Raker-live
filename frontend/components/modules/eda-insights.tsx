'use client'

import { Activity, AlertTriangle, CalendarDays, GitBranch, TrendingUp } from 'lucide-react'
import { useMemo, useState } from 'react'

import { DashboardPanel, DashboardTable, MetricCard } from '@/components/dashboard-widgets'
import { DistributionPlot, LinePlot } from '@/components/module-charts'
import {
  ControlBar, DateControl, ErrorState, Limitations, LoadingState, MetaStrip,
  NumberControl, SelectControl, StatusPill, TextControl,
} from '@/components/module-ui'
import type { ControlOption } from '@/components/module-ui'
import { useApiQuery, useRouteOptions } from '@/lib/routeranker/hooks'
import { formatDate, formatDecimal, formatInteger, formatWindow } from '@/lib/routeranker/format'
import type { EdaAnomaliesResponse, EdaCorrelationsResponse, EdaSummaryResponse, EdaTrendsResponse, Granularity } from '@/lib/routeranker/types'

type Tab = 'summary' | 'trends' | 'anomalies' | 'correlations'
const tabs: Array<{ id: Tab; label: string }> = [
  { id: 'summary', label: 'Summary' },
  { id: 'trends', label: 'Trends' },
  { id: 'anomalies', label: 'Anomalies' },
  { id: 'correlations', label: 'Correlations' },
]
const granularityOptions: ControlOption[] = [
  { value: 'day', label: 'Daily' },
  { value: 'week', label: 'Weekly' },
  { value: 'month', label: 'Monthly' },
]

export function EdaInsights() {
  const routeOptions = useRouteOptions()
  const [tab, setTab] = useState<Tab>('summary')
  const [routeText, setRouteText] = useState('')
  const [startDate, setStartDate] = useState('')
  const [endDate, setEndDate] = useState('')
  const [granularity, setGranularity] = useState<Granularity>('month')
  const [routeLimit, setRouteLimit] = useState('20')
  const [minObservations, setMinObservations] = useState('30')

  const routes = useMemo(() => routeText.split(',').map((value) => value.trim()).filter(Boolean), [routeText])
  const shared = useMemo(() => ({
    dataset: 'frozen_raw' as const,
    routes: routes.length ? routes : undefined,
    start_date: startDate || undefined,
    end_date: endDate || undefined,
  }), [routes, startDate, endDate])

  const summary = useApiQuery<EdaSummaryResponse>('/eda/summary', { ...shared, route_limit: Number(routeLimit) || 20 })
  const trends = useApiQuery<EdaTrendsResponse>('/eda/trends', { ...shared, granularity }, tab === 'trends')
  const anomalies = useApiQuery<EdaAnomaliesResponse>('/eda/anomalies', { ...shared, route_limit: Number(routeLimit) || 20 }, tab === 'anomalies')
  const correlations = useApiQuery<EdaCorrelationsResponse>('/eda/correlations', {
    ...shared, route_limit: Math.min(8, Number(routeLimit) || 8), min_observations: Number(minObservations) || 30,
  }, tab === 'correlations')

  const trendPoints = useMemo(
    () => (trends.data?.series ?? []).filter((point) => point.route === null).map((point) => ({ date: point.period_start, value: point.rides })),
    [trends.data],
  )
  const stats = summary.data?.descriptive_statistics ?? []

  return (
    <>
      <DashboardPanel title="EDA controls" description="Descriptive analysis over published daily CTA ridership." icon={TrendingUp}>
        <ControlBar>
          <TextControl label="Routes" value={routeText} onChange={setRouteText} placeholder="All routes" list="eda-route-catalog" />
          <datalist id="eda-route-catalog">
            {routeOptions.routes.map((route) => <option key={route} value={route} />)}
          </datalist>
          <DateControl label="Start date" value={startDate} onChange={setStartDate} />
          <DateControl label="End date" value={endDate} onChange={setEndDate} />
          <SelectControl label="Trend granularity" value={granularity} options={granularityOptions} onChange={(value) => setGranularity(value as Granularity)} />
          <NumberControl label="Route limit" value={routeLimit} onChange={setRouteLimit} min={1} max={50} />
          <NumberControl label="Min aligned days" value={minObservations} onChange={setMinObservations} min={2} max={500} />
        </ControlBar>
        {routeOptions.error ? <ErrorState error={routeOptions.error} onRetry={routeOptions.reload} /> : null}
      </DashboardPanel>

      <div className="tab-bar" role="tablist" aria-label="EDA views">
        {tabs.map((item) => (
          <button
            key={item.id}
            type="button"
            role="tab"
            aria-selected={tab === item.id}
            className="tab-button"
            data-active={tab === item.id ? 'true' : undefined}
            onClick={() => setTab(item.id)}
          >
            {item.label}
          </button>
        ))}
      </div>

      {summary.error ? <ErrorState error={summary.error} onRetry={summary.reload} /> : null}
      {summary.loading && !summary.data ? <LoadingState label="Loading EDA summary…" /> : null}

      {tab === 'summary' && summary.data ? (
        <>
          <MetaStrip meta={summary.data.meta} />
          <Limitations items={summary.data.limitations} />
          <div className="metric-grid">
            <MetricCard label="Routes in scope" value={formatInteger(summary.data.route_count)} caption={`${formatInteger(summary.data.observation_count)} observations`} icon={Activity} />
            <MetricCard label="Window" value={formatWindow(summary.data.window.start, summary.data.window.end)} caption="Observed CTA service dates" icon={CalendarDays} />
            <MetricCard label="Findings" value={formatInteger(summary.data.findings.length)} caption="Transparent rule-based findings" icon={GitBranch} />
            <MetricCard label="Distribution bins" value={formatInteger(summary.data.distribution.length)} caption="Route-level observed values" icon={TrendingUp} />
          </div>
          <div className="compact-grid compact-grid--two">
            <DashboardPanel title="Descriptive statistics" description="Computed from observed values only" icon={Activity} className="route-table-panel">
              <DashboardTable
                label="EDA descriptive statistics"
                columns={[
                  { id: 'field', label: 'Field', render: (row) => row.field },
                  { id: 'count', label: 'Count', numeric: true, render: (row) => formatInteger(row.count) ?? '—' },
                  { id: 'mean', label: 'Mean', numeric: true, render: (row) => formatDecimal(row.mean) ?? '—' },
                  { id: 'median', label: 'Median', numeric: true, render: (row) => formatDecimal(row.median) ?? '—' },
                  { id: 'p25', label: 'P25', numeric: true, render: (row) => formatDecimal(row.p25) ?? '—' },
                  { id: 'p75', label: 'P75', numeric: true, render: (row) => formatDecimal(row.p75) ?? '—' },
                ]}
                rows={stats}
                getRowId={(row) => row.field}
                empty={<div className="px-3 py-4 text-xs text-muted-foreground">No descriptive statistics returned.</div>}
              />
            </DashboardPanel>
            <DashboardPanel title="Route distribution" description="Equal-width bins of observed route averages" icon={TrendingUp}>
              <DistributionPlot data={summary.data.distribution} />
            </DashboardPanel>
          </div>
          <DashboardPanel title="Findings" description="Machine-readable observations from the backend" icon={GitBranch} className="route-table-panel">
            <DashboardTable
              label="EDA findings"
              columns={[
                { id: 'code', label: 'Code', render: (row) => row.code },
                { id: 'severity', label: 'Severity', render: (row) => <StatusPill status={row.severity} /> },
                { id: 'message', label: 'Finding', render: (row) => row.message },
                { id: 'value', label: 'Value', numeric: true, render: (row) => row.value === null ? '—' : String(row.value) },
              ]}
              rows={summary.data.findings}
              getRowId={(row) => `${row.code}-${row.message}`}
              empty={<div className="px-3 py-4 text-xs text-muted-foreground">No findings returned.</div>}
            />
          </DashboardPanel>
        </>
      ) : null}

      {tab === 'trends' ? (
        <>
          {trends.error ? <ErrorState error={trends.error} onRetry={trends.reload} /> : null}
          {trends.loading && !trends.data ? <LoadingState label="Loading EDA trends…" /> : null}
          {trends.data ? (
            <>
              <MetaStrip meta={trends.data.meta} />
              <Limitations items={trends.data.limitations} />
              <DashboardPanel title="Calendar trend" description={`Network series · ${trends.data.granularity}`} icon={CalendarDays}>
                <LinePlot data={trendPoints} valueKey="value" name="Rides" />
              </DashboardPanel>
              <DashboardPanel title="Day-of-week seasonality" description="Observed averages by weekday and route" icon={TrendingUp} className="route-table-panel">
                <DashboardTable
                  label="EDA day of week"
                  columns={[
                    { id: 'route', label: 'Route', render: (row) => row.route },
                    { id: 'day', label: 'Day', render: (row) => row.day_name },
                    { id: 'days', label: 'Observed days', numeric: true, render: (row) => formatInteger(row.observed_days) ?? '—' },
                    { id: 'avg', label: 'Avg. daily rides', numeric: true, render: (row) => formatDecimal(row.avg_daily_rides) ?? '—' },
                  ]}
                  rows={trends.data.day_of_week}
                  getRowId={(row) => `${row.route}-${row.day_of_week}`}
                  empty={<div className="px-3 py-4 text-xs text-muted-foreground">No day-of-week buckets returned.</div>}
                />
              </DashboardPanel>
            </>
          ) : null}
        </>
      ) : null}

      {tab === 'anomalies' ? (
        <>
          {anomalies.error ? <ErrorState error={anomalies.error} onRetry={anomalies.reload} /> : null}
          {anomalies.loading && !anomalies.data ? <LoadingState label="Loading anomaly candidates…" /> : null}
          {anomalies.data ? (
            <>
              <MetaStrip meta={anomalies.data.meta} />
              <Limitations items={anomalies.data.limitations} />
              <div className="metric-grid">
                <MetricCard label="Anomaly candidates" value={formatInteger(anomalies.data.anomalies.length)} caption="IQR rule, no observation altered" icon={AlertTriangle} />
                <MetricCard label="Routes examined" value={formatInteger(anomalies.data.routes_examined)} caption="Within selected scope" icon={Activity} />
                <MetricCard label="Points examined" value={formatInteger(anomalies.data.points_examined)} caption="Observed daily values" icon={CalendarDays} />
                <MetricCard label="IQR multiplier" value={formatDecimal(anomalies.data.iqr_multiplier)} caption={anomalies.data.method} icon={TrendingUp} />
              </div>
              <DashboardPanel title="Anomaly candidates" description="Observed daily values outside the documented IQR bounds" icon={AlertTriangle} className="route-table-panel">
                <DashboardTable
                  label="EDA anomaly candidates"
                  columns={[
                    { id: 'route', label: 'Route', render: (row) => row.route },
                    { id: 'date', label: 'Date', render: (row) => formatDate(row.date) ?? row.date },
                    { id: 'value', label: 'Value', numeric: true, render: (row) => formatDecimal(row.value) ?? '—' },
                    { id: 'direction', label: 'Direction', render: (row) => <StatusPill status={row.direction} /> },
                    { id: 'bounds', label: 'Bounds', render: (row) => `${formatDecimal(row.lower_bound) ?? '—'} – ${formatDecimal(row.upper_bound) ?? '—'}` },
                    { id: 'reason', label: 'Reason', render: (row) => row.reason },
                  ]}
                  rows={anomalies.data.anomalies}
                  getRowId={(row) => `${row.route}-${row.date}`}
                  empty={<div className="px-3 py-4 text-xs text-muted-foreground">No anomaly candidates for this selection.</div>}
                />
              </DashboardPanel>
            </>
          ) : null}
        </>
      ) : null}

      {tab === 'correlations' ? (
        <>
          {correlations.error ? <ErrorState error={correlations.error} onRetry={correlations.reload} /> : null}
          {correlations.loading && !correlations.data ? <LoadingState label="Loading route correlations…" /> : null}
          {correlations.data ? (
            <>
              <MetaStrip meta={correlations.data.meta} />
              <Limitations items={correlations.data.limitations} />
              <DashboardPanel title="Route-pair correlations" description={`Pearson r from aligned observations · minimum ${formatInteger(correlations.data.min_observations)} days`} icon={GitBranch} className="route-table-panel">
                <DashboardTable
                  label="EDA route correlations"
                  columns={[
                    { id: 'pair', label: 'Routes', render: (row) => `${row.route_a} / ${row.route_b}` },
                    { id: 'r', label: 'Pearson r', numeric: true, render: (row) => formatDecimal(row.pearson_r, 3) ?? '—' },
                    { id: 'days', label: 'Aligned days', numeric: true, render: (row) => formatInteger(row.aligned_days) ?? '—' },
                    { id: 'status', label: 'Status', render: (row) => <StatusPill status={row.status} /> },
                    { id: 'reason', label: 'Reason', render: (row) => row.reason ?? '—' },
                  ]}
                  rows={correlations.data.correlations}
                  getRowId={(row) => `${row.route_a}-${row.route_b}`}
                  empty={<div className="px-3 py-4 text-xs text-muted-foreground">No route pairs had enough aligned observations.</div>}
                />
              </DashboardPanel>
            </>
          ) : null}
        </>
      ) : null}
    </>
  )
}
