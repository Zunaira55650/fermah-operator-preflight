import { useEffect, useState, type ReactNode } from 'react'
import {
  ApiError,
  checkApiHealth,
  diagnosticStatuses,
  requestAudit,
  type ApiConnectionState,
  type AuditCheck,
  type AuditReport,
  type DiagnosticStatus,
  type DiagnosticStatusCounts,
} from './api'
import { demoAuditReport } from './demoData'
import './App.css'

const isDemoMode = import.meta.env.MODE === 'demo'

type SectionId =
  | 'overview'
  | 'hardware'
  | 'gpu'
  | 'docker'
  | 'configuration'
  | 'telemetry'
  | 'security'

type IconName =
  | 'brand'
  | 'overview'
  | 'hardware'
  | 'gpu'
  | 'docker'
  | 'configuration'
  | 'telemetry'
  | 'security'
  | 'sun'
  | 'moon'
  | 'menu'
  | 'close'
  | 'chevron'
  | 'arrow'
  | 'report'
  | 'download'
  | 'shield'

type NavigationItem = {
  id: SectionId
  label: string
  icon: IconName
}

type SectionInfo = {
  id: Exclude<SectionId, 'overview'>
  label: string
  title: string
  description: string
  icon: IconName
}

const iconContent: Record<IconName, ReactNode> = {
  brand: (
    <>
      <path d="m12 2.8 8.2 4.7v9L12 21.2l-8.2-4.7v-9L12 2.8Z" />
      <path d="m12 7.1 4.5 2.6v5.1L12 17.4l-4.5-2.6V9.7L12 7.1Z" />
      <path d="m12 10.1 1.8 1v2l-1.8 1-1.8-1v-2l1.8-1Z" />
    </>
  ),
  overview: (
    <>
      <rect x="3.5" y="3.5" width="7" height="7" rx="1.5" />
      <rect x="13.5" y="3.5" width="7" height="4.5" rx="1.5" />
      <rect x="13.5" y="10.5" width="7" height="10" rx="1.5" />
      <rect x="3.5" y="13.5" width="7" height="7" rx="1.5" />
    </>
  ),
  hardware: (
    <>
      <rect x="5" y="5" width="14" height="14" rx="2" />
      <path d="M9 9h6v6H9zM9 1.8v3.1m6-3.1v3.1M9 19.1v3.1m6-3.1v3.1M1.8 9h3.1m14.2 0h3.1M1.8 15h3.1m14.2 0h3.1" />
    </>
  ),
  gpu: (
    <>
      <rect x="3" y="5" width="18" height="14" rx="2" />
      <path d="M7 9h7v6H7zM17 9v.01M17 12v.01M17 15v.01M8 19v2m8-2v2" />
    </>
  ),
  docker: (
    <>
      <path d="M2.5 14.5h15.2c1.8 0 3.2-.8 4.1-2.3.4 4.1-2.2 7.3-6.8 7.3H9.2c-3.6 0-5.8-1.7-6.7-5Z" />
      <path d="M6 11h3v3H6zm4 0h3v3h-3zm4 0h3v3h-3zm-4-4h3v3h-3zm-4 0h3v3H6zm4-4h3v3h-3z" />
      <path d="M18 8.2c1.5-.2 2.6.1 3.4 1-.8 1-1.9 1.4-3.4 1.1" />
    </>
  ),
  configuration: (
    <>
      <path d="M13.5 3.2a2 2 0 0 0-3 0L9.4 4.6l-1.8-.2a2 2 0 0 0-2.1 2.1l.2 1.8-1.4 1.1a2 2 0 0 0 0 3l1.4 1.1-.2 1.8a2 2 0 0 0 2.1 2.1l1.8-.2 1.1 1.4a2 2 0 0 0 3 0l1.1-1.4 1.8.2a2 2 0 0 0 2.1-2.1l-.2-1.8 1.4-1.1a2 2 0 0 0 0-3l-1.4-1.1.2-1.8a2 2 0 0 0-2.1-2.1l-1.8.2-1.1-1.4Z" />
      <circle cx="12" cy="11" r="3" />
    </>
  ),
  telemetry: (
    <>
      <path d="M3 12h3l2.2-6 4.2 12 2.3-6H21" />
      <path d="M3 4v16m18-16v16" opacity=".35" />
    </>
  ),
  security: (
    <>
      <path d="M12 2.8 19 5.6v5.3c0 4.7-2.9 8.1-7 10.3-4.1-2.2-7-5.6-7-10.3V5.6l7-2.8Z" />
      <path d="m9 11.6 2 2 4-4" />
    </>
  ),
  sun: (
    <>
      <circle cx="12" cy="12" r="3.7" />
      <path d="M12 2v2m0 16v2M4.9 4.9l1.4 1.4m11.4 11.4 1.4 1.4M2 12h2m16 0h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" />
    </>
  ),
  moon: <path d="M20.2 15.1A8.3 8.3 0 0 1 8.9 3.8 8.5 8.5 0 1 0 20.2 15.1Z" />,
  menu: <path d="M4 7h16M4 12h16M4 17h16" />,
  close: <path d="m6 6 12 12M18 6 6 18" />,
  chevron: <path d="m9 18 6-6-6-6" />,
  arrow: (
    <>
      <path d="M5 12h14" />
      <path d="m13 6 6 6-6 6" />
    </>
  ),
  report: (
    <>
      <path d="M6 3.5h8l4 4v13H6z" />
      <path d="M14 3.5v4h4M9 12h6m-6 3.5h6" />
    </>
  ),
  download: (
    <>
      <path d="M12 3.5v11m0 0 4-4m-4 4-4-4" />
      <path d="M5 16v4h14v-4" />
    </>
  ),
  shield: (
    <>
      <path d="M12 2.8 19 5.6v5.3c0 4.7-2.9 8.1-7 10.3-4.1-2.2-7-5.6-7-10.3V5.6l7-2.8Z" />
      <path d="M12 8v4m0 3.2v.1" />
    </>
  ),
}

