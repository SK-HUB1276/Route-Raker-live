import { ArrowLeft, LayoutGrid, RotateCw, TriangleAlert } from 'lucide-react'
import Link from 'next/link'
import type { ReactNode } from 'react'
import { DashboardEmpty } from '@/components/dashboard-widgets'
import { Button, buttonVariants } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'

export function PageLoading() {
  return (
    <div className="overview-layout" role="status" aria-busy="true">
      <span className="sr-only">Loading page</span>
      <Skeleton className="min-h-[9.35rem] rounded-xl" />
      <Skeleton className="h-14 rounded-[var(--radius)]" />
      <div className="metric-grid">
        {Array.from({ length: 4 }, (_, index) => <Skeleton key={index} className="h-[7.4rem] rounded-[var(--radius)]" />)}
      </div>
      <div className="overview-charts">
        <Skeleton className="h-[16.5rem] rounded-[var(--radius)]" />
        <Skeleton className="h-[16.5rem] rounded-[var(--radius)]" />
      </div>
    </div>
  )
}

export function StatePanel({ children }: { children: ReactNode }) {
  return <div className="dashboard-panel module-placeholder">{children}</div>
}

export function ErrorState({ title = 'Something went wrong', description = 'This page could not be displayed. Try again, or return to Network Overview.', onRetry }: { title?: string; description?: string; onRetry?: () => void }) {
  return (
    <div className="overview-layout">
      <StatePanel>
        <div role="alert" className="flex flex-col items-center">
          <DashboardEmpty icon={TriangleAlert} title={title} description={description} />
        </div>
        <div className="flex flex-wrap items-center justify-center gap-2">
          {onRetry ? <Button variant="outline" size="sm" onClick={onRetry}><RotateCw data-icon="inline-start" aria-hidden="true" /> Try again</Button> : null}
          <Link href="/" className={buttonVariants({ variant: 'outline', size: 'sm' })}>
            <LayoutGrid data-icon="inline-start" aria-hidden="true" /> Network Overview
          </Link>
        </div>
      </StatePanel>
    </div>
  )
}

export function NotFoundState() {
  return (
    <div className="overview-layout">
      <StatePanel>
        <DashboardEmpty icon={TriangleAlert} title="Page not found" description="This page does not exist in RouteRanker." />
        <Link href="/" className={buttonVariants({ variant: 'outline', size: 'sm' })}>
          <ArrowLeft data-icon="inline-start" aria-hidden="true" /> Back to Network Overview
        </Link>
      </StatePanel>
    </div>
  )
}
