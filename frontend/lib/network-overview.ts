export type RidershipPoint = { date: string; riders: number }
export type ServiceMode = { mode: 'bus' | 'rail' | 'other'; trips: number }
export type RoutePerformance = {
  id: string
  name: string
  mode: string
  boardings: number | null
  onTimePercent: number | null
  ridersPerServiceHour: number | null
}

export type OverviewData = {
  metrics: { activeRoutes: number | null; boardings: number | null; onTimePercent: number | null; ridersPerServiceHour: number | null }
  ridership: RidershipPoint[]
  serviceMix: ServiceMode[]
  routes: RoutePerformance[]
}

export const emptyOverview: OverviewData = {
  metrics: { activeRoutes: null, boardings: null, onTimePercent: null, ridersPerServiceHour: null },
  ridership: [],
  serviceMix: [],
  routes: [],
}
