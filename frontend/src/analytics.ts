export interface PerformanceRecord {
  id: number
  created_at: string
  kind: 'stream' | 'command'
  operation: string
  outcome: 'completed' | 'cancelled' | 'failed'
  duration_seconds: number
  first_chunk_seconds: number | null
  tokens_per_second: number | null
  generated_tokens: number | null
}

export interface PerformanceSummary {
  total_operations: number
  completed_operations: number
  cancelled_operations: number
  failed_operations: number
  stream_operations: number
  command_operations: number
  completed_streams: number

  completion_rate_percent: number | null
  cancellation_rate_percent: number | null
  failure_rate_percent: number | null

  avg_duration_seconds: number | null
  avg_stream_duration_seconds: number | null
  avg_first_chunk_seconds: number | null
  avg_tokens_per_second: number | null

  total_generated_tokens: number | null
  token_measurement_count: number
}

export interface PerformanceAnalytics {
  generated_at: string
  limit: number
  scope: string
  summary: PerformanceSummary
  records: PerformanceRecord[]
}

export interface GPUDevice {
  index: string
  name: string
  utilization_percent: number | null
  memory_used_mib: number | null
  memory_total_mib: number | null
  memory_percent: number | null
  temperature_c: number | null
}

export interface GPUSnapshot {
  available: boolean
  sampled_at: string
  devices: GPUDevice[]
  message: string | null
}

export class AnalyticsError extends Error {
  readonly status: number

  constructor(status: number) {
    super(`Analytics request failed: HTTP ${status}`)
    this.name = 'AnalyticsError'
    this.status = status
  }
}

async function request<T>(
  path: string,
  token: string,
  signal: AbortSignal,
): Promise<T> {

  const response = await fetch(path, {

    method: 'GET',

    headers: {
      Authorization: `Bearer ${token}`,
      Accept: 'application/json',
    },

    cache: 'no-store',
    credentials: 'omit',
    redirect: 'error',
    signal,
  })

  if (!response.ok) {
    throw new AnalyticsError(response.status)
  }

  const contentType =
    response.headers.get('Content-Type') ?? ''

  if (!contentType.includes('application/json')) {
    throw new Error('Unexpected analytics response.')
  }

  return await response.json() as T
}

export async function getPerformance(
  token: string,
  limit: number,
  signal: AbortSignal,
): Promise<PerformanceAnalytics> {

  if (
    !Number.isInteger(limit) ||
    limit < 1 ||
    limit > 2000
  ) {
    throw new Error('Invalid history limit.')
  }

  const result = await request<PerformanceAnalytics>(
    `/api/analytics/performance?limit=${limit}`,
    token,
    signal,
  )

  if (
    !result ||
    !result.summary ||
    !Array.isArray(result.records) ||
    result.limit !== limit
  ) {
    throw new Error('Invalid performance data.')
  }

  return result
}

export async function getGPU(
  token: string,
  signal: AbortSignal,
): Promise<GPUSnapshot> {

  const result = await request<GPUSnapshot>(
    '/api/analytics/gpu',
    token,
    signal,
  )

  if (
    !result ||
    typeof result.available !== 'boolean' ||
    !Array.isArray(result.devices)
  ) {
    throw new Error('Invalid GPU data.')
  }

  return result
}