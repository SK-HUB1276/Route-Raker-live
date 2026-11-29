<<<<<<< HEAD
# RouteRanker backend

FastAPI backend for RouteRanker v1. It exposes liveness/readiness checks, a
read-only one-day-ahead demand forecast endpoint backed by the frozen
`p2_rf_demand` model, a server-side live daily CTA ridership endpoint backed by
the approved Socrata resource, server-side CTA Bus Tracker v3 vehicle and
prediction endpoints, read-only historical CTA ridership analytics, live
CTA Bus Tracker analytics, historical CTA ridership replay sessions,
evidence-backed route optimization, and Phase 7 forecast analytics. It does
not use a database, frontend code, Train Tracker, service alerts, or deployment
infrastructure.

## Forecast endpoint

```text
POST /api/v1/forecast
```

Request:

```json
{
  "route": "1",
  "target_date": "2026-07-15"
}
```

Only `route` and `target_date` are supported. `route` is normalized by
stripping surrounding whitespace. `target_date` must be an ISO `YYYY-MM-DD`
date inside frozen coverage (`2024-08-01` through `2026-07-31`).

Successful response:

```json
{
  "status": "ok",
  "route": "1",
  "target_date": "2026-07-15",
  "predicted_demand": 412.37,
  "model_id": "p2_rf_demand",
  "forecast_horizon": 1
}
```

Withheld response:

```json
{
  "status": "withheld",
  "route": "999",
  "target_date": "2026-07-15",
  "reason_code": "unsupported_route",
  "message": "Route 999 is not supported by the frozen training data; no forecast was generated."
}
```

Withheld forecasts return HTTP 200 with `status="withheld"`. Malformed requests
return HTTP 422. Model or artifact initialization failures return HTTP 503.

Reason codes are the exact Phase 3 codes; comma-joined combinations are
preserved:

```text
unsupported_route
lag_1d_boardings
lag_7d_boardings
lag_14d_boardings
lag_21d_boardings
lag_28d_boardings_no_donor
```

No forecast is generated for a withheld record.

## Phase 7 forecasting analytics endpoints

These additive endpoints reuse the verified `p2_rf_demand` service and the
hash-verified frozen evaluation artifacts. They do not retrain, replace, or
modify a model artifact, do not read live bus telemetry as model input, and do
not expose provisional observations as forecast evidence.

| Endpoint | Purpose |
|---|---|
| `GET /api/v1/forecast/support?target_date=...&horizon=1` | Report whether a date is inside frozen coverage. `horizon` is validated as exactly `1`; unsupported dates return HTTP 200 with `supported=false` instead of a fabricated extension. |
| `POST /api/v1/forecast/routes` | Forecast up to 50 unique routes for one frozen target date. Each route returns `ok` or the exact Phase 3 withholding reason. |
| `GET /api/v1/forecast/model/provenance` | Report selected model, contract, artifact SHA-256 hashes, split ranges, selection basis, source fingerprint, and limitations. |
| `GET /api/v1/forecast/model/metrics?split=validation\|test` | Return the reported overall MAE, RMSE, WAPE, row counts, withholding summary, and provenance. |
| `GET /api/v1/forecast/model/routes/{route}?split=validation\|test` | Return that route's reported frozen performance row. Unknown routes return HTTP 404. |
| `GET /api/v1/forecast/model/coverage?split=validation\|test` | Report scored, partial, and fully withheld routes with exact withholding reason strings. |
| `GET /api/v1/forecast/model/actual-vs-predicted?split=...&route=...` | Return frozen route-day actual rides and selected-model predictions, including withheld rows with `prediction=null`. |
| `POST /api/v1/optimization/scenarios/with-forecast` | Evaluate a Phase 6 scenario and separately attach a one-day-ahead prediction. |

Batch forecast request:

```json
{
  "routes": ["1", "79"],
  "target_date": "2026-07-15",
  "horizon": 1
}
```

The response contains one discriminated result per route (`status="ok"` or
`status="withheld"`), plus a coverage summary with `requested_routes`,
`successful_routes`, `withheld_routes`, and `unavailable_routes`. Route strings
are normalized and must be unique. Any other horizon, a date after
`2026-07-31`, duplicate routes, or an extra field returns HTTP 422 with
`code="validation_error"`.

Reported selected-model metrics are read from the hash-verified
`validation_results.csv` and `test_results.csv`; Phase 7 does not recalculate
them for API responses:

| Split | Target rows | Scored rows | Withheld rows | MAE | RMSE | WAPE % |
|---|---:|---:|---:|---:|---:|---:|
| validation | 6,859 | 6,560 | 299 | 342.12684033484794 | 581.5257565228973 | 6.333739052157899 |
| test | 7,014 | 6,542 | 472 | 407.563350117166 | 686.7665507614576 | 7.853591861051413 |

MAE is mean absolute error, RMSE is root mean squared error, and
`WAPE_percent = 100 * sum(abs_error) / sum(actual)`. WAPE is returned only when
`actual_sum > 0` and at least one row was scored; otherwise `wape_percent` is
`null` and `wape_invalid_reason` explains why. MAE/RMSE are `null` when no rows
were scored. No percentage is invented for an invalid denominator.

Route-level metrics come only from `per_route_results.csv` and
`withheld_by_route.csv`. Actual-versus-predicted rows come only from
`validation_predictions.csv` and `test_predictions.csv`, filtered to
`method="p2_rf_demand"`. Withheld rows preserve their exact reason and never
become zero predictions. Matching split ranges are validation
`2026-04-01`–`2026-05-31` and test `2026-06-01`–`2026-07-31`; demand-full ranges
remain in provenance only.

The evaluation repository verifies the training report SHA-256, each output
SHA-256 and row count, selected method/policy, frozen preprocessing flag,
selection basis, split bounds, and count consistency before exposing data. A
hash or schema failure returns HTTP 503 with
`code="forecast_evaluation_unavailable"`. Coverage configuration failure uses
`code="forecast_coverage_unavailable"`; model/feature failure uses
`code="service_unavailable"`.

Optimization integration response shape:

```json
{
  "scenario": { "...": "existing ScenarioResponse, observed-only" },
  "forecast": {
    "status": "ok",
    "route": "1",
    "target_date": "2026-07-15",
    "predicted_demand": 412.37,
    "model_id": "p2_rf_demand",
    "forecast_horizon": 1
  },
  "prediction_role": "forecast_prediction_not_observed_ridership",
  "interpretation": ["..."]
}
```

`scenario.demand` and `scenario.service_comparison` continue to use observed
Phase 3 ridership only. The separate `forecast` object never changes scenario
baselines, proposed schedules, or demand scores.

Limitations: no multi-day horizon is validated; no live telemetry is a model
input; no operational history exists after `2026-07-31`; provisional
observations stay outside forecast evidence; and optimization integration does
not model passenger response, capacity, cost, travel time, or headway.

## Live ridership endpoint

```text
GET /api/v1/ridership/latest
```

This endpoint reads the approved public Socrata resource server-side:

```text
https://data.cityofchicago.org/resource/jyb9-n7fm.json
```

It returns the actual maximum service date available in that dataset and all
validated route-wise records for that date. It never calls the model, changes
the 12-feature contract, extends frozen forecast coverage, or merges live rows
into `cta_ridership.csv`.

Example response shape:

```json
{
  "source": "socrata:jyb9-n7fm",
  "status": "ok",
  "fetched_at": "2026-11-27T07:22:18.068243Z",
  "latest_service_date": "2026-09-30",
  "records": [
    {
      "route": "1",
      "date": "2026-09-30",
      "daytype": "W",
      "rides": 1642.0
    }
  ],
  "record_count": 125,
  "freshness": {
    "status": "stale",
    "age_days": 58,
    "threshold_days": 30,
    "as_of": "2026-11-27",
    "source_updated_at": "2026-11-20T20:38:40.883000Z"
  }
}
```

`status="empty"` is returned with `latest_service_date=null` when the source
has no observations; no date is fabricated. `freshness.status` is `fresh`,
`stale`, or `unknown`, computed from the actual latest service date and the
configurable `ROUTERANKER_RIDERSHIP_FRESHNESS_DAYS` threshold.

Validation is fail-closed. The connector rejects missing required fields,
non-string route IDs, unparseable dates, daytypes other than `W`/`A`/`U`,
nonnumeric or negative rides, malformed `source_updated_at` values, duplicate
`route`/`date` keys, and mismatches between the queried maximum date and the
returned records. Timeouts and retryable upstream failures are retried up to
`ROUTERANKER_SOCRATA_RETRIES`; timeouts return HTTP 504 and upstream or
validation failures return HTTP 502 with structured error codes.

A process-level in-memory cache and an operational JSON cache avoid repeat
external requests while `ROUTERANKER_RIDERSHIP_CACHE_TTL_SECONDS` is valid. The
cache path defaults to:

```text
D:\RouteRanker-App\backend\data\operational\ridership\latest_cache.json
```

The service rejects any configured cache path outside the RouteRanker
application tree. It never writes to `D:\springboard`.

## Historical analytics endpoints

All Phase 3 analytics endpoints are read-only, versioned under `/api/v1`, and
derived from actual CTA daily ridership observations. They never call the model,
never use Bus Tracker vehicle or prediction telemetry as ridership, and never
write to `D:\springboard`.

