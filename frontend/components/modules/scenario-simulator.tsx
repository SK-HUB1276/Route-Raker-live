'use client'

import { CalendarDays, FlaskConical, Info, SlidersHorizontal } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'

import { DashboardPanel, DashboardTable, MetricCard } from '@/components/dashboard-widgets'
import {
  ControlBar, DateControl, ErrorState, InfoList, JsonBlock, Limitations, LoadingState,
  MetaStrip, NumberControl, SelectControl, StatusPill, TextControl, ToggleGroup,
} from '@/components/module-ui'
import type { ControlOption } from '@/components/module-ui'
import { Button } from '@/components/ui/button'
import { asRecord } from '@/lib/routeranker/client'
import { formatDecimal, formatInteger, formatWindow } from '@/lib/routeranker/format'
import { useApiMutation, useApiQuery, useRouteOptions } from '@/lib/routeranker/hooks'
import type { ForecastSupportResponse, Metric, ModelProvenanceResponse, ScenarioWithForecastResponse } from '@/lib/routeranker/types'

const adjustmentOptions: ControlOption[] = [
  { value: 'multiplier', label: 'Frequency multiplier' },
  { value: 'delta', label: 'Trip delta' },
]
const metricOptions: ControlOption[] = [
  { value: 'avg_daily_rides', label: 'Avg. daily rides' },
  { value: 'total_rides', label: 'Total rides' },
]

