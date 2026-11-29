'use client'

import { Activity, ChevronRight, Menu, PanelLeftClose, PanelLeftOpen, Unplug, X } from 'lucide-react'
import Link from 'next/link'
import { usePathname } from 'next/navigation'
import { useId, useRef, useState, type ReactNode } from 'react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { findDashboardLink, navigation } from '@/lib/dashboard-navigation'
import { useApiQuery } from '@/lib/routeranker/hooks'
import type { HealthResponse } from '@/lib/routeranker/types'
import { cn } from '@/lib/utils'

type ConnectionStatus = 'checking' | 'online' | 'offline'

const CONNECTION_LABELS: Record<ConnectionStatus, string> = {
  checking: 'Checking backend',
  online: 'Backend online',
  offline: 'Backend unavailable',
}

function Brand({ onNavigate }: { onNavigate?: () => void }) {
  return (
    <Link href="/" onClick={onNavigate} className="brand-link" aria-label="RouteRanker home">
      <span className="brand-mark" aria-hidden="true">
        <svg viewBox="0 0 40 40" fill="none" className="size-full" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <path d="M14 15h9a5 5 0 0 1 0 10h-8m2-4-4 4 4 4" />
          <circle cx="12" cy="15" r="2" />
        </svg>
      </span>
      <span className="sidebar-copy flex min-w-0 flex-col gap-1">
        <span className="brand-name">ROUTERANKER</span>
        <span className="brand-subtitle">TRANSIT INTELLIGENCE PLATFORM</span>
      </span>
    </Link>
  )
}

function SidebarNavigation({ pathname, onNavigate, collapsed }: { pathname: string; onNavigate?: () => void; collapsed?: boolean }) {
  const navigationId = useId()

  return (
    <nav aria-label="Dashboard" className="sidebar-navigation">
      {navigation.map((group, index) => (
        <div key={group.label} className="nav-group">
          <p className="nav-label sidebar-copy" id={`${navigationId}-${index}`}>{group.label}</p>
          <ul aria-labelledby={`${navigationId}-${index}`}>
            {group.items.map(({ label, href, icon: Icon, live }) => (
              <li key={href}>
                <Link
                  href={href}
                  aria-current={pathname === href ? 'page' : undefined}
                  aria-label={live ? `${label} (Live module)` : label}
                  title={collapsed ? label : undefined}
                  onClick={onNavigate}
                  className="sidebar-link"
                >
                  <Icon className="nav-icon" aria-hidden="true" />
                  <span className="sidebar-copy truncate">{label}</span>
                  {live ? <span className="nav-live sidebar-copy" aria-hidden="true">LIVE</span> : null}
                </Link>
              </li>
            ))}
          </ul>
        </div>
      ))}
    </nav>
  )
}

function ConnectionLink({ status, onNavigate }: { status: ConnectionStatus; onNavigate?: () => void }) {
  const Icon = status === 'online' ? Activity : Unplug
  return (
    <div className="sidebar-footer">
      <Link
        href="/data-and-coverage"
        onClick={onNavigate}
        className="connection-link"
        title={`Data connection: ${CONNECTION_LABELS[status]}`}
        aria-label={`Data connection: ${CONNECTION_LABELS[status]}`}
      >
        <span className="connection-icon" data-state={status} aria-hidden="true"><Icon className="size-4" /></span>
        <span className="sidebar-copy flex flex-col gap-0.5">
          <span className="connection-title">Data connection</span>
          <span className="connection-status">{CONNECTION_LABELS[status]}</span>
        </span>
        <ChevronRight className="sidebar-copy ml-auto size-3.5 text-muted-foreground" aria-hidden="true" />
      </Link>
    </div>
  )
}

export function DashboardShell({ children }: { children: ReactNode }) {
  const pathname = usePathname()
  const active = findDashboardLink(pathname)
  const [collapsed, setCollapsed] = useState(false)
  const mobileNavigation = useRef<HTMLDialogElement>(null)
  const closeNavigation = () => mobileNavigation.current?.close()
  const health = useApiQuery<HealthResponse>('/health')
  const connection: ConnectionStatus = health.data?.status === 'ok'
    ? 'online'
    : health.error || (!health.loading && health.status !== null)
      ? 'offline'
      : 'checking'

  return (
    <div className={cn('dashboard-shell', collapsed && 'sidebar-is-collapsed')}>
      <a href="#main-content" className="skip-link">Skip to main content</a>
      <aside id="desktop-sidebar" className="desktop-sidebar">
        <Brand />
        <SidebarNavigation pathname={pathname} collapsed={collapsed} />
        <ConnectionLink status={connection} />
      </aside>

      <dialog
        ref={mobileNavigation}
        aria-labelledby="mobile-menu-title"
        className="mobile-navigation"
        onClick={(event) => { if (event.target === event.currentTarget) closeNavigation() }}
      >
        <div className="mobile-navigation-inner">
          <h2 id="mobile-menu-title" className="sr-only">Dashboard navigation</h2>
          <div className="flex items-center justify-between pr-2">
            <Brand onNavigate={closeNavigation} />
            <Button variant="ghost" size="icon-sm" aria-label="Close navigation" onClick={closeNavigation}><X /></Button>
          </div>
          <SidebarNavigation pathname={pathname} onNavigate={closeNavigation} />
          <ConnectionLink status={connection} onNavigate={closeNavigation} />
        </div>
      </dialog>

      <div className="min-w-0">
        <header className="dashboard-header">
          <div className="flex min-w-0 items-center gap-3 sm:gap-4">
            <Button className="desktop-toggle" variant="ghost" size="icon-sm" aria-controls="desktop-sidebar" aria-expanded={!collapsed} aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'} onClick={() => setCollapsed(!collapsed)}>
              {collapsed ? <PanelLeftOpen /> : <PanelLeftClose />}
            </Button>
            <Button className="mobile-toggle" variant="ghost" size="icon-sm" aria-label="Open navigation" aria-haspopup="dialog" onClick={() => mobileNavigation.current?.showModal()}><Menu /></Button>
            <div className="h-4 w-px shrink-0 bg-border" aria-hidden="true" />
            <nav aria-label="Breadcrumb" className="min-w-0">
              <ol className="flex min-w-0 items-center gap-2.5 text-xs sm:text-[13px]">
                <li className="hidden text-muted-foreground min-[450px]:block">{active?.group ?? 'Workspace'}</li>
                <li className="hidden text-muted-foreground min-[450px]:block" aria-hidden="true"><ChevronRight className="size-3.5" /></li>
                <li aria-current="page" className="truncate font-medium text-foreground">{active?.item.label ?? 'Page not found'}</li>
              </ol>
            </nav>
          </div>
          <Badge variant="outline" className="header-status" aria-live="polite">
            <span className="status-dot" data-state={connection} aria-hidden="true" /> {CONNECTION_LABELS[connection]}
          </Badge>
        </header>
        <main id="main-content" tabIndex={-1} className="dashboard-content">{children}</main>
      </div>
    </div>
  )
}
