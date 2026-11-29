'use client'

import { CalendarDays, History, Pause, Play, RotateCcw, SkipBack, SkipForward } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'

import { DashboardPanel, DashboardTable, MetricCard } from '@/components/dashboard-widgets'
import {
  ControlBar, DateControl, ErrorState, Limitations, LoadingState, MetaStrip,
  NumberControl, SelectControl, StatusPill, TextControl, ToggleGroup,
} from '@/components/module-ui'
import type { ControlOption } from '@/components/module-ui'
import { Button } from '@/components/ui/button'
import { formatDate, formatDecimal, formatInteger, formatWindow, shiftIsoDate } from '@/lib/routeranker/format'
import { useApiMutation, useApiQuery, useRouteOptions } from '@/lib/routeranker/hooks'
import type { Metric, ReplayFrame, ReplaySession, ReplayStatistics } from '@/lib/routeranker/types'

const metricOptions: ControlOption[] = [
  { value: 'total_rides', label: 'Total rides' },
  { value: 'avg_daily_rides', label: 'Avg. daily rides' },
]
const speedOptions: ControlOption[] = [
  { value: '0.5', label: '0.5×' },
  { value: '1.0', label: '1×' },
  { value: '2.0', label: '2×' },
  { value: '4.0', label: '4×' },
  { value: '8.0', label: '8×' },
]

export function HistoricalReplay() {
  const options = useRouteOptions()
  const [routeText, setRouteText] = useState('3, 4, 20')
  const [startDate, setStartDate] = useState('')
  const [endDate, setEndDate] = useState('')
  const [metric, setMetric] = useState<Metric>('total_rides')
  const [speed, setSpeed] = useState('1.0')
  const [session, setSession] = useState<ReplaySession | null>(null)

  const routes = useMemo(() => routeText.split(',').map((value) => value.trim()).filter(Boolean).slice(0, 20), [routeText])
  const sessionId = session?.session_id ?? null
  const create = useApiMutation<ReplaySession>('/replay/sessions')
  const control = useApiMutation<ReplaySession>(sessionId ? `/replay/sessions/${sessionId}/control` : null)
  const frame = useApiQuery<ReplayFrame>(sessionId ? `/replay/sessions/${sessionId}/data` : null)
  const stats = useApiQuery<ReplayStatistics>(sessionId ? `/replay/sessions/${sessionId}/statistics` : null)

  const refreshFrame = () => {
    frame.reload()
    stats.reload()
  }

  const sendControl = async (action: 'start' | 'pause' | 'resume' | 'reset' | 'seek' | 'speed' | 'advance', extra: {
    date?: string
    speed?: number
    steps?: number
  } = {}) => {
    const result = await control.run({ action, date: extra.date ?? null, speed: extra.speed ?? null, steps: extra.steps ?? null })
    if (result) {
      setSession(result)
      refreshFrame()
    }
  }

  useEffect(() => {
    if (session?.status !== 'playing' || !sessionId) return
    const timer = window.setInterval(() => {
      void sendControl('advance', { steps: 1, speed: session.speed })
    }, Math.max(600, 1600 / (session.speed || 1)))
    return () => window.clearInterval(timer)
    // sendControl is intentionally excluded; the timer is rebuilt only when playback state changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [session?.status, session?.speed, sessionId])

  const startSession = async () => {
    const result = await create.run({
      dataset: 'frozen_raw',
      date: null,
      start_date: startDate || null,
      end_date: endDate || null,
      routes,
      metric,
      speed: Number(speed) as 0.5 | 1 | 2 | 4 | 8,
    })
    if (result) setSession(result)
  }

  const networkRides = frame.data?.network && typeof frame.data.network.total_rides === 'number'
    ? frame.data.network.total_rides
    : null

  return (
    <>
      <div className="module-notice" role="note">
        <History className="size-4" aria-hidden="true" />
        <div>
          <strong>Frozen daily observations</strong>
          <p>Replay moves through real CTA service dates. Missing dates remain missing and are never filled with zero ridership.</p>
        </div>
      </div>

      <DashboardPanel title="Replay setup" description="Create a process-local replay session from the frozen CTA dataset." icon={CalendarDays}>
        <ControlBar>
          <TextControl label="Routes" value={routeText} onChange={setRouteText} placeholder="3, 4, 20" list="replay-route-catalog" />
          <datalist id="replay-route-catalog">
            {options.routes.map((route) => <option key={route} value={route} />)}
          </datalist>
          <DateControl label="Start date" value={startDate} onChange={setStartDate} />
          <DateControl label="End date" value={endDate} onChange={setEndDate} />
          <ToggleGroup label="Metric" value={metric} options={metricOptions} onChange={(value) => setMetric(value as Metric)} />
          <SelectControl label="Speed" value={speed} options={speedOptions} onChange={setSpeed} />
          <Button type="button" size="sm" onClick={startSession} disabled={!routes.length || create.loading}>
            {create.loading ? 'Creating…' : 'Create session'}
          </Button>
        </ControlBar>
        {options.error ? <ErrorState error={options.error} onRetry={options.reload} /> : null}
        {create.error ? <ErrorState error={create.error} /> : null}
        {create.loading ? <LoadingState label="Creating replay session…" /> : null}
      </DashboardPanel>

      {session ? (
        <>
          <DashboardPanel title="Playback controls" description={`Session ${session.session_id} · ${formatWindow(session.window.start, session.window.end)}`} icon={History}>
            <div className="replay-controls">
              <Button type="button" size="sm" variant="outline" onClick={() => void sendControl('start')} disabled={session.status === 'playing'}><Play /> Start</Button>
              <Button type="button" size="sm" variant="outline" onClick={() => void sendControl('pause')} disabled={session.status !== 'playing'}><Pause /> Pause</Button>
              <Button type="button" size="sm" variant="outline" onClick={() => void sendControl('resume')} disabled={session.status !== 'paused'}><Play /> Resume</Button>
              <Button type="button" size="sm" variant="outline" onClick={() => void sendControl('reset')}><RotateCcw /> Reset</Button>
              <Button
                type="button"
                size="sm"
                variant="outline"
                onClick={() => void sendControl('seek', { date: shiftIsoDate(frame.data?.date ?? session.window.start, -1) })}
              >
                <SkipBack /> Previous
              </Button>
              <Button type="button" size="sm" variant="outline" onClick={() => void sendControl('advance', { steps: 1 })}><SkipForward /> Next</Button>
              <SelectControl
                label="Playback speed"
                value={String(session.speed)}
                options={speedOptions}
                onChange={(value) => void sendControl('speed', { speed: Number(value) })}
              />
              <DateControl
                label="Seek to date"
                value={frame.data?.date ?? ''}
                onChange={(value) => { if (value) void sendControl('seek', { date: value }) }}
              />
              <StatusPill status={session.status} />
            </div>
            <div className="replay-timeline" aria-label={`Replay position ${session.position} of ${session.timeline_length}`}>
              <div className="replay-timeline-fill" style={{ width: `${session.timeline_length ? (session.position / session.timeline_length) * 100 : 0}%` }} />
            </div>
            <p className="text-[0.7rem] text-muted-foreground">
              Position {formatInteger(session.position)} of {formatInteger(session.timeline_length)} · current date {formatDate(session.current_date) ?? 'not started'}
            </p>
            {control.error ? <ErrorState error={control.error} /> : null}
            <Limitations items={session.limitations} />
          </DashboardPanel>

          {frame.error ? <ErrorState error={frame.error} onRetry={frame.reload} /> : null}
          {frame.loading && !frame.data ? <LoadingState label="Loading replay frame…" /> : null}
          {frame.data ? (
            <>
              <div className="metric-grid">
                <MetricCard label="Frame date" value={formatDate(frame.data.date)} caption={frame.data.missing_date ? 'No observation on this date' : 'Observed service date'} icon={CalendarDays} />
                <MetricCard label="Network rides" value={formatInteger(networkRides)} caption="Daily CTA total for this frame" icon={History} />
                <MetricCard label="Routes observed" value={formatInteger(frame.data.routes.filter((route) => route.observed).length)} caption={`${formatInteger(frame.data.routes.length)} selected routes`} icon={History} />
                <MetricCard label="Missing routes" value={formatInteger(frame.data.missing_routes.length)} caption="Not zero-filled" icon={CalendarDays} />
              </div>

              <DashboardPanel title="Route frame" description={`Observed daily rides on ${formatDate(frame.data.date) ?? 'the selected date'}`} icon={History} className="route-table-panel">
                <DashboardTable
                  label="Replay route frame"
                  columns={[
                    { id: 'route', label: 'Route', render: (row) => row.route },
                    { id: 'rides', label: 'Rides', numeric: true, render: (row) => row.rides === null ? 'Not observed' : formatInteger(row.rides) },
                    { id: 'avg', label: 'Avg. daily', numeric: true, render: (row) => formatDecimal(row.avg_daily_rides) ?? '—' },
                    { id: 'observed', label: 'Status', render: (row) => <StatusPill status={row.observed ? 'observed' : 'unavailable'} /> },
                    { id: 'reason', label: 'Reason', render: (row) => row.reason ?? '—' },
                  ]}
                  rows={frame.data.routes}
                  getRowId={(row) => row.route}
                  empty={<div className="px-3 py-4 text-xs text-muted-foreground">No route rows in this frame.</div>}
                />
                <Limitations items={frame.data.limitations} />
              </DashboardPanel>
            </>
          ) : null}

          {stats.data ? (
            <DashboardPanel title="Session statistics" description={`Window ${formatWindow(stats.data.window.start, stats.data.window.end)}`} icon={History}>
              <MetaStrip meta={stats.data.network.meta} />
              <DashboardTable
                label="Replay route statistics"
                columns={[
                  { id: 'route', label: 'Route', render: (row) => row.route },
                  { id: 'days', label: 'Observed days', numeric: true, render: (row) => formatInteger(row.observed_days) ?? '—' },
                  { id: 'total', label: 'Total rides', numeric: true, render: (row) => formatInteger(row.total_rides) ?? '—' },
                  { id: 'avg', label: 'Avg. daily', numeric: true, render: (row) => formatDecimal(row.avg_daily_rides) ?? '—' },
                ]}
                rows={stats.data.routes.routes}
                getRowId={(row) => row.route}
                empty={<div className="px-3 py-4 text-xs text-muted-foreground">No route statistics returned.</div>}
              />
              {stats.data.missing_dates.length ? (
                <p className="text-[0.7rem] text-muted-foreground">{formatInteger(stats.data.missing_dates.length)} missing dates in window; no zero fill applied.</p>
              ) : null}
              <Limitations items={stats.data.limitations} />
            </DashboardPanel>
          ) : null}
        </>
      ) : (
        <div className="dashboard-panel module-placeholder">
          <p className="text-sm text-muted-foreground">Create a replay session to load real daily observations.</p>
        </div>
      )}
    </>
  )
}