```text
GET /api/v1/analytics/routes
GET /api/v1/analytics/routes/ranking
GET /api/v1/analytics/routes/extremes
GET /api/v1/analytics/temporal/series
GET /api/v1/analytics/temporal/day-of-week
GET /api/v1/analytics/temporal/peak-periods
GET /api/v1/analytics/routes/compare
GET /api/v1/analytics/network/summary
GET /api/v1/analytics/network/trends
GET /api/v1/analytics/network/contribution
GET /api/v1/analytics/quality/report
```

### Shared query parameters

| Parameter | Values | Default | Applies to |
|---|---|---|---|
| `dataset` | `frozen_raw`, `p2_features`, `provisional_raw` | `frozen_raw` | all endpoints |
| `start_date`, `end_date` | inclusive ISO `YYYY-MM-DD` | dataset coverage | all endpoints |
| `routes` | repeated route strings, e.g. `routes=1&routes=X9` | all observed routes | route and temporal endpoints; required for comparison |
| `metric` | `total_rides`, `avg_daily_rides` | endpoint-specific | rankings, extremes, temporal, comparison |
| `direction` | `asc`, `desc` | `desc` | ranking |
| `limit` / `top` | `1`–`200` | endpoint-specific | rankings/extremes use `limit`; peak periods and contribution accept `top` as an audit-compatible alias |
| `min_observation_days` | `1`–`730` | `1` for route summaries; `30` for ranking/extremes | routes, ranking, extremes |
| `granularity` | series: `day`, `week`, `month`; peaks: `day_of_week`, `week`, `month`, `weekday_weekend` | `day` / `day_of_week` | temporal and network series, peak periods, comparison |
| `baseline_start_date`, `baseline_end_date` | inclusive ISO dates, must end before the current window | omitted | comparison |
| `expected_routes_source` | `known_catalog`, `observed` | `known_catalog` | quality report |
| `sample_limit` | `1`–`200` | `20` | quality report |

`frozen_raw` and `p2_features` are limited to the frozen window
`2024-08-01` through `2026-07-31`. `p2_features` reads the processed grid but only
the observed `rides` column is treated as ridership; derived lag fields are not
analytics inputs. `provisional_raw` is off by default, requires a `start_date`
after `2026-07-31`, and is marked `frozen=false` in every response.

### Metric definitions

- `total_rides = sum(rides)` over selected observed route-days.
- `avg_daily_rides = total_rides / observed_days`, where `observed_days` is the
  count of distinct observed dates for that route.
- `coverage_fraction = observed_days / expected_days`. Missing observations are
  never imputed, interpolated, or zero-filled.
- Ranking is descriptive, stable, and deterministic: sort by the selected metric
  in `asc`/`desc` order, then by route string ascending. Routes below
  `min_observation_days` appear in `excluded_routes`.
- Week buckets start on Monday; month buckets use `YYYY-MM`.
- `day_of_week` uses calendar `weekday()` (`0=Monday`), and `weekday_weekend`
  derives from the calendar date rather than the raw `daytype` field.
- Peak periods are the highest observed daily-level buckets. Hour-of-day peaks
  are unsupported and return HTTP 422; GTFS `stop_times` are scheduled times and
  are not used as observed boarding hours.
- Comparison series align on explicit windows. Dates without observations for
  every requested route are reported in `missing_dates`, not as zero-ride rows.
  Growth is returned only when both baseline dates are supplied; a zero baseline
  returns `change_pct=null` with reason `zero_baseline`.
- Network contribution shares use one denominator: the sum of observed rides
  across all routes in the selected window.

### Response structure

Every response uses a strict Pydantic model with an `AnalyticsMeta` object:

```text
generated_at          ISO timestamp when the response was produced
as_of                 ISO date of the latest observation used
source                logical source identifier, e.g. "cta_ridership_raw:frozen"
source_updated_at     null for historical files
source_hash           SHA-256 of the source file actually read
freshness             { status, age_days, threshold_days, as_of, source_updated_at }
coverage_start        selected inclusive start date
coverage_end          selected inclusive end date
dataset               frozen_raw|p2_features|provisional_raw
frozen                boolean
row_count             number of source rows used
route_count           number of routes represented
metric_definition     human-readable formula
exclusions            same policy exclusions as excluded_routes
excluded_routes       explicit unknown/no-observation/low-observation routes
limitations           explicit caveats, including daily-only ridership
```

A real example of the `/analytics/routes` structure for route `79` on
`2024-08-01` is:

```json
{
  "routes": [
    {
      "route": "79",
      "observed_days": 1,
      "expected_days": 1,
      "coverage_fraction": 1.0,
      "total_rides": 15493,
      "avg_daily_rides": 15493.0,
      "first_date": "2024-08-01",
      "last_date": "2024-08-01"
    }
  ],
  "meta": {
    "generated_at": "<computed-utc-timestamp>",
    "as_of": "2024-08-01",
    "source": "cta_ridership_raw:frozen",
    "source_updated_at": null,
    "source_hash": "<sha256-of-the-source-file-read>",
    "freshness": {
      "status": "stale",
      "age_days": "<utc-today-minus-2024-08-01>",
      "threshold_days": 30,
      "as_of": "2024-08-01",
      "source_updated_at": null
    },
    "coverage_start": "2024-08-01",
    "coverage_end": "2024-08-01",
    "dataset": "frozen_raw",
    "frozen": true,
    "row_count": 1,
    "route_count": 1,
    "metric_definition": "Observed daily route rides; average uses distinct observed route-days.",
    "exclusions": [],
    "excluded_routes": [],
    "limitations": [
      "Daily passenger ridership only; no hourly ridership data is available.",
      "Missing observations are never imputed, interpolated, or zero-filled.",
      "CTA Bus Tracker vehicle and prediction telemetry is never used as ridership.",
      "Frozen historical window is 2024-08-01 to 2026-07-31."
    ]
  }
}
```

The quality endpoint additionally returns `summary`, `missing_dates`,
`missing_routes`, `duplicate_keys`, `coverage_by_route`, `freshness`, and
`source_hash`. It is the only endpoint that tolerates duplicate or invalid source
rows in order to report them; all other analytics endpoints fail closed when
those defects are present.

### Caching and errors

A bounded process-local read-through cache stores computed aggregates keyed by
dataset, source signature, window, routes, granularity, metric, limit, and policy.
Freshness is recomputed at serve time, so a cached response cannot appear fresh
merely because it was recently cached. Cache settings are optional environment
variables documented in `.env.example`:

```text
ROUTERANKER_ANALYTICS_CACHE_TTL_SECONDS=300
ROUTERANKER_ANALYTICS_CACHE_MAX_ENTRIES=32
ROUTERANKER_ANALYTICS_MAX_ROUTES=50
ROUTERANKER_ANALYTICS_MAX_POINTS=5000
ROUTERANKER_ANALYTICS_MIN_OBSERVATION_DAYS=30
ROUTERANKER_ANALYTICS_SAMPLE_LIMIT=20
```

Invalid dates, inverted windows, unknown datasets/metrics/granularities, too many
routes, and excessive limits return HTTP 422 with `code="validation_error"`.
Missing or unreadable historical sources return HTTP 503 with
`code="analytics_data_unavailable"`. Missing settings return HTTP 503 with
`code="analytics_configuration_error"`.

The raw source contains actual rows through `2026-09-30`, but the frozen serving
window ends `2026-07-31`. As of `2026-11-28`, frozen data is stale under the
30-day ridership freshness threshold; post-freeze rows are available only under
explicit `provisional_raw` requests and remain outside the frozen modelling data.

## Historical replay endpoints

Phase 5 replay adds playback state over the same verified daily ridership
observations used by Phase 3. It is **historical passenger-ridership replay**,
not live GPS replay. It never fabricates passenger counts, bus positions,
hourly ridership, imputed values, interpolated values, or zero-filled rides.

```text
POST /api/v1/replay/sessions
GET  /api/v1/replay/sessions/{session_id}
POST /api/v1/replay/sessions/{session_id}/control
GET  /api/v1/replay/sessions/{session_id}/data?selected_date=YYYY-MM-DD
GET  /api/v1/replay/sessions/{session_id}/statistics
POST /api/v1/replay/compare
```

| Endpoint | Purpose |
|---|---|
| `POST /replay/sessions` | Create a bounded, process-local session for a date or inclusive date range. |
| `GET /replay/sessions/{session_id}` | Retrieve playback state, position, speed, window, route scope, and provenance. |
| `POST /replay/sessions/{session_id}/control` | Start, pause, resume, reset, seek, change speed, or advance playback. |
| `GET /replay/sessions/{session_id}/data` | Read observed daily route rides and network totals for one date. |
| `GET /replay/sessions/{session_id}/statistics` | Read route-level and network-level statistics for the whole session window. |
| `POST /replay/compare` | Compare two explicit historical periods using Phase 3 alignment and growth logic. |

### Session creation parameters

```json
{
  "dataset": "frozen_raw",
  "start_date": "2024-08-01",
  "end_date": "2024-08-14",
  "routes": ["1", "79"],
  "metric": "avg_daily_rides",
  "speed": 1.0
}
```

| Parameter | Values | Default | Rule |
|---|---|---|---|
| `dataset` | `frozen_raw`, `p2_features`, `provisional_raw` | `frozen_raw` | Uses the Phase 3 dataset policy; no dataset path is modified. |
| `date` | ISO `YYYY-MM-DD` | omitted | Selects a one-day replay; mutually exclusive with `start_date`/`end_date`. |
| `start_date`, `end_date` | inclusive ISO dates | dataset coverage | Inverted ranges return HTTP 422. |
| `routes` | repeated route strings, e.g. `1`, `X9` | all observed routes | Normalized and bounded by `analytics_max_routes`; unknown routes stay explicit. |
| `metric` | `total_rides`, `avg_daily_rides` | `avg_daily_rides` | Descriptive Phase 3 metric only; no model score. |
| `speed` | `0.5`, `1.0`, `2.0`, `4.0`, `8.0` | `1.0` | Any other speed returns HTTP 422. |

