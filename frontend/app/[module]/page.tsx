import type { Metadata } from 'next'
import { notFound } from 'next/navigation'
import type { ComponentType } from 'react'
import { PageHero } from '@/components/page-hero'
import { BestRouteToday } from '@/components/modules/best-route-today'
import { DataCoverage } from '@/components/modules/data-coverage'
import { EdaInsights } from '@/components/modules/eda-insights'
import { HistoricalReplay } from '@/components/modules/historical-replay'
import { ModelPerformance } from '@/components/modules/model-performance'
import { OptimisationActions } from '@/components/modules/optimisation-actions'
import { PipelineArchitecture } from '@/components/modules/pipeline-architecture'
import { ProductivityRanking } from '@/components/modules/productivity-ranking'
import { RouteComparison } from '@/components/modules/route-comparison'
import { ScenarioSimulator } from '@/components/modules/scenario-simulator'
import { MODULE_DESCRIPTIONS, findDashboardLink, navigation } from '@/lib/dashboard-navigation'

export const dynamicParams = false
export function generateStaticParams() {
  return navigation.flatMap(({ items }) => items.flatMap(({ href }) => href === '/' ? [] : [{ module: href.slice(1) }]))
}

const MODULE_COMPONENTS: Record<string, ComponentType> = {
  '/best-route-today': BestRouteToday,
  '/productivity-ranking': ProductivityRanking,
  '/route-comparison': RouteComparison,
  '/historical-replay': HistoricalReplay,
  '/eda-insights': EdaInsights,
  '/scenario-simulator': ScenarioSimulator,
  '/optimisation-actions': OptimisationActions,
  '/model-performance': ModelPerformance,
  '/data-and-coverage': DataCoverage,
  '/pipeline-and-architecture': PipelineArchitecture,
}

type ModuleProps = { params: Promise<{ module: string }> }

export async function generateMetadata({ params }: ModuleProps): Promise<Metadata> {
  const match = findDashboardLink(`/${(await params).module}`)
  return match ? { title: match.item.label } : {}
}

export default async function ModulePage({ params }: ModuleProps) {
  const match = findDashboardLink(`/${(await params).module}`)
  if (!match) notFound()

  const ModuleComponent = MODULE_COMPONENTS[match.item.href]
  if (!ModuleComponent) notFound()
  const Icon = match.item.icon
  const description = MODULE_DESCRIPTIONS[match.item.href] ?? match.item.label

  return (
    <div className="overview-layout">
      <PageHero
        icon={Icon}
        eyebrow={match.group}
        title={match.item.label}
        description={description}
      />
      <ModuleComponent />
    </div>
  )
}
