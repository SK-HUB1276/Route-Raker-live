'use client'

import { Activity, CalendarDays, Database, Route as RouteIcon, ShieldCheck } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'

import { DashboardPanel, DashboardTable, MetricCard } from '@/components/dashboard-widgets'
import { MultiLinePlot } from '@/components/module-charts'
import {
  ControlBar, DateControl, ErrorState, InfoList, Limitations, LoadingState,
  MetaStrip, NumberControl, SelectControl, StatusPill, ToggleGroup,
} from '@/components/module-ui'
import type { ControlOption } from '@/components/module-ui'
import { formatDate, formatDecimal, formatInteger, formatPercent, formatWindow } from '@/lib/routeranker/format'
import { useApiQuery, useRouteOptions } from '@/lib/routeranker/hooks'
import type { ActualPredictedResponse, ModelCoverageResponse, ModelMetricsResponse, ModelProvenanceResponse, Split } from '@/lib/routeranker/types'

const splitOptions: ControlOption[] = [
  { value: 'validation', label: 'Validation' },
  { value: 'test', label: 'Test' },
]

export function ModelPerformance() {
  const routeOptions = useRouteOptions()
  const [split, setSplit] = useState<Split>('test')
  const [route, setRoute] = useState('')
  const [startDate, setStartDate] = useState('')
  const [endDate, setEndDate] = useState('')
  const [limit, setLimit] = useState('100')

  useEffect(() => {
    if (!route && routeOptions.routes.length) setRoute(routeOptions.routes[0])
  }, [routeOptions.routes, route])

  const provenance = useApiQuery<ModelProvenanceResponse>('/forecast/model/provenance')
  const metrics = useApiQuery<ModelMetricsResponse>('/forecast/model/metrics', { split })
  const coverage = useApiQuery<ModelCoverageResponse>('/forecast/model/coverage', { split })
  const actual = useApiQuery<ActualPredictedResponse>('/forecast/model/actual-vs-predicted', {
    split, route, start_date: startDate || undefined, end_date: endDate || undefined,
    limit: Math.max(1, Math.min(500, Number(limit) || 100)),
  }, Boolean(route))

  const chartData = useMemo(() => (actual.data?.rows ?? []).map((row) => ({
    date: row.date,
    actual: row.actual_rides,
    predicted: row.predicted_demand,
  })), [actual.data])

  const series = useMemo(() => [
    { key: 'actual', label: 'Observed rides' },
    { key: 'predicted', label: 'Frozen model prediction' },
  ], [])

  return (
    <>
      <div className="module-notice" role="note">
        <ShieldCheck className="size-4" aria-hidden="true" />
        <div>
          <strong>Frozen p2_rf_demand evidence</strong>
          <p>Metrics and predictions come from the selected frozen model only. Horizon is fixed at one day ahead; withheld rows stay withheld and are never treated as zero.</p>
        </div>
      </div>

      <DashboardPanel title="Model controls" description="Inspect frozen validation or test evidence for one real CTA route." icon={Activity}>
        <ControlBar>
          <ToggleGroup label="Split" value={split} options={splitOptions} onChange={(value) => setSplit(value as Split)} />
          <label className="control-field">
            <span>Route</span>
            <select className="control-input" value={route} onChange={(event) => setRoute(event.target.value)}>
              <option value="">Select route</option>
              {routeOptions.routes.map((item) => <option key={item} value={item}>{item}</option>)}
            </select>
          </label>
          <DateControl label="Start date" value={startDate} onChange={setStartDate} />
          <DateControl label="End date" value={endDate} onChange={setEndDate} />
          <NumberControl label="Row limit" value={limit} onChange={setLimit} min={1} max={500} />
        </ControlBar>
        {routeOptions.error ? <ErrorState error={routeOptions.error} onRetry={routeOptions.reload} /> : null}
      </DashboardPanel>

      {metrics.error ? <ErrorState error={metrics.error} onRetry={metrics.reload} /> : null}
      {coverage.error ? <ErrorState error={coverage.error} onRetry={coverage.reload} /> : null}
      {actual.error ? <ErrorState error={actual.error} onRetry={actual.reload} /> : null}
      {provenance.error ? <ErrorState error={provenance.error} onRetry={provenance.reload} /> : null}
      {(metrics.loading || coverage.loading || actual.loading) && !metrics.data ? <LoadingState label="Loading frozen model evidence…" /> : null}

      {metrics.data ? (
        <>
          <div className="metric-grid">
            <MetricCard label="MAE" value={formatDecimal(metrics.data.mae)} caption={`${metrics.data.split} split`} icon={Activity} />
            <MetricCard label="RMSE" value={formatDecimal(metrics.data.rmse)} caption={`${formatInteger(metrics.data.scored_rows)} scored rows`} icon={Activity} />
            <MetricCard label="WAPE" value={formatPercent(metrics.data.wape_percent)} caption={metrics.data.wape_valid ? 'Weighted absolute percentage error' : (metrics.data.wape_invalid_reason ?? 'Not valid')} icon={Database} />
            <MetricCard label="Withheld" value={formatPercent(metrics.data.withheld_fraction * 100)} caption={`${formatInteger(metrics.data.withheld_rows)} withheld rows`} icon={ShieldCheck} />
          </div>

          <DashboardPanel title="Overall metrics" description={`${metrics.data.model_id} · ${metrics.data.policy} · ${metrics.data.family}`} icon={Activity}>
            <InfoList items={[
              { label: 'Split', value: <StatusPill status={metrics.data.split} /> },
              { label: 'Target rows', value: formatInteger(metrics.data.target_rows) ?? '—' },
              { label: 'Scored rows', value: formatInteger(metrics.data.scored_rows) ?? '—' },
              { label: 'Withheld rows', value: formatInteger(metrics.data.withheld_rows) ?? '—' },
              { label: 'Withheld reasons', value: metrics.data.withheld_reasons || 'None' },
              { label: 'Contract', value: metrics.data.provenance.contract_version },
              { label: 'Serving window', value: formatWindow(metrics.data.provenance.serving_window.start, metrics.data.provenance.serving_window.end) },
              { label: 'Model SHA-256', value: metrics.data.provenance.model_sha256 },
            ]} />
            <Limitations items={metrics.data.provenance.limitations} />
          </DashboardPanel>
        </>
      ) : null}

      {coverage.data ? (
        <DashboardPanel title="Prediction coverage" description={`Route availability in the ${coverage.data.split} split`} icon={RouteIcon} className="route-table-panel">
          <div className="metric-grid mb-3">
            <MetricCard label="Target routes" value={formatInteger(coverage.data.target_routes)} caption="Expected routes" icon={RouteIcon} />
            <MetricCard label="Complete" value={formatInteger(coverage.data.complete_routes)} caption="All rows scored" icon={ShieldCheck} />
            <MetricCard label="Partial" value={formatInteger(coverage.data.partial_routes)} caption="Some rows withheld" icon={Activity} />
            <MetricCard label="Unavailable" value={formatInteger(coverage.data.unavailable_routes)} caption="No scored rows" icon={Database} />
          </div>
          <DashboardTable
            label="Model prediction coverage"
            columns={[
              { id: 'route', label: 'Route', render: (row) => row.route },
              { id: 'availability', label: 'Availability', render: (row) => <StatusPill status={row.availability} /> },
              { id: 'target', label: 'Target rows', numeric: true, render: (row) => formatInteger(row.target_rows) ?? '—' },
              { id: 'scored', label: 'Scored', numeric: true, render: (row) => formatInteger(row.scored_rows) ?? '—' },
              { id: 'withheld', label: 'Withheld', numeric: true, render: (row) => formatInteger(row.withheld_rows) ?? '—' },
              { id: 'reason', label: 'Reason', render: (row) => row.withheld_reasons || '—' },
            ]}
            rows={coverage.data.routes}
            getRowId={(row) => row.route}
            empty={<div className="px-3 py-4 text-xs text-muted-foreground">No coverage rows returned.</div>}
          />
        </DashboardPanel>
      ) : null}

      {actual.data ? (
        <>
          <DashboardPanel title="Actual vs predicted" description={`${actual.data.route} · ${formatWindow(actual.data.window.start, actual.data.window.end)}`} icon={CalendarDays}>
            <MultiLinePlot data={chartData} series={series} emptyTitle="No actual/predicted rows" />
            {actual.data.truncated ? (
              <p className="text-[0.7rem] text-muted-foreground">
                Showing {formatInteger(actual.data.row_count)} of {formatInteger(actual.data.total_matching_rows)} matching rows.
              </p>
            ) : null}
          </DashboardPanel>
          <DashboardPanel title="Prediction rows" description="Withheld predictions remain null" icon={Database} className="route-table-panel">
            <DashboardTable
              label="Actual and predicted rows"
              columns={[
                { id: 'date', label: 'Date', render: (row) => formatDate(row.date) ?? row.date },
                { id: 'actual', label: 'Observed rides', numeric: true, render: (row) => formatDecimal(row.actual_rides) ?? '—' },
                { id: 'predicted', label: 'Predicted demand', numeric: true, render: (row) => row.predicted_demand === null ? 'Withheld' : formatDecimal(row.predicted_demand) },
                { id: 'eligible', label: 'Eligible', render: (row) => <StatusPill status={row.eligible ? 'eligible' : 'withheld'} /> },
                { id: 'reason', label: 'Withhold reason', render: (row) => row.withhold_reason ?? '—' },
              ]}
              rows={actual.data.rows}
              getRowId={(row) => row.date}
              empty={<div className="px-3 py-4 text-xs text-muted-foreground">No rows matched this route and window.</div>}
            />
          </DashboardPanel>
        </>
      ) : null}

      {provenance.data ? (
        <DashboardPanel title="Frozen provenance" description="Model and evidence identity from the backend" icon={ShieldCheck}>
          <InfoList items={[
            { label: 'Selected model', value: provenance.data.selected_model },
            { label: 'Policy', value: provenance.data.selected_policy },
            { label: 'Contract', value: provenance.data.contract_version },
            { label: 'Features', value: formatInteger(provenance.data.feature_names.length) },
            { label: 'Bundle SHA-256', value: provenance.data.bundle_sha256 },
            { label: 'Contract SHA-256', value: provenance.data.contract_sha256 },
            { label: 'Report SHA-256', value: provenance.data.evaluation_report_sha256 },
          ]} />
          <Limitations items={provenance.data.limitations} />
        </DashboardPanel>
      ) : null}
    </>
  )
}
