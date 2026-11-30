# RouteRanker

> A read-only transit intelligence platform for Chicago CTA bus ridership analytics, live vehicle evidence, historical replay, schedule-aware optimization scenarios, and frozen one-day-ahead demand forecasting.

---

## Table of Contents

- [Executive Summary](#executive-summary)
- [System Architecture](#system-architecture)
- [Methodology](#methodology)
- [User Interface](#user-interface)
- [REST API](#rest-api)
- [Technology Stack](#technology-stack)
- [Repository Structure](#repository-structure)
- [Local Setup](#local-setup)
- [Assumptions & Limitations](#assumptions--limitations)

---

## Executive Summary

RouteRanker is a full-stack transit intelligence dashboard built around Chicago Transit Authority (CTA) data. It combines **frozen historical daily ridership evidence**, **provisional post-freeze ridership observations**, **live CTA Bus Tracker v3 vehicle telemetry**, and a **frozen one-day-ahead demand model** into a single, read-only dashboard.

The platform is designed for evidence-first analysis, not unsupported operational automation. It explicitly separates:

- **Observed daily passenger ridership** (historical/provisional CTA ridership records)
- **Live vehicle observations** (CTA Bus Tracker vehicles/predictions; vehicle counts are **not** passenger counts)
- **Frozen model predictions** (separately labelled, horizon `1`, never merged into observed ridership)

### Core capabilities

| Area | Capability | Evidence boundary |
|---|---|---|
| Network analytics | Network summary, trends, contribution, quality diagnostics | Frozen/provisional observed daily ridership |
| Route analysis | Productivity ranking, extremes, route comparison, temporal/day-of-week/peak analysis | Observed daily ridership only |
| Live operations | Best Route Today, live overview, route/status/distribution, tracker routes/vehicles/directions/stops/predictions | Genuine CTA Bus Tracker v3 telemetry only |
| Historical replay | Session-based replay, frame-by-frame observed values, replay comparison/statistics | Observed daily ridership; process-local sessions |
| EDA | Summary, trends, anomalies, correlations | Descriptive, observed-only; no causal claims |
| Optimization | Demand bands, opportunities, route summary, scenario simulation, scenario+forecast | Descriptive schedule/ridership evidence; hypothetical scenarios |
| Forecasting | One-day-ahead forecast, batch forecast, support, frozen model provenance/metrics/coverage/actual-vs-predicted | Frozen `p2_rf_demand`, horizon `1`, frozen evidence through `2026-07-31` |
| Coverage & diagnostics | Data coverage inventory, pipeline/architecture, health/readiness | Non-secret diagnostics; readiness is foundation-only |

---

## System Architecture

### High-level architecture

```mermaid
flowchart LR
    subgraph Sources["Approved Data Sources (Read-Only)"]
        FR["Frozen CTA Ridership CSV\ncta_ridership_raw:frozen"]
        PF["P2 Feature Dataset\ncta_ridership_p2:frozen"]
        PR["Provisional Raw Ridership\npost-freeze observations"]
        MA["Frozen Model Artifacts\np2_rf_demand + serving bundle + contract"]
        EV["Frozen Evaluation Artifacts\nvalidation/test predictions & reports"]
        CTA["CTA Bus Tracker API v3\nvehicles/routes/stops/predictions"]
    end

    subgraph Backend["FastAPI Backend (D:\\RouteRanker-App\\backend)"]
        API["/api/v1 Router"]
        SVC["Domain Services\nAnalytics / EDA / Replay / Optimization\nForecast / Model Evaluation / Live / Coverage / System"]
        SCHEMA["Strict Pydantic Schemas\nextra=forbid"]
        CACHE["Process-local / file caches\n(analytics cache, replay sessions,\nridership cache, tracker in-memory cache)"]
    end

    subgraph Frontend["Next.js Frontend (D:\\RouteRanker-App\\frontend)"]
        UI["App Router Dashboard\n11 modules"]
        PROXY["Server-side proxy\n/api/route-ranker/[...path]"]
        CLIENT["Typed API client/hooks"]
    end

    subgraph User["User Browser"]
        B["Dashboard UI"]
    end

    FR --> SVC
    PF --> SVC
    PR --> SVC
    MA --> SVC
    EV --> SVC
    CTA --> SVC
    SVC --> SCHEMA --> API
    SVC <--> CACHE
    B --> UI --> CLIENT --> PROXY --> API
    API --> PROXY --> CLIENT --> UI --> B
```

### Data flow

```mermaid
flowchart TD
    U["User selects module/filter"] --> FE["Next.js page/module"]
    FE --> C["Client hook/query"]
    C --> P["Server proxy /api/route-ranker/*"]
    P -->|adds /api/v1 once| BE["FastAPI endpoint"]

    BE --> D{"Data class"}
    D -->|Historical/Provisional ridership| H["Analytics/EDA/Replay/Data Coverage services"]
    D -->|Live CTA telemetry| L["CTA Bus Tracker connector + Live Analytics"]
    D -->|Frozen forecast/evaluation| M["Feature generation + frozen p2_rf_demand + model evaluation"]
    D -->|Diagnostics| Sys["System/Coverage/Health services"]

    H --> R["Strict JSON response + provenance/meta"]
    L --> R
    M --> R
    Sys --> R

    R --> V["Frontend renders states\nloading / empty / error / success"]
    V --> N["Explicit labels:\nvehicle != passenger\nprediction != observed ridership\nfrozen != provisional"]
```

### Architectural boundaries

- **Backend is authoritative** for data access, validation, calculations, provenance, and error envelopes.
- **Frontend proxy is server-only**: the browser calls same-origin `/api/route-ranker/*`; the route handler in `frontend/app/api/route-ranker/[...path]/route.ts` resolves the backend URL server-side.
  - `ROUTE_RANKER_API_URL` is required on the server (`process.env.ROUTE_RANKER_API_URL?.trim()`). If it is missing, the proxy returns a clear JSON `500` configuration error (`configuration_error`); it does not fall back to a hardcoded tunnel/default origin.
  - URL normalization: trailing slashes are removed and a trailing `/api/v1` is stripped from the configured origin, then `/api/v1/<segments>` is appended exactly once. Request query params are forwarded.
  - Allowed roots: `health`, `ridership`, `tracker`, `forecast`, `analytics`, `live-analytics`, `eda`, `data-coverage`, `system`, `replay`, `optimization`. Unsupported paths return `400`.
  - Methods: `GET` and `POST` only. Upstream fetch uses `cache: no-store` and `AbortSignal.timeout(150_000)` (150s).
  - Error handling: missing config returns JSON `500` configuration error; fetch failures return JSON `502` with `Cannot reach RouteRanker backend: ...`; non-JSON upstream responses return a JSON error with upstream/status code; JSON upstream bodies/status/content-type are passed through with `cache-control: no-store`.
- **Frozen evidence is read-only**: no model retraining, no artifact mutation, no `D:\springboard` writes.
- **Live telemetry is isolated**: CTA Bus Tracker data is never used as model input and never presented as passenger ridership.

---

## Methodology

### 1) Data sources and evidence classes

| Source / dataset | Class | Used by | Notes |
|---|---|---|---|
| `cta_ridership_raw:frozen` | Frozen observed daily ridership | Analytics, EDA, Replay, Optimization, Data Coverage | Primary frozen historical evidence. Calendar daily observations only. |
| `cta_ridership_p2:frozen` | Frozen derived P2 feature dataset | Analytics/coverage support where applicable; model/evidence lineage | Contains derived lag fields; observed ridership remains the `rides` column. |
| `cta_ridership_raw:provisional` | Provisional observed daily ridership | Analytics/Data Coverage when explicitly selected | Post-freeze observations; kept separate from frozen modeling evidence. |
| CTA Bus Tracker API v3 | Live vehicle telemetry | Tracker, Live Analytics, Best Route Today | Genuine CTA bus vehicles/predictions only. No trains, no service alerts, no passenger counts. |
| Frozen model artifacts | Frozen ML serving evidence | Forecast, Forecast Support, Model Performance | `p2_rf_demand` serving bundle + feature contract + evaluation artifacts. Read-only. |
| Schedule/optimization support data | Verified schedule evidence | Optimization scenarios/summaries/opportunities | Used for descriptive schedule comparisons; missing schedule data is reported explicitly. |

### 2) Historical analytics methodology

- **Observation unit:** daily route-level passenger ridership (`route`, `date`, `daytype`, `rides`).
- **No fabrication:** missing observations are not imputed, interpolated, or zero-filled.
- **Deterministic aggregations:** route summaries, rankings, extremes, temporal series, day-of-week, peak periods, comparisons, contribution, and quality reports are computed from observed records.
- **Provenance:** responses include metadata such as dataset, source/source hash, coverage bounds, freshness, row/route counts, metric definitions, exclusions, and limitations.
- **Granularity:** `day`, `week`, `month`; no hourly ridership.

### 3) Live vehicle methodology

- **Source:** CTA Bus Tracker v3 endpoints (`getroutes`, `getvehicles`, `getdirections`, `getstops`, `getpredictions`) via backend-only connector.
- **Freshness:** stale/unknown vehicle observations are never presented as live; freshness is computed from source timestamps.
- **Best Route Today:** evidence-only deterministic ranking based on live vehicle observations. It is **not** passenger ridership, not service quality, and not an operational recommendation.
- **Credential safety:** CTA key is server-side only; responses expose presence/configuration state only.

### 4) Forecasting methodology

| Item | Verified value / rule |
|---|---|
| Selected model | `p2_rf_demand` |
| Feature contract | `demand_features_p2` ΓÇö exactly 12 features, exact order preserved |
| Forecast horizon | `1` day ahead |
| Frozen evidence end | `2026-07-31` |
| Prediction floor | Applied outside loaded pipeline as nonnegative floor (`max(prediction, 0.0)`) when prediction is authorized |
| Withholding | Unsupported routes, missing required history, or invalid/out-of-coverage requests are withheld/rejected per contract |
| Live telemetry as model input | **False** ΓÇö no Bus Tracker/GPS data enters model features |

**Exact 12-feature order:**

```text
route
day_of_week
month
is_weekend
lag_1d_boardings
lag_7d_boardings
lag_14d_boardings
lag_21d_boardings
lag_28d_boardings
seasonal_lag_observations
past_four_same_weekdays_mean
lag_28_available
```

### 5) Frozen evaluation metrics (verified)

Metrics below are from frozen evaluation artifacts for the selected `p2_rf_demand` model (read-only; no retraining performed).

| Split | MAE | RMSE | WAPE | Scored rows | Withheld rows |
|---|---:|---:|---:|---:|---:|
| Frozen validation | 342.13 | 581.53 | 6.334% | 6,560 / 6,859 | 299 |
| Frozen test | 407.56 | 686.77 | 7.854% | 6,542 / 7,014 | 472 |

> Use `/api/v1/forecast/model/metrics` and related model-evidence endpoints as the runtime source of truth for displayed values. Do not hardcode alternate metrics.

### 6) Phase 10 post-freeze evaluation (not approved for serving extension)

Phase 10 evaluated post-freeze operational-history compatibility against the frozen `p2_rf_demand` contract. The newer records were **feature-compatible**, but the model was **not demonstrated safe for an extended coverage period**.

| Evaluation | MAE | RMSE | WAPE | Scored | Withheld | Decision |
|---|---:|---:|---:|---:|---:|---|
| Post-freeze evaluation | 599.01 | 976.40 | 11.349% | 70 | 55 | Do **not** extend forecast coverage |

**Prohibition:** Post-freeze data is **not approved for forecast serving**. The backend must not extend frozen forecast coverage beyond the approved frozen boundary (`2024-08-01` through `2026-07-31`) based on this evaluation. Missing lags/withholding behavior must remain explicit.

### 7) Replay and scenario methodology

- **Historical replay:** replays observed daily ridership records by selected date/session controls. It is **daily ridership replay, not GPS/bus-movement replay**. Missing dates/routes return explicit missing/null states; no zero-fill.
- **Replay sessions:** process-local, not durable/shareable/exported. Clients should recreate on `404 replay_session_not_found`.
- **Scenario simulator:** hypothetical schedule changes (frequency multiplier or trip delta) produce descriptive schedule/service outputs. It does **not** infer passenger demand response, capacity, cost, headway, or travel-time impacts.
- **Scenario + forecast:** forecast prediction is returned separately and labelled `forecast_prediction_not_observed_ridership`.

---

## User Interface

The frontend is a **Next.js App Router** dashboard (`frontend/`) with a dark transit-intelligence layout and 11 modules.

### Dashboard modules

Module names and routes match `frontend/lib/dashboard-navigation.ts`.

| # | Module | Route | Frontend description (source) | Primary data class |
|---:|---|---|---|---|
| 1 | Network Overview | `/` | Monitor ridership and route contribution across the published CTA bus network. | Frozen/provisional observed ridership |
| 2 | Best Route Today | `/best-route-today` | Evidence-only ranking of current CTA vehicles on the routes you select. Vehicle counts are not ridership. | Live CTA Bus Tracker telemetry |
| 3 | Productivity Ranking | `/productivity-ranking` | Deterministic ranking of real CTA routes by published daily ridership over a selected window. | Observed daily ridership |
| 4 | Route Comparison | `/route-comparison` | Compare observed daily ridership across real CTA routes and an optional baseline window. | Observed daily ridership |
| 5 | Historical Replay | `/historical-replay` | Step through frozen daily CTA observations with explicit replay controls and no zero-filled gaps. | Observed daily ridership (process-local replay session) |
| 6 | EDA Insights | `/eda-insights` | Descriptive statistics, anomalies, trends, and correlations computed from observed CTA ridership. | Observed daily ridership |
| 7 | Scenario Simulator | `/scenario-simulator` | Hypothetical service changes with a separately labelled one-day-ahead forecast. No ridership impact is inferred. | Schedule evidence + optional frozen forecast |
| 8 | Optimisation Actions | `/optimisation-actions` | Descriptive demand bands and ranked service-gap signals derived from real ridership and verified schedules. | Observed ridership + verified schedule evidence |
| 9 | Model Performance | `/model-performance` | Frozen p2_rf_demand metrics, withheld predictions, coverage, and provenance. | Frozen model evaluation artifacts |
| 10 | Data & Coverage | `/data-and-coverage` | Approved dataset inventory, artifact verification, quality diagnostics, and the latest published snapshot. | Coverage/quality/provenance metadata |
| 11 | Pipeline & Architecture | `/pipeline-and-architecture` | Observable backend architecture, pipeline stages, dependencies, checks, and model contract. | System diagnostics / non-secret health evidence |

### UI behavior notes

- **Loading/empty/error/success states** are handled at module level.
- **Route selection** uses real backend route catalogs where applicable; no invented route IDs as default truth.
- **Live module labels** clearly distinguish vehicle observations from passenger ridership.
- **Forecast UI** must keep withheld/unsupported states explicit and never synthesize predictions.
- **Replay UI** depends on backend process-local sessions; session loss should be handled by recreating the session.

---

## REST API

The backend exposes canonical routes under `/api/v1`. Root `/health` and `/health/ready` aliases are also available. The table below reflects the current OpenAPI surface.

### Endpoint summary

| Method | Path | Summary | Primary module/use |
|---|---|---|---|
| GET | `/api/v1/analytics/network/contribution` | Route contribution to network ridership | Network Overview |
| GET | `/api/v1/analytics/network/summary` | Network-level ridership summary | Network Overview |
| GET | `/api/v1/analytics/network/trends` | Network-level daily, weekly, or monthly trends | Network Overview |
| GET | `/api/v1/analytics/quality/report` | Historical ridership data quality and coverage | Network Overview / Data & Coverage |
| GET | `/api/v1/analytics/routes` | Observed ridership by route | Route analytics |
| GET | `/api/v1/analytics/routes/compare` | Compare multiple CTA routes over consistent windows | Route Comparison |
| GET | `/api/v1/analytics/routes/extremes` | Highest and lowest performing routes | Productivity Ranking |
| GET | `/api/v1/analytics/routes/ranking` | Deterministic route performance ranking | Productivity Ranking |
| GET | `/api/v1/analytics/temporal/day-of-week` | Day-of-week ridership comparison | Productivity/temporal analysis |
| GET | `/api/v1/analytics/temporal/peak-periods` | Highest supported demand periods | Productivity/temporal analysis |
| GET | `/api/v1/analytics/temporal/series` | Daily, weekly, or monthly ridership series | Productivity/temporal analysis |
| GET | `/api/v1/data-coverage` | Unified CTA dataset, coverage, quality, and artifact inventory | Data & Coverage |
| GET | `/api/v1/eda/anomalies` | IQR anomaly candidates in observed daily ridership | EDA Insights |
| GET | `/api/v1/eda/correlations` | Aligned route-pair correlations from observed daily ridership | EDA Insights |
| GET | `/api/v1/eda/summary` | Exploratory summary of observed CTA ridership | EDA Insights |
| GET | `/api/v1/eda/trends` | Calendar trends and day-of-week seasonality | EDA Insights |
| POST | `/api/v1/forecast` | One-day-ahead demand forecast | Scenario/forecast services |
| POST | `/api/v1/forecast/routes` | Forecast demand for multiple routes on one frozen date | Forecast services |
| GET | `/api/v1/forecast/model/actual-vs-predicted` | Frozen actual versus predicted route-day rows | Model Performance |
| GET | `/api/v1/forecast/model/coverage` | Reported route-level prediction coverage and withholding | Model Performance |
| GET | `/api/v1/forecast/model/metrics` | Reported overall model metrics for one frozen split | Model Performance |
| GET | `/api/v1/forecast/model/provenance` | Frozen forecasting model and evaluation provenance | Model Performance |
| GET | `/api/v1/forecast/model/routes/{route}` | Reported route-level model performance for one frozen split | Model Performance |
| GET | `/api/v1/forecast/support` | Describe supported forecast date and horizon | Forecast/Scenario |
| GET | `/api/v1/health` | Liveness check | Health |
| GET | `/api/v1/health/ready` | Foundation readiness check | Health |
| GET | `/api/v1/live-analytics/best-route` | Evidence-only live route ranking | Best Route Today |
| GET | `/api/v1/live-analytics/overview` | Live CTA bus analytics overview | Live operations |
| GET | `/api/v1/live-analytics/predictions` | Arrival prediction analytics by stop and route | Live operations |
| GET | `/api/v1/live-analytics/routes` | Route-wise live bus analytics | Live operations |
| GET | `/api/v1/live-analytics/status` | Live CTA feed health and freshness | Live operations |
| GET | `/api/v1/live-analytics/vehicles/distribution` | Live vehicle distribution and map points | Live operations |
| GET | `/api/v1/optimization/demand-bands` | Classify routes by observed demand | Optimisation Actions |
| GET | `/api/v1/optimization/opportunities` | Rank evidence-backed optimization opportunities | Optimisation Actions |
| GET | `/api/v1/optimization/routes/{route}/summary` | Route-level optimization evidence summary | Optimisation Actions |
| POST | `/api/v1/optimization/scenarios` | Simulate a hypothetical schedule change | Scenario Simulator / Optimisation |
| POST | `/api/v1/optimization/scenarios/with-forecast` | Optimization scenario with a separately labelled forecast | Scenario Simulator |
| POST | `/api/v1/replay/compare` | Compare historical replay periods | Historical Replay |
| POST | `/api/v1/replay/sessions` | Create a historical replay session | Historical Replay |
| GET | `/api/v1/replay/sessions/{session_id}` | Retrieve replay session state | Historical Replay |
| POST | `/api/v1/replay/sessions/{session_id}/control` | Control replay playback | Historical Replay |
| GET | `/api/v1/replay/sessions/{session_id}/data` | Read replay data for one date | Historical Replay |
| GET | `/api/v1/replay/sessions/{session_id}/statistics` | Historical route and network replay statistics | Historical Replay |
| GET | `/api/v1/ridership/latest` | Latest daily CTA bus ridership | Live Ridership / data context |
| GET | `/api/v1/system/pipeline` | Pipeline, architecture, lineage, and operational diagnostics | Pipeline & Architecture |
| GET | `/api/v1/tracker/directions` | Tracker Directions | Live tracker |
| GET | `/api/v1/tracker/predictions` | Tracker Predictions | Live tracker |
| GET | `/api/v1/tracker/routes` | Tracker Routes | Live tracker |
| GET | `/api/v1/tracker/stops` | Tracker Stops | Live tracker |
| GET | `/api/v1/tracker/vehicles` | Tracker Vehicles | Live tracker |
| GET | `/health` | Liveness check (root alias) | Health |
| GET | `/health/ready` | Foundation readiness check (root alias) | Health |

### API conventions

- **Canonical prefix:** `/api/v1` (hardcoded). `ROUTERANKER_API_PREFIX` is parsed but ignored by routing; diagnostics disclose this.
- **Response style:** strict Pydantic schemas (`extra="forbid"` where applicable), explicit provenance/meta/freshness fields.
- **Errors:** structured JSON `{"detail": ..., "code": ...}`; validation errors may return structured detail.
- **Withholding vs error:** unsupported forecast requests may return `200` with `status="withheld"` and reason code; invalid/out-of-coverage requests return validation errors.
- **Auth/secrets:** CTA credentials are backend-only environment variables. No credential values are returned by API responses.

---

## Technology Stack

| Layer | Technology | Notes |
|---|---|---|
| Frontend framework | Next.js 16 (App Router), React 19, TypeScript | `frontend/package.json` |
| Frontend styling/UI | Tailwind CSS 4, shadcn/base-ui components, Lucide icons, Recharts | Dark dashboard UI |
| Frontend package manager | pnpm (`pnpm@12.3.4`) | Lockfile present |
| Backend framework | FastAPI, Pydantic, Uvicorn | Canonical `/api/v1` app |
| Backend language/runtime | Python 3.15.x (project venv) | Use isolated `backend/.venv` |
| Data/ML libraries | pandas, NumPy, scikit-learn, joblib, scipy | Frozen model/runtime compatibility preserved |
| HTTP/testing | httpx, pytest | Backend tests and HTTP clients |
| External live source | CTA Bus Tracker API v3 | Server-side only |
| Data domain | CTA Chicago ridership and bus telemetry | No MTA/New York data |

---

## Repository Structure

```text
D:\RouteRanker-App
Γö£ΓöÇΓöÇ backend/
Γöé   Γö£ΓöÇΓöÇ app/
Γöé   Γöé   Γö£ΓöÇΓöÇ api/v1/                 # Route handlers (analytics, eda, forecast, live, replay, etc.)
Γöé   Γöé   Γö£ΓöÇΓöÇ core/                   # Settings/config
Γöé   Γöé   Γö£ΓöÇΓöÇ schemas/                # Strict Pydantic response/request schemas
Γöé   Γöé   Γö£ΓöÇΓöÇ services/               # Domain logic, connectors, repositories, model/eval services
Γöé   Γöé   ΓööΓöÇΓöÇ main.py                 # FastAPI app factory / app instance
Γöé   Γö£ΓöÇΓöÇ data/operational/ridership/ # App-local runtime cache (generated; not source evidence)
Γöé   Γö£ΓöÇΓöÇ tests/                      # API/service/unit/regression tests
Γöé   Γö£ΓöÇΓöÇ README.md
Γöé   ΓööΓöÇΓöÇ requirements.txt
Γö£ΓöÇΓöÇ docs/                           # Backend audits, reports, handoff/spec docs
Γö£ΓöÇΓöÇ frontend/
Γöé   Γö£ΓöÇΓöÇ app/                        # Next.js App Router pages + server proxy route
Γöé   Γö£ΓöÇΓöÇ components/                 # Dashboard shell, module components, charts, UI primitives
Γöé   Γö£ΓöÇΓöÇ lib/                        # Client/hooks/types/format/navigation utilities
Γöé   Γö£ΓöÇΓöÇ .gitignore
Γöé   Γö£ΓöÇΓöÇ components.json
Γöé   Γö£ΓöÇΓöÇ next.config.mjs
Γöé   Γö£ΓöÇΓöÇ package.json
Γöé   Γö£ΓöÇΓöÇ pnpm-lock.yaml
Γöé   Γö£ΓöÇΓöÇ pnpm-workspace.yaml
Γöé   Γö£ΓöÇΓöÇ postcss.config.mjs
Γöé   ΓööΓöÇΓöÇ tsconfig.json
Γö£ΓöÇΓöÇ archive/
Γöé   Γö£ΓöÇΓöÇ development-notes/          # Archived dev audits/specs/handoff notes
Γöé   ΓööΓöÇΓöÇ phase-reports/              # Archived phase reports, diagnostics, and Phase 10 eval artifacts
Γö£ΓöÇΓöÇ .env.example                    # Environment template (review before staging)
Γö£ΓöÇΓöÇ .gitignore                      # Root ignore policy (review before staging)
ΓööΓöÇΓöÇ README.md
```

> Note: `frontend/.next`, `frontend/node_modules`, `frontend/.env.local`, `backend/.venv`, `__pycache__`, and other generated/local files may exist on disk but are excluded/ignored and should not be staged as source.

---

## Local Setup

### Prerequisites

- Windows PowerShell
- Python base interpreter: `C:\Python315\python.exe`
- Node.js compatible with Next.js 16 / React 19 toolchain
- pnpm (workspace uses `pnpm@12.3.4`)
- Access to approved read-only data/model paths configured in environment variables
- Optional: CTA Bus Tracker API key for live tracker endpoints

### 1) Backend setup (PowerShell)

```powershell
# From repo root
Set-Location D:\RouteRanker-App

# Create isolated venv if needed
& 'C:\Python315\python.exe' -m venv 'D:\RouteRanker-App\backend\.venv'

# Install backend dependencies
& 'D:\RouteRanker-App\backend\.venv\Scripts\python.exe' -m pip install -r 'D:\RouteRanker-App\backend\requirements.txt'

# Configure environment (copy and edit locally; do not commit secrets)
Copy-Item .env.example .env -ErrorAction SilentlyContinue
# Edit .env with approved read-only paths and server-side CTA key as needed
```

### 2) Start backend (PowerShell)

```powershell
Set-Location D:\RouteRanker-App\backend
& 'D:\RouteRanker-App\backend\.venv\Scripts\python.exe' -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Backend URLs:

```text
Health:     http://127.0.0.1:8000/health
Ready:      http://127.0.0.1:8000/health/ready
API root:   http://127.0.0.1:8000/api/v1
Swagger:    http://127.0.0.1:8000/docs
ReDoc:      http://127.0.0.1:8000/redoc
OpenAPI:    http://127.0.0.1:8000/openapi.json
```

### 3) Frontend setup (PowerShell)

```powershell
Set-Location D:\RouteRanker-App\frontend

# Install dependencies
pnpm install

# Configure local server-side frontend env (do not commit).
# frontend/.env.local must define ROUTE_RANKER_API_URL for the server-only proxy.
# This variable is required; the proxy returns a clear configuration error if missing.
# The browser never sees this variable; requests go to same-origin /api/route-ranker/*.
# Example:
# ROUTE_RANKER_API_URL=http://127.0.0.1:8000
```

### 4) Start frontend (PowerShell)

```powershell
Set-Location D:\RouteRanker-App\frontend
pnpm dev
```

For a production build/local production run:

```powershell
Set-Location D:\RouteRanker-App\frontend
pnpm build
pnpm start
```

### 5) Backend tests (PowerShell)

```powershell
Set-Location D:\RouteRanker-App\backend
& 'D:\RouteRanker-App\backend\.venv\Scripts\python.exe' -m pytest -q
```

Optional opt-in frozen evidence/model checks (read-only, requires configured paths):

```powershell
Set-Location D:\RouteRanker-App\backend
$env:ROUTERANKER_FROZEN_MODEL_LOAD='1'
$env:ROUTERANKER_FROZEN_PREDICTION_REPRODUCTION='1'
$env:ROUTERANKER_FROZEN_EVIDENCE='1'
& 'D:\RouteRanker-App\backend\.venv\Scripts\python.exe' -m pytest -q
```

---

## Assumptions & Limitations

### Data and interpretation limits

- **Daily ridership only.** No hourly ridership data is available. Do not infer hourly demand.
- **Vehicle counts are not passenger counts.** CTA Bus Tracker vehicles/predictions are telemetry evidence only.
- **Live telemetry is not model input.** No GPS/Bus Tracker data enters the frozen forecast feature contract.
- **No trains or service alerts.** Scope is CTA bus data/evidence as implemented.
- **No imputation/interpolation/zero-fill** for missing historical observations. Missing values remain missing/null and are reported explicitly.
- **Provisional != frozen.** Provisional post-freeze observations are separate from frozen modeling/evaluation evidence.

### Forecast/model limits

- **Model:** frozen `p2_rf_demand` only; no retraining/replacement in this repo workflow.
- **Horizon:** one day ahead (`horizon=1`) only. No multi-day forecasting.
- **Coverage boundary:** frozen evidence/model support is bounded by approved frozen coverage (`2024-08-01` through `2026-07-31`). Out-of-coverage requests are rejected/withheld as specified by API contracts.
- **Post-freeze data is not approved for forecast serving.** Phase 10 post-freeze evaluation showed degradation (MAE 599.01, RMSE 976.40, WAPE 11.349%, 70 scored / 55 withheld) and did **not** demonstrate safety for extended coverage. Do **not** extend forecast coverage beyond `2026-07-31`.
- **Withheld predictions are normal.** A withheld forecast is an explicit, truthful stateΓÇönot a failure to be hidden.

### Replay/scenario limits

- **Replay sessions are process-local.** They are not persistent, not shareable across restarts, and not an export API.
- **Scenario simulator is hypothetical.** It models schedule changes/descriptive outputs; it does **not** infer passenger demand response, capacity, cost, travel-time, headway, or guaranteed operational outcomes.
- **No causal claims.** EDA correlations/anomalies/findings are descriptive and require careful interpretation.

### Operational/security limits

- **No authentication layer** is implemented in the current backend foundation.
- **Credentials are server-side only.** CTA keys/tokens must never be exposed to the browser.
- **Readiness is foundation-only.** `/health/ready` does not assert upstream CTA/frozen artifact availability; use `/api/v1/system/pipeline` and domain endpoints for deeper diagnostics.
- **CORS/prefix behavior:** canonical API prefix is `/api/v1`; configured prefix override is parsed but ignored by routing.

### Documentation status

This README is grounded in repository source, schemas/tests, and backend readiness/verification reports present in the repo at the time of writing. If runtime data, environment configuration, or external CTA availability changes, live endpoint responses remain the authoritative operational source.