const sectionInfo: Record<Exclude<SectionId, 'overview'>, SectionInfo> = {
  hardware: {
    id: 'hardware',
    label: 'Hardware',
    title: 'Hardware inventory',
    description: 'A local view of the host resources available to a prover.',
    icon: 'hardware',
  },
  gpu: {
    id: 'gpu',
    label: 'GPU',
    title: 'GPU diagnostics',
    description: 'GPU and CUDA inventory, reported only when observed.',
    icon: 'gpu',
  },
  docker: {
    id: 'docker',
    label: 'Docker',
    title: 'Container environment',
    description: 'Docker tooling and runtime diagnostics for this host.',
    icon: 'docker',
  },
  configuration: {
    id: 'configuration',
    label: 'Configuration',
    title: 'Configuration audit',
    description: 'A privacy-preserving review of a local Prover Node configuration.',
    icon: 'configuration',
  },
  telemetry: {
    id: 'telemetry',
    label: 'Telemetry',
    title: 'Telemetry inventory',
    description: 'A local inventory of telemetry tools and configuration signals.',
    icon: 'telemetry',
  },
  security: {
    id: 'security',
    label: 'Security',
    title: 'Local security review',
    description: 'Selected configuration privacy and file metadata checks.',
    icon: 'security',
  },
}

const navigationGroups: { label: string; items: NavigationItem[] }[] = [
  {
    label: 'Workspace',
    items: [{ id: 'overview', label: 'Overview', icon: 'overview' }],
  },
  {
    label: 'Diagnostics',
    items: [
      { id: 'hardware', label: 'Hardware', icon: 'hardware' },
      { id: 'gpu', label: 'GPU', icon: 'gpu' },
      { id: 'docker', label: 'Docker', icon: 'docker' },
    ],
  },
  {
    label: 'Operations',
    items: [
      { id: 'configuration', label: 'Configuration', icon: 'configuration' },
      { id: 'telemetry', label: 'Telemetry', icon: 'telemetry' },
      { id: 'security', label: 'Security', icon: 'security' },
    ],
  },
]

const diagnosticCards: {
  id: Exclude<SectionId, 'overview'>
  summary: string
}[] = [
  { id: 'hardware', summary: 'CPU, memory & storage' },
  { id: 'gpu', summary: 'NVIDIA & CUDA inventory' },
  { id: 'docker', summary: 'Runtime & container tooling' },
  { id: 'configuration', summary: 'Local TOML structure' },
  { id: 'telemetry', summary: 'Collector tools & signals' },
  { id: 'security', summary: 'Privacy & file metadata' },
]

type AuditState = 'idle' | 'loading' | 'success' | 'error'

function checksForArea(
  report: AuditReport | null,
  area: Exclude<SectionId, 'overview'>,
): AuditCheck[] {
  if (report === null) {
    return []
  }

  return report.checks.filter((check) => {
    switch (area) {
      case 'hardware':
        return (
          check.category === 'platform'
          || check.category === 'runtime'
          || (
            check.category === 'hardware'
            && !/nvidia|cuda/i.test(check.check_id)
          )
          || check.check_id.startsWith('audit.system_inventory')
        )
      case 'gpu':
        return (
          check.check_id.startsWith('hardware.nvidia')
          || check.check_id.startsWith('hardware.cuda')
        )
      case 'docker':
        return (
          check.check_id.startsWith('container.docker')
          || check.check_id === 'container.nvidia_container_toolkit'
        )
      case 'configuration':
        return check.category === 'configuration'
      case 'telemetry':
        return check.category === 'telemetry' || check.check_id === 'config.telemetry'
      case 'security':
        return check.category === 'security'
    }
  })
}

