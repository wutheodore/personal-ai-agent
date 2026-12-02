import { OperationCancelled } from './operation'
export interface StreamMetrics {
  eval_count: number | null
  first_chunk_seconds: number | null
  elapsed_seconds: number | null
  tokens_per_second: number | null
  done_reason: string
}

export interface StreamResult {
  text: string
  chunks: number
  metrics: StreamMetrics
}

const MAX_RECORD_CHARS = 524288
const MAX_RESPONSE_CHARS = 200000
const MAX_EVENTS = 4100

function readMetric(value: unknown): number | null {
  if (
    typeof value === 'number' &&
    Number.isFinite(value) &&
    value >= 0
  ) {
    return value
  }

  return null
}

export async function streamChat(
  token: string,
  message: string,
  onDelta: (text: string) => void,
  operationId?: string,
  onStart?: () => void,
): Promise<StreamResult> {

  const prompt = message.trim()

  if (!prompt || prompt.length > 2000) {
    throw new Error('Invalid streaming message.')
  }

  if (prompt.startsWith('/')) {
    throw new Error(
      'Slash commands must use the command endpoint.',
    )
  }

  const response = await fetch('/api/chat/stream', {
    method: 'POST',

    headers: {
      Authorization: `Bearer ${token}`,
      'Content-Type': 'application/json',
      Accept: 'application/x-ndjson',
      ...(operationId
        ? { 'X-Agent-Operation-ID': operationId }
        : {}),
    },

    body: JSON.stringify({
      message: prompt,
    }),

    cache: 'no-store',
    redirect: 'error',
    credentials: 'omit',
  })

  if (!response.ok) {
    const data = await response.json().catch(() => null)

    const detail =
      typeof data?.detail === 'string'
        ? data.detail
        : response.statusText

    throw new Error(
      `HTTP ${response.status}: ${detail}`,
    )
  }

  const contentType =
    response.headers.get('Content-Type') ?? ''

  if (!contentType.includes('application/x-ndjson')) {
    throw new Error('Unexpected streaming content type.')
  }

  if (!response.body) {
    throw new Error('Streaming response body is missing.')
  }

  const reader = response.body.getReader()

  const decoder = new TextDecoder('utf-8', {
    fatal: true,
  })

  let buffer = ''
  let text = ''

  let chunks = 0
  let eventCount = 0
  let started = false

  let metrics: StreamMetrics | null = null

  function processLine(line: string) {

    if (!line.trim()) return

    if (line.length > MAX_RECORD_CHARS) {
      throw new Error('Streaming record is too large.')
    }

    eventCount += 1

    if (eventCount > MAX_EVENTS) {
      throw new Error('Streaming event limit exceeded.')
    }

    const parsed: unknown = JSON.parse(line)

    if (
      typeof parsed !== 'object' ||
      parsed === null ||
      Array.isArray(parsed)
    ) {
      throw new Error('Invalid streaming event.')
    }

    const event = parsed as Record<string, unknown>

    if (metrics !== null) {
      throw new Error('Unexpected event after completion.')
    }

    switch (event.type) {

      case 'start':

        if (started || event.mode !== 'direct') {
          throw new Error('Unexpected stream start event.')
        }

        started = true
        onStart?.()

        break

      case 'delta':

        if (
          !started ||
          typeof event.text !== 'string'
        ) {
          throw new Error('Invalid text event.')
        }

        text += event.text

        if (text.length > MAX_RESPONSE_CHARS) {
          throw new Error('Response size limit exceeded.')
        }

        chunks += 1

        onDelta(text)

        break

      case 'done':

        if (!started) {
          throw new Error('Unexpected completion event.')
        }

        metrics = {
          eval_count:
            readMetric(event.eval_count),

          first_chunk_seconds:
            readMetric(event.first_chunk_seconds),

          elapsed_seconds:
            readMetric(event.elapsed_seconds),

          tokens_per_second:
            readMetric(event.tokens_per_second),

          done_reason:
            typeof event.done_reason === 'string'
              ? event.done_reason
              : 'unknown',
        }

        break

      case 'cancelled':

        if (!started) {
          throw new Error('Unexpected cancellation event.')
        }

        throw new OperationCancelled()

      case 'error':

        throw new Error(
          typeof event.message === 'string'
            ? event.message
            : 'Local AI streaming failed.',
        )

      default:

        throw new Error('Unknown streaming event type.')
    }
  }

  function consumeBuffer() {

    let newlineIndex = buffer.indexOf('\n')

    while (newlineIndex !== -1) {

      const line = buffer.slice(0, newlineIndex)

      buffer = buffer.slice(newlineIndex + 1)

      processLine(line)

      newlineIndex = buffer.indexOf('\n')
    }

    if (buffer.length > MAX_RECORD_CHARS) {
      throw new Error('Streaming buffer limit exceeded.')
    }
  }

  try {

    while (true) {

      const { done, value } = await reader.read()

      if (done) break

      buffer += decoder.decode(value, {
        stream: true,
      })

      consumeBuffer()
    }

    buffer += decoder.decode()

    consumeBuffer()

    if (buffer.trim()) {
      throw new Error('Incomplete final streaming record.')
    }

    if (!started || metrics === null) {
      throw new Error('Stream ended before completion.')
    }

    if (!text.trim()) {
      throw new Error('The model returned no visible text.')
    }

    return {
      text,
      chunks,
      metrics,
    }

  } finally {

    try {
      await reader.cancel()
    } catch {
      // The connection may already be closed.
    }

    reader.releaseLock()
  }
}