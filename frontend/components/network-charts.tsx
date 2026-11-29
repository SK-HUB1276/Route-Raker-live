'use client'

import { BarChart3, BusFront, LineChart as TrendIcon, PieChart as MixIcon } from 'lucide-react'
import { CartesianGrid, Line, LineChart, Pie, PieChart, XAxis, YAxis } from 'recharts'
import { DashboardEmpty, DashboardPanel } from '@/components/dashboard-widgets'
import { ChartContainer, ChartTooltip, ChartTooltipContent, type ChartConfig } from '@/components/ui/chart'
import type { RidershipPoint, ServiceMode } from '@/lib/network-overview'

const ridershipConfig = { riders: { label: 'Boardings', color: 'var(--chart-1)' } } satisfies ChartConfig
const serviceConfig = {
  bus: { label: 'Bus', color: 'var(--chart-1)' },
  rail: { label: 'Rail', color: 'var(--chart-2)' },
  other: { label: 'Other', color: 'var(--chart-3)' },
} satisfies ChartConfig
const dateLabel = new Intl.DateTimeFormat('en', { month: 'short', day: 'numeric', timeZone: 'UTC' })

export function RidershipChart({ points, period }: { points: RidershipPoint[]; period: string }) {
  return (
    <DashboardPanel title="Ridership trend" description={`Passenger boardings · ${period.toLowerCase()}`} icon={TrendIcon}>
      {points.length ? (
        <ChartContainer config={ridershipConfig} className="chart-plot aspect-auto" aria-label="Passenger boardings over time">
          <LineChart accessibilityLayer data={points} margin={{ left: 4, right: 12, top: 12, bottom: 4 }}>
            <CartesianGrid vertical={false} strokeDasharray="3 4" />
            <XAxis dataKey="date" tickLine={false} axisLine={false} tickFormatter={(date: string) => dateLabel.format(new Date(date))} />
            <YAxis tickLine={false} axisLine={false} allowDecimals={false} width={44} />
            <ChartTooltip content={<ChartTooltipContent labelFormatter={(date) => dateLabel.format(new Date(date))} />} />
            <Line dataKey="riders" type="monotone" stroke="var(--color-riders)" strokeWidth={2} dot={false} activeDot />
          </LineChart>
        </ChartContainer>
      ) : (
        <div className="chart-plot empty-plot">
          <div className="plot-grid" aria-hidden="true" />
          <DashboardEmpty icon={BarChart3} title="No ridership data" description="Boarding trends will appear when a data source is connected." />
        </div>
      )}
    </DashboardPanel>
  )
}

export function ServiceMixChart({ modes }: { modes: ServiceMode[] }) {
  const chartData = modes.filter(({ trips }) => trips > 0).map((mode) => ({ ...mode, fill: `var(--color-${mode.mode})` }))

  return (
    <DashboardPanel title="Service mix" description="Scheduled trips by transit mode" icon={MixIcon}>
      {chartData.length ? (
        <ChartContainer config={serviceConfig} className="chart-plot aspect-auto" aria-label="Scheduled trips by transit mode">
          <PieChart accessibilityLayer>
            <ChartTooltip content={<ChartTooltipContent nameKey="mode" hideLabel />} />
            <Pie data={chartData} dataKey="trips" nameKey="mode" innerRadius="56%" outerRadius="76%" paddingAngle={3} />
          </PieChart>
        </ChartContainer>
      ) : (
        <div className="chart-plot empty-mix">
          <div className="mix-ring" aria-hidden="true" />
          <DashboardEmpty icon={BusFront} title="No service data" description="Mode breakdown is not available yet." />
        </div>
      )}
    </DashboardPanel>
  )
}