function countStatuses(checks: AuditCheck[]): DiagnosticStatusCounts {
  return diagnosticStatuses.reduce<DiagnosticStatusCounts>(
    (counts, status) => ({
      ...counts,
      [status]: checks.filter((check) => check.status === status).length,
    }),
    {
      PASS: 0,
      WARNING: 0,
      FAIL: 0,
      UNSUPPORTED: 0,
    },
  )
}

function downloadAuditReport(report: AuditReport) {
  const blob = new Blob([JSON.stringify(report, null, 2)], {
    type: 'application/json',
  })
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  const timestamp = new Date(report.generated_at)
    .toISOString()
    .replace(/[:.]/g, '-')

  link.href = url
  link.download = `fermah-preflight-audit-${timestamp}.json`
  document.body.append(link)
  link.click()
  link.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}

function formatAuditTimestamp(timestamp: string): string {
  const date = new Date(timestamp)
  if (Number.isNaN(date.getTime())) {
    return timestamp
  }
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: 'medium',
    timeStyle: 'short',
  }).format(date)
}

function Icon({
  name,
  size = 18,
  className,
}: {
  name: IconName
  size?: number
  className?: string
}) {
  return (
    <svg
      aria-hidden="true"
      className={className}
      fill="none"
      height={size}
      stroke="currentColor"
      strokeLinecap="round"
      strokeLinejoin="round"
      strokeWidth="1.7"
      viewBox="0 0 24 24"
      width={size}
    >
      {iconContent[name]}
    </svg>
  )
}

function Sidebar({
  activeSection,
  connectionState,
  demoMode,
  isOpen,
  onNavigate,
  onClose,
}: {
  activeSection: SectionId
  connectionState: ApiConnectionState
  demoMode: boolean
  isOpen: boolean
  onNavigate: (section: SectionId) => void
  onClose: () => void
}) {
  return (
    <>
      {isOpen && (
        <button
          aria-label="Dismiss navigation overlay"
          className="sidebar-backdrop"
          onClick={onClose}
          type="button"
        />
      )}
      <aside className={`sidebar${isOpen ? ' sidebar--open' : ''}`}>
        <button
          aria-label="Close navigation"
          className="sidebar-close"
          onClick={onClose}
          type="button"
        >
          <Icon name="close" size={17} />
        </button>
        <button
          aria-label="Go to overview"
          className="brand"
          onClick={() => onNavigate('overview')}
          type="button"
        >
          <span className="brand-mark">
            <Icon name="brand" size={29} />
          </span>
          <span className="brand-copy">
            <span className="brand-name">fermah</span>
            <span className="brand-product">OPERATOR PREFLIGHT</span>
          </span>
          <span className="brand-version">UI</span>
        </button>

        <div className="workspace-select">
          <span className="workspace-icon">
            <Icon name="hardware" size={16} />
          </span>
          <span className="workspace-copy">
            <span className="workspace-label">WORKSPACE</span>
            <span className="workspace-name">
              {demoMode ? 'Synthetic sample' : 'Local environment'}
            </span>
          </span>
        </div>

        <nav aria-label="Primary navigation" className="sidebar-nav" id="primary-navigation">
          {navigationGroups.map((group) => (
            <div className="nav-group" key={group.label}>
              <p className="nav-group-label">{group.label}</p>
              {group.items.map((item) => (
                <button
                  aria-current={activeSection === item.id ? 'page' : undefined}
                  className={`nav-item${activeSection === item.id ? ' nav-item--active' : ''}`}
                  key={item.id}
                  onClick={() => onNavigate(item.id)}
                  type="button"
                >
                  <Icon name={item.icon} size={17} />
                  <span>{item.label}</span>
                  {activeSection === item.id && <span className="nav-active-mark" />}
                </button>
              ))}
            </div>
          ))}
        </nav>

        <div className="sidebar-bottom">
          <div className="privacy-card">
            <span className="privacy-icon">
              <Icon name="shield" size={16} />
            </span>
            <div>
              <p className="privacy-title">
                {demoMode ? 'Synthetic sample data' : 'Local by design'}
              </p>
              <p className="privacy-copy">
                {demoMode ? 'No system scan is performed.' : 'No data leaves this workspace.'}
              </p>
            </div>
            {!demoMode && (
              <span
                aria-label={`Local API ${connectionState}`}
                className={`privacy-indicator privacy-indicator--${connectionState}`}
              />
            )}
          </div>
          <div className="sidebar-meta">
            <span>OPERATOR PREFLIGHT</span>
            <span>{demoMode ? 'SYNTHETIC DEMO · NO SCAN' : 'LOCAL AUDIT · READ ONLY'}</span>
          </div>
        </div>
      </aside>
    </>
  )
}

