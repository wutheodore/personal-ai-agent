import { OperationCancelled } from './operation'
import type { AgentResponse } from './api'

const PROGRESS_COMMANDS = new Set([
  '/calc',
  '/system',
  '/read',
  '/check',
  '/review',
  '/rag',
  '/websearch',
  '/papers',
  '/wfnext',
  '/wfauto',
])

const MAX_RECORD_CHARS = 1048576
const MAX_EVENTS = 100

export function supportsProgress(
  command: string,
): boolean {

  const name = command.trim().split(/\s+/)[0]

  return PROGRESS_COMMANDS.has(name)
}

export async function runProgressCommand(
  token: string,
  command: string,
  onProgress: (message: string) => void,
  operationId?: string,
  onStart?: () => void,
): Promise<AgentResponse> {

  if (!supportsProgress(command)) {
    throw new Error(
      'This command does not support live progress.',
    )
  }

  const response = await fetch('/api/command/progress', {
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
      command,
    }),

    cache: 'no-store',
    redirect: 'error',
    credentials: 'omit',
  })

  if (!response.ok) {

    const data = await response.json().catch(() => null)

    throw new Error(
      `HTTP ${response.status}: ${
        typeof data?.detail === 'string'
          ? data.detail
          : response.statusText
      }`,
    )
  }

  const contentType =
    response.headers.get('Content-Type') ?? ''

  if (!contentType.includes('application/x-ndjson')) {

    throw new Error(
      'Unexpected progress response format.',
    )
  }

  if (!response.body) {
    throw new Error('Progress stream is missing.')
  }

  const reader = response.body.getReader()

  const decoder = new TextDecoder('utf-8', {
    fatal: true,
  })

  let buffer = ''
  let started = false
  let eventCount = 0

  let result: AgentResponse | null = null

  function processLine(line: string) {

    if (!line.trim()) return

    if (line.length > MAX_RECORD_CHARS) {
      throw new Error('Progress record is too large.')
    }

    eventCount += 1

    if (eventCount > MAX_EVENTS) {
      throw new Error('Progress event limit exceeded.')
    }

    const parsed: unknown = JSON.parse(line)

    if (
      typeof parsed !== 'object' ||
      parsed === null ||
      Array.isArray(parsed)
    ) {
      throw new Error('Invalid progress event.')
    }

    const event = parsed as Record<string, unknown>

    if (result !== null) {
      throw new Error('Unexpected event after result.')
    }

    if (event.type === 'start') {

      if (started || event.mode !== 'command') {
        throw new Error('Invalid start event.')
      }

      started = true
      onStart?.()

      onProgress('Command accepted by the agent.')

    } else if (event.type === 'progress') {

      if (
        !started ||
        typeof event.message !== 'string'
      ) {
        throw new Error('Invalid progress message.')
      }

      onProgress(event.message)

    } else if (event.type === 'result') {

      if (
        !started ||
        typeof event.reply !== 'string' ||
        typeof event.state !== 'object' ||
        event.state === null ||
        Array.isArray(event.state)
      ) {
        throw new Error('Invalid command result.')
      }

      result = {
        reply: event.reply,
        state: event.state as AgentResponse['state'],
      }

    } else if (event.type === 'cancelled') {

      if (!started) {
        throw new Error('Unexpected cancellation event.')
      }

      throw new OperationCancelled()

    } else if (event.type === 'error') {

      throw new Error(
        typeof event.message === 'string'
          ? event.message
          : 'Agent operation failed.',
      )

    } else {

      throw new Error('Unknown progress event.')
    }
  }

  function consumeBuffer() {

    let index = buffer.indexOf('\n')

    while (index !== -1) {

      const line = buffer.slice(0, index)

      buffer = buffer.slice(index + 1)

      processLine(line)

      index = buffer.indexOf('\n')
    }

    if (buffer.length > MAX_RECORD_CHARS) {
      throw new Error('Progress buffer limit exceeded.')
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

    if (buffer.trim() || !started || result === null) {

      throw new Error(
        'Progress stream ended before completion. '
        + 'Refresh the agent status before retrying.',
      )
    }

    return result

  } finally {

    try {
      await reader.cancel()
    } catch {
      // The connection may already be closed.
    }

    reader.releaseLock()
  }
}