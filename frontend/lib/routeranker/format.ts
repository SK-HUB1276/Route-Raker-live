import { createElement, type ReactNode } from 'react'

const integerFormatter = new Intl.NumberFormat('en')
const decimalFormatter = new Intl.NumberFormat('en', { maximumFractionDigits: 1 })
const compactFormatter = new Intl.NumberFormat('en', { notation: 'compact', maximumFractionDigits: 1 })
const dateFormatter = new Intl.DateTimeFormat('en', { month: 'short', day: 'numeric', year: 'numeric', timeZone: 'UTC' })
const shortDateFormatter = new Intl.DateTimeFormat('en', { month: 'short', day: 'numeric', timeZone: 'UTC' })
const dateTimeFormatter = new Intl.DateTimeFormat('en', {
  month: 'short', day: 'numeric', year: 'numeric', hour: '2-digit', minute: '2-digit', timeZone: 'UTC',
})

export const formatInteger = (value: number | null | undefined): string | null =>
  value === null || value === undefined || !Number.isFinite(value) ? null : integerFormatter.format(value)

export const formatDecimal = (value: number | null | undefined, digits = 1): string | null => {
  if (value === null || value === undefined || !Number.isFinite(value)) return null
  if (digits === 1) return decimalFormatter.format(value)
  return new Intl.NumberFormat('en', { maximumFractionDigits: digits, minimumFractionDigits: digits }).format(value)
}

export const formatCompact = (value: number | null | undefined): string | null =>
  value === null || value === undefined || !Number.isFinite(value) ? null : compactFormatter.format(value)

export const formatPercent = (value: number | null | undefined, digits = 1): string | null => {
  const formatted = formatDecimal(value, digits)
  return formatted === null ? null : `${formatted}%`
}

export const formatDate = (value: string | null | undefined): string | null => {
  if (!value) return null
  const date = new Date(value.length === 10 ? `${value}T00:00:00Z` : value)
  return Number.isNaN(date.getTime()) ? null : dateFormatter.format(date)
}

export const formatShortDate = (value: string | null | undefined): string | null => {
  if (!value) return null
  const date = new Date(value.length === 10 ? `${value}T00:00:00Z` : value)
  return Number.isNaN(date.getTime()) ? null : shortDateFormatter.format(date)
}

export const formatDateTime = (value: string | null | undefined): string | null => {
  if (!value) return null
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? null : `${dateTimeFormatter.format(date)} UTC`
}

export const formatWindow = (start?: string | null, end?: string | null): string => {
  const left = formatDate(start)
  const right = formatDate(end)
  if (left && right) return `${left} – ${right}`
  return left ?? right ?? 'Full available window'
}

export const shiftIsoDate = (iso: string, days: number): string => {
  const date = new Date(`${iso.slice(0, 10)}T00:00:00Z`)
  date.setUTCDate(date.getUTCDate() + days)
  return date.toISOString().slice(0, 10)
}

export const present = (value: string | null | undefined): ReactNode =>
  value ?? createElement(
    'span',
    null,
    createElement('span', { 'aria-hidden': true }, '—'),
    createElement('span', { className: 'sr-only' }, 'Not available'),
  )

export const pluralize = (value: number, singular: string, plural = `${singular}s`): string =>
  `${formatInteger(value) ?? String(value)} ${value === 1 ? singular : plural}`