function Topbar({
  title,
  theme,
  connectionState,
  demoMode,
  menuOpen,
  onMenu,
  onToggleTheme,
}: {
  title: string
  theme: 'dark' | 'light'
  connectionState: ApiConnectionState
  demoMode: boolean
  menuOpen: boolean
  onMenu: () => void
  onToggleTheme: () => void
}) {
  return (
    <header className="topbar">
      <button
        aria-label={menuOpen ? 'Close navigation' : 'Open navigation'}
        aria-controls="primary-navigation"
        aria-expanded={menuOpen}
        className="mobile-menu-button"
        onClick={onMenu}
        type="button"
      >
        <Icon name={menuOpen ? 'close' : 'menu'} size={19} />
      </button>
      <div aria-label={`Current page: ${title}`} className="breadcrumb">
        <span className="breadcrumb-root">WORKSPACE</span>
        <Icon name="chevron" size={13} />
        <span className="breadcrumb-current">{title}</span>
      </div>
      <div className="topbar-actions">
        {demoMode ? (
          <div className="environment-badge environment-badge--demo">
            <span className="environment-dot" />
            <span>SAMPLE DATA</span>
          </div>
        ) : (
          <div
            aria-live="polite"
            className={`environment-badge environment-badge--${connectionState}`}
          >
            <span className="environment-dot" />
            <span>LOCAL API</span>
            <span className="environment-divider" />
            <span className="environment-status">
              {connectionState === 'checking'
                ? 'CHECKING'
                : connectionState === 'connected'
                  ? 'CONNECTED'
                  : 'NOT CONNECTED'}
            </span>
          </div>
        )}
        <span aria-hidden="true" className="topbar-separator" />
        <button
          aria-label={theme === 'dark' ? 'Switch to light theme' : 'Switch to dark theme'}
          aria-pressed={theme === 'light'}
          className="theme-toggle"
          onClick={onToggleTheme}
          title={theme === 'dark' ? 'Switch to light theme' : 'Switch to dark theme'}
          type="button"
        >
          <Icon name={theme === 'dark' ? 'sun' : 'moon'} size={16} />
          <span>{theme === 'dark' ? 'Light' : 'Dark'}</span>
        </button>
      </div>
    </header>
  )
}

function PageHeading({
  eyebrow,
  title,
  description,
  aside,
}: {
  eyebrow: string
  title: string
  description: string
  aside?: ReactNode
}) {
  return (
    <div className="page-heading">
      <div>
        <p className="eyebrow">{eyebrow}</p>
        <h1>{title}</h1>
        <p className="page-description">{description}</p>
      </div>
      {aside}
    </div>
  )
}

function AuditEmptyState({
  auditError,
  auditState,
  demoMode,
  report,
  onStart,
  onDownload,
}: {
  auditError: string
  auditState: AuditState
  demoMode: boolean
  report: AuditReport | null
  onStart: () => void
  onDownload: () => void
}) {
  const isLoading = auditState === 'loading'
  const heading = demoMode
    ? 'Sample audit results'
    : isLoading
      ? 'Collecting local diagnostics'
      : report === null
        ? 'No scan performed yet'
        : 'Audit report received'

  return (
    <section aria-labelledby="audit-state-title" className="audit-hero">
      <div className="audit-hero-content">
        <div className="hero-label">
          <span className="hero-label-dot" />
          {demoMode
            ? 'SYNTHETIC DEMO DATA'
            : isLoading
              ? 'RUNNING LOCAL AUDIT'
              : report === null
                ? 'INITIAL WORKSPACE'
                : 'LATEST LOCAL AUDIT'}
        </div>
        <h2 id="audit-state-title">{heading}</h2>
        <p className="audit-hero-description">
          {demoMode
            ? 'These illustrative results are fixed sample data, not a scan of your computer. Readiness remains not assessed.'
            : isLoading
              ? 'The local diagnostic engine is gathering observed environment facts. This can take a short while.'
              : report === null
                ? 'Start with a clear, local picture of your operator environment. Nothing is collected until you choose to run an audit.'
                : `${report.summary.total_checks} checks returned. Results describe observations only; readiness remains not assessed.`}
        </p>
        <div className="hero-action-row">
          {demoMode ? (
            <span className="sample-results-indicator" role="status">
              Sample results are shown below
            </span>
          ) : (
            <>
              <button
                aria-busy={isLoading}
                className="primary-button"
                disabled={isLoading}
                onClick={onStart}
                type="button"
              >
                <span>
                  {isLoading
                    ? 'Running audit…'
                    : report === null
                      ? 'Start an audit'
                      : 'Run another audit'}
                </span>
                {isLoading
                  ? <span aria-hidden="true" className="loading-spinner" />
                  : <Icon name="arrow" size={16} />}
              </button>
              {report !== null && (
                <button
                  className="secondary-button download-button"
                  onClick={onDownload}
                  type="button"
                >
                  <Icon name="download" size={16} />
                  <span>Download report</span>
                </button>
              )}
              <span className="hero-action-note">
                {report === null ? 'Local diagnostics · read-only' : 'Latest report stays in this session'}
              </span>
            </>
          )}
        </div>
        {auditError && (
          <p className="audit-error" role="alert">
            {auditError}
          </p>
        )}
        {!demoMode && auditState === 'success' && report !== null && (
          <p className="audit-success" role="status">
            Audit complete. The report contains observed checks; no readiness claim is made.
          </p>
        )}
      </div>
      <div aria-hidden="true" className="audit-visual">
        <div className="audit-orbit audit-orbit--outer" />
        <div className="audit-orbit audit-orbit--middle" />
        <div className="audit-orbit audit-orbit--inner" />
        <span className="orbit-point orbit-point--top" />
        <span className="orbit-point orbit-point--right" />
        <span className="orbit-point orbit-point--bottom" />
        <span className="orbit-point orbit-point--left" />
        <span className="orbit-core">
          <Icon name="brand" size={35} />
        </span>
        <span className="orbit-caption">
          {demoMode ? 'SYNTHETIC SAMPLE' : 'LOCAL · READ-ONLY'}
        </span>
      </div>
    </section>
  )
}

function DiagnosticOverview({
  demoMode,
  report,
  onNavigate,
}: {
  demoMode: boolean
  report: AuditReport | null
  onNavigate: (section: SectionId) => void
}) {
  return (
    <section aria-labelledby="diagnostic-overview-title" className="diagnostics-section">
      <div className="section-heading">
        <div>
          <p className="eyebrow">
            {demoMode ? 'SYNTHETIC SAMPLE' : report === null ? 'AUDIT SCOPE' : 'AUDIT RESULTS'}
          </p>
          <h2 id="diagnostic-overview-title">
            {demoMode
              ? 'Illustrative sample checks'
              : report === null
                ? 'What will be checked'
                : 'Checks in the latest audit'}
          </h2>
        </div>
        <span className="section-meta">6 DIAGNOSTIC AREAS</span>
      </div>
      <div className="diagnostic-grid">
        {diagnosticCards.map(({ id, summary }) => {
          const section = sectionInfo[id]
          const checks = checksForArea(report, id)
          return (
            <button
              className="diagnostic-card"
              key={id}
              onClick={() => onNavigate(id)}
              type="button"
            >
              <span className={`diagnostic-icon diagnostic-icon--${id}`}>
                <Icon name={section.icon} size={19} />
              </span>
              <span className="diagnostic-copy">
                <span className="diagnostic-title">{section.label}</span>
                <span className="diagnostic-summary">
                  {demoMode ? summary.replace('Local', 'Example') : summary}
                </span>
              </span>
              <span className="diagnostic-status">
                {report === null
                  ? 'NOT ASSESSED'
                  : `${checks.length} ${checks.length === 1 ? 'CHECK' : 'CHECKS'}`}
              </span>
              <Icon className="diagnostic-chevron" name="chevron" size={16} />
            </button>
          )
        })}
      </div>
    </section>
  )
}

function AuditChecksPanel({
  checks,
  hasReport,
}: {
  checks: AuditCheck[]
  hasReport: boolean
}) {
  const [statusFilter, setStatusFilter] = useState<DiagnosticStatus | 'ALL'>('ALL')
  const [searchQuery, setSearchQuery] = useState('')
  const normalizedQuery = searchQuery.trim().toLocaleLowerCase()
  const filteredChecks = checks.filter((check) => (
    (statusFilter === 'ALL' || check.status === statusFilter)
    && (
      normalizedQuery.length === 0
      || check.title.toLocaleLowerCase().includes(normalizedQuery)
      || check.check_id.toLocaleLowerCase().includes(normalizedQuery)
    )
  ))

  return (
    <div className="audit-checks-panel">
      {!hasReport ? (
        <div className="review-empty">
          <strong>No audit checks to review yet</strong>
          <span>Run a local audit to search and filter its observed checks.</span>
        </div>
      ) : checks.length === 0 ? (
        <div className="review-empty">
          <strong>No checks in this area</strong>
          <span>The latest report contains no checks for this diagnostic area.</span>
        </div>
      ) : (
        <>
          <div className="review-toolbar">
            <div className="review-filter-group">
              <span className="review-control-label">FILTER STATUS</span>
              <div aria-label="Filter checks by status" className="review-filters" role="group">
                {(['ALL', ...diagnosticStatuses] as const).map((status) => (
                  <button
                    aria-pressed={statusFilter === status}
                    className={`review-filter${statusFilter === status ? ' review-filter--active' : ''}`}
                    key={status}
                    onClick={() => setStatusFilter(status)}
                    type="button"
                  >
                    {status}
                  </button>
                ))}
              </div>
            </div>
            <label className="review-search">
              <span className="review-control-label">SEARCH CHECKS</span>
              <input
                aria-label="Search checks by title or ID"
                onChange={(event) => setSearchQuery(event.target.value)}
                placeholder="Title or check ID"
                type="search"
                value={searchQuery}
              />
            </label>
          </div>
          <p aria-live="polite" className="review-result-count">
            Showing {filteredChecks.length} of {checks.length} checks
          </p>
          {filteredChecks.length === 0 ? (
            <div className="review-empty" role="status">
              <strong>No checks match these filters</strong>
              <span>Try another status or search term.</span>
              <button
                className="review-reset"
                onClick={() => {
                  setStatusFilter('ALL')
                  setSearchQuery('')
                }}
                type="button"
              >
                Clear filters
              </button>
            </div>
          ) : (
            <div className="check-list">
              {filteredChecks.map((check) => (
                <article
                  className={`check-card check-card--${check.status.toLowerCase()}`}
                  key={check.check_id}
                >
                  <div className="check-card-heading">
                    <div>
                      <p className="check-category">{check.category}</p>
                      <p className="check-id">{check.check_id}</p>
                      <h3>{check.title}</h3>
                    </div>
                    <span className={`check-status check-status--${check.status.toLowerCase()}`}>
                      {check.status}
                    </span>
                  </div>
                  <p className="check-explanation">{check.explanation}</p>
                  {check.evidence.length > 0 && (
                    <ul className="check-evidence">
                      {check.evidence.map((item, index) => (
                        <li key={`${check.check_id}-${index}`}>{item}</li>
                      ))}
                    </ul>
                  )}
                  {check.remediation !== null && (
                    <p className="check-remediation">
                      <strong>Suggested action:</strong> {check.remediation}
                    </p>
                  )}
                </article>
              ))}
            </div>
          )}
        </>
      )}
    </div>
  )
}