Sessions are held in memory only, capped at 64 entries, and evicted oldest-first
when the cap is reached. A session's timeline is every calendar date in its
resolved window; it is bounded by the existing `analytics_max_points` setting.
The backend does not run a timer. Clients move playback through `control`.

### Replay controls

`POST /replay/sessions/{session_id}/control` accepts exactly one action and
only the fields that action requires:

| Action | Required field | Behavior |
|---|---|---|
| `start` | — | Move an idle or paused session to `playing`; restart a completed session at position 0. |
| `pause` | — | Move only a `playing` session to `paused`. |
| `resume` | — | Move only a `paused` session to `playing`. |
| `reset` | — | Return to `idle`, position 0. |
| `seek` | `date` | Set the position to an ISO date inside the session window; out-of-window dates return HTTP 422. Dates without observations remain valid missing dates. |
| `speed` | `speed` | Set one of the five allowed speed values. |
| `advance` | optional `steps` (`0`–`10000`, default `1`) | While `playing`, move zero dates for `steps=0`, otherwise `max(1, ceil(steps * speed))` timeline dates; reaching the last date sets `completed`. |

Invalid state transitions, such as `pause` before `start` or `advance` while
paused, return HTTP 422 with `code="validation_error"`. A control response is
the full updated session state.

### Response structures

`POST /replay/sessions`, `GET /replay/sessions/{session_id}`, and every control
response use `ReplaySessionState`:

```text
session_id        opaque UUID
status            idle|playing|paused|completed
dataset           frozen_raw|p2_features|provisional_raw
window            { start, end }
routes            normalized requested route identifiers
metric            total_rides|avg_daily_rides
speed             0.5|1.0|2.0|4.0|8.0
position          zero-based index into the calendar timeline
timeline_length   inclusive calendar dates in the window
current_date      ISO date at the current position
created_at        UTC creation timestamp
updated_at        UTC last-control timestamp
limitations       replay and dataset caveats
meta              full Phase 3 AnalyticsMeta provenance object
```

`GET /replay/sessions/{session_id}/data` uses `ReplayFrame`. `selected_date` is
optional; when omitted, the current playback date is used. Reading a frame does
not change session state.

```text
session_id        opaque UUID
date              ISO date represented by this frame
position          zero-based timeline index
session_status    current playback status
missing_date      true only when no route observations exist for that date
network           null when the date is missing; otherwise unfiltered network totals
routes            one row per requested route, or one per observed route if unfiltered
missing_routes    requested routes with no observation on this date
limitations       explicit replay caveats
meta              Phase 3 provenance from the route query
```

Each route row contains `route`, `rides`, `avg_daily_rides`, `observed`, and
`reason`. Missing route rows use `rides=null` and `avg_daily_rides=null`; never
`0`. `reason` is `unknown_route` or `no_observation_on_date`. Network rows use
`network_total_rides`, `avg_daily_network_rides`, `observed_days`,
`route_count`, and `latest_date`.

An exact real-data frame for route `79` on `2024-08-01` has this shape:

```json
{
  "session_id": "<uuid>",
  "date": "2024-08-01",
  "position": 0,
  "session_status": "idle",
  "missing_date": false,
  "network": {
    "network_total_rides": 21626,
    "avg_daily_network_rides": 21626.0,
    "observed_days": 1,
    "route_count": 3,
    "latest_date": "2024-08-01"
  },
  "routes": [
    {
      "route": "79",
      "rides": 15493,
      "avg_daily_rides": 15493.0,
      "observed": true,
      "reason": null
    }
  ],
  "missing_routes": [],
  "limitations": [
    "Replay advances over calendar dates only; daily ridership is never labelled hourly.",
    "No bus GPS positions, synthetic passenger counts, imputation, interpolation, or zero-fill is used.",
    "Replay sessions are process-local and are not persisted between backend restarts.",
    "The backend does not run a timer; clients advance playback through the control endpoint."
  ],
  "meta": {
    "source": "cta_ridership_raw:frozen",
    "source_hash": "<sha256-of-the-source-file-read>",
    "dataset": "frozen_raw",
    "frozen": true,
    "coverage_start": "2024-08-01",
    "coverage_end": "2024-08-01",
    "row_count": 1,
    "route_count": 1
  }
}
```

Only the fields needed to show the replay contract are expanded above; the
actual `meta` object contains every Phase 3 `AnalyticsMeta` field documented in
the historical analytics section.

`GET /replay/sessions/{session_id}/statistics` returns:

```text
session_id      opaque UUID
window          { start, end }
routes          complete Phase 3 RoutesResponse for the session's route scope
network         complete Phase 3 NetworkSummaryResponse, never route-filtered
missing_dates   calendar dates in the window with no observation in that scope
limitations     replay and dataset caveats
```

`POST /replay/compare` accepts `dataset`, `routes` (at least one),
`current_start_date`, `current_end_date`, `baseline_start_date`,
`baseline_end_date`, `metric`, and `granularity`. The baseline must end before
the current window starts. Its response contains `dataset`, `metric`,
`current_window`, `baseline_window`, the complete Phase 3
`RouteComparisonResponse` as `routes`, and unfiltered `network_current` and
`network_baseline` summaries.

### Replay formulas, provenance, and errors

- Replay route rides are the observed `rides` value for that route and date;
  `avg_daily_rides` over one day equals that observed value.
- Network totals sum all observed route rides on the selected date. Route
  filters affect `routes`, never `network`.
- `missing_dates` are enumerated from the selected calendar window and checked
  against real source observations. They are not inferred from neighbouring
  dates.
- Every state, frame, statistics, and comparison response carries Phase 3
  provenance: `generated_at`, `as_of`, logical `source`, `source_hash`,
  `freshness`, selected `coverage_start`/`coverage_end`, `dataset`, `frozen`,
  `row_count`, and `route_count`. Historical `source_updated_at` is `null`.
- The default `frozen_raw` scope is limited to `2024-08-01` through
  `2026-07-31`. The verified raw source itself spans `2001-01-01` through
  `2026-09-30`; dates before the frozen start and after `2026-07-31` are not
  part of frozen replay. Post-freeze dates require explicit
  `provisional_raw` and are marked `frozen=false`. As of `2026-11-28`, frozen
  data is stale under the 30-day freshness threshold.
- Invalid requests, inverted or out-of-window dates, disallowed speeds,
  unwanted extra fields, missing action fields, invalid state transitions, and
  invalid comparison windows return HTTP 422 with `code="validation_error"`.
- Unknown or evicted sessions return HTTP 404 with
  `code="replay_session_not_found"`. Missing or unreadable historical sources
  return HTTP 503 with `code="analytics_data_unavailable"`; invalid settings
  return HTTP 503 with `code="analytics_configuration_error"`.
- All replay request and response models use `extra="forbid"`. No new
  dependency or environment setting was introduced; replay reuses the existing
  analytics cache, bounds, repository, and freshness policy.

Limitations:

- Replay is daily-only. No hourly ridership is derived from GTFS stop times.
- No bus GPS or vehicle telemetry is part of replay.
- Missing route/date observations remain null and are never zero-filled.
- Session state is process-local, not durable, and is lost on restart or
  eviction.
- The backend never advances a session automatically; clients issue control
  calls.
- Network statistics are intentionally unfiltered even when a route filter is
  active.

## Route optimization endpoints

Phase 6 adds route scoring, service-gap signals, opportunity ranking, and
scenario simulation. It is an evidence layer over Phase 3 ridership analytics
and the verified GTFS-derived schedule output. A scenario is **hypothetical**:
it never describes a real CTA operational change.

```text
GET  /api/v1/optimization/demand-bands?dataset=frozen_raw&start_date=YYYY-MM-DD&end_date=YYYY-MM-DD&metric=avg_daily_rides
GET  /api/v1/optimization/routes/{route}/summary?dataset=frozen_raw&start_date=YYYY-MM-DD&end_date=YYYY-MM-DD&metric=avg_daily_rides
GET  /api/v1/optimization/opportunities?dataset=frozen_raw&start_date=YYYY-MM-DD&end_date=YYYY-MM-DD&metric=avg_daily_rides&limit=20
POST /api/v1/optimization/scenarios
```

| Endpoint | Purpose |
|---|---|
| `GET /optimization/demand-bands` | Separate observed routes into `high_demand`, `low_demand`, and `typical` groups. |
| `GET /optimization/routes/{route}/summary` | Return one route's demand, schedule, aligned comparison, gap signal, assumptions, and provenance. |
| `GET /optimization/opportunities` | Rank routes that have both real ridership and aligned verified schedule evidence. |
| `POST /optimization/scenarios` | Compare a real baseline schedule with a hypothetical trip or multiplier adjustment. |

The three GET endpoints accept `dataset`, `start_date`, `end_date`, and `metric`
as query parameters. Only `POST /api/v1/optimization/scenarios` carries the
window in its JSON body (`date` or `start_date`/`end_date`, mutually exclusive).
Route identifiers such as `X9` stay exact after whitespace trimming. These Phase 6
endpoints do not call the forecasting model, read Bus Tracker telemetry, write to
`D:\springboard`, or change a Phase 3/4/5 contract. The additive Phase 7
`POST /api/v1/optimization/scenarios/with-forecast` combines observed scenario
evidence with a separately labelled one-day-ahead prediction; see the Phase 7
section above.

