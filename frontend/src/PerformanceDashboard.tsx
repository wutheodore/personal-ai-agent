import { useEffect, useState } from 'react'

import {
  getPerformance,
  getGPU,
  AnalyticsError,
} from './analytics'

import type {
  PerformanceAnalytics,
  PerformanceRecord,
  GPUSnapshot,
  GPUDevice,
} from './analytics'

import './performance.css'


function formatNumber(
  value: number | null | undefined,
  digits = 2,
): string {

  if (
    typeof value !== 'number' ||
    !Number.isFinite(value)
  ) {
    return 'N/A'
  }

  return value.toLocaleString(undefined, {
    maximumFractionDigits: digits,
  })
}


function formatDate(value: string): string {

  const date = new Date(value)

  return Number.isNaN(date.getTime())
    ? 'Unknown'
    : date.toLocaleString()
}


function errorText(error: unknown): string {

  if (
    error instanceof AnalyticsError &&
    error.status === 401
  ) {
    return 'Authentication expired. Reconnect your AI Agent.'
  }

  return error instanceof Error
    ? error.message
    : 'Unable to retrieve analytics.'
}


function MetricCard({
  label,
  value,
  unit = '',
}: {
  label: string
  value: string
  unit?: string
}) {

  return (
    <div className="perf-metric">
      <small>{label}</small>

      <strong>
        {value}
        {value !== 'N/A' && unit && (
          <span> {unit}</span>
        )}
      </strong>
    </div>
  )
}


function TrendChart({
  records,
  field,
  title,
  unit,
}: {
  records: PerformanceRecord[]
  field: 'tokens_per_second' | 'first_chunk_seconds'
  title: string
  unit: string
}) {

  const points = records
    .filter(record =>
      record.kind === 'stream' &&
      record.outcome === 'completed'
    )
    .map(record => ({
      id: record.id,
      value: record[field],
    }))
    .filter(
      (point): point is { id: number; value: number } =>
        typeof point.value === 'number' &&
        Number.isFinite(point.value) &&
        point.value >= 0,
    )
    .slice(0, 60)
    .reverse()

  const width = 600
  const height = 220

  const left = 65
  const right = 20
  const top = 20
  const bottom = 35

  const chartWidth = width - left - right
  const chartHeight = height - top - bottom

  const maximum = Math.max(
    0.01,
    ...points.map(point => point.value),
  ) * 1.1

  const coordinates = points.map((point, index) => ({

    ...point,

    x: points.length === 1
      ? left + chartWidth / 2
      : left + index / (points.length - 1) * chartWidth,

    y: top + chartHeight
      - point.value / maximum * chartHeight,
  }))

  return (
    <section className="perf-panel">

      <h3>{title}</h3>

      {points.length === 0 ? (

        <p className="perf-empty">
          No completed streaming measurements yet.
        </p>

      ) : (

        <>
          <svg
            className="perf-chart"
            viewBox={`0 0 ${width} ${height}`}
            role="img"
            aria-label={`${title}, ${points.length} recorded measurements`}
          >

            {[0, 0.25, 0.5, 0.75, 1].map(fraction => {

              const y =
                top + chartHeight * (1 - fraction)

              return (
                <g key={fraction}>

                  <line
                    x1={left}
                    x2={width - right}
                    y1={y}
                    y2={y}
                    stroke="currentColor"
                    strokeOpacity={0.18}
                    strokeDasharray="4 5"
                  />

                  <text
                    x={left - 8}
                    y={y + 4}
                    textAnchor="end"
                    fill="currentColor"
                    fontSize="12"
                  >
                    {formatNumber(maximum * fraction)}
                  </text>

                </g>
              )
            })}

            <polyline
              points={coordinates
                .map(point => `${point.x},${point.y}`)
                .join(' ')}
              fill="none"
              stroke="var(--perf-accent)"
              strokeWidth="2.5"
              strokeLinejoin="round"
              strokeLinecap="round"
            />

            {coordinates.map(point => (

              <circle
                key={point.id}
                cx={point.x}
                cy={point.y}
                r={3.5}
                fill="var(--perf-accent)"
              >
                <title>
                  {`Operation #${point.id}: ${formatNumber(point.value)} ${unit}`}
                </title>
              </circle>

            ))}

            <text
              x={left}
              y={height - 10}
              fill="currentColor"
              fontSize="12"
            >
              Earlier
            </text>

            <text
              x={width - right}
              y={height - 10}
              fill="currentColor"
              fontSize="12"
              textAnchor="end"
            >
              Latest
            </text>

          </svg>

          <small>
            Latest {points.length} available measurements
            in the selected history window.
            Unit: {unit}
          </small>
        </>
      )}

    </section>
  )
}


function UsageBar({
  label,
  percent,
  detail,
}: {
  label: string
  percent: number | null
  detail: string
}) {

  const valid =
    typeof percent === 'number' &&
    Number.isFinite(percent) &&
    percent >= 0 &&
    percent <= 100

  return (

    <div className="perf-usage">

      <div className="perf-usage-heading">
        <span>{label}</span>
        <strong>{detail}</strong>
      </div>

      {valid ? (

        <progress
          className="perf-usage-bar"
          value={percent}
          max={100}
          aria-label={label}
        />

      ) : (

        <small>Measurement unavailable</small>

      )}

    </div>
  )
}