function AuditSummary({
  demoMode,
  report,
}: {
  demoMode: boolean
  report: AuditReport | null
}) {
  return (
    <section aria-labelledby="audit-summary-title" className="audit-summary">
      <div className="summary-heading">
        <div>
          <p className="eyebrow">{isDemoMode ? 'SYNTHETIC REPORT SUMMARY' : 'REPORT SUMMARY'}</p>
          <h2 id="audit-summary-title">{isDemoMode ? 'Sample check statuses' : 'Audit status'}</h2>
        </div>
        <span className="summary-total">
          {report === null
            ? 'Awaiting first audit'
            : `${report.summary.total_checks} ${report.summary.total_checks === 1 ? 'check' : 'checks'}`}
        </span>
      </div>
      <div
        aria-label={demoMode ? 'Sample status counts' : 'Audit status counts'}
        className="summary-grid"
      >
        {diagnosticStatuses.map((status) => (
          <div className={`summary-card summary-card--${status.toLowerCase()}`} key={status}>
            <span className="summary-label">{status}</span>
            <strong className="summary-value">
              {report === null ? 'Not assessed' : report.summary.status_counts[status]}
            </strong>
          </div>
        ))}
      </div>
    </section>
  )
}

function ReportPanel({
  demoMode,
  report,
}: {
  demoMode: boolean
  report: AuditReport | null
}) {
  return (
    <section aria-labelledby="report-panel-title" className="report-panel">
      <div className="panel-heading">
        <div>
          <p className="eyebrow">REPORT</p>
          <h2 id="report-panel-title">{demoMode ? 'Sample report' : 'Audit report'}</h2>
        </div>
        <span className="pending-tag">
          {demoMode
            ? 'SYNTHETIC SAMPLE'
            : report === null
              ? 'AWAITING FIRST AUDIT'
              : 'LATEST REPORT'}
        </span>
      </div>
      {report === null ? (
        <div className="report-empty">
          <span className="report-empty-icon">
            <Icon name="report" size={22} />
          </span>
          <div>
            <p className="report-empty-title">Your report will appear here</p>
            <p className="report-empty-copy">
              {demoMode
                ? 'Synthetic sample results will appear here.'
                : 'Run a local audit to view its timestamp and structured findings.'}
            </p>
          </div>
        </div>
      ) : (
        <div className="report-latest">
          <span className="report-empty-icon">
            <Icon name="report" size={22} />
          </span>
          <div className="report-latest-copy">
            <p className="report-empty-title">
              {demoMode ? 'Illustrative sample findings' : 'Unified operator audit'}
            </p>
            <p className="report-empty-copy">
              {demoMode
                ? `${report.summary.total_checks} synthetic checks · no system scan`
                : `${report.summary.total_checks} checks · schema ${report.schema_version}`}
            </p>
            {!demoMode && (
              <time dateTime={report.generated_at}>
                {formatAuditTimestamp(report.generated_at)}
              </time>
            )}
          </div>
        </div>
      )}
      <div className="report-panel-footer">
        <span>
          {demoMode
            ? 'SAMPLE DATA ONLY'
            : report === null
              ? 'NO REPORTS GENERATED YET'
              : 'CURRENT SESSION ONLY'}
        </span>
        {!demoMode && (
          <span className="footer-lock"><Icon name="shield" size={13} /> PRIVATE BY DEFAULT</span>
        )}
      </div>
    </section>
  )
}

