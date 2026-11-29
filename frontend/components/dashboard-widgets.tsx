import { CalendarDays, type LucideIcon } from 'lucide-react'
import type { ReactNode } from 'react'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Empty, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from '@/components/ui/empty'
import { Select, SelectContent, SelectGroup, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { cn } from '@/lib/utils'

export function MetricCard({ label, value, caption, icon: Icon }: { label: string; value: string | null; caption: string; icon: LucideIcon }) {
  return (
    <Card className="dashboard-panel metric-card">
      <CardHeader className="metric-header">
        <span className="metric-icon"><Icon className="size-4" aria-hidden="true" /></span>
        <CardTitle className="metric-label">{label}</CardTitle>
      </CardHeader>
      <CardContent className="metric-content">
        <p className="metric-value">{value ?? <><span aria-hidden="true">&mdash;</span><span className="sr-only">Not available</span></>}</p>
        <p className="metric-caption">{caption}</p>
      </CardContent>
    </Card>
  )
}

export function DashboardPanel({ title, description, children, className, icon: Icon }: { title: string; description: string; children: ReactNode; className?: string; icon: LucideIcon }) {
  return (
    <Card className={cn('dashboard-panel dashboard-widget', className)}>
      <CardHeader className="widget-header">
        <div className="flex min-w-0 flex-col gap-1">
          <CardTitle className="widget-title"><h2>{title}</h2></CardTitle>
          <CardDescription className="widget-description">{description}</CardDescription>
        </div>
        <span className="widget-icon" aria-hidden="true"><Icon className="size-4" /></span>
      </CardHeader>
      <CardContent className="widget-content">{children}</CardContent>
    </Card>
  )
}

export function DashboardEmpty({ icon: Icon, title, description, className }: { icon: LucideIcon; title: string; description: string; className?: string }) {
  return (
    <Empty className={cn('dashboard-empty', className)}>
      <EmptyHeader>
        <EmptyMedia variant="icon"><Icon aria-hidden="true" /></EmptyMedia>
        <EmptyTitle>{title}</EmptyTitle>
        <EmptyDescription>{description}</EmptyDescription>
      </EmptyHeader>
    </Empty>
  )
}

type FilterOption<T extends string> = { value: T; label: string }

export function PeriodFilter<T extends string>({ value, options, onChange }: { value: T; options: FilterOption<T>[]; onChange: (value: T) => void }) {
  return (
    <Select items={options} value={value} onValueChange={(value) => { if (value !== null) onChange(value) }}>
      <SelectTrigger aria-label="Reporting period" className="period-filter">
        <CalendarDays className="size-4" aria-hidden="true" />
        <SelectValue />
      </SelectTrigger>
      <SelectContent alignItemWithTrigger={false} align="end">
        <SelectGroup>
          {options.map((option) => <SelectItem key={option.value} value={option.value}>{option.label}</SelectItem>)}
        </SelectGroup>
      </SelectContent>
    </Select>
  )
}

type Column<T> = { id: string; label: string; numeric?: boolean; render: (row: T) => ReactNode }

export function DashboardTable<T>({ columns, rows, getRowId, label, empty }: { columns: Column<T>[]; rows: T[]; getRowId: (row: T) => string; label: string; empty: ReactNode }) {
  return (
    <>
      <Table aria-label={label} className="dashboard-table">
        <TableHeader>
          <TableRow>{columns.map((column) => <TableHead key={column.id} scope="col" className={cn(column.numeric && 'text-right')}>{column.label}</TableHead>)}</TableRow>
        </TableHeader>
        {rows.length > 0 ? (
          <TableBody>
            {rows.map((row) => (
              <TableRow key={getRowId(row)}>
                {columns.map((column) => <TableCell key={column.id} className={cn(column.numeric && 'text-right tabular-nums')}>{column.render(row)}</TableCell>)}
              </TableRow>
            ))}
          </TableBody>
        ) : null}
      </Table>
      {rows.length === 0 ? <div className="empty-table-cell">{empty}</div> : null}
    </>
  )
}