### Scenario request

```json
{
  "route": "1",
  "dataset": "frozen_raw",
  "date": "2026-07-30",
  "metric": "avg_daily_rides",
  "frequency_multiplier": 1.5
}
```

| Field | Rule |
|---|---|
| `route` | Required real CTA route identifier. Unknown routes return HTTP 422. |
| `dataset`, `metric`, `date`, `start_date`, `end_date` | Same scope and window rules as Phase 3; `date` is mutually exclusive with the range. |
| `frequency_multiplier` | `> 0`; scales verified scheduled trips and service hours by the same factor. Mutually exclusive with `trip_delta`. |
| `trip_delta` | Non-zero integer added to scheduled trips on every observed schedule row; service hours scale by the resulting trip ratio. |
| `min_scheduled_trips`, `max_scheduled_trips` | Optional constraints on the proposed mean scheduled trips. |

Exactly one adjustment is required. Zero/negative multipliers, both adjustments
together, neither adjustment, an inverted or out-of-window range, extra fields,
a delta that makes any observed date non-positive, and constraint violations are
rejected. A delta cannot scale service hours when a baseline date has zero
trips. All request and response models use `extra="forbid"`.

### Scoring, comparison, and scenario formulas

- `demand_score` is a deterministic midrank percentile of the selected real
  metric among routes observed in the same window:
  `100 * (fewer + (tied - 1) / 2) / (route_count - 1)`. A single observed route
  scores `50`. Bands are `high_demand` at `>= 75`, `low_demand` at `<= 25`, and
  `typical` otherwise; unavailable demand scores produce `unavailable`.
- `avg_scheduled_trips` and `avg_scheduled_service_hours` are means over real
  route-day rows in the verified schedule CSV. `observation_days` counts those
  rows; `expected_days` counts calendar dates in the window. Missing rows stay
  unavailable; they are never zero-filled.
- `rides_per_scheduled_trip` is computed only on dates where observed ridership
  and a verified schedule row both exist. It is
  `sum(observed rides) / sum(scheduled trips)` over those aligned dates, not
  observed load, crowding, capacity, or headway.
- `high_demand_low_scheduled_trips` requires a high-demand route whose mean
  scheduled trips are at or below the window median.
  `high_utilization_low_frequency` requires an aligned rides-per-trip percentile
  of at least `75` with mean scheduled trips at or below that median. Signal
  thresholds are descriptive; they claim no cause or operational improvement.
- `opportunity_score = min(100, 0.5 * demand_score + 0.5 * utilization_percentile + gap_bonus)`,
  where the gap bonus is `10` for `high_demand_low_scheduled_trips` and `5` for
  `high_utilization_low_frequency`. Only routes with aligned real evidence are
  ranked. Scores are deterministic, with route ID as the tie-break.
- A multiplier scenario sets proposed trips and hours to
  `baseline * multiplier`. A trip-delta scenario adds the delta to each baseline
  row's trips and multiplies service hours by
  `proposed total trips / baseline total trips`. Absolute change is
  `proposed mean - baseline mean`; percentage change is absolute change divided
  by the real baseline mean. Percentages are null when the baseline is zero.

### Provenance, assumptions, and errors

The schedule source is
`D:\springboard\data\processed\cta_v1\expanded_scheduled_route_day_service.csv`.
It is read only after its SHA-256 matches the `outputs` entry in
`preprocessing_manifest.json` (verified source SHA-256
`2cf9bfbf10fedd8b6280577a4a899e647ce9011b367638bbee0155eb77654ff8`). Every
response includes `schedule_provenance` with the source and manifest hashes,
verification flag, load time, coverage, row count, snapshots, and limitations.
Every response also carries the full Phase 3 `meta` object. A hash mismatch,
unreadable source, duplicate key, or invalid row returns HTTP 503 with
`code="analytics_data_unavailable"`.

`forecast_route_supported` reports only membership in the frozen P2 training
catalog; it is not a prediction and does not change the 12-feature contract.
`capacity_change` is always `null` because no verified passenger-capacity source
exists. `unavailable_estimates` gives explicit reasons for capacity, headway,
ridership response, cost, and travel-time estimates. Assumptions and limitations
are returned on every optimization response.

Invalid routes, windows, adjustments, and constraints use the existing
structured envelope with HTTP 422 and `code="validation_error"`. Missing or
invalid settings return HTTP 503 with `code="analytics_configuration_error"`.
Schedule absence without source corruption returns a successful response with
`status="insufficient_schedule_data"` or `status="insufficient_data"` and null
metrics rather than an invented scenario.

Limitations:

- Scenario results are hypothetical schedule scaling only. They do not predict
  rider response, crowding, cost, travel time, or operational improvement.
- GTFS `frequencies.txt` has no data rows in the verified snapshots, so headway
  is unavailable and is never inferred.
- No verified passenger-capacity source exists; vehicle counts are never
  treated as passengers.
- Schedule coverage is `2025-11-23` through `2026-07-31`; dates outside it are
  unsupported for schedule comparison even if ridership exists.
- Live telemetry is never used as historical ridership or schedule evidence.
- Demand percentiles are relative to the routes observed in the selected
  window, not absolute service-quality grades.

## CTA Bus Tracker endpoints

```text
GET /api/v1/tracker/routes
GET /api/v1/tracker/vehicles?route=1
GET /api/v1/tracker/directions?route=1
GET /api/v1/tracker/stops?route=1&direction=Eastbound
GET /api/v1/tracker/stops?stop_id=123
GET /api/v1/tracker/predictions?stop_id=123&route=1&top=5
```

These endpoints call the documented CTA Bus Tracker v3 operations server-side:

| Endpoint | Upstream operation | Documented parameters used |
|---|---|---|
| `/tracker/routes` | `getroutes` | — |
| `/tracker/vehicles` | `getvehicles` | `rt`, `tmres=s` |
| `/tracker/directions` | `getdirections` | `rt` |
| `/tracker/stops` | `getstops` | `rt` + `dir`, or `stpid` |
| `/tracker/predictions` | `getpredictions` | `stpid`, optional `rt`, optional `top`, `tmres=s` |

`format=json` is added to every upstream request. The base URL is fixed in code
at `https://www.ctabustracker.com/bustime/api/v3` and cannot be redirected.
`route` and `stop_id` accept repeated query values or a comma-separated value.
Identifiers are validated and deduplicated; at most **10** `rt`, `stpid`, or
`vid` identifiers may be sent in one upstream request. `top` is limited to
1–50. Invalid input returns HTTP 422 before any upstream call.

Every response uses a stable envelope with `source`, `status`, `fetched_at`,
`source_timestamp`, `freshness`, `served_from_cache`, `cache_age_seconds`, and a
typed item array (`routes`, `vehicles`, `directions`, `stops`, or `predictions`).
`status="empty"` is valid when CTA has no data; no records are fabricated.

Vehicle example:

```json
{
  "source": "cta_bus_tracker_v3",
  "status": "ok",
  "fetched_at": "2026-11-27T12:00:00Z",
  "source_timestamp": "2026-11-27T11:59:30Z",
  "freshness": {
    "status": "fresh",
    "age_seconds": 30,
    "threshold_seconds": 120
  },
  "served_from_cache": false,
  "cache_age_seconds": 0.0,
  "vehicles": [
    {
      "vehicle_id": "1001",
      "route": "1",
      "destination": "Downtown",
      "latitude": 41.88,
      "longitude": -87.62,
      "heading": 90,
      "pattern_id": 123,
      "source_timestamp": "2026-11-27T11:59:30Z",
      "location_status": "fresh",
      "location_age_seconds": 30,
      "is_live": true,
      "delayed": false,
      "speed_mph": 12,
      "passenger_load": "EMPTY",
      "zone": null
    }
  ],
  "vehicle_count": 1
}
```

`is_live` is `true` only when `location_status` is `fresh` and the CTA
timestamp age is within `ROUTERANKER_CTA_TRACKER_VEHICLE_STALE_SECONDS`. Stale
locations are returned with `location_status="stale"` and `is_live=false`; they
are never described as live. When CTA omits `tmstmp`, the row is returned with
`location_status="unknown"`, `source_timestamp=null`,
`location_age_seconds=null`, and `is_live=false`. An invalid timestamp string is
rejected as a malformed upstream response; no positions or times are invented.
Prediction rows carry the same freshness logic via `status`, `age_seconds`, and
the 120-second prediction threshold. CTA local timestamps
(`YYYYMMDD HH:MM[:SS]`) are normalized to UTC in `America/Chicago`. CTA
publishes vehicle data about once every 30 seconds; `tmres=s` requests seconds
where available.

Prediction example:

```json
{
  "source": "cta_bus_tracker_v3",
  "status": "ok",
  "fetched_at": "2026-11-27T12:00:00Z",
  "source_timestamp": "2026-11-27T11:59:30Z",
  "freshness": {
    "status": "fresh",
    "age_seconds": 30,
    "threshold_seconds": 120
  },
  "served_from_cache": false,
  "cache_age_seconds": 0.0,
  "predictions": [
    {
      "stop_id": "123",
      "stop_name": "Michigan & Madison",
      "vehicle_id": "1001",
      "route": "1",
      "direction": "Eastbound",
      "destination": "Downtown",
      "prediction_type": "A",
      "predicted_timestamp": "2026-11-27T12:05:00Z",
      "generated_timestamp": "2026-11-27T11:59:30Z",
      "minutes": 5.0,
      "delayed": false,
      "dynamic_action": 18,
      "is_canceled": true,
      "status": "fresh",
      "age_seconds": 30,
      "passenger_load": "EMPTY"
    }
  ],
  "prediction_count": 1
}
```

Authentication is backend-only. Export
`CTA_BUS_TRACKER_API_KEY=<real-key>` in the service shell; `.env.example`
contains only the placeholder `CTA_BUS_TRACKER_API_KEY=<YOUR_CTA_BUS_TRACKER_API_KEY>`,
which is treated as unset. The key is sent only in the upstream query, never to
the frontend, never returned in an API response, and never written to logs or
cache. A transport-log redaction filter masks `key=...` values emitted by
`httpx`, including INFO-level request URLs. No live CTA call is made when the
key is unset.

Cache and polling strategy:

- In-memory process cache only; nothing is written to disk or `D:\springboard`.
- Realtime snapshots (vehicles/predictions) have a 15-second TTL.
- Reference snapshots (routes/directions/stops) have a 300-second TTL.
- A process-global minimum interval of 1 second throttles upstream calls even
  when cache keys differ; clients must not poll every browser independently.
- Upstream timeout is 10 seconds. A bounded retry (`cta_tracker_retries`, default
  1 with 0.5-second backoff) applies only to timeouts, transport failures, and
  HTTP 5xx responses. Authentication, rate-limit, validation, and malformed
  responses are never retried.
- Vehicle and prediction freshness is recomputed at serve time, including for
  cached rows, so a cached fresh row that crosses the 120-second threshold is
  returned as stale instead of being served as live.
- Repeated requests served from cache report `served_from_cache=true` and
  `cache_age_seconds`; no new upstream request is made.
- Structured error codes are `tracker_not_configured` (503),
  `cta_authentication_failed` (401), `cta_rate_limited` (429), `cta_no_data`
  (404), `cta_upstream_timeout` (504), `cta_invalid_response` (502), and
  `cta_upstream_error` (502). Parameter rejection remains `validation_error`
  (422). The message and code are returned in the stable error envelope; the
  credential is never included.

These endpoints are observational only. They do not call the forecast service,
enter the 12-feature contract, mix GPS into demand forecasting, or extend
coverage beyond `2026-07-31`.

## Live bus analytics endpoints

All live analytics endpoints are additive, versioned under `/api/v1`, and built
only from the normalized snapshots returned by the verified Bus Tracker
connector. They never call CTA directly, never synthesize vehicle positions,
and never treat vehicle counts, passenger-load labels, or predictions as
passenger counts.

```text
GET /api/v1/live-analytics/overview?route=1&stop_id=123
GET /api/v1/live-analytics/routes?route=1&route=X9
GET /api/v1/live-analytics/vehicles/distribution?route=1&limit=200
GET /api/v1/live-analytics/predictions?stop_id=123&route=1&top=10
GET /api/v1/live-analytics/status?route=1&stop_id=123
```

| Endpoint | Purpose | Required | Optional |
|---|---|---|---|
| `/live-analytics/overview` | Route-level live totals and route statuses, with optional prediction totals | `route` | `stop_id`, `top` |
| `/live-analytics/routes` | Detailed active/delayed/freshness counts by requested route | `route` | — |
| `/live-analytics/vehicles/distribution` | Active-vehicle shares plus real coordinates for map plotting | `route` | `limit` |
| `/live-analytics/predictions` | Arrival/departure analytics by stop, route, and direction | `stop_id` | `route`, `top` |
| `/live-analytics/status` | Health and freshness of the explicitly requested feeds | at least one of `route`, `stop_id` | the other identifier, `top` |

Query parameters:

| Parameter | Rule | Default |
|---|---|---|
| `route` | Repeated or comma-separated alphanumeric CTA route identifiers; at most 10 | required for overview/routes/distribution; optional elsewhere |
| `stop_id` | Repeated or comma-separated numeric CTA stop identifiers; at most 10 | required for predictions; optional elsewhere |
| `top` | CTA predictions-per-stop limit, 1–50 | omitted, letting CTA apply its default |
| `limit` | Maximum vehicle points returned by the distribution endpoint, 1–1000 | 200 |

### Live metric definitions

- `vehicle_count` is the number of CTA vehicle rows returned for the requested
  routes. It is not a passenger count.
- `active_vehicle_count` counts only rows whose connector `is_live` value is
  `true`, meaning CTA `tmstmp` produced a fresh location.
- `delayed_vehicle_count` and `delayed_prediction_count` use only the CTA `dly`
  field. No proximity, speed, or schedule-derived delay class is invented.
- Route `status` is `no_vehicles`, `stale`, `unknown`, or `live`. A route is
  `live` only when it has vehicles and every vehicle location is fresh. The
  least reassuring observed status wins.
- `share_active_pct = 100 * route_active_vehicles / total_active_vehicles` over
  the selected routes. If no active vehicles exist, every share is `0.0`.
- `arrival_prediction_count` uses CTA `typ=A`; `departure_prediction_count`
  uses `typ=D`. “Approaching” statistics are limited to CTA arrival
  predictions; no geographic proximity threshold is inferred.
- `canceled_prediction_count` preserves the connector's documented CTA `dyn`
  17/18 rule.
- `next_arrival_minutes` is the minimum fresh CTA `prdctdn` value among
  `typ=A` predictions. It is `null` when no fresh arrival countdown exists;
  stale countdowns are never promoted to live values.
- `overall_status` for feed status is `live`, `partial`, `stale`, `empty`, or
  `unknown`. `live=true` only when every requested feed is live.

### Actual CTA fields used

| Snapshot | CTA fields consumed |
|---|---|
| Vehicles (`getvehicles`) | `vid`, `rt`, `des`, `lat`, `lon`, `hdg`, `pid`, `tmstmp`, `dly`, `spd`, `psgld`, `zone` |
| Predictions (`getpredictions`) | `stpid`, `stpnm`, `vid`, `rt`, `rtdir`, `des`, `typ`, `prdtm`, `tmstmp`, `prdctdn`, `dly`, `dyn`, `psgld` |

The connector also supplies normalized `location_status`,
`location_age_seconds`, `is_live`, prediction `status`, `age_seconds`, and
`is_canceled` values derived from those source fields.

### Response structure

Every live analytics response uses strict Pydantic models with
`extra="forbid"`. Vehicle, prediction, freshness, and envelope fields reuse the
verified tracker schemas. The `meta` object on analytic responses contains the
same provenance fields as `/api/v1/tracker/*`:

```text
source                cta_bus_tracker_v3
status                ok|empty
fetched_at            UTC time the connector fetched the snapshot
source_timestamp      newest CTA source timestamp, or null
freshness             { status, age_seconds, threshold_seconds }
served_from_cache     connector cache hit flag
cache_age_seconds     age of a cached snapshot at serve time
is_live               true only for fresh real-time rows
```

Illustrative overview shape (values below show structure, not an observed CTA
snapshot):

```json
{
  "meta": {
    "source": "cta_bus_tracker_v3",
    "status": "ok",
    "fetched_at": "2026-11-28T12:00:00Z",
    "source_timestamp": "2026-11-28T11:59:30Z",
    "freshness": {
      "status": "fresh",
      "age_seconds": 30,
      "threshold_seconds": 120
    },
    "served_from_cache": false,
    "cache_age_seconds": 0.0,
    "is_live": true
  },
  "totals": {
    "requested_route_count": 1,
    "observed_route_count": 1,
    "vehicle_count": 2,
    "active_vehicle_count": 2,
    "delayed_vehicle_count": 0,
    "fresh_location_count": 2,
    "stale_location_count": 0,
    "unknown_location_count": 0
  },
  "routes": [
    {
      "route": "1",
      "status": "live",
      "vehicle_count": 2,
      "active_vehicle_count": 2,
      "delayed_vehicle_count": 0,
      "fresh_location_count": 2,
      "stale_location_count": 0,
      "unknown_location_count": 0,
      "latest_source_timestamp": "2026-11-28T11:59:30Z",
      "destination_counts": [{"value": "Downtown", "count": 2}],
      "passenger_load_counts": [{"value": "EMPTY", "count": 2}]
    }
  ],
  "prediction_summary": null,
  "limitations": [
    "Vehicle counts are CTA vehicle observations and are not passenger counts.",
    "Live status uses CTA source timestamps; stale or unknown rows are never described as live.",
    "Arrival analytics uses only CTA typ=A predictions; no proximity threshold is inferred.",
    "Delay counts preserve the CTA dly field; no delay classification is inferred.",
    "Canceled predictions preserve the connector's documented CTA dyn 17/18 rule.",
    "Bus Tracker telemetry is not ridership and is never used by the model or historical analytics."
  ]
}
```

Illustrative prediction shape:

```json
{
  "meta": {
    "source": "cta_bus_tracker_v3",
    "status": "ok",
    "fetched_at": "2026-11-28T12:00:00Z",
    "source_timestamp": "2026-11-28T11:59:30Z",
    "freshness": {
      "status": "fresh",
      "age_seconds": 30,
      "threshold_seconds": 120
    },
    "served_from_cache": false,
    "cache_age_seconds": 0.0,
    "is_live": true
  },
  "summary": {
    "requested_stop_count": 1,
    "requested_route_count": 1,
    "prediction_count": 1,
    "arrival_prediction_count": 1,
    "departure_prediction_count": 0,
    "delayed_prediction_count": 0,
    "canceled_prediction_count": 0,
    "fresh_prediction_count": 1,
    "stale_prediction_count": 0,
    "next_arrival_minutes": 5.0
  },
  "groups": [
    {
      "stop_id": "123",
      "stop_name": "Michigan & Madison",
      "route": "1",
      "prediction_count": 1,
      "arrival_prediction_count": 1,
      "departure_prediction_count": 0,
      "delayed_prediction_count": 0,
      "canceled_prediction_count": 0,
      "fresh_prediction_count": 1,
      "stale_prediction_count": 0,
      "next_arrival_minutes": 5.0,
      "latest_source_timestamp": "2026-11-28T11:59:30Z",
      "directions": [
        {
          "direction": "Eastbound",
          "prediction_count": 1,
          "arrival_prediction_count": 1,
          "departure_prediction_count": 0,
          "delayed_prediction_count": 0,
          "next_arrival_minutes": 5.0
        }
      ]
    }
  ],
  "predictions": [
    {
      "stop_id": "123",
      "stop_name": "Michigan & Madison",
      "vehicle_id": "1001",
      "route": "1",
      "direction": "Eastbound",
      "destination": "Downtown",
      "prediction_type": "A",
      "predicted_timestamp": "2026-11-28T12:05:00Z",
      "generated_timestamp": "2026-11-28T11:59:30Z",
      "minutes": 5.0,
      "delayed": false,
      "dynamic_action": null,
      "is_canceled": false,
      "status": "fresh",
      "age_seconds": 30,
      "passenger_load": "EMPTY"
    }
  ],
  "limitations": [
    "Vehicle counts are CTA vehicle observations and are not passenger counts.",
    "Live status uses CTA source timestamps; stale or unknown rows are never described as live.",
    "Arrival analytics uses only CTA typ=A predictions; no proximity threshold is inferred.",
    "Delay counts preserve the CTA dly field; no delay classification is inferred.",
    "Canceled predictions preserve the connector's documented CTA dyn 17/18 rule.",
    "Bus Tracker telemetry is not ridership and is never used by the model or historical analytics.",
    "next_arrival_minutes is omitted when no fresh CTA typ=A countdown is available."
  ]
}
```

The `predictions` array contains the same normalized fields as
`/api/v1/tracker/predictions`.

### Caching, freshness, and errors

No new cache, credential, dependency, or setting was added. Live analytics
reuses the connector's 15-second realtime cache, 300-second reference cache,
global request throttle, serve-time freshness recomputation, and
`CTA_BUS_TRACKER_API_KEY` configuration. Cached fresh rows that cross the
120-second vehicle or prediction threshold are returned as stale and lose
`is_live`.

Empty CTA results remain `status="empty"` with no fabricated rows. Missing
timestamps remain `unknown`; stale rows remain `stale`; neither is described as
live. Upstream failures use the existing tracker error envelope and codes:
`tracker_not_configured` (503), `cta_authentication_failed` (401),
`cta_rate_limited` (429), `cta_no_data` (404), `cta_upstream_timeout` (504),
`cta_invalid_response` (502), and `cta_upstream_error` (502). Invalid route,
stop, `top`, `limit`, or missing feed selection returns HTTP 422 with
`code="validation_error"`.

Limitations:

- CTA Bus Tracker does not provide passenger counts; these endpoints describe
  vehicle telemetry and arrival predictions only.
- Hour-of-day demand, delay duration, schedule adherence, and geographic
  proximity classification are not inferred.
- Feed status checks only the feeds explicitly requested by `route` and/or
  `stop_id`; route identifiers do not filter the prediction health check.
- The distribution endpoint caps map points at 1000 and reports
  `vehicles_truncated` when the CTA response exceeds `limit`.
- All data is process-local and in memory; no durable live-analytics history is
  written to `D:\springboard` or anywhere else.
- Live telemetry never enters the frozen model, the 12-feature contract, or the
  historical analytics engine.

## Phase 8.1 Bus Tracker diagnosis

Phase 8.1 separated three failures that previously looked similar:

1. The frontend default base URL is `http://127.0.0.1:8000`, but no backend
   process was listening on port 8000. A direct request failed before reaching
   FastAPI. Start the backend with the command above before using the dashboard.
2. No `CTA_BUS_TRACKER_API_KEY` was configured in the service environment. The
   backend now returns `503` with `code="tracker_not_configured"` instead of a
   generic outage. CTA itself was reachable; a controlled dummy-key request
   returned CTA's documented `Invalid API access key supplied` error.
3. CTA Bus Tracker publishes about once every 30 seconds. Vehicle freshness is
   derived from CTA `tmstmp`, not from browser time. Missing timestamps are
   `unknown` and never live; cached rows are re-evaluated at serve time.

Evidence, CORS/preflight checks, timestamp policy sources, and test counts are
recorded in `D:\RouteRanker-App\phase8_diagnostics\PHASE8_1_REPORT.md`.

## Architecture

- `app/api/v1/forecast.py` handles HTTP request/response concerns.
- `app/api/v1/ridership.py` exposes the live ridership snapshot endpoint and
  maps source failures to structured HTTP errors.
- `app/api/v1/tracker.py` exposes the five CTA Bus Tracker endpoints, validates
  query parameters, and maps upstream failures to structured HTTP errors.
- `app/api/v1/analytics.py` exposes the eleven read-only historical analytics
  endpoints and maps analytics-layer failures to structured HTTP errors.
- `app/api/v1/live_analytics.py` exposes the five live Bus Tracker analytics
  endpoints and reuses the verified tracker dependency and error mapping.
- `app/api/v1/replay.py` exposes the six historical replay endpoints and maps
  replay session, validation, configuration, and data errors to the shared
  structured envelope.
- `app/api/v1/optimization.py` exposes the four route optimization endpoints and
  reuses the shared structured error envelope.
- `app/schemas/analytics.py` validates and serializes strict analytics responses.
- `app/schemas/live_analytics.py` validates and serializes strict live-analytics
  responses, reusing tracker envelope, vehicle, prediction, and freshness models.
- `app/schemas/replay.py` validates strict replay session, control, comparison,
  frame, statistics, and state payloads without extra fields.
- `app/schemas/optimization.py` validates strict demand, summary, opportunity,
  and scenario payloads without extra fields.
- `app/schemas/forecast.py` validates the forecast request and serializes responses.
- `app/schemas/ridership.py` validates and serializes live ridership responses.
- `app/schemas/tracker.py` validates and serializes stable Bus Tracker responses.
- `app/services/forecast.py` orchestrates Phase 3 feature generation and the
  verified model, caches readiness, and applies the nonnegative floor.
- `app/services/cta_socrata.py` retrieves, paginates, validates, and caches live
  ridership; it is isolated from forecast history and feature logic.
- `app/services/cta_bus_tracker.py` is the only CTA Bus Tracker v3 client. It
  validates inputs, normalizes upstream rows, caches snapshots, throttles
  requests, and never exposes or logs the API key.
- `app/services/live_analytics_service.py` groups and summarizes tracker
  snapshots without opening an HTTP connection or deriving synthetic values.
- `app/services/analytics_common.py` defines the dataset/metric vocabulary,
  validation helpers, freshness calculation, and limitation constants.
- `app/services/analytics_repository.py` reads approved CSV files only, hashes
  their bytes, and builds immutable in-memory indexes.
- `app/services/analytics_metrics.py` holds pure aggregation functions with no
  I/O and no imputation.
- `app/services/analytics_service.py` resolves queries, enforces policies,
  attaches provenance, and owns the bounded aggregate cache.
- `app/services/replay_service.py` owns bounded process-local session state and
  delegates all historical reads to the Phase 3 analytics service and repository.
- `app/services/optimization_schedule_repository.py` verifies and reads only the
  manifest-matched GTFS-derived route-day service CSV.
- `app/services/optimization_service.py` composes Phase 3 analytics with the
  verified schedule source; it owns scoring, gap signals, ranking, and scenario
  scaling without invoking the model or duplicating Phase 3 aggregates.
- `app/services/historical_features.py` remains the only Phase 3 feature source.
- `app/services/model_loading.py` remains the only frozen artifact loader.
- `app/core/config.py` supplies frozen paths and filenames from environment
  variables; it never opens frozen files itself.

Prediction input is always:

```python
frame[contract.names]
```

and the nonnegative floor is applied outside the fitted pipeline:

```python
np.maximum(pipeline.predict(frame[contract.names]), 0.0)
```

## Start the backend

From `D:\RouteRanker-App\backend`:

```powershell
& 'D:\RouteRanker-App\backend\.venv\Scripts\python.exe' -m uvicorn app.main:app --reload
```

API docs are available at `http://127.0.0.1:8000/docs`.

## Run tests

From `D:\RouteRanker-App\backend`:

```powershell
& 'D:\RouteRanker-App\backend\.venv\Scripts\python.exe' -m pytest -q
```

Dependency consistency:

```powershell
& 'D:\RouteRanker-App\backend\.venv\Scripts\python.exe' -m pip check
```

Phase 6 endpoint coverage is in `tests/test_optimization_api.py`; its controlled
fixtures in `tests/optimization_fixtures.py` use exact real ridership and
GTFS-derived schedule rows and never synthesize operational values.

Frozen verification tests are opt-in and are skipped by default:

```powershell
$env:ROUTERANKER_FROZEN_MODEL_LOAD = '1'
$env:ROUTERANKER_FROZEN_PREDICTION_REPRODUCTION = '1'
& 'D:\RouteRanker-App\backend\.venv\Scripts\python.exe' -m pytest tests/test_model_loading.py tests/test_prediction_reproduction.py -q
```

## Model artifact configuration

