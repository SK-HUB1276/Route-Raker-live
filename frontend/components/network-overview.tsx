'use client'

import { Activity, ArrowUpRight, Clock3, Database, List, PieChart, Route, Users, Zap } from 'lucide-react'
import Link from 'next/link'
import { useMemo, useState } from 'react'

import { DashboardEmpty, DashboardPanel, DashboardTable, MetricCard, PeriodFilter } from '@/components/dashboard-widgets'
import { HorizontalBarPlot, LinePlot } from '@/components/module-charts'
import { ErrorState, Limitations, LoadingState, MetaStrip } from '@/components/module-ui'
import { PageHero } from '@/components/page-hero'
import { buttonVariants } from '@/components/ui/button'
import { useApiQuery } from '@/lib/routeranker/hooks'
import { formatCompact, formatDecimal, formatInteger, formatPercent, shiftIsoDate } from '@/lib/routeranker/format'
import type { NetworkContributionResponse, NetworkSummaryResponse, RouteRankingResponse, RoutesResponse, TemporalSeriesResponse } from '@/lib/routeranker/types'
import { cn } from '@/lib/utils'

const periods = [
  { label: 'Latest 7 observed days', value: '7d' },
  { label: 'Latest 30 observed days', value: '30d' },
  { label: 'Latest 90 observed days', value: '90d' },
] satisfies { label: string; value: string }[]

type OverviewRow = {
  id: string
  route: string
  observedDays: number
  boardings: number | null
  avgDaily: number
  coverage: number
}

const showValue = (value: string | null) => value ?? <><span aria-hidden="true">&mdash;</span><span className="sr-only">Not available</span></>

const routeColumns = [
  { id: 'route', label: 'Route', render: (row: OverviewRow) => row.route },
  { id: 'days', label: 'Observed days', numeric: true, render: (row: OverviewRow) => showValue(formatInteger(row.observedDays)) },
  { id: 'boardings', label: 'Boardings', numeric: true, render: (row: OverviewRow) => showValue(formatInteger(row.boardings)) },
  { id: 'avg', label: 'Avg. daily rides', numeric: true, render: (row: OverviewRow) => showValue(formatDecimal(row.avgDaily)) },
  { id: 'coverage', label: 'Coverage', numeric: true, render: (row: OverviewRow) => showValue(formatPercent(row.coverage * 100, 0)) },
]

function ConnectionNotice({ error, loading }: { error?: string | null; loading?: boolean }) {
  const title = error ? 'Backend data unavailable' : loading ? 'Connecting to backend data' : 'Connected to published CTA data'
  const description = error
    ? error
    : loading
      ? 'Loading network provenance and coverage from the RouteRanker API.'
      : 'Ridership comes from published daily CTA observations. Service hours and on-time performance are not published in this dataset.'
  return (
    <div className="data-notice" role="note">
      <span className="notice-icon" aria-hidden="true"><Database className="size-4" /></span>
      <div className="notice-copy">
        <strong className="block text-[0.77rem] font-semibold leading-tight">{title}</strong>
        <p className="mt-0.5 text-[0.72rem] leading-relaxed text-muted-foreground">{description}</p>
      </div>
      <Link href="/data-and-coverage" className={cn(buttonVariants({ variant: 'outline', size: 'sm' }), 'notice-link')}>
        Data &amp; Coverage <ArrowUpRight data-icon="inline-end" aria-hidden="true" />
      </Link>
    </div>
  )
}

