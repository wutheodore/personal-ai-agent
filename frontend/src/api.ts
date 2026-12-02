export interface PendingExecution {
  id: string
  action: string
  path: string
  sha256: string
}

export interface PendingEdit {
  id: string
  path: string
}

export interface AgentState {
  version: string
  model: string
  engine: string
  mode: string

  pending_execution: PendingExecution | null
  pending_edit: PendingEdit | null

  task: unknown

  workflow: {
    id: string
    kind: string
    status: string
    subject: string
    step: number
    total_steps: number
  } | null
}

export interface AgentResponse {
  reply: string
  state: AgentState
}

export interface HistoryItem {
  id: number
  user_text: string
  assistant_text: string
  created_at: string
}

export interface MemoryItem {
  id: number
  note: string
  created_at: string
}

export interface ActivityItem {
  event_id: string
  occurred_at: string
  project_id: string | null
  scope: 'project' | 'global' | 'unassigned'
  category: string
  operation: string
  outcome: string
  relative_path: string | null
}

export interface ActivityStatus {
  task: { id: string; status: string; stage: string } | null
  workflow: { id: string; status: string; step: number; total_steps: number } | null
}

async function request<T>(
  path: string,
  token: string,
  method = 'GET',
  body?: unknown,
): Promise<T> {
  const headers: Record<string, string> = {
    Accept: 'application/json',
  }

  if (token) {
    headers.Authorization = `Bearer ${token}`
  }

  if (body !== undefined) {
    headers['Content-Type'] = 'application/json'
  }

  const response = await fetch(path, {
    method,
    headers,
    body:
      body === undefined
        ? undefined
        : JSON.stringify(body),
    cache: 'no-store',
    redirect: 'error',
  })

  const data = await response.json().catch(() => null)

  if (!response.ok) {
    const detail = data?.detail

    throw new Error(
      typeof detail === 'string'
        ? `HTTP ${response.status}: ${detail}`
        : `HTTP ${response.status}: ${
            detail
              ? JSON.stringify(detail)
              : response.statusText
          }`,
    )
  }

  if (data === null) {
    throw new Error('Invalid API response.')
  }

  return data as T
}

export const api = {
  health: () =>
    request<{ status: string; version: string }>(
      '/health',
      '',
    ),

  status: (token: string) =>
    request<AgentState>(
      '/api/status',
      token,
    ),

  chat: (token: string, message: string) =>
    request<AgentResponse>(
      '/api/chat',
      token,
      'POST',
      { message },
    ),

  command: (token: string, command: string) =>
    request<AgentResponse>(
      '/api/command',
      token,
      'POST',
      { command },
    ),

  approve: (
    token: string,
    kind: 'execution' | 'edit',
    approvalId: string,
  ) =>
    request<AgentResponse>(
      '/api/approve',
      token,
      'POST',
      {
        kind,
        approval_id: approvalId,
      },
    ),

  history: (token: string) =>
    request<{ items: HistoryItem[] }>(
      '/api/history?limit=20',
      token,
    ),

  memories: (token: string) =>
    request<{ items: MemoryItem[] }>(
      '/api/memories',
      token,
    ),

  remember: (token: string, note: string) =>
    request<{ items: MemoryItem[] }>(
      '/api/memories',
      token,
      'POST',
      { note },
    ),

  activity: (token: string, params: URLSearchParams) =>
    request<{ items: ActivityItem[]; total: number; limit: number; offset: number; retention_limit: number }>(
      `/api/activity?${params.toString()}`, token,
    ),

  activityStatus: (token: string) =>
    request<ActivityStatus>('/api/activity/status', token),
}
