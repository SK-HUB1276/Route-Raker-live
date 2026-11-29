import {
  Activity, BarChart3, Database, FlaskConical, GitBranch, GitCompareArrows,
  History, LayoutGrid, Radio, SlidersHorizontal, TrendingUp,
  type LucideIcon,
} from 'lucide-react'

type DashboardLink = { label: string; href: string; icon: LucideIcon; live?: boolean }

export const navigation: { label: string; items: DashboardLink[] }[] = [
  {
    label: 'Overview',
    items: [
      { label: 'Network Overview', href: '/', icon: LayoutGrid },
      { label: 'Best Route Today', href: '/best-route-today', icon: Radio, live: true },
    ],
  },
  {
    label: 'Analysis',
    items: [
      { label: 'Productivity Ranking', href: '/productivity-ranking', icon: BarChart3 },
      { label: 'Route Comparison', href: '/route-comparison', icon: GitCompareArrows },
      { label: 'Historical Replay', href: '/historical-replay', icon: History },
      { label: 'EDA Insights', href: '/eda-insights', icon: TrendingUp },
    ],
  },
  {
    label: 'Optimisation',
    items: [
      { label: 'Scenario Simulator', href: '/scenario-simulator', icon: FlaskConical },
      { label: 'Optimisation Actions', href: '/optimisation-actions', icon: SlidersHorizontal },
    ],
  },
  {
    label: 'Models & Data',
    items: [
      { label: 'Model Performance', href: '/model-performance', icon: Activity },
      { label: 'Data & Coverage', href: '/data-and-coverage', icon: Database },
      { label: 'Pipeline & Architecture', href: '/pipeline-and-architecture', icon: GitBranch },
    ],
  },
]

export const MODULE_DESCRIPTIONS: Record<string, string> = {
  '/best-route-today': 'Evidence-only ranking of current CTA vehicles on the routes you select. Vehicle counts are not ridership.',
  '/productivity-ranking': 'Deterministic ranking of real CTA routes by published daily ridership over a selected window.',
  '/route-comparison': 'Compare observed daily ridership across real CTA routes and an optional baseline window.',
  '/historical-replay': 'Step through frozen daily CTA observations with explicit replay controls and no zero-filled gaps.',
  '/eda-insights': 'Descriptive statistics, anomalies, trends, and correlations computed from observed CTA ridership.',
  '/scenario-simulator': 'Hypothetical service changes with a separately labelled one-day-ahead forecast. No ridership impact is inferred.',
  '/optimisation-actions': 'Descriptive demand bands and ranked service-gap signals derived from real ridership and verified schedules.',
  '/model-performance': 'Frozen p2_rf_demand metrics, withheld predictions, coverage, and provenance.',
  '/data-and-coverage': 'Approved dataset inventory, artifact verification, quality diagnostics, and the latest published snapshot.',
  '/pipeline-and-architecture': 'Observable backend architecture, pipeline stages, dependencies, checks, and model contract.',
}

export function findDashboardLink(pathname: string) {
  for (const group of navigation) {
    const item = group.items.find((link) => link.href === pathname)
    if (item) return { group: group.label, item }
  }
}
