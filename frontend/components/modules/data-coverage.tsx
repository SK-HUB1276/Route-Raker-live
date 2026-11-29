'use client'

import { CalendarDays, Database, HardDriveDownload, ShieldCheck, Table2 } from 'lucide-react'

import { DashboardPanel, DashboardTable, MetricCard } from '@/components/dashboard-widgets'
import {
  ErrorState, InfoList, JsonBlock, Limitations, LoadingState, MetaStrip, StatusPill,
} from '@/components/module-ui'
import { formatDate, formatDateTime, formatInteger, formatPercent, formatWindow } from '@/lib/routeranker/format'
import { useApiQuery } from '@/lib/routeranker/hooks'
import type { DataCoverageResponse, QualityReportResponse, RidershipLatestResponse } from '@/lib/routeranker/types'

export function DataCoverage() {
  const coverage = useApiQuery<DataCoverageResponse>('/data-coverage')
  const quality = useApiQuery<QualityReportResponse>('/analytics/quality/report', { dataset: 'frozen_raw' })
  const latest = useApiQuery<RidershipLatestResponse>('/ridership/latest')

  const summary = quality.data?.summary
  const verifiedArtifacts = (coverage.data?.artifacts ?? []).filter((artifact) => artifact.hash_matches === true).length

  return (
    <>
      {coverage.error ? <ErrorState error={coverage.error} onRetry={coverage.reload} /> : null}
      {quality.error ? <ErrorState error={quality.error} onRetry={quality.reload} /> : null}
      {latest.error ? <ErrorState error={latest.error} onRetry={latest.reload} /> : null}
      {(coverage.loading || quality.loading || latest.loading) && !coverage.data ? <LoadingState label="Loading coverage and quality diagnostics…" /> : null}

      {coverage.data ? (
        <>
          <div className="metric-grid">
            <MetricCard label="Frozen window" value={formatWindow(coverage.data.frozen_window?.start, coverage.data.frozen_window?.end)} caption="Approved CTA observation scope" icon={CalendarDays} />
            <MetricCard label="Datasets" value={formatInteger(coverage.data.datasets.length)} caption="Approved ridership inventory" icon={Database} />
            <MetricCard label="Verified artifacts" value={`${formatInteger(verifiedArtifacts)} / ${formatInteger(coverage.data.artifacts.length)}`} caption="Hash matches from backend" icon={ShieldCheck} />
            <MetricCard label="Known routes" value={formatInteger(coverage.data.route_catalog.known_route_count)} caption="Frozen P2 route catalog" icon={Table2} />
          </div>
          <Limitations items={coverage.data.limitations} />
          <Limitations items={coverage.data.diagnostics} title="Diagnostics" />

          <DashboardPanel title="Dataset inventory" description="Frozen and provisional ridership sources reported by the backend" icon={Database} className="route-table-panel">
            <DashboardTable
              label="Dataset coverage inventory"
              columns={[
                { id: 'dataset', label: 'Dataset', render: (row) => row.dataset },
                { id: 'status', label: 'Status', render: (row) => <StatusPill status={row.status} /> },
                { id: 'window', label: 'Coverage', render: (row) => formatWindow(row.coverage_start, row.coverage_end) },
                { id: 'days', label: 'Route-days', numeric: true, render: (row) => formatInteger(row.observed_route_days) ?? '—' },
                { id: 'routes', label: 'Routes', numeric: true, render: (row) => formatInteger(row.route_count) ?? '—' },
                { id: 'hash', label: 'Source hash', render: (row) => row.source_hash ? `${row.source_hash.slice(0, 12)}…` : '—' },
                { id: 'reason', label: 'Reason', render: (row) => row.reason ?? '—' },
              ]}
              rows={coverage.data.datasets}
              getRowId={(row) => row.dataset}
              empty={<div className="px-3 py-4 text-xs text-muted-foreground">No dataset inventory returned.</div>}
            />
          </DashboardPanel>

          <DashboardPanel title="Frozen artifacts" description="Presence and SHA-256 verification of approved artifacts" icon={HardDriveDownload} className="route-table-panel">
            <DashboardTable
              label="Frozen artifact verification"
              columns={[
                { id: 'role', label: 'Role', render: (row) => row.role },
                { id: 'file', label: 'File', render: (row) => row.filename },
                { id: 'present', label: 'Present', render: (row) => <StatusPill status={row.present ? 'available' : 'missing'} /> },
                { id: 'hash', label: 'Hash match', render: (row) => <StatusPill status={row.hash_matches === null ? 'unknown' : (row.hash_matches ? 'verified' : 'mismatch')} /> },
                { id: 'bytes', label: 'Size', numeric: true, render: (row) => formatInteger(row.size_bytes) ?? '—' },
              ]}
              rows={coverage.data.artifacts}
              getRowId={(row) => `${row.role}-${row.filename}`}
              empty={<div className="px-3 py-4 text-xs text-muted-foreground">No artifacts reported.</div>}
            />
          </DashboardPanel>

          <DashboardPanel title="Route catalog" description="Known-route provenance from frozen P2 training rows" icon={Table2}>
            <InfoList items={[
              { label: 'Status', value: <StatusPill status={coverage.data.route_catalog.status} /> },
              { label: 'Source', value: coverage.data.route_catalog.source },
              { label: 'Known routes', value: formatInteger(coverage.data.route_catalog.known_route_count) ?? '—' },
              { label: 'Sample', value: coverage.data.route_catalog.known_routes_sample.join(', ') || '—' },
              { label: 'Reason', value: coverage.data.route_catalog.reason ?? '—' },
            ]} />
            <JsonBlock value={coverage.data.sources} label="Source inventory" />
          </DashboardPanel>
        </>
      ) : null}

      {quality.data ? (
        <>
          <MetaStrip meta={quality.data.meta} />
          <div className="metric-grid">
            <MetricCard label="Coverage" value={formatPercent(summary?.coverage_fraction === undefined ? null : summary.coverage_fraction * 100, 1)} caption="Observed route-day coverage" icon={Database} />
            <MetricCard label="Observed route-days" value={formatInteger(summary?.observed_route_days)} caption={`of ${formatInteger(summary?.expected_route_days) ?? '—'} expected`} icon={CalendarDays} />
            <MetricCard label="Missing route-days" value={formatInteger(summary?.missing_route_day_count)} caption="Not zero-filled" icon={Table2} />
            <MetricCard label="Duplicate keys" value={formatInteger(summary?.duplicate_key_count)} caption="Observed route/date duplicates" icon={ShieldCheck} />
          </div>
          <DashboardPanel title="Quality diagnostics" description="Frozen ridership dataset integrity report" icon={ShieldCheck}>
            <InfoList items={[
              { label: 'Missing dates', value: formatInteger(summary?.missing_date_count) ?? '—' },
              { label: 'Missing routes', value: formatInteger(summary?.missing_route_count) ?? '—' },
              { label: 'Zero rides', value: formatInteger(summary?.zero_ride_count) ?? '—' },
              { label: 'Invalid rows', value: formatInteger(summary?.invalid_row_count) ?? '—' },
              { label: 'Source hash', value: quality.data.source_hash },
              { label: 'Freshness', value: <StatusPill status={quality.data.freshness.status} /> },
            ]} />
            <Limitations items={quality.data.meta.limitations} />
          </DashboardPanel>
        </>
      ) : null}

      {latest.data ? (
        <DashboardPanel title="Latest published ridership snapshot" description={`${latest.data.status} · ${formatDateTime(latest.data.fetched_at)}`} icon={Database} className="route-table-panel">
          <InfoList items={[
            { label: 'Source', value: latest.data.source },
            { label: 'Latest service date', value: formatDate(latest.data.latest_service_date) ?? '—' },
            { label: 'Records', value: formatInteger(latest.data.record_count) ?? '—' },
            { label: 'Freshness', value: <StatusPill status={latest.data.freshness.status} /> },
          ]} />
          <DashboardTable
            label="Latest published daily CTA ridership"
            columns={[
              { id: 'route', label: 'Route', render: (row) => row.route },
              { id: 'date', label: 'Service date', render: (row) => formatDate(row.date) ?? row.date },
              { id: 'daytype', label: 'Day type', render: (row) => row.daytype },
              { id: 'rides', label: 'Rides', numeric: true, render: (row) => formatInteger(row.rides) ?? '—' },
            ]}
            rows={latest.data.records.slice(0, 15)}
            getRowId={(row) => `${row.route}-${row.date}`}
            empty={<div className="px-3 py-4 text-xs text-muted-foreground">No published ridership records returned.</div>}
          />
        </DashboardPanel>
      ) : null}
    </>
  )
}
