export const diagnosticStatuses = [
  'PASS',
  'WARNING',
  'FAIL',
  'UNSUPPORTED',
] as const

export type DiagnosticStatus = (typeof diagnosticStatuses)[number]
export type DiagnosticStatusCounts = Record<DiagnosticStatus, number>

export type AuditCheck = {
  check_id: string
  category: string
  title: string
  status: DiagnosticStatus
  explanation: string
  evidence: string[]
  remediation: string | null
}

export type AuditSectionId =
  | 'system_inventory'
  | 'configuration_audit'
  | 'security_audit'

export type AuditSection = {
  title: string
  summary: {
    total_checks: number
    status_counts: DiagnosticStatusCounts
  }
  checks: AuditCheck[]
}

export type AuditReport = {
  schema_version: string
  command: 'audit'
  generated_at: string
  summary: {
    total_checks: number
    status_counts: DiagnosticStatusCounts
    readiness: {
      status: 'NOT_ASSESSED'
      explanation: string
    }
  }
  checks: AuditCheck[]
  sections: Record<AuditSectionId, AuditSection>
}

export type ApiConnectionState = 'checking' | 'connected' | 'disconnected'

export class ApiError extends Error {
  readonly status: number | null

  constructor(
    message: string,
    status: number | null,
  ) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function isDiagnosticStatus(value: unknown): value is DiagnosticStatus {
  return (
    typeof value === 'string'
    && diagnosticStatuses.includes(value as DiagnosticStatus)
  )
}

function isStatusCounts(value: unknown): value is DiagnosticStatusCounts {
  return (
    isRecord(value)
    && diagnosticStatuses.every(
      (status) => Number.isInteger(value[status]) && (value[status] as number) >= 0,
    )
  )
}

function isAuditCheck(value: unknown): value is AuditCheck {
  return (
    isRecord(value)
    && typeof value.check_id === 'string'
    && typeof value.category === 'string'
    && typeof value.title === 'string'
    && isDiagnosticStatus(value.status)
    && typeof value.explanation === 'string'
    && Array.isArray(value.evidence)
    && value.evidence.every((item) => typeof item === 'string')
    && (value.remediation === null || typeof value.remediation === 'string')
  )
}

function countsMatch(
  counts: DiagnosticStatusCounts,
  checks: AuditCheck[],
): boolean {
  return diagnosticStatuses.every(
    (status) => counts[status] === checks.filter((check) => check.status === status).length,
  )
}

function isAuditSection(value: unknown): value is AuditSection {
  return (
    isRecord(value)
    && typeof value.title === 'string'
    && isRecord(value.summary)
    && Number.isInteger(value.summary.total_checks)
    && Array.isArray(value.checks)
    && value.checks.every(isAuditCheck)
    && value.summary.total_checks === value.checks.length
    && isStatusCounts(value.summary.status_counts)
    && countsMatch(value.summary.status_counts, value.checks)
  )
}

function isAuditReport(value: unknown): value is AuditReport {
  const sections = isRecord(value) ? value.sections : undefined
  if (
    !isRecord(value)
    || value.schema_version !== '1.0'
    || value.command !== 'audit'
    || typeof value.generated_at !== 'string'
    || !Number.isFinite(Date.parse(value.generated_at))
    || !isRecord(value.summary)
    || !Number.isInteger(value.summary.total_checks)
    || !isStatusCounts(value.summary.status_counts)
    || !isRecord(value.summary.readiness)
    || value.summary.readiness.status !== 'NOT_ASSESSED'
    || typeof value.summary.readiness.explanation !== 'string'
    || !Array.isArray(value.checks)
    || !value.checks.every(isAuditCheck)
    || value.summary.total_checks !== value.checks.length
    || !countsMatch(value.summary.status_counts, value.checks)
    || !isRecord(sections)
  ) {
    return false
  }

  const sectionIds: AuditSectionId[] = [
    'system_inventory',
    'configuration_audit',
    'security_audit',
  ]
  return sectionIds.every((sectionId) => isAuditSection(sections[sectionId]))
}

async function requestJson(path: string, init?: RequestInit): Promise<unknown> {
  let response: Response
  try {
    response = await fetch(path, {
      ...init,
      cache: 'no-store',
      credentials: 'omit',
      redirect: 'error',
    })
  } catch (error) {
    if (error instanceof Error && error.name === 'AbortError') {
      throw error
    }
    throw new ApiError(
      'The local API is unavailable. Start `fermah-preflight serve` and try again.',
      null,
    )
  }

  let payload: unknown
  try {
    payload = JSON.parse(await response.text()) as unknown
  } catch {
    throw new ApiError('The local API returned invalid JSON.', response.status)
  }
  if (!response.ok) {
    const message =
      isRecord(payload) && typeof payload.message === 'string'
        ? payload.message
        : `The local API returned HTTP ${response.status}.`
    throw new ApiError(message, response.status)
  }
  return payload
}

export async function checkApiHealth(): Promise<void> {
  const payload = await requestJson('/api/health')
  if (!isRecord(payload) || payload.status !== 'ok') {
    throw new ApiError('The local API returned an invalid health response.', 502)
  }
}

export async function requestAudit(): Promise<AuditReport> {
  const payload = await requestJson('/api/audit', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({}),
  })
  if (!isAuditReport(payload)) {
    throw new ApiError('The local API returned an invalid audit report.', 502)
  }
  return payload
}
