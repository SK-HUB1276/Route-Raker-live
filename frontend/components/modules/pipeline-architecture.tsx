'use client'

import { Activity, Boxes, CheckCircle2, GitBranch, Layers3, Network, ShieldCheck } from 'lucide-react'

import { DashboardPanel, DashboardTable, MetricCard } from '@/components/dashboard-widgets'
import {
  ErrorState, InfoList, JsonBlock, Limitations, LoadingState, StatusPill,
} from '@/components/module-ui'
import { formatDateTime } from '@/lib/routeranker/format'
import { useApiQuery } from '@/lib/routeranker/hooks'
import type { ReadinessResponse, SystemPipelineResponse } from '@/lib/routeranker/types'

export function PipelineArchitecture() {
  const pipeline = useApiQuery<SystemPipelineResponse>('/system/pipeline')
  const readiness = useApiQuery<ReadinessResponse>('/health/ready')

  const architecture = pipeline.data?.architecture
  const checks = Object.entries(readiness.data?.checks ?? {})
  const readyChecks = checks.filter(([, value]) => value === true).length

  return (
    <>
      <div className="module-notice" role="note">
        <Network className="size-4" aria-hidden="true" />
        <div>
          <strong>Backend self-report</strong>
          <p>Every stage, dependency, and check below is reported by the running FastAPI service. Configuration values are shown only when the backend marks them safe to expose.</p>
        </div>
      </div>

      {pipeline.error ? <ErrorState error={pipeline.error} onRetry={pipeline.reload} /> : null}
      {readiness.error ? <ErrorState error={readiness.error} onRetry={readiness.reload} /> : null}
      {(pipeline.loading || readiness.loading) && !pipeline.data ? <LoadingState label="Loading pipeline diagnostics…" /> : null}

      {readiness.data ? (
        <DashboardPanel title="Foundation readiness" description={`Reported by ${readiness.data.service} ${readiness.data.version}`} icon={ShieldCheck}>
          <div className="metric-grid mb-3">
            <MetricCard label="Readiness" value={readiness.data.status} caption="Backend liveness and foundation check" icon={CheckCircle2} />
            <MetricCard label="Checks passed" value={`${readyChecks} / ${checks.length}`} caption="Backend-reported boolean checks" icon={Activity} />
          </div>
          <InfoList items={checks.map(([name, value]) => ({ label: name, value: <StatusPill status={value ? 'ok' : 'unavailable'} /> }))} />
        </DashboardPanel>
      ) : null}

      {pipeline.data ? (
        <>
          <div className="metric-grid">
            <MetricCard label="Service" value={pipeline.data.architecture.service} caption={`Version ${pipeline.data.architecture.version}`} icon={Boxes} />
            <MetricCard label="API prefix" value={pipeline.data.architecture.active_api_prefix} caption="Canonical backend prefix" icon={Network} />
            <MetricCard label="Pipeline stages" value={String(pipeline.data.stages.length)} caption="Backend-reported stages" icon={Layers3} />
            <MetricCard label="Model horizon" value={`${pipeline.data.model_contract.forecast_horizon} day`} caption={pipeline.data.model_contract.selected_model} icon={GitBranch} />
          </div>

          <DashboardPanel title="Runtime architecture" description={pipeline.data.architecture.canonical_prefix_note} icon={Network}>
            <InfoList items={[
              { label: 'Active API prefix', value: pipeline.data.architecture.active_api_prefix },
              { label: 'Configured prefix', value: pipeline.data.architecture.configured_api_prefix },
              { label: 'Override ignored', value: <StatusPill status={pipeline.data.architecture.api_prefix_override_ignored ? 'warning' : 'ok'} /> },
              { label: 'Root health aliases', value: pipeline.data.architecture.root_health_aliases.join(', ') || '—' },
              { label: 'Docs paths', value: pipeline.data.architecture.docs_paths.join(', ') || '—' },
              { label: 'CORS origins', value: pipeline.data.architecture.cors_origins.join(', ') || '—' },
              { label: 'Allowed methods', value: pipeline.data.architecture.allowed_methods.join(', ') },
              { label: 'Authentication', value: <StatusPill status={pipeline.data.architecture.authentication} /> },
              { label: 'Generated at', value: formatDateTime(pipeline.data.generated_at) ?? '—' },
            ]} />
          </DashboardPanel>

          <DashboardPanel title="Pipeline stages" description="Observable inputs, outputs, and availability of each backend stage" icon={Layers3} className="route-table-panel">
            <DashboardTable
              label="Backend pipeline stages"
              columns={[
                { id: 'stage', label: 'Stage', render: (row) => row.stage },
                { id: 'status', label: 'Status', render: (row) => <StatusPill status={row.status} /> },
                { id: 'description', label: 'Description', render: (row) => row.description },
                { id: 'inputs', label: 'Inputs', render: (row) => row.inputs.join(', ') || '—' },
                { id: 'outputs', label: 'Outputs', render: (row) => row.outputs.join(', ') || '—' },
                { id: 'detail', label: 'Detail', render: (row) => row.detail ?? '—' },
              ]}
              rows={pipeline.data.stages}
              getRowId={(row) => row.stage}
              empty={<div className="px-3 py-4 text-xs text-muted-foreground">No pipeline stages were reported.</div>}
            />
          </DashboardPanel>

          <DashboardPanel title="Dependencies" description="Presence and purpose of backend configuration and artifacts" icon={Boxes} className="route-table-panel">
            <DashboardTable
              label="Backend dependencies"
              columns={[
                { id: 'name', label: 'Dependency', render: (row) => row.name },
                { id: 'kind', label: 'Kind', render: (row) => row.kind },
                { id: 'value', label: 'Value', render: (row) => row.value },
                { id: 'status', label: 'Status', render: (row) => <StatusPill status={row.status} /> },
                { id: 'detail', label: 'Detail', render: (row) => row.detail ?? '—' },
              ]}
              rows={pipeline.data.dependencies}
              getRowId={(row) => `${row.name}-${row.kind}`}
              empty={<div className="px-3 py-4 text-xs text-muted-foreground">No dependencies were reported.</div>}
            />
          </DashboardPanel>

          <DashboardPanel title="Model contract" description="Frozen model identity and serving boundary reported by the backend" icon={GitBranch}>
            <InfoList items={[
              { label: 'Selected model', value: pipeline.data.model_contract.selected_model },
              { label: 'Feature count', value: String(pipeline.data.model_contract.feature_count) },
              { label: 'Feature names', value: pipeline.data.model_contract.feature_names.join(', ') || '—' },
              { label: 'Forecast horizon', value: `${pipeline.data.model_contract.forecast_horizon} day` },
              { label: 'Frozen evidence end', value: pipeline.data.model_contract.frozen_evidence_end },
              { label: 'Live telemetry as input', value: <StatusPill status={pipeline.data.model_contract.live_telemetry_used_as_model_input ? 'warning' : 'ok'} /> },
            ]} />
          </DashboardPanel>

          <div className="compact-grid compact-grid--two">
            <DashboardPanel title="Data lineage" description="Ordered lineage reported by the service" icon={GitBranch}>
              <ol className="lineage-list">
                {pipeline.data.lineage.map((item) => <li key={item}>{item}</li>)}
              </ol>
            </DashboardPanel>

            <DashboardPanel title="Operational checks" description="Warnings and unavailable diagnostics are preserved" icon={Activity}>
              <DashboardTable
                label="Backend operational checks"
                columns={[
                  { id: 'name', label: 'Check', render: (row) => row.name },
                  { id: 'status', label: 'Status', render: (row) => <StatusPill status={row.status} /> },
                  { id: 'detail', label: 'Detail', render: (row) => row.detail },
                ]}
                rows={pipeline.data.checks}
                getRowId={(row) => row.name}
                empty={<div className="px-3 py-4 text-xs text-muted-foreground">No operational checks were reported.</div>}
              />
            </DashboardPanel>
          </div>

          <Limitations items={pipeline.data.limitations} />
          <Limitations items={pipeline.data.diagnostics} title="Diagnostics" />
          <JsonBlock value={pipeline.data} label="Raw pipeline report" />
        </>
      ) : null}
    </>
  )
}