Export the `ROUTERANKER_*` variables from `D:\RouteRanker-App\.env.example` in
the service shell. Uvicorn does not load that file automatically.

Required frozen settings for forecasting:

```text
ROUTERANKER_ARTIFACT_ROOT=D:\springboard\data\processed\models
ROUTERANKER_MODEL_FILE=p2_rf_demand.joblib
ROUTERANKER_SERVING_BUNDLE=serving_bundle.joblib
ROUTERANKER_FEATURE_CONTRACT=feature_contract.json
ROUTERANKER_CTA_PROCESSED_DIR=D:\springboard\data\processed\cta_v1
ROUTERANKER_PREPROCESSING_MANIFEST=preprocessing_manifest.json
ROUTERANKER_P2_FEATURES_FILE=daily_forecasting_features_p2.csv
ROUTERANKER_HISTORY_ROOT=D:\springboard\data\raw\ridership
ROUTERANKER_HISTORY_FILE=cta_ridership.csv
```

Artifacts are accessed read-only at their approved frozen paths. They are never
copied into the application, retrained, or modified. Hash verification is
performed before loading, and the selected model cannot be substituted.

Runtime versions are pinned and verified: Python 3.15.2, scikit-learn 1.9.1,
pandas 3.1.1, numpy 2.5.4, and joblib 1.6.0.

The verified readiness context is cached for the process lifetime. A process
restart is required after any approved artifact or configuration change.

## Live ridership configuration

The Socrata resource URL (`jyb9-n7fm`) is fixed in code so the connector cannot
be redirected to another dataset. The public endpoint does not require a token;
if `ROUTERANKER_SOCRATA_APP_TOKEN` is set, it is sent only from the backend in
the `X-App-Token` header and is never exposed in a response.

```text
ROUTERANKER_SOCRATA_TIMEOUT_SECONDS=15
ROUTERANKER_SOCRATA_RETRIES=2
ROUTERANKER_SOCRATA_RETRY_BACKOFF_SECONDS=0.5
ROUTERANKER_SOCRATA_PAGE_SIZE=1000
ROUTERANKER_SOCRATA_MAX_PAGES=10
ROUTERANKER_RIDERSHIP_CACHE_PATH=D:\RouteRanker-App\backend\data\operational\ridership\latest_cache.json
ROUTERANKER_RIDERSHIP_CACHE_TTL_SECONDS=3600
ROUTERANKER_RIDERSHIP_FRESHNESS_DAYS=30
```

Live records are stored only in the operational cache above. They are never
written into `D:\springboard`, never overwrite `cta_ridership.csv`, and never
become inputs to `p2_rf_demand`.

## CTA Bus Tracker configuration

```text
CTA_BUS_TRACKER_API_KEY=<real-key-exported-in-service-shell>
ROUTERANKER_CTA_TRACKER_TIMEOUT_SECONDS=10
ROUTERANKER_CTA_TRACKER_MIN_REQUEST_INTERVAL_SECONDS=1
ROUTERANKER_CTA_TRACKER_REALTIME_CACHE_TTL_SECONDS=15
ROUTERANKER_CTA_TRACKER_REFERENCE_CACHE_TTL_SECONDS=300
ROUTERANKER_CTA_TRACKER_VEHICLE_STALE_SECONDS=120
ROUTERANKER_CTA_TRACKER_PREDICTION_STALE_SECONDS=120
```

The upstream base URL is fixed in code. All Phase 8 tests mock external calls;
no real CTA Bus Tracker request is made during the test suite.

## Known limitations

- Frozen target coverage ends `2026-07-31`; later dates need an approved
  operational history source. Live ridership records are intentionally separate
  and do not extend forecast coverage.
- The live ridership endpoint exposes observations only. It does not generate
  forecasts, optimize routes, or write operational data into model history.
- Bus Tracker data is transient, in-memory, and observational. Stale vehicle
  locations are flagged, and GPS coordinates never enter demand forecasting.
- No raw GTFS parser, database, authentication, frontend, or deployment is
  included in the backend; optimization reads only the pre-verified derived
  schedule CSV.
- `POST /api/v1/forecast` has no optional parameters; batch forecasts are
  available only through `POST /api/v1/forecast/routes` (horizon 1, frozen dates).
- Unsupported routes and missing required history are withheld rather than
  scored.
- The public API exposes verified model, bundle, contract, evaluation report,
  and CSV artifact hashes through Phase 7 provenance endpoints. It does not
  expose raw feature rows or pipeline internals.

## Phase 8 integration contract

The complete frontend integration specification is
`docs/PHASE_8_BACKEND_INTEGRATION_SPEC.md`. It inventories all 45 registered
OpenAPI operations, their parameters, response schemas, sources, and error
codes, plus UI state guidance and dashboard data dependencies.

Client-facing rules:

- Use the hardcoded prefix `/api/v1` for every call. `ROUTERANKER_API_PREFIX`
  is parsed by settings but is not used by route registration.
- Use `/api/v1/health` and `/api/v1/health/ready`. The root aliases `/health`
  and `/health/ready` remain for compatibility but are not the canonical URLs.
- Every error has a top-level `code`. `detail` may be a string, a list of
  `{loc,msg,type}` objects (framework validation), or a structured message;
  clients must parse the union and key off `code`.
- No caller authentication exists. `CTA_BUS_TRACKER_API_KEY` and the optional
  Socrata token stay server-side. CORS defaults to
  `http://localhost:5173` and `http://127.0.0.1:5173`, methods `GET`, `POST`,
  and `OPTIONS`, all headers, no credentials.
- Respect freshness/caching: analytics and optimization use a 300 s TTL,
  Bus Tracker 15 s realtime / 300 s reference caches with a 1 s throttle,
  daily ridership a 3600 s cache, and replay sessions are process-local only.
  Frozen evidence ends `2026-07-31`; predictions are not observed ridership.
- Health/readiness verify foundation configuration only. They do not verify
  CTA upstreams, Socrata, cache freshness, or frozen artifact availability;
  those are reported by each domain's own endpoints and error codes.

Phase 8 changed only API-layer cleanup, one error-ordering fix in
`POST /api/v1/optimization/scenarios/with-forecast`, one regression test, and
documentation. Frozen artifacts, the selected model, the verified Bus Tracker
connector, frontend code, and dependencies were not changed. Full backend suite:
267 passed, 4 skipped.
=======
# RouteRanker GTFS ingestion

This backend slice ingests the supplied GTFS ZIP, validates all supported GTFS
tables, and writes source-preserving Parquet tables plus JSON and Markdown data
quality reports. It does not infer route geometry or service exceptions, and it
does not create passenger, traffic, demand, or live vehicle data.

## Windows setup and run