function GPUCard({ gpu }: { gpu: GPUDevice }) {

  return (

    <div className="perf-gpu">

      <div className="perf-gpu-heading">

        <div>
          <h4>{gpu.name}</h4>
          <small>GPU {gpu.index}</small>
        </div>

        <strong>
          {gpu.temperature_c === null
            ? 'N/A'
            : `${formatNumber(gpu.temperature_c, 1)}°C`}
        </strong>

      </div>

      <UsageBar
        label="GPU utilization"
        percent={gpu.utilization_percent}
        detail={
          gpu.utilization_percent === null
            ? 'N/A'
            : `${formatNumber(gpu.utilization_percent)}%`
        }
      />

      <UsageBar
        label="VRAM usage"
        percent={gpu.memory_percent}
        detail={
          `${formatNumber(gpu.memory_used_mib, 0)} / `
          + `${formatNumber(gpu.memory_total_mib, 0)} MiB`
        }
      />

      <small>
        Device-wide hardware snapshot.
      </small>

    </div>
  )
}


export default function PerformanceDashboard({
  token,
}: {
  token: string
}) {

  const [limit, setLimit] = useState(100)
  const [autoRefresh, setAutoRefresh] = useState(true)

  const [refreshCount, setRefreshCount] = useState(0)

  const [analytics, setAnalytics] =
    useState<PerformanceAnalytics | null>(null)

  const [gpu, setGPU] =
    useState<GPUSnapshot | null>(null)

  const [performanceError, setPerformanceError] =
    useState('')

  const [gpuError, setGPUError] = useState('')

  const [outcomeFilter, setOutcomeFilter] =
    useState('all')


  useEffect(() => {

    let disposed = false

    let nextRefresh:
      ReturnType<typeof setTimeout> | undefined

    const lifecycle = new AbortController()

    async function load() {

      const signal = AbortSignal.any([
        lifecycle.signal,
        AbortSignal.timeout(12000),
      ])

      const [performanceResult, gpuResult] =
        await Promise.allSettled([

          getPerformance(token, limit, signal),

          getGPU(token, signal),

        ])

      if (disposed) return

      if (performanceResult.status === 'fulfilled') {

        setAnalytics(performanceResult.value)
        setPerformanceError('')

      } else {

        setAnalytics(null)
        setPerformanceError(
          errorText(performanceResult.reason),
        )
      }

      if (gpuResult.status === 'fulfilled') {

        setGPU(gpuResult.value)
        setGPUError('')

      } else {

        setGPU(null)
        setGPUError(errorText(gpuResult.reason))
      }

      const authFailed = [
        performanceResult,
        gpuResult,
      ].some(result =>
        result.status === 'rejected' &&
        result.reason instanceof AnalyticsError &&
        result.reason.status === 401,
      )

      if (autoRefresh && !authFailed) {

        nextRefresh = setTimeout(() => {
          void load()
        }, 10000)

      }
    }

    void load()

    return () => {

      disposed = true

      lifecycle.abort()

      if (nextRefresh !== undefined) {
        clearTimeout(nextRefresh)
      }
    }

  }, [token, limit, autoRefresh, refreshCount])


  const summary = analytics?.summary

  const records = analytics?.records ?? []

  const visibleRecords = records.filter(record =>
    outcomeFilter === 'all' ||
    record.outcome === outcomeFilter,
  )

  return (

    <div className="performance-dashboard">

      <header className="perf-header">

        <div>
          <h2>Performance overview</h2>

          <small>
            Local AI operation analytics
          </small>
        </div>

        <button
          type="button"
          className="perf-refresh-button"
          onClick={() =>
            setRefreshCount(value => value + 1)
          }
        >
          Refresh data
        </button>

      </header>

      <div className="perf-controls">

        <label>
          History window

          <select
            value={limit}
            onChange={event =>
              setLimit(Number(event.target.value))
            }
          >
            {[20, 50, 100, 500, 2000].map(value => (

              <option key={value} value={value}>
                Last {value} operations
              </option>

            ))}
          </select>
        </label>

        <label className="perf-auto-refresh">

          <input
            type="checkbox"
            checked={autoRefresh}
            onChange={event =>
              setAutoRefresh(event.target.checked)
            }
          />

          Auto-refresh every 10 seconds

        </label>

      </div>

      {performanceError && (
        <p className="perf-error" role="alert">
          {performanceError}
        </p>
      )}

      {!analytics && !performanceError && (
        <p className="perf-empty">
          Loading performance measurements...
        </p>
      )}

      {summary && analytics && (

        <>
          <small className="perf-timestamp">
            Updated: {formatDate(analytics.generated_at)}
            {' | '}
            Window: latest {analytics.limit} operations
          </small>

          <div className="perf-metric-grid">

            <MetricCard
              label="Average generation speed"
              value={formatNumber(
                summary.avg_tokens_per_second,
              )}
              unit="t/s"
            />

            <MetricCard
              label="Average first chunk"
              value={formatNumber(
                summary.avg_first_chunk_seconds,
                3,
              )}
              unit="s"
            />

            <MetricCard
              label="Recorded operations"
              value={formatNumber(
                summary.total_operations, 0,
              )}
            />

            <MetricCard
              label="Completion rate"
              value={formatNumber(
                summary.completion_rate_percent,
              )}
              unit="%"
            />

            <MetricCard
              label="Generated tokens"
              value={formatNumber(
                summary.total_generated_tokens, 0,
              )}
            />

            <MetricCard
              label="Average operation duration"
              value={formatNumber(
                summary.avg_duration_seconds,
              )}
              unit="s"
            />

            <MetricCard
              label="Stream operations"
              value={formatNumber(
                summary.stream_operations, 0,
              )}
            />

            <MetricCard
              label="Command operations"
              value={formatNumber(
                summary.command_operations, 0,
              )}
            />

          </div>

          <div className="perf-chart-grid">

            <TrendChart
              records={records}
              field="tokens_per_second"
              title="Generation speed history"
              unit="tokens/sec"
            />

            <TrendChart
              records={records}
              field="first_chunk_seconds"
              title="First-chunk latency history"
              unit="seconds"
            />

          </div>

          <section className="perf-panel">

            <h3>Operation outcomes</h3>

            {summary.total_operations > 0 ? (

              <div className="perf-outcome-bar">

                {[
                  ['completed', summary.completed_operations],
                  ['cancelled', summary.cancelled_operations],
                  ['failed', summary.failed_operations],
                ].map(([name, count]) => (

                  <div
                    key={name}
                    className={`perf-segment ${name}`}
                    style={{
                      width: `${
                        Number(count)
                        / summary.total_operations * 100
                      }%`,
                    }}
                    title={`${name}: ${count}`}
                  />

                ))}

              </div>

            ) : (

              <p className="perf-empty">
                No operations recorded.
              </p>

            )}

            <div className="perf-outcome-legend">

              <span className="completed">
                Completed: {summary.completed_operations}
              </span>

              <span className="cancelled">
                Cancelled: {summary.cancelled_operations}
              </span>

              <span className="failed">
                Failed: {summary.failed_operations}
              </span>

            </div>

            <small>
              Completion means a request returned normally,
              not necessarily that its underlying task succeeded.
            </small>

          </section>

        </>
      )}

      <section className="perf-panel">

        <h3>NVIDIA GPU monitoring</h3>

        {gpuError && (
          <p className="perf-error" role="alert">
            {gpuError}
          </p>
        )}

        {!gpu && !gpuError && (
          <p className="perf-empty">
            Loading GPU measurements...
          </p>
        )}

        {gpu && (

          <>
            <small>
              Sampled: {formatDate(gpu.sampled_at)}
            </small>

            {gpu.available ? (

              gpu.devices.map(device => (
                <GPUCard
                  key={device.index}
                  gpu={device}
                />
              ))

            ) : (

              <p className="perf-empty">
                {gpu.message ?? 'GPU information unavailable.'}
              </p>

            )}
          </>
        )}

      </section>

      <section className="perf-panel">

        <div className="perf-table-heading">

          <h3>Recent operations</h3>

          <select
            aria-label="Filter operation outcomes"
            value={outcomeFilter}
            onChange={event =>
              setOutcomeFilter(event.target.value)
            }
          >
            <option value="all">All outcomes</option>
            <option value="completed">Completed</option>
            <option value="cancelled">Cancelled</option>
            <option value="failed">Failed</option>
          </select>

        </div>

        <small>
          Showing {Math.min(visibleRecords.length, 100)}
          {' of '}{visibleRecords.length} matching records.
        </small>

        <div className="perf-table-scroll">

          <table className="perf-table">

            <thead>
              <tr>
                <th>Time</th>
                <th>Operation</th>
                <th>Outcome</th>
                <th>Duration (s)</th>
                <th>Tokens/s</th>
                <th>Tokens</th>
              </tr>
            </thead>

            <tbody>

              {visibleRecords.slice(0, 100).map(record => (

                <tr key={record.id}>

                  <td>
                    {formatDate(record.created_at)}
                  </td>

                  <td>{record.operation}</td>

                  <td className={record.outcome}>
                    {record.outcome}
                  </td>

                  <td>
                    {formatNumber(
                      record.duration_seconds, 3,
                    )}
                  </td>

                  <td>
                    {formatNumber(
                      record.tokens_per_second,
                    )}
                  </td>

                  <td>
                    {formatNumber(
                      record.generated_tokens, 0,
                    )}
                  </td>

                </tr>

              ))}

            </tbody>

          </table>

          {visibleRecords.length === 0 && (
            <p className="perf-empty">
              No matching operation records.
            </p>
          )}

        </div>

      </section>

      <footer className="perf-footer">
        Local measurements only. Direct streams and supported
        progress commands are recorded. GPU values are current
        snapshots, not historical measurements.
      </footer>

    </div>
  )
}