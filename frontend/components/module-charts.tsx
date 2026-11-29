'use client'

import { BarChart3, LineChart as TrendIcon } from 'lucide-react'
import { Bar, BarChart, CartesianGrid, Line, LineChart, XAxis, YAxis } from 'recharts'

import { DashboardEmpty } from '@/components/dashboard-widgets'
import { ChartContainer, ChartTooltip, ChartTooltipContent, type ChartConfig } from '@/components/ui/chart'
import { formatShortDate } from '@/lib/routeranker/format'

const palette = ['var(--chart-1)', 'var(--chart-2)', 'var(--chart-3)', '#f3b76c', '#7ee0ad', '#c4a7ff']

function EmptyPlot({ title, description }: { title: string; description: string }) {
  return (
    <div className="chart-plot empty-plot">
      <div className="plot-grid" aria-hidden="true" />
      <DashboardEmpty icon={TrendIcon} title={title} description={description} />
    </div>
  )
}

export function LinePlot({ data, xKey = 'date', valueKey = 'value', name, emptyTitle = 'No series data' }: {
  data: Array<Record<string, string | number | null>>
  xKey?: string
  valueKey?: string
  name: string
  emptyTitle?: string
}) {
  if (!data.length) return <EmptyPlot title={emptyTitle} description="The backend returned no points for this selection." />

  const config: ChartConfig = { [valueKey]: { label: name, color: 'var(--chart-1)' } }
  return (
    <ChartContainer config={config} className="chart-plot aspect-auto" aria-label={name}>
      <LineChart accessibilityLayer data={data} margin={{ left: 4, right: 12, top: 12, bottom: 4 }}>
        <CartesianGrid vertical={false} strokeDasharray="3 4" />
        <XAxis dataKey={xKey} tickLine={false} axisLine={false} tickFormatter={(value: string) => formatShortDate(value) ?? value} />
        <YAxis tickLine={false} axisLine={false} width={52} />
        <ChartTooltip content={<ChartTooltipContent labelFormatter={(value) => formatShortDate(String(value)) ?? String(value)} />} />
        <Line dataKey={valueKey} type="monotone" stroke={`var(--color-${valueKey})`} strokeWidth={2} dot={false} activeDot />
      </LineChart>
    </ChartContainer>
  )
}

export function MultiLinePlot({ data, series, xKey = 'date', emptyTitle = 'No comparison series' }: {
  data: Array<Record<string, string | number | null>>
  series: Array<{ key: string; label: string }>
  xKey?: string
  emptyTitle?: string
}) {
  if (!data.length || !series.length) {
    return <EmptyPlot title={emptyTitle} description="The backend returned no aligned points for this selection." />
  }

  const config: ChartConfig = Object.fromEntries(
    series.map((item, index) => [item.key, { label: item.label, color: palette[index % palette.length] }]),
  )
  return (
    <ChartContainer config={config} className="chart-plot aspect-auto" aria-label="Route comparison series">
      <LineChart accessibilityLayer data={data} margin={{ left: 4, right: 12, top: 12, bottom: 4 }}>
        <CartesianGrid vertical={false} strokeDasharray="3 4" />
        <XAxis dataKey={xKey} tickLine={false} axisLine={false} tickFormatter={(value: string) => formatShortDate(value) ?? value} />
        <YAxis tickLine={false} axisLine={false} width={52} />
        <ChartTooltip content={<ChartTooltipContent labelFormatter={(value) => formatShortDate(String(value)) ?? String(value)} />} />
        {series.map((item) => (
          <Line key={item.key} dataKey={item.key} type="monotone" stroke={`var(--color-${item.key})`} strokeWidth={2} dot={false} activeDot />
        ))}
      </LineChart>
    </ChartContainer>
  )
}

export function HorizontalBarPlot({ data, labelKey, valueKey, name, emptyTitle = 'No ranked data' }: {
  data: Array<Record<string, string | number | null>>
  labelKey: string
  valueKey: string
  name: string
  emptyTitle?: string
}) {
  if (!data.length) {
    return (
      <div className="chart-plot empty-plot">
        <div className="plot-grid" aria-hidden="true" />
        <DashboardEmpty icon={BarChart3} title={emptyTitle} description="The backend returned no ranked rows for this selection." />
      </div>
    )
  }

  const config: ChartConfig = { [valueKey]: { label: name, color: 'var(--chart-1)' } }
  return (
    <ChartContainer config={config} className="chart-plot aspect-auto" aria-label={name}>
      <BarChart accessibilityLayer data={data} layout="vertical" margin={{ left: 4, right: 16, top: 8, bottom: 4 }}>
        <CartesianGrid horizontal={false} strokeDasharray="3 4" />
        <XAxis type="number" tickLine={false} axisLine={false} />
        <YAxis type="category" dataKey={labelKey} tickLine={false} axisLine={false} width={52} />
        <ChartTooltip content={<ChartTooltipContent />} />
        <Bar dataKey={valueKey} fill={`var(--color-${valueKey})`} radius={[0, 4, 4, 0]} />
      </BarChart>
    </ChartContainer>
  )
}

export function DistributionPlot({ data }: { data: Array<{ bin_start: number; bin_end: number; route_count: number }> }) {
  if (!data.length) return <EmptyPlot title="No distribution data" description="The backend returned no bins for this selection." />

  const config: ChartConfig = { route_count: { label: 'Routes', color: 'var(--chart-2)' } }
  const rows = data.map((bin) => ({ ...bin, label: `${Math.round(bin.bin_start)}–${Math.round(bin.bin_end)}` }))
  return (
    <ChartContainer config={config} className="chart-plot aspect-auto" aria-label="Route distribution">
      <BarChart accessibilityLayer data={rows} margin={{ left: 4, right: 12, top: 12, bottom: 4 }}>
        <CartesianGrid vertical={false} strokeDasharray="3 4" />
        <XAxis dataKey="label" tickLine={false} axisLine={false} />
        <YAxis tickLine={false} axisLine={false} width={44} allowDecimals={false} />
        <ChartTooltip content={<ChartTooltipContent />} />
        <Bar dataKey="route_count" fill="var(--color-route_count)" radius={[4, 4, 0, 0]} />
      </BarChart>
    </ChartContainer>
  )
}