export function ScenarioSimulator() {
  const routeOptions = useRouteOptions()
  const provenance = useApiQuery<ModelProvenanceResponse>('/forecast/model/provenance')
  const [route, setRoute] = useState('')
  const [adjustment, setAdjustment] = useState<'multiplier' | 'delta'>('multiplier')
  const [multiplier, setMultiplier] = useState('1.25')
  const [tripDelta, setTripDelta] = useState('1')
  const [minTrips, setMinTrips] = useState('')
  const [maxTrips, setMaxTrips] = useState('')
  const [metric, setMetric] = useState<Metric>('avg_daily_rides')
  const [startDate, setStartDate] = useState('')
  const [endDate, setEndDate] = useState('')
  const [forecastDate, setForecastDate] = useState('')

  useEffect(() => {
    if (!route && routeOptions.routes.length) setRoute(routeOptions.routes[0])
  }, [routeOptions.routes, route])
  useEffect(() => {
    if (!forecastDate && provenance.data?.serving_window.end) setForecastDate(provenance.data.serving_window.end)
  }, [provenance.data, forecastDate])

  const support = useApiQuery<ForecastSupportResponse>(
    '/forecast/support',
    { target_date: forecastDate || undefined, horizon: 1 },
    Boolean(forecastDate),
  )
  const scenario = useApiMutation<ScenarioWithForecastResponse>('/optimization/scenarios/with-forecast')

  const body = useMemo(() => ({
    dataset: 'frozen_raw',
    metric,
    route,
    start_date: startDate || null,
    end_date: endDate || null,
    date: null,
    frequency_multiplier: adjustment === 'multiplier' ? Number(multiplier) : null,
    trip_delta: adjustment === 'delta' ? Number(tripDelta) : null,
    min_scheduled_trips: minTrips ? Number(minTrips) : null,
    max_scheduled_trips: maxTrips ? Number(maxTrips) : null,
    forecast_date: forecastDate,
    horizon: 1 as const,
  }), [metric, route, startDate, endDate, adjustment, multiplier, tripDelta, minTrips, maxTrips, forecastDate])

  const submit = () => void scenario.run(body)
  const forecastRecord = asRecord(scenario.data?.forecast)
  const forecastStatus = typeof forecastRecord.status === 'string' ? forecastRecord.status : null

  return (
    <>
      <div className="module-notice" role="note">
        <FlaskConical className="size-4" aria-hidden="true" />
        <div>
          <strong>Hypothetical service scenario</strong>
          <p>The scenario changes verified scheduled trips and service hours only. It does not estimate ridership, capacity, delay, or an operational result. The forecast is a separately labelled one-day-ahead prediction.</p>
        </div>
      </div>

      <DashboardPanel title="Scenario inputs" description="Choose a real CTA route, a hypothetical schedule change, and a supported forecast date." icon={SlidersHorizontal}>
        <ControlBar>
          <label className="control-field">
            <span>Route</span>
            <select className="control-input" value={route} onChange={(event) => setRoute(event.target.value)}>
              <option value="">Select route</option>
              {routeOptions.routes.map((item) => <option key={item} value={item}>{item}</option>)}
            </select>
          </label>
          <ToggleGroup label="Adjustment" value={adjustment} options={adjustmentOptions} onChange={(value) => setAdjustment(value as 'multiplier' | 'delta')} />
          {adjustment === 'multiplier' ? (
            <NumberControl label="Frequency multiplier" value={multiplier} onChange={setMultiplier} min={0.1} max={10} step={0.05} />
          ) : (
            <NumberControl label="Trip delta" value={tripDelta} onChange={setTripDelta} min={-50} max={50} />
          )}
          <NumberControl label="Min scheduled trips" value={minTrips} onChange={setMinTrips} min={0} placeholder="Any" />
          <NumberControl label="Max scheduled trips" value={maxTrips} onChange={setMaxTrips} min={0} placeholder="Any" />
          <SelectControl label="Metric" value={metric} options={metricOptions} onChange={(value) => setMetric(value as Metric)} />
          <DateControl label="Scenario start" value={startDate} onChange={setStartDate} />
          <DateControl label="Scenario end" value={endDate} onChange={setEndDate} />
          <DateControl label="Forecast date" value={forecastDate} onChange={setForecastDate} />
          <Button type="button" size="sm" onClick={submit} disabled={!route || !forecastDate || scenario.loading}>
            {scenario.loading ? 'Running…' : 'Run scenario + forecast'}
          </Button>
        </ControlBar>
        {routeOptions.error ? <ErrorState error={routeOptions.error} onRetry={routeOptions.reload} /> : null}
        {provenance.error ? <ErrorState error={provenance.error} onRetry={provenance.reload} /> : null}
      </DashboardPanel>

      <DashboardPanel title="Forecast date support" description="Horizon is fixed at one day ahead; no other horizon is validated." icon={CalendarDays}>
        {support.loading ? <LoadingState label="Checking forecast support…" /> : null}
        {support.error ? <ErrorState error={support.error} onRetry={support.reload} /> : null}
        {support.data ? (
          <InfoList items={[
            { label: 'Target date', value: support.data.target_date },
            { label: 'Supported', value: <StatusPill status={support.data.supported ? 'supported' : 'unavailable'} /> },
            { label: 'Serving window', value: formatWindow(support.data.serving_window.start, support.data.serving_window.end) },
            { label: 'Reason', value: support.data.reason ?? 'None' },
            { label: 'Model', value: support.data.model_id },
          ]} />
        ) : null}
      </DashboardPanel>

      {scenario.error ? <ErrorState error={scenario.error} /> : null}
      {scenario.loading ? <LoadingState label="Running hypothetical scenario…" /> : null}

      {scenario.data ? (
        <>
          <MetaStrip meta={scenario.data.scenario.meta} />
          <Limitations items={scenario.data.scenario.limitations} title="Scenario limitations" />
          <div className="metric-grid">
            <MetricCard label="Scenario route" value={scenario.data.scenario.route} caption={scenario.data.scenario.status.replaceAll('_', ' ')} icon={SlidersHorizontal} />
            <MetricCard label="Baseline trips/day" value={formatDecimal(scenario.data.scenario.baseline.scheduled_trips)} caption="Verified scheduled service" icon={CalendarDays} />
            <MetricCard label="Proposed trips/day" value={formatDecimal(scenario.data.scenario.proposed.scheduled_trips)} caption="Hypothetical only" icon={SlidersHorizontal} />
            <MetricCard label="Trip change" value={formatDecimal(scenario.data.scenario.change.scheduled_trips_pct)} caption="Percent change in scheduled trips" icon={FlaskConical} />
          </div>

          <DashboardPanel title="Scenario metrics" description={`Window ${formatWindow(scenario.data.scenario.window.start, scenario.data.scenario.window.end)}`} icon={SlidersHorizontal}>
            <DashboardTable
              label="Scenario scheduled-service metrics"
              columns={[
                { id: 'metric', label: 'Metric', render: (row) => row.label },
                { id: 'baseline', label: 'Baseline', numeric: true, render: (row) => formatDecimal(row.baseline) ?? '—' },
                { id: 'proposed', label: 'Proposed', numeric: true, render: (row) => formatDecimal(row.proposed) ?? '—' },
                { id: 'change', label: 'Change', numeric: true, render: (row) => row.change === null ? '—' : formatDecimal(row.change, 2) },
              ]}
              rows={[
                { id: 'trips', label: 'Scheduled trips', baseline: scenario.data.scenario.baseline.scheduled_trips, proposed: scenario.data.scenario.proposed.scheduled_trips, change: scenario.data.scenario.change.scheduled_trips_abs },
                { id: 'hours', label: 'Scheduled service hours', baseline: scenario.data.scenario.baseline.scheduled_service_hours, proposed: scenario.data.scenario.proposed.scheduled_service_hours, change: scenario.data.scenario.change.scheduled_service_hours_abs },
              ]}
              getRowId={(row) => row.id}
              empty={<div className="px-3 py-4 text-xs text-muted-foreground">No scenario metrics returned.</div>}
            />
            {scenario.data.scenario.unavailable_estimates.length ? (
              <Limitations items={scenario.data.scenario.unavailable_estimates} title="Unavailable estimates" />
            ) : null}
          </DashboardPanel>

          <DashboardPanel title="Separate forecast" description="Prediction role: not observed ridership and not a scenario outcome." icon={FlaskConical}>
            <InfoList items={[
              { label: 'Prediction role', value: <StatusPill status={scenario.data.prediction_role} /> },
              { label: 'Forecast status', value: <StatusPill status={forecastStatus} /> },
              { label: 'Route', value: typeof forecastRecord.route === 'string' ? forecastRecord.route : scenario.data.scenario.route },
              { label: 'Target date', value: typeof forecastRecord.target_date === 'string' ? forecastRecord.target_date : forecastDate },
              { label: 'Predicted demand', value: typeof forecastRecord.predicted_demand === 'number' ? formatDecimal(forecastRecord.predicted_demand) : '—' },
            ]} />
            {typeof forecastRecord.message === 'string' ? <p className="text-xs text-muted-foreground">{forecastRecord.message}</p> : null}
            <Limitations items={scenario.data.interpretation} title="Interpretation" />
            <JsonBlock value={scenario.data.forecast} label="Forecast response" />
          </DashboardPanel>
        </>
      ) : null}
    </>
  )
}