function ReadinessPanel({
  demoMode,
  report,
}: {
  demoMode: boolean
  report: AuditReport | null
}) {
  return (
    <aside aria-labelledby="readiness-title" className="readiness-panel">
      <div className="readiness-topline">
        <span className="readiness-mark"><Icon name="shield" size={16} /></span>
        <span className="readiness-tag">READINESS</span>
      </div>
      <p className="readiness-state" id="readiness-title">Not assessed</p>
      <p className="readiness-copy">
        {report?.summary.readiness.explanation
          ?? 'No complete, verified operator requirements have been evaluated. This dashboard does not infer compatibility or security.'}
      </p>
      <div className="readiness-rule" />
      <div className="readiness-note">
        <span className="readiness-note-dot" />
        <span>
          {demoMode
            ? 'Sample checks do not establish readiness.'
            : 'Readiness remains unknown, even after diagnostic checks run.'}
        </span>
      </div>
    </aside>
  )
}

function OverviewPage({
  auditError,
  auditState,
  demoMode,
  report,
  onStart,
  onNavigate,
}: {
  auditError: string
  auditState: AuditState
  demoMode: boolean
  report: AuditReport | null
  onStart: () => void
  onNavigate: (section: SectionId) => void
}) {
  return (
    <>
      <PageHeading
        aside={
          <div className="last-audit">
            <span className="last-audit-label">{demoMode ? 'SAMPLE DATA' : 'LAST AUDIT'}</span>
            <span className="last-audit-value">
              {demoMode
                ? 'Synthetic example'
                : report === null
                  ? 'Never'
                  : formatAuditTimestamp(report.generated_at)}
            </span>
          </div>
        }
        description={
          demoMode
            ? 'Illustrative sample results only; this site does not scan your computer.'
            : 'A thoughtful starting point for understanding your local prover environment.'
        }
        eyebrow={demoMode ? 'DEMO  /  SAMPLE RESULTS' : 'OPERATOR CONSOLE  /  LOCAL PREFLIGHT'}
        title="Operator overview"
      />
      <AuditEmptyState
        auditError={auditError}
        auditState={auditState}
        demoMode={demoMode}
        onDownload={() => {
          if (report !== null) {
            downloadAuditReport(report)
          }
        }}
        onStart={onStart}
        report={report}
      />
      <AuditSummary demoMode={demoMode} report={report} />
      <DiagnosticOverview demoMode={demoMode} onNavigate={onNavigate} report={report} />
      <section aria-labelledby="audit-checks-title" className="section-results review-section">
        <div className="section-results-heading">
          <div>
            <p className="eyebrow">REPORT REVIEW</p>
            <h2 id="audit-checks-title">Search audit checks</h2>
          </div>
        </div>
        <AuditChecksPanel checks={report?.checks ?? []} hasReport={report !== null} />
      </section>
      <div className="overview-lower">
        <ReportPanel demoMode={demoMode} report={report} />
        <ReadinessPanel demoMode={demoMode} report={report} />
      </div>
      <div className="local-note">
        <span className="local-note-icon"><Icon name="shield" size={15} /></span>
        <span>
          {demoMode ? (
            <><strong>Synthetic sample only.</strong> No system scan is performed; no compatibility or readiness is implied.</>
          ) : (
            <><strong>Local-first, by design.</strong> No Fermah service is contacted.
              Configuration values and secrets are never displayed.</>
          )}
        </span>
      </div>
    </>
  )
}

function SectionPage({
  demoMode,
  section,
  report,
  onBack,
}: {
  demoMode: boolean
  section: SectionInfo
  report: AuditReport | null
  onBack: () => void
}) {
  const checks = checksForArea(report, section.id)
  const counts = countStatuses(checks)

  return (
    <>
      <PageHeading
        description={
          demoMode
            ? `Synthetic sample data for ${section.label.toLowerCase()}; no system scan was performed.`
            : section.description
        }
        eyebrow={`${demoMode ? 'DEMO SAMPLE' : 'DIAGNOSTICS'}  /  ${section.label.toUpperCase()}`}
        title={
          demoMode && section.id === 'security'
            ? 'Security review'
            : section.title
        }
      />
      {report === null ? (
        <section aria-labelledby="section-empty-title" className="section-empty-panel">
          <div className={`section-empty-icon section-empty-icon--${section.id}`}>
            <Icon name={section.icon} size={24} />
          </div>
          <span className="section-status">NOT ASSESSED</span>
          <h2 id="section-empty-title">No diagnostic data yet</h2>
          <p>
            {demoMode
              ? 'No sample checks are provided for this area.'
              : 'This area remains unassessed until a local audit returns results. No values are inferred or filled in.'}
          </p>
          <button className="secondary-button" onClick={onBack} type="button">
            <span>Return to overview</span>
            <Icon name="arrow" size={15} />
          </button>
        </section>
      ) : (
        <section aria-labelledby="section-results-title" className="section-results">
          <div className="section-results-heading">
            <div>
              <p className="eyebrow">{demoMode ? 'SYNTHETIC SAMPLE' : 'LATEST AUDIT'}</p>
              <h2 id="section-results-title">{section.label} checks</h2>
            </div>
            <div aria-label={`${checks.length} checks`} className="section-counts">
              {diagnosticStatuses.map((status) => (
                <span
                  className={`status-count status-count--${status.toLowerCase()}`}
                  key={status}
                >
                  {status} {counts[status]}
                </span>
              ))}
            </div>
          </div>
          {checks.length === 0 ? (
            <p className="section-no-checks">
              The latest report contains no checks for this area.
            </p>
          ) : (
            <AuditChecksPanel checks={checks} hasReport />
          )}
        </section>
      )}
      <div className="section-disclaimer">
        <Icon name="shield" size={16} />
        <span>
          Diagnostic observations do not establish operator readiness. Readiness remains not assessed.
        </span>
      </div>
    </>
  )
}