export function NetworkOverview() {
  const [period, setPeriod] = useState('30d')
  const periodLabel = periods.find(({ value }) => value === period)?.label ?? periods[0].label

  const summary = useApiQuery<NetworkSummaryResponse>('/analytics/network/summary')
  const coverageEnd = summary.data?.meta.coverage_end ?? summary.data?.latest_date ?? ''
  const days = period === '7d' ? 7 : period === '90d' ? 90 : 30
  const coverageStart = useMemo(() => (coverageEnd ? shiftIsoDate(coverageEnd, -(days - 1)) : ''), [coverageEnd, days])
  const enabled = Boolean(coverageEnd)

  const shared = useMemo(() => ({
    dataset: 'frozen_raw' as const,
    start_date: coverageStart || undefined,
    end_date: coverageEnd || undefined,
  }), [coverageStart, coverageEnd])

  const trends = useApiQuery<TemporalSeriesResponse>('/analytics/network/trends', shared, enabled)
  const contribution = useApiQuery<NetworkContributionResponse>('/analytics/network/contribution', { ...shared, limit: 6 }, enabled)
  const ranking = useApiQuery<RouteRankingResponse>('/analytics/routes/ranking', {
    ...shared, metric: 'avg_daily_rides', direction: 'desc', limit: 8,
  }, enabled)
  const routeDetails = useApiQuery<RoutesResponse>('/analytics/routes', shared, enabled)

  const ridership = useMemo(() => {
    const points = trends.data?.series ?? []
    const networkOnly = points.filter((point) => point.route === null)
    return (networkOnly.length ? networkOnly : points).map((point) => ({ date: point.period_start, riders: point.rides }))
  }, [trends.data])

  const contributions = useMemo(
    () => (contribution.data?.contributions ?? []).map((item) => ({ label: item.route, route: item.route, share_pct: item.share_pct })),
    [contribution.data],
  )

  const routes = useMemo<OverviewRow[]>(() => {
    const byRoute = new Map((routeDetails.data?.routes ?? []).map((item) => [item.route, item]))
    return (ranking.data?.ranked ?? []).map((item) => {
      const detail = byRoute.get(item.route)
      return {
        id: item.route,
        route: item.route,
        observedDays: item.observed_days,
        boardings: detail?.total_rides ?? null,
        avgDaily: item.value,
        coverage: item.coverage_fraction,
      }
    })
  }, [ranking.data, routeDetails.data])

  const metrics = {
    activeRoutes: summary.data?.route_count ?? null,
    boardings: summary.data?.network_total_rides ?? null,
    onTimePercent: null,
    ridersPerServiceHour: null,
  }

  return (
    <>
      <PageHero
        icon={Activity}
        eyebrow="Transit network"
        title="Network Overview"
        description="Monitor ridership and route contribution across the published CTA bus network."
      />
      <ConnectionNotice error={summary.error} loading={summary.loading && !summary.data} />

      {summary.data ? <MetaStrip meta={summary.data.meta} /> : null}
      {summary.error ? <ErrorState error={summary.error} onRetry={summary.reload} /> : null}
      {summary.loading && !summary.data ? <LoadingState label="Loading network summary…" /> : null}
      {summary.data ? <Limitations items={summary.data.meta.limitations} /> : null}

      <section aria-labelledby="metrics-title" className="metric-section">
        <div className="section-heading">
          <h2 id="metrics-title">Key metrics</h2>
          <PeriodFilter value={period} options={periods} onChange={setPeriod} />
        </div>
        <div className="metric-grid">
          <MetricCard label="Active routes" value={formatInteger(metrics.activeRoutes)} caption="Observed CTA routes in window" icon={Route} />
          <MetricCard label="Total ridership" value={formatCompact(metrics.boardings)} caption="Published daily CTA rides" icon={Users} />
          <MetricCard label="On-time performance" value={null} caption="Not published in CTA ridership data" icon={Clock3} />
          <MetricCard label="Avg. productivity" value={null} caption="Service hours unavailable in this dataset" icon={Zap} />
        </div>
      </section>

      <div className="overview-charts">
        <DashboardPanel
          title="Ridership trend"
          description={`Published daily CTA rides · ${periodLabel.toLowerCase()}`}
          icon={Activity}
        >
          {trends.error ? <ErrorState error={trends.error} onRetry={trends.reload} /> : null}
          {trends.loading && !trends.data ? <LoadingState label="Loading ridership trend…" /> : null}
          {trends.data ? <LinePlot data={ridership} valueKey="riders" name="Boardings" /> : null}
        </DashboardPanel>
        <DashboardPanel title="Route contribution" description="Share of observed rides by route" icon={PieChart}>
          {contribution.error ? <ErrorState error={contribution.error} onRetry={contribution.reload} /> : null}
          {contribution.loading && !contribution.data ? <LoadingState label="Loading route contribution…" /> : null}
          {contribution.data ? (
            <HorizontalBarPlot data={contributions} labelKey="label" valueKey="share_pct" name="Share %" emptyTitle="No contribution data" />
          ) : null}
        </DashboardPanel>
      </div>

      <DashboardPanel title="Route performance" description={`Observed ridership by route · ${periodLabel.toLowerCase()}`} icon={List} className="route-table-panel">
        {ranking.error ? <ErrorState error={ranking.error} onRetry={ranking.reload} /> : null}
        {routeDetails.error ? <ErrorState error={routeDetails.error} onRetry={routeDetails.reload} /> : null}
        {ranking.loading && !ranking.data ? <LoadingState label="Loading route ranking…" /> : null}
        {routeDetails.loading && !routeDetails.data ? <LoadingState label="Loading route totals…" /> : null}
        {ranking.data && routeDetails.data ? (
          <DashboardTable
            label="Route performance"
            columns={routeColumns}
            rows={routes}
            getRowId={(row) => row.id}
            empty={<DashboardEmpty icon={Route} title="No route performance data" description="The backend returned no ranked routes for this window." />}
          />
        ) : null}
      </DashboardPanel>
    </>
  )
}
