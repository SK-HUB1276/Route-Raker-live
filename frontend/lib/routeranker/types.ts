/** Server-verified response shapes used by the RouteRanker dashboard. */

export type Dataset = 'frozen_raw' | 'p2_features' | 'provisional_raw'
export type Split = 'validation' | 'test'
export type Metric = 'total_rides' | 'avg_daily_rides'
export type Granularity = 'day' | 'week' | 'month'

export type Window = { start: string; end: string }

export type AnalyticsExclusion = {
  route: string
  reason: string
  observed_days: number | null
}

export type AnalyticsMeta = {
  generated_at: string
  as_of: string
  source: string
  source_updated_at: string | null
  source_hash: string
  freshness: {
    status: 'fresh' | 'stale' | 'unknown'
    age_days: number | null
    threshold_days: number
    as_of: string
    source_updated_at: string | null
  }
  coverage_start: string
  coverage_end: string
  dataset: Dataset
  frozen: boolean
  row_count: number
  route_count: number
  metric_definition: string
  exclusions: AnalyticsExclusion[]
  excluded_routes?: AnalyticsExclusion[]
  limitations: string[]
}

export type TemporalPoint = {
  period_start: string
  period_end: string
  route: string | null
  rides: number
  total_rides: number
  observed_days: number
  coverage_fraction: number
}

export type RouteSummary = {
  route: string
  observed_days: number
  expected_days: number
  coverage_fraction: number
  total_rides: number
  avg_daily_rides: number
  first_date: string | null
  last_date: string | null
}

export type RankedRoute = {
  rank: number
  route: string
  value: number
  observed_days: number
  coverage_fraction: number
}

export type Growth = {
  route: string
  baseline_value: number | null
  current_value: number | null
  change_abs: number | null
  change_pct: number | null
  direction: 'growth' | 'decline' | 'flat' | 'unavailable'
  reason: string | null
}

export type HealthResponse = {
  status: string
  service?: string
  version?: string
  [key: string]: unknown
}

export type ReadinessResponse = {
  status: string
  service: string
  version: string
  checks: Record<string, boolean>
}

export type NetworkSummaryResponse = {
  meta: AnalyticsMeta
  network_total_rides: number
  avg_daily_network_rides: number
  observed_days: number
  route_count: number
  latest_date: string | null
}

export type TemporalSeriesResponse = {
  meta: AnalyticsMeta
  granularity: Granularity
  metric: Metric
  series: TemporalPoint[]
}

export type RoutesResponse = {
  meta: AnalyticsMeta
  routes: RouteSummary[]
}

export type RouteRankingResponse = {
  meta: AnalyticsMeta
  metric: Metric
  direction: 'asc' | 'desc'
  ranked: RankedRoute[]
  excluded_routes: AnalyticsExclusion[]
}

export type RouteComparisonResponse = {
  meta: AnalyticsMeta
  current_window: Window
  baseline_window: Window | null
  metric: Metric
  series: TemporalPoint[]
  missing_dates: string[]
  summary: RouteSummary[]
  growth: Growth[]
  excluded_routes: AnalyticsExclusion[]
}

export type NetworkContributionResponse = {
  meta: AnalyticsMeta
  network_total_rides: number
  contributions: Array<{ route: string; total_rides: number; share_pct: number }>
  distribution: Array<{ bin_start: number; bin_end: number; route_count: number }>
}

export type QualityReportResponse = {
  meta: AnalyticsMeta
  summary: {
    expected_route_days: number
    observed_route_days: number
    missing_route_day_count: number
    coverage_fraction: number
    missing_date_count: number
    missing_date_count_truncated: boolean
    missing_route_count: number
    missing_route_count_truncated: boolean
    duplicate_key_count: number
    duplicate_key_count_truncated: boolean
    zero_ride_count: number
    invalid_row_count: number
  }
  missing_dates: string[]
  missing_routes: string[]
  duplicate_keys: Array<{ route: string; date: string }>
  coverage_by_route: Array<{ route: string; expected_days: number; observed_days: number; coverage_fraction: number }>
  freshness: AnalyticsMeta['freshness']
  source_hash: string
}

export type LiveMeta = {
  source: string
  status: 'ok' | 'empty'
  fetched_at: string
  source_timestamp: string | null
  freshness: {
    status: 'fresh' | 'stale' | 'unknown'
    age_seconds: number | null
    threshold_seconds: number
  }
  served_from_cache: boolean
  cache_age_seconds: number
  is_live: boolean
}

export type LiveBestRouteEntry = {
  route: string
  rank: number | null
  evidence_status: 'sufficient' | 'insufficient' | 'no_vehicles'
  score: number
  vehicle_count: number
  active_vehicle_count: number
  fresh_location_count: number
  delayed_vehicle_count: number
  stale_location_count: number
  unknown_location_count: number
  latest_source_timestamp: string | null
  reason: string | null
}

export type LiveBestRouteResponse = {
  meta: LiveMeta
  ranking_method: string
  criteria: string[]
  min_fresh_vehicles: number
  ranked_routes: LiveBestRouteEntry[]
  leading_route: string | null
  leading_route_reason: string | null
  limitations: string[]
}

export type LiveOverviewResponse = {
  meta: LiveMeta
  totals: {
    requested_route_count: number
    observed_route_count: number
    vehicle_count: number
    active_vehicle_count: number
    delayed_vehicle_count: number
    fresh_location_count: number
    stale_location_count: number
    unknown_location_count: number
  }
  routes: Array<{
    route: string
    status: 'live' | 'stale' | 'unknown' | 'no_vehicles'
    vehicle_count: number
    active_vehicle_count: number
    delayed_vehicle_count: number
    fresh_location_count: number
    stale_location_count: number
    unknown_location_count: number
    latest_source_timestamp: string | null
    destination_counts: Array<{ value: string; count: number }>
    passenger_load_counts: Array<{ value: string; count: number }>
  }>
  prediction_summary: unknown
  limitations: string[]
}

export type LiveFeedStatusResponse = {
  generated_at: string
  overall_status: 'live' | 'partial' | 'stale' | 'empty' | 'unknown'
  live: boolean
  checks: Array<{
    feed: 'vehicles' | 'predictions'
    status: 'ok' | 'empty'
    source: string
    fetched_at: string
    source_timestamp: string | null
    freshness: LiveMeta['freshness']
    served_from_cache: boolean
    cache_age_seconds: number
    item_count: number
    is_live: boolean
    live_status: 'live' | 'stale' | 'empty' | 'unknown'
    reason: string | null
  }>
  limitations: string[]
}

export type TrackerRoutesResponse = {
  source?: string
  status?: string
  fetched_at?: string
  routes: Array<{ route: string; [key: string]: unknown }>
  [key: string]: unknown
}

export type ReplaySession = {
  session_id: string
  status: 'idle' | 'playing' | 'paused' | 'completed'
  dataset: Dataset
  window: Window
  routes: string[]
  metric: Metric
  speed: number
  position: number
  timeline_length: number
  current_date: string | null
  created_at: string
  updated_at: string
  limitations: string[]
  meta: AnalyticsMeta
}

export type ReplayFrame = {
  session_id: string
  date: string
  position: number
  session_status: ReplaySession['status']
  missing_date: boolean
  network: { total_rides?: number; avg_daily_rides?: number; [key: string]: unknown } | null
  routes: Array<{
    route: string
    rides: number | null
    avg_daily_rides: number | null
    observed: boolean
    reason: string | null
  }>
  missing_routes: string[]
  limitations: string[]
  meta: AnalyticsMeta
}

export type ReplayStatistics = {
  session_id: string
  window: Window
  routes: RoutesResponse
  network: NetworkSummaryResponse
  missing_dates: string[]
  limitations: string[]
}

export type DemandBandEntry = {
  route: string
  observed_days: number
  total_rides: number
  avg_daily_rides: number
  demand_score: number
  demand_band: 'high_demand' | 'low_demand' | 'typical' | 'unavailable'
}

export type DemandBandsResponse = {
  window: Window
  dataset: Dataset
  metric: Metric
  high_demand: DemandBandEntry[]
  low_demand: DemandBandEntry[]
  typical: DemandBandEntry[]
  assumptions: string[]
  limitations: string[]
  meta: AnalyticsMeta
}

export type OptimizationOpportunity = {
  rank: number
  route: string
  opportunity_score: number
  demand_score: number
  demand_band: DemandBandEntry['demand_band']
  avg_daily_rides: number | null
  avg_scheduled_trips: number | null
  rides_per_scheduled_trip: number | null
  service_gap_signal: string
  reason: string
}

export type OptimizationOpportunitiesResponse = {
  window: Window
  dataset: Dataset
  metric: Metric
  opportunities: OptimizationOpportunity[]
  assumptions: string[]
  limitations: string[]
  schedule_provenance: Record<string, unknown>
  meta: AnalyticsMeta
}

export type OptimizationSummaryResponse = {
  route: string
  window: Window
  dataset: Dataset
  metric: Metric
  status: 'ready' | 'insufficient_data'
  demand: RouteSummary | null
  demand_score: number
  demand_band: DemandBandEntry['demand_band']
  forecast_route_supported: boolean
  schedule: {
    availability: 'available' | 'unavailable'
    observation_days: number
    expected_days: number
    avg_scheduled_trips: number | null
    avg_scheduled_service_hours: number | null
    source_snapshots: string[]
    reason: string | null
  }
  service_comparison: {
    availability: 'available' | 'unavailable'
    aligned_days: number
    avg_daily_rides: number | null
    avg_scheduled_trips: number | null
    rides_per_scheduled_trip: number | null
    reason: string | null
  }
  service_gap_signal: string
  assumptions: string[]
  limitations: string[]
  schedule_provenance: Record<string, unknown>
  meta: AnalyticsMeta
}

export type ScenarioMetrics = {
  scheduled_trips: number | null
  scheduled_service_hours: number | null
  observation_days: number
}

export type ScenarioResponse = {
  route: string
  window: Window
  dataset: Dataset
  metric: Metric
  status: 'simulated' | 'insufficient_schedule_data'
  baseline: ScenarioMetrics
  proposed: ScenarioMetrics
  change: {
    scheduled_trips_abs: number | null
    scheduled_trips_pct: number | null
    scheduled_service_hours_abs: number | null
    scheduled_service_hours_pct: number | null
  }
  demand: RouteSummary | null
  service_comparison: { availability: string; aligned_days: number; avg_daily_rides: number | null; avg_scheduled_trips: number | null; rides_per_scheduled_trip: number | null; reason: string | null }
  assumptions: string[]
  limitations: string[]
  unavailable_estimates: string[]
  capacity_change: null
  schedule_provenance: Record<string, unknown>
  meta: AnalyticsMeta
}

export type ScenarioWithForecastResponse = {
  scenario: ScenarioResponse
  forecast: unknown
  prediction_role: 'forecast_prediction_not_observed_ridership'
  interpretation: string[]
}

export type EdaSummaryResponse = {
  generated_at: string
  meta: AnalyticsMeta
  window: Window
  dataset: Dataset
  route_count: number
  observation_count: number
  descriptive_statistics: Array<{ field: string; count: number; min: number | null; max: number | null; mean: number | null; median: number | null; std_dev: number | null; p25: number | null; p75: number | null; total: number | null }>
  distribution: Array<{ bin_start: number; bin_end: number; route_count: number }>
  route_patterns: Array<{ route: string; observed_days: number; coverage_fraction: number; total_rides: number; avg_daily_rides: number; min_daily_rides: number | null; max_daily_rides: number | null; std_dev_daily_rides: number | null; first_date: string | null; last_date: string | null }>
  findings: Array<{ code: string; severity: 'info' | 'warning'; message: string; value: number | string | null }>
  methodology: string[]
  limitations: string[]
}

export type EdaTrendsResponse = {
  meta: AnalyticsMeta
  granularity: Granularity
  series: TemporalPoint[]
  day_of_week: Array<{ route: string; day_of_week: number; day_name: string; observed_days: number; total_rides: number; avg_daily_rides: number; value: number }>
  methodology: string[]
  limitations: string[]
}

export type EdaAnomaliesResponse = {
  meta: AnalyticsMeta
  method: string
  iqr_multiplier: number
  routes_examined: number
  points_examined: number
  anomalies: Array<{ route: string; date: string; value: number; direction: 'low' | 'high'; method: string; lower_bound: number; upper_bound: number; reason: string }>
  methodology: string[]
  limitations: string[]
}

export type EdaCorrelationsResponse = {
  meta: AnalyticsMeta
  correlations: Array<{ route_a: string; route_b: string; pearson_r: number | null; aligned_days: number; status: 'computed' | 'insufficient_samples' | 'zero_variance'; reason: string | null }>
  routes_examined: number
  min_observations: number
  methodology: string[]
  limitations: string[]
}

export type DataCoverageResponse = {
  generated_at: string
  frozen_window: Window | null
  datasets: Array<{
    dataset: Dataset
    source: string
    path: string
    status: 'available' | 'unavailable'
    frozen: boolean
    coverage_start: string | null
    coverage_end: string | null
    observed_route_days: number | null
    route_count: number | null
    source_hash: string | null
    quality: QualityReportResponse['summary'] | null
    reason: string | null
  }>
  artifacts: Array<{
    role: string
    filename: string
    path: string
    present: boolean
    size_bytes: number | null
    expected_sha256: string | null
    actual_sha256: string | null
    hash_matches: boolean | null
  }>
  route_catalog: { status: string; source: string; known_route_count: number | null; known_routes_sample: string[]; reason: string | null }
  sources: Record<string, unknown>
  limitations: string[]
  diagnostics: string[]
}

export type SystemPipelineResponse = {
  generated_at: string
  architecture: {
    service: string
    version: string
    active_api_prefix: string
    configured_api_prefix: string
    api_prefix_override_ignored: boolean
    root_health_aliases: string[]
    docs_paths: string[]
    cors_origins: string[]
    allowed_methods: string[]
    authentication: 'none'
    canonical_prefix_note: string
  }
  stages: Array<{ stage: string; description: string; inputs: string[]; outputs: string[]; status: 'available' | 'configured' | 'unavailable' | 'warning'; detail: string | null }>
  dependencies: Array<{ name: string; kind: string; value: string; status: 'configured' | 'missing' | 'not_applicable'; detail: string | null }>
  lineage: string[]
  model_contract: { selected_model: string; feature_count: number; feature_names: string[]; forecast_horizon: 1; frozen_evidence_end: string; live_telemetry_used_as_model_input: boolean }
  checks: Array<{ name: string; status: 'ok' | 'warning' | 'unavailable'; detail: string }>
  limitations: string[]
  diagnostics: string[]
}

export type ModelProvenanceResponse = {
  selected_model: 'p2_rf_demand'
  selected_policy: 'P2'
  contract_version: string
  feature_names: string[]
  model_sha256: string
  bundle_sha256: string
  contract_sha256: string
  serving_window: Window
  split_ranges: Record<string, unknown>
  selection_basis: Record<string, unknown>
  source_fingerprint: Record<string, unknown>
  evaluation_report_sha256: string
  artifacts: Array<{ filename: string; sha256: string; rows: number | null; verified: boolean }>
  limitations: string[]
}

export type ModelMetricsResponse = {
  target_rows: number
  scored_rows: number
  withheld_rows: number
  withheld_fraction: number
  abs_error_sum: number
  actual_sum: number
  mae: number | null
  rmse: number | null
  wape_percent: number | null
  wape_valid: boolean
  wape_invalid_reason: string | null
  withheld_reasons: string
  split: Split
  model_id: 'p2_rf_demand'
  policy: string
  family: string
  provenance: ModelProvenanceResponse
}

export type ModelCoverageResponse = {
  split: Split
  model_id: 'p2_rf_demand'
  target_routes: number
  complete_routes: number
  partial_routes: number
  unavailable_routes: number
  routes: Array<{ route: string; target_rows: number; scored_rows: number; withheld_rows: number; withheld_fraction: number; withheld_reasons: string; availability: 'complete' | 'partial' | 'unavailable' }>
  provenance: ModelProvenanceResponse
}

export type ActualPredictedResponse = {
  split: Split
  route: string
  window: Window
  rows: Array<{ date: string; actual_rides: number; predicted_demand: number | null; eligible: boolean; withhold_reason: string | null }>
  row_count: number
  total_matching_rows: number
  truncated: boolean
  provenance: ModelProvenanceResponse
}

export type ForecastSupportResponse = {
  target_date: string
  horizon: 1
  model_id: 'p2_rf_demand'
  supported: boolean
  reason: string | null
  serving_window: Window
  provenance: Record<string, unknown>
}

export type RidershipLatestResponse = {
  source: string
  status: 'ok' | 'empty'
  fetched_at: string
  latest_service_date: string | null
  records: Array<{ route: string; date: string; daytype: 'W' | 'A' | 'U'; rides: number }>
  record_count: number
  freshness: AnalyticsMeta['freshness']
}
