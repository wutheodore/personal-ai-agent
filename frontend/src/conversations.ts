export type Conversation = {
  id: string
  title: string
  archived: boolean
  project_id: string | null
  turn_count: number
  created_at: string
  updated_at: string
}
export type Project = { id: string; title: string; created_at: string; updated_at: string }
export type Turn = {
  id: number
  conversation_id: string
  user_text: string
  assistant_text: string
  created_at: string
}
export type Snapshot = { conversation: Conversation; turns: Turn[] }
export type WorkspaceMode = 'scoped' | 'conversation' | 'agent'
export type Result = { conversation_id: string; reply: string; turn: Turn; route?: string }
export type StreamResult = { kind: 'result'; result: Result } | { kind: 'cancelled' }
const root = '/api/conversations'

function object(value: unknown): Record<string, unknown> {
  if (typeof value !== 'object' || value === null || Array.isArray(value)) throw new Error('Invalid workspace response.')
  return value as Record<string, unknown>
}
function text(value: unknown): string {
  if (typeof value !== 'string') throw new Error('Invalid workspace text.')
  return value
}
function integer(value: unknown): number {
  if (typeof value !== 'number' || !Number.isSafeInteger(value) || value < 0) throw new Error('Invalid workspace number.')
  return value
}
function uuid(value: unknown): string {
  const id = text(value)
  if (!/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/.test(id)) throw new Error('Invalid ID.')
  return id
}
function project(value: unknown): Project {
  const v = object(value)
  return { id: uuid(v.id), title: text(v.title), created_at: text(v.created_at), updated_at: text(v.updated_at) }
}
function conversation(value: unknown): Conversation {
  const v = object(value)
  if (typeof v.archived !== 'boolean') throw new Error('Invalid archive status.')
  const id = text(v.id)
  if (!/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/.test(id)) throw new Error('Invalid conversation ID.')
  return { id, title: text(v.title), archived: v.archived, project_id: v.project_id === null ? null : uuid(v.project_id), turn_count: integer(v.turn_count), created_at: text(v.created_at), updated_at: text(v.updated_at) }
}
function turn(value: unknown, id: string): Turn {
  const v = object(value)
  if (v.conversation_id !== id) throw new Error('Conversation mismatch.')
  return { id: integer(v.id), conversation_id: id, user_text: text(v.user_text), assistant_text: text(v.assistant_text), created_at: text(v.created_at) }
}
function result(value: unknown, id: string): Result {
  const v = object(value)
  if (v.conversation_id !== id) throw new Error('Conversation mismatch.')
  const saved = turn(v.turn, id)
  const reply = text(v.reply)
  if (saved.assistant_text !== reply) throw new Error('Saved reply mismatch.')
  return { conversation_id: id, reply, turn: saved, route: typeof v.route === 'string' ? v.route : undefined }
}
async function request(token: string, path: string, method = 'GET', body?: unknown, signal?: AbortSignal): Promise<unknown> {
  const response = await fetch(path, {
    method, headers: { Authorization: `Bearer ${token}`, Accept: 'application/json', ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}) },
    body: body === undefined ? undefined : JSON.stringify(body), signal: signal ?? AbortSignal.timeout(20000),
    cache: 'no-store', credentials: 'omit', redirect: 'error',
  })
  if (!response.ok) throw new Error(`Workspace request failed: HTTP ${response.status}.`)
  return response.json()
}
export async function listChats(token: string, offset = 0, signal?: AbortSignal, archived = false, query = '', projectScope = 'all'): Promise<Conversation[]> {
  const v = object(await (query ? request(token, `${root}/search`, 'POST', { query, archived, limit: 50, offset, project: projectScope }, signal) : request(token, `${root}?limit=50&offset=${offset}&archived=${archived}&project=${encodeURIComponent(projectScope)}`, 'GET', undefined, signal)))
  if (!Array.isArray(v.items) || v.items.length > 50) throw new Error('Invalid conversation list.')
  return v.items.map(conversation)
}
export async function newChat(token: string, title: string, projectId: string | null = null): Promise<Conversation> {
  const chat = conversation(await request(token, root, 'POST', { title, project_id: projectId }))
  if (chat.project_id !== projectId) throw new Error('Conversation project mismatch.')
  return chat
}
export async function listProjects(token: string, signal?: AbortSignal): Promise<Project[]> {
  const v = object(await request(token, '/api/projects', 'GET', undefined, signal))
  if (!Array.isArray(v.items) || v.items.length > 200) throw new Error('Invalid project list.')
  return v.items.map(project)
}
export async function newProject(token: string, title: string): Promise<Project> {
  return project(await request(token, '/api/projects', 'POST', { title }))
}
export async function renameProject(token: string, id: string, title: string): Promise<Project> {
  const result = project(await request(token, `/api/projects/${encodeURIComponent(id)}/title`, 'PATCH', { title }))
  if (result.id !== id) throw new Error('Project mismatch.')
  return result
}
export async function moveChat(token: string, id: string, projectId: string | null): Promise<Conversation> {
  const chat = conversation(await request(token, `${root}/${encodeURIComponent(id)}/project`, 'PATCH', { project_id: projectId }))
  if (chat.id !== id || chat.project_id !== projectId) throw new Error('Conversation assignment mismatch.')
  return chat
}
export async function renameChat(token: string, id: string, title: string): Promise<Conversation> {
  const chat = conversation(await request(token, `${root}/${encodeURIComponent(id)}/title`, 'PATCH', { title }))
  if (chat.id !== id) throw new Error('Conversation mismatch.')
  return chat
}
export async function archiveChat(token: string, id: string, archived: boolean): Promise<Conversation> {
  const chat = conversation(await request(token, `${root}/${encodeURIComponent(id)}/archive`, 'PATCH', { archived }))
  if (chat.id !== id || chat.archived !== archived) throw new Error('Archive response mismatch.')
  return chat
}
export async function getChat(token: string, id: string, before?: number): Promise<Snapshot> {
  const v = object(await request(token, `${root}/${encodeURIComponent(id)}?limit=50${before === undefined ? '' : `&before_id=${before}`}`))
  const chat = conversation(v.conversation)
  if (chat.id !== id || !Array.isArray(v.turns) || v.turns.length > 50) throw new Error('Invalid conversation history.')
  return { conversation: chat, turns: v.turns.map(t => turn(t, id)) }
}
export async function askAgent(token: string, id: string, message: string): Promise<Result> {
  return result(await request(token, `${root}/${encodeURIComponent(id)}/agent`, 'POST', { message }, AbortSignal.timeout(300000)), id)
}
export async function streamConversation(token: string, id: string, message: string, mode: Exclude<WorkspaceMode, 'agent'>, operationId: string, callbacks: { start: () => void; delta: (text: string) => void; progress: (text: string) => void }): Promise<StreamResult> {
  const response = await fetch(`${root}/${encodeURIComponent(id)}/${mode === 'scoped' ? 'agent/stream' : 'stream'}`, {
    method: 'POST', headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json', Accept: 'application/x-ndjson', 'X-Agent-Operation-ID': operationId },
    body: JSON.stringify({ message }), cache: 'no-store', credentials: 'omit', redirect: 'error', signal: AbortSignal.timeout(300000),
  })
  if (!response.ok) throw new Error(`Workspace stream failed: HTTP ${response.status}.`)
  if (!response.body || !response.headers.get('content-type')?.includes('application/x-ndjson')) throw new Error('Unexpected stream response.')
  const reader = response.body.getReader()
  const decoder = new TextDecoder('utf-8', { fatal: true })
  let buffer = '', accumulated = '', count = 0
  let started = false
  let terminal: StreamResult | undefined
  function consume(line: string) {
    if (!line.trim()) return
    if (line.length > 1048576 || ++count > 4200 || terminal) throw new Error('Invalid stream sequence.')
    const event = object(JSON.parse(line))
    if (event.type === 'start') {
      if (started || event.conversation_id !== id || event.mode !== mode) throw new Error('Unexpected stream start.')
      started = true
      callbacks.start()
    } else {
      if (!started) throw new Error('Stream start missing.')
      if (event.type === 'delta') {
        accumulated += text(event.text)
        if (accumulated.length > 200000) throw new Error('Stream text exceeded limit.')
        callbacks.delta(accumulated)
      } else if (event.type === 'progress') callbacks.progress(text(event.message))
      else if (event.type === 'result') terminal = { kind: 'result', result: result(event, id) }
      else if (event.type === 'cancelled') terminal = { kind: 'cancelled' }
      else if (event.type === 'error') throw new Error(text(event.message))
      else throw new Error('Unknown stream event.')
    }
  }
  try {
    while (true) {
      const chunk = await reader.read()
      if (chunk.done) { buffer += decoder.decode(); break }
      buffer += decoder.decode(chunk.value, { stream: true })
      let index: number
      while ((index = buffer.indexOf('\n')) !== -1) {
        consume(buffer.slice(0, index)); buffer = buffer.slice(index + 1)
      }
      if (buffer.length > 1048576) throw new Error('Stream record exceeded limit.')
    }
    if (buffer.trim()) consume(buffer)
    if (!terminal) throw new Error('Stream ended without confirmation.')
    return terminal
  } finally {
    try { await reader.cancel() } catch { /* connection already closed */ }
    reader.releaseLock()
  }
}