Use Python 3.10 or newer. From the project root:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e .\backend
```

Run preprocessing from the project root:

```powershell
$env:PYTHONPATH = "backend\src"
python -m routeranker.ingestion.pipeline --archive data/raw/mtc-gtfs.zip --output data/processed/gtfs
```

Run unit tests:

```powershell
python -m unittest discover -s backend/tests -v
```

The pipeline does not overwrite the ZIP. Generated output defaults to
`data/processed/gtfs/`; rerunning updates generated Parquet and report files in
that output directory. Each Parquet table retains input columns as strings and
adds typed numeric convenience columns such as `stop_lat_value`,
`stop_sequence_value`, and schedule `*_seconds`. Calendar exceptions are
preserved when supplied. If `calendar_dates.txt` is absent, a schema-correct
empty Parquet table is emitted and the report records its absence.

The report treats structural/schema/relationship errors as a failed status,
and keeps quality warnings (blank fields, duplicates, unused records) visible
without dropping affected data. GTFS after-midnight times such as `25:10:00`
are retained and converted to seconds after the service-day start.

## Phase 2: exploratory data analysis

After Phase 1 has generated the Parquet tables, run the EDA from the project
root:

```powershell
$env:PYTHONPATH = "backend\src"
python -m routeranker.analysis.eda --input data/processed/gtfs --output data/processed/eda
```

The EDA reads the processed tables, lazily scans `stop_times.parquet`, and
writes route/stop summaries, weekday calendar counts, scheduled trip starts by
service hour, route/service/direction headway estimates, distinct route-stop
coverage, all shared route pairs with Jaccard similarity, three PNG charts,
and JSON/Markdown reports to `data/processed/eda/`.
Route coverage percentages use the count of distinct stops referenced by trips
as their denominator; they are stop-network coverage measures, not geographic
area coverage.

Headways are differences between consecutive scheduled first-stop departures
within a route, calendar service, and direction. Weekday counts apply the
calendar flags to trip templates. Since `calendar_dates.txt` and
`frequencies.txt` are absent, date exceptions and frequency-based service are
not included. All figures describe the timetable; they do not measure
passenger demand, actual service regularity, traffic, or occupancy.

## Phase 3: feature engineering

Run feature generation after Phase 1 and Phase 2:

```powershell
$env:PYTHONPATH = "backend\src"
python -m routeranker.features.engineering --archive data/raw/mtc-gtfs.zip --gtfs data/processed/gtfs --eda data/processed/eda --output data/processed/features
```

This writes raw and normalized route, stop, and route-pair feature tables in
both CSV and Parquet, plus a feature dictionary, normalization parameters, and
source-validation reports to `data/processed/features/`. The route peak
windows are 07:00-10:00 and 16:00-19:00 (first-stop departure time); they are
explicit analytical windows rather than official MTC peak classifications.
Peak/off-peak figures apply `calendar.txt` weekday flags to trip templates.

Normalized numeric features use median imputation followed by z-score scaling
with scikit-learn `StandardScaler`, fitted separately at route, stop, and
route-pair levels. Raw feature tables keep missing headways/spans as null and
retain unused routes/stops with zero counts. Normalization parameters are
saved in `normalization_parameters.json`.

## Phase 4: scheduled route clustering

Run K-Means and DBSCAN after Phase 3:

```powershell
$env:PYTHONPATH = "backend\src"
python -m routeranker.clustering.route_clusters --features data/processed/features --output data/processed/clustering --seed 42
```

The module validates the Phase 3 reports and raw/normalized route feature
alignment, profiles feature distributions and missingness, then fits its own
median imputer and z-score scaler on routes with scheduled trip records only.
It uses log1p for trip/stop/headway/span magnitudes, peak departure share,
shared-stop ratio, and varying missingness indicators. The Phase 3 normalized
table is inspected but not used for fitting because its scaler includes routes
with no scheduled trip records. Routes without trip records remain in
prediction tables with an explicit excluded status; missing headways stay
marked by an indicator after median imputation.

K-Means evaluates k=2..10 and selects the highest sampled silhouette. DBSCAN
tries radii based on nearest-neighbor distance quantiles, requiring at least
two non-noise clusters, a valid silhouette, and 10% inliers where possible.
Metrics, models, predictions, original-scale profiles, quality summaries, PCA
coordinates/chart, and a detailed report are written to
`data/processed/clustering/`. A fixed seed makes stochastic steps reproducible
for unchanged inputs and package versions. DBSCAN must be refit to cluster a
changed route population.

Clusters summarize schedule and stop-network similarities only. They are not
passenger-demand predictions, actual operating performance, or judgments of
route quality. Silhouette and Davies-Bouldin scores are internal diagnostics
without ground-truth labels. `calendar_dates.txt`, `frequencies.txt`, and
`shapes.txt` are absent, limiting exception-date, frequency-based, and
geometry-aware analysis.

Run all phase tests with:

```powershell
python -m unittest discover -s backend/tests -v
```

## Phase 5: FastAPI backend

### Install and start on Windows

From the project root, install the backend and its API dependencies:

```powershell
python -m pip install -e .\backend
python -m pip install -e ".\backend[dev]"
$env:PYTHONPATH = "backend\src"
python -m uvicorn routeranker.api.app:app --host 127.0.0.1 --port 8000
```

The first install line installs runtime dependencies; the second adds HTTPX for
the API test client. Alternatively, from the `backend` directory use
`python -m pip install -e ".[dev]"`. The server reads the existing processed
outputs from `data/processed/`; it does not launch preprocessing or retrain
models. Override the root with `ROUTERANKER_PROCESSED_DIR`. CORS allows only
`http://localhost:5173` and `http://127.0.0.1:5173` by default. Set
`ROUTERANKER_CORS_ORIGINS` to an explicit comma-separated list of local origins
when needed. API docs: `http://127.0.0.1:8000/docs`; ReDoc:
`http://127.0.0.1:8000/redoc`.

All endpoints are read-only and use the `/api/v1` prefix. Collection endpoints
support bounded `limit`/`offset` pagination. Missing phase outputs return HTTP
503 with `{"detail":"...","code":"dataset_unavailable"}`; unknown route or
stop IDs return 404. Query validation failures return 422. Example requests:

```text
GET /api/v1/routes?limit=25&offset=0&min_trips=10&max_headway_seconds=3600
GET /api/v1/routes/ROUTE_ID
GET /api/v1/routes/ROUTE_ID/features
GET /api/v1/routes/ROUTE_ID/clusters
GET /api/v1/routes/compare?route_ids=ROUTE_A&route_ids=ROUTE_B
GET /api/v1/stops?limit=50&min_routes=2
GET /api/v1/stops/STOP_ID
GET /api/v1/stops/STOP_ID/routes
GET /api/v1/stops/route-counts?limit=100
GET /api/v1/analytics/statistics
GET /api/v1/analytics/routes/statistics
GET /api/v1/analytics/stops/statistics
GET /api/v1/analytics/scheduled-trips/by-hour
GET /api/v1/analytics/headways?route_id=ROUTE_ID
GET /api/v1/analytics/route-similarity?route_id=ROUTE_ID&limit=20
GET /api/v1/analytics/clusters
GET /api/v1/ml/models
GET /api/v1/ml/assignments/ROUTE_ID
GET /api/v1/ml/clusters
GET /api/v1/ml/metrics
GET /health
```

For example, a paginated route collection has this shape (values below are
illustrative schema only; query the API for actual feed values):

```json
{"items":[{"route_id":"...","trip_count":null,"kmeans_cluster_id":null}],"total":0,"limit":25,"offset":0}
```

Other response shapes (field values are examples, not dataset statistics):

```text
GET /api/v1/routes/{route_id}
{"route_id":"<GTFS route_id>","route_short_name":"...","trip_count":null,"stop_count":null}

GET /api/v1/routes/{route_id}/features
{"route_id":"<GTFS route_id>","total_scheduled_trip_records":null,"average_first_stop_headway_seconds":null,"headway_missing":null}

GET /api/v1/routes/{route_id}/clusters
{"route_id":"<GTFS route_id>","kmeans_cluster_id":null,"dbscan_cluster_id":null,"fit_status":"clustered"}

GET /api/v1/routes/compare?route_ids={id_a}&route_ids={id_b}
{"routes":[{"route_id":"<GTFS route_id>"}],"compared_route_ids":["<id_a>","<id_b>"],"note":"..."}

GET /api/v1/stops/{stop_id}
{"stop_id":"<GTFS stop_id>","stop_name":"...","route_count":null,"trip_count":null}

GET /api/v1/stops/{stop_id}/routes
[{"route_id":"<GTFS route_id>","route_short_name":"...","route_long_name":"..."}]

GET /api/v1/analytics/statistics
{"gtfs_quality_status":"...","dataset_totals":{},"limitations":{},"interpretation":"Scheduled GTFS only."}

GET /api/v1/analytics/headways
{"groups_with_estimates":0,"groups_without_estimates":0,"median_of_group_medians_seconds":null,"note":"..."}

GET /api/v1/analytics/route-similarity
[{"route_id_a":"<GTFS route_id>","route_id_b":"<GTFS route_id>","shared_stop_count":0,"jaccard_similarity":0.0}]

GET /api/v1/ml/metrics
[{"algorithm":"KMeans","n_clusters":0,"silhouette_score":null,"noise_count":0,"inlier_count":0}]
```

`/api/v1/routes` filters are `q`, `min_trips`, `max_trips`, `min_stops`,
`min_headway_seconds`, `max_headway_seconds`, `algorithm` (`kmeans` or
`dbscan`), and `cluster_id`. Headway filters use Phase 3's route-level average
scheduled first-stop headway. `/api/v1/stops` supports `q` and `min_routes`.

Route and stop values come from Phase 1 GTFS tables and Phase 2 summaries;
route/stop analytical features and overlap values come from Phase 3; saved
cluster assignments, profiles, model files, and diagnostics come from Phase 4.
The API reads compact summaries and route-stop coverage rather than loading the
1.36-million-row stop-times table for endpoint requests. Process-level caching
avoids rereading the same artifact; restart the server after regenerating
processed outputs. The endpoint `/api/v1/ml/models` reads the saved joblib
artifacts once and returns their fit metadata. It does not retrain. Saved
assignments are returned as-is; DBSCAN cannot predict labels for unseen routes
and must be refit to changed data. K-Means metadata identifies its fitted
feature set, but the API does not offer a new-route prediction endpoint.

All schedule frequency/headway values describe the supplied GTFS timetable,
not passenger demand, actual waiting times, or delivered operations. The feed
does not provide `calendar_dates.txt`, `frequencies.txt`, or `shapes.txt`; these
limitations are exposed in overall statistics and remain applicable to API
responses.

## Current feed limitations

The generated Phase 4 joblib models were serialized with scikit-learn 1.5.0;
`backend/pyproject.toml` pins that exact runtime and limits NumPy to 1.x for
compatibility. Reinstall dependencies from the project file rather than
upgrading either library independently, since scikit-learn pickle compatibility
across versions is not guaranteed.

See `PROJECT_PLAN.md` for the initial archive inventory. `shapes.txt` and
`calendar_dates.txt` are absent from the supplied feed. The pipeline reports
those missing optional tables and does not invent geometries or exceptions.

## Phase 7 validation and runtime compatibility

The backend dev extra is `httpx>=0.27,<1.0`; install it with
`python -m pip install -e ".\backend[dev]"` from the project root. The current
workspace run had HTTPX absent, so four `TestClient` tests were skipped. Five
opt-in live HTTP integration tests passed against the actual processed feed.
In this environment, PyPI access was blocked and the dev extra could not be
installed; do not treat the skipped tests as passes.

The Phase 4 joblib artifacts were serialized with scikit-learn 1.5.0, which is
pinned in `pyproject.toml`. The active `.venv` contains 1.9.1: loading emits
`InconsistentVersionWarning`, and a real K-Means prediction fails because the
unpickled `SimpleImputer` lacks `_fill_dtype`. With Python 3.12/scikit-learn
1.5.0, model loading and inference were verified against the processed route
features: K-Means predictions and DBSCAN fitted labels each matched saved
assignments for 3,934 active routes. A separate deterministic end-to-end
clustering run with seed 42 also completed in a temporary output directory.
Recreate/install the backend environment from this package metadata before
deployment; do not load these artifacts under the mismatched runtime.

>>>>>>> origin/kishore
