import { AlertCircle, Database, Info, RefreshCw, type LucideIcon } from 'lucide-react'
import type { ReactNode } from 'react'

import { DashboardEmpty } from '@/components/dashboard-widgets'
import { Button } from '@/components/ui/button'
import { formatDateTime, formatWindow } from '@/lib/routeranker/format'
import type { AnalyticsMeta } from '@/lib/routeranker/types'

export function LoadingState({ label = 'Loading backend data…' }: { label?: string }) {
  return (
    <div className="module-state" role="status" aria-busy="true">
      <RefreshCw className="size-4 animate-spin" aria-hidden="true" />
      <span>{label}</span>
    </div>
  )
}

export function ErrorState({ error, onRetry }: { error: string; onRetry?: () => void }) {
  return (
    <div className="module-state module-state--error" role="alert">
      <AlertCircle className="size-4" aria-hidden="true" />
      <div className="module-state-copy">
        <strong>Backend request could not be completed</strong>
        <span>{error}</span>
      </div>
      {onRetry ? <Button type="button" variant="outline" size="sm" onClick={onRetry}>Retry</Button> : null}
    </div>
  )
}

export function EmptyState({ icon: Icon, title, description }: { icon: LucideIcon; title: string; description: string }) {
  return <DashboardEmpty icon={Icon} title={title} description={description} />
}

export function Limitations({ items, title = 'Data limitations' }: { items?: string[]; title?: string }) {
  if (!items?.length) return null
  return (
    <div className="module-notice" role="note">
      <Info className="size-4" aria-hidden="true" />
      <div>
        <strong>{title}</strong>
        <ul>
          {items.map((item) => <li key={item}>{item}</li>)}
        </ul>
      </div>
    </div>
  )
}

export function ControlBar({ children }: { children: ReactNode }) {
  return <div className="control-bar">{children}</div>
}

export function ControlField({ label, children, className }: { label: string; children: ReactNode; className?: string }) {
  return (
    <label className={className ? `control-field ${className}` : 'control-field'}>
      <span>{label}</span>
      {children}
    </label>
  )
}

export type ControlOption = { value: string; label: string }

export function SelectControl({ label, value, options, onChange, disabled }: {
  label: string
  value: string
  options: ControlOption[]
  onChange: (value: string) => void
  disabled?: boolean
}) {
  return (
    <ControlField label={label}>
      <select className="control-input" value={value} onChange={(event) => onChange(event.target.value)} disabled={disabled}>
        {options.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
      </select>
    </ControlField>
  )
}

export function DateControl({ label, value, onChange, placeholder }: {
  label: string
  value: string
  onChange: (value: string) => void
  placeholder?: string
}) {
  return (
    <ControlField label={label}>
      <input
        className="control-input"
        type="date"
        value={value}
        placeholder={placeholder}
        onChange={(event) => onChange(event.target.value)}
      />
    </ControlField>
  )
}

export function NumberControl({ label, value, onChange, min, max, step = 1, placeholder }: {
  label: string
  value: string
  onChange: (value: string) => void
  min?: number
  max?: number
  step?: number
  placeholder?: string
}) {
  return (
    <ControlField label={label}>
      <input
        className="control-input"
        type="number"
        value={value}
        min={min}
        max={max}
        step={step}
        placeholder={placeholder}
        onChange={(event) => onChange(event.target.value)}
      />
    </ControlField>
  )
}

export function TextControl({ label, value, onChange, placeholder, list }: {
  label: string
  value: string
  onChange: (value: string) => void
  placeholder?: string
  list?: string
}) {
  return (
    <ControlField label={label}>
      <input
        className="control-input"
        type="text"
        value={value}
        placeholder={placeholder}
        list={list}
        onChange={(event) => onChange(event.target.value)}
      />
    </ControlField>
  )
}

export function ToggleGroup<T extends string>({ label, value, options, onChange }: {
  label: string
  value: T
  options: ControlOption[]
  onChange: (value: T) => void
}) {
  return (
    <div className="control-field">
      <span>{label}</span>
      <div className="toggle-group" role="group" aria-label={label}>
        {options.map((option) => (
          <button
            key={option.value}
            type="button"
            className="toggle-button"
            data-active={value === option.value ? 'true' : undefined}
            aria-pressed={value === option.value}
            onClick={() => onChange(option.value as T)}
          >
            {option.label}
          </button>
        ))}
      </div>
    </div>
  )
}

export function StatusPill({ status }: { status: string | null | undefined }) {
  const normalized = (status ?? 'unknown').toLowerCase()
  const tone = ['ok', 'live', 'fresh', 'available', 'complete', 'simulated', 'ready', 'scored'].includes(normalized)
    ? 'ok'
    : ['warning', 'partial', 'stale', 'withheld', 'insufficient', 'paused'].includes(normalized)
      ? 'warning'
      : ['error', 'unavailable', 'empty', 'no_vehicles', 'invalid'].includes(normalized)
        ? 'error'
        : 'neutral'
  return <span className="status-pill" data-tone={tone}>{status ?? 'unknown'}</span>
}

export function MetaStrip({ meta }: { meta?: AnalyticsMeta | null }) {
  if (!meta) return null
  const items = [
    { label: 'Source', value: meta.source },
    { label: 'Window', value: formatWindow(meta.coverage_start, meta.coverage_end) },
    { label: 'Freshness', value: `${meta.freshness.status}${meta.freshness.age_days === null ? '' : ` · ${meta.freshness.age_days}d`}` },
    { label: 'Rows', value: meta.row_count.toLocaleString('en') },
    { label: 'Dataset', value: `${meta.dataset}${meta.frozen ? ' · frozen' : ''}` },
    { label: 'Generated', value: formatDateTime(meta.generated_at) },
  ]
  return (
    <div className="meta-strip">
      <Database className="size-3.5" aria-hidden="true" />
      {items.map((item) => (
        <span key={item.label}><em>{item.label}</em>{item.value}</span>
      ))}
    </div>
  )
}

export function InfoList({ items }: { items: Array<{ label: string; value: ReactNode }> }) {
  return (
    <dl className="info-list">
      {items.map((item) => (
        <div key={item.label}>
          <dt>{item.label}</dt>
          <dd>{item.value}</dd>
        </div>
      ))}
    </dl>
  )
}

export function JsonBlock({ value, label = 'Raw backend response' }: { value: unknown; label?: string }) {
  const text = JSON.stringify(value ?? null, null, 2)
  return (
    <details className="json-block">
      <summary>{label}</summary>
      <pre>{text}</pre>
    </details>
  )
}

export function SectionHeading({ title, description, children }: { title: string; description?: string; children?: ReactNode }) {
  return (
    <div className="section-heading">
      <div>
        <h2>{title}</h2>
        {description ? <p>{description}</p> : null}
      </div>
      {children}
    </div>
  )
}