function App() {
  const [activeSection, setActiveSection] = useState<SectionId>('overview')
  const [theme, setTheme] = useState<'dark' | 'light'>('dark')
  const [connectionState, setConnectionState] =
    useState<ApiConnectionState>(isDemoMode ? 'disconnected' : 'checking')
  const [auditState, setAuditState] = useState<AuditState>('idle')
  const [auditError, setAuditError] = useState('')
  const [report, setReport] = useState<AuditReport | null>(
    isDemoMode ? demoAuditReport : null,
  )
  const [mobileNavOpen, setMobileNavOpen] = useState(false)

  useEffect(() => {
    if (isDemoMode) {
      return
    }

    let active = true
    const refreshConnection = () => {
      void checkApiHealth()
        .then(() => {
          if (active) {
            setConnectionState('connected')
          }
        })
        .catch(() => {
          if (active) {
            setConnectionState('disconnected')
          }
        })
    }

    refreshConnection()
    const intervalId = window.setInterval(refreshConnection, 10000)
    return () => {
      active = false
      window.clearInterval(intervalId)
    }
  }, [])

  useEffect(() => {
    if (!mobileNavOpen) {
      return
    }

    function closeOnEscape(event: KeyboardEvent) {
      if (event.key === 'Escape') {
        setMobileNavOpen(false)
      }
    }

    window.addEventListener('keydown', closeOnEscape)
    return () => window.removeEventListener('keydown', closeOnEscape)
  }, [mobileNavOpen])

  const activeTitle =
    activeSection === 'overview' ? 'Overview' : sectionInfo[activeSection].label

  function navigateTo(section: SectionId) {
    setActiveSection(section)
    setMobileNavOpen(false)
  }

  async function runAudit() {
    if (isDemoMode) {
      return
    }

    setAuditState('loading')
    setAuditError('')
    try {
      const nextReport = await requestAudit()
      setReport(nextReport)
      setAuditState('success')
      setConnectionState('connected')
    } catch (error) {
      setAuditState('error')
      if (error instanceof ApiError && error.status === null) {
        setConnectionState('disconnected')
      }
      setAuditError(
        error instanceof ApiError
          ? error.message
          : 'The local audit could not be completed. Check the API server and try again.',
      )
    }
  }

  return (
    <div className={`app-shell${isDemoMode ? ' app-shell--demo' : ''}`} data-theme={theme}>
      <a className="skip-link" href="#main-content">Skip to content</a>
      <Sidebar
        activeSection={activeSection}
        connectionState={connectionState}
        demoMode={isDemoMode}
        isOpen={mobileNavOpen}
        onClose={() => setMobileNavOpen(false)}
        onNavigate={navigateTo}
      />
      <div className="app-main">
        {isDemoMode && (
          <div className="demo-banner" role="status">
            DEMO — SYNTHETIC SAMPLE DATA — NO SYSTEM SCAN PERFORMED
          </div>
        )}
        <Topbar
          connectionState={connectionState}
          demoMode={isDemoMode}
          menuOpen={mobileNavOpen}
          onMenu={() => setMobileNavOpen((open) => !open)}
          onToggleTheme={() =>
            setTheme((currentTheme) => currentTheme === 'dark' ? 'light' : 'dark')
          }
          theme={theme}
          title={activeTitle}
        />
        <main className="page-content" id="main-content">
          {activeSection === 'overview' ? (
            <OverviewPage
              auditError={auditError}
              auditState={auditState}
              demoMode={isDemoMode}
              onNavigate={navigateTo}
              onStart={() => void runAudit()}
              report={report}
            />
          ) : (
            <SectionPage
              onBack={() => navigateTo('overview')}
              demoMode={isDemoMode}
              report={report}
              section={sectionInfo[activeSection]}
            />
          )}
          <footer className="page-footer">
            <span>FERMAH OPERATOR PREFLIGHT</span>
            <span>{isDemoMode ? 'SYNTHETIC DATA · NO SYSTEM SCAN' : 'LOCAL API · LOOPBACK ONLY'}</span>
          </footer>
        </main>
      </div>
    </div>
  )
}

export default App
