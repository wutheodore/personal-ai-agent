import { useState, useRef, useEffect } from 'react'
import type { FormEvent } from 'react'
import PerformanceDashboard from './PerformanceDashboard'
import ConversationWorkspace from './ConversationWorkspace'
import KnowledgeLibrary from './KnowledgeLibrary'
import FileExplorer from './FileExplorer'
import ProjectsOverview from './ProjectsOverview'
import ActivityHistory from './ActivityHistory'

import { api } from './api'
import {
  supportsProgress,
  runProgressCommand,
} from './progress'
import { streamChat } from './stream'
import {
  OperationCancelled,
  requestStop,
} from './operation'
import type { StreamMetrics } from './stream'

import type {
  AgentState,
  AgentResponse,
  HistoryItem,
  MemoryItem,
} from './api'

import MessageContent from './MessageContent'
import './App.css'
import './usability.css'
import './streaming.css'

type Page =
  | 'Projects'
  | 'Explorer'
  | 'Knowledge'
  | 'Workspace'
  | 'Chat'
  | 'History'
  | 'Activity'
  | 'Memory'
  | 'Approvals'
  | 'Performance'
  | 'Settings'

type Message = {
  role: 'user' | 'assistant'
  content: string
  markdown?: boolean
  direct?: boolean
}

type ApprovalKind = 'execution' | 'edit'

type ApprovalReview = {
  kind: ApprovalKind
  id: string
  text: string
}

const pages: Page[] = [
  'Projects',
  'Workspace',
  'Knowledge',
  'Explorer',
  'Chat',
  'History',
  'Activity',
  'Memory',
  'Approvals',
  'Performance',
  'Settings',
]

function getPending(
  state: AgentState | null,
  kind: ApprovalKind,
) {
  return kind === 'execution'
    ? state?.pending_execution
    : state?.pending_edit
}

function App() {
  const [token, setToken] = useState('')
  const [connected, setConnected] = useState(false)

  const [state, setState] =
    useState<AgentState | null>(null)

  const [page, setPage] = useState<Page>('Projects')
  const [visitedPages, setVisitedPages] = useState<Page[]>(['Projects', 'Chat'])
  const [selectedProjectId, setSelectedProjectId] = useState('')
  const [explorerProjectId, setExplorerProjectId] = useState('')

  const [messages, setMessages] =
    useState<Message[]>([])

  const [history, setHistory] =
    useState<HistoryItem[]>([])

  const [memories, setMemories] =
    useState<MemoryItem[]>([])

  const [input, setInput] = useState('')

  const operationRef = useRef<string | null>(null)

  const [activeOperationId, setActiveOperationId] =
    useState<string | null>(null)

  const [stopPending, setStopPending] =
    useState(false)

  const [stopMessage, setStopMessage] =
    useState('')

  const [progressItems, setProgressItems] =
    useState<string[]>([])

  const [chatMode, setChatMode] =
    useState<'agent' | 'stream'>('agent')

  const [liveText, setLiveText] =
    useState<string | null>(null)

  const [streamInfo, setStreamInfo] =
    useState<{
      metrics: StreamMetrics
      chunks: number
    } | null>(null)
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  const [review, setReview] =
    useState<ApprovalReview | null>(null)

  const [confirmed, setConfirmed] = useState(false)

  const requestLock = useRef(false)

  const chatRef = useRef<HTMLElement>(null)

  const [theme, setTheme] =
    useState<'dark' | 'light'>('dark')

  const [sidebarCollapsed, setSidebarCollapsed] =
    useState(false)

  const toggleTheme = () => {
    setTheme(previous =>
      previous === 'dark' ? 'light' : 'dark'
    )
  }

  useEffect(() => {
    if (page === 'Chat' && chatRef.current) {
      chatRef.current.scrollTop =
        chatRef.current.scrollHeight
    }
  }, [messages, page, busy, liveText, progressItems])



  const addMessage = (
    role: Message['role'],
    content: string,
    markdown = false,
    direct = false,
  ) => {
    setMessages(previous => [
      ...previous,
      { role, content, markdown, direct },
    ])
  }

  const updateResponse = (
    result: AgentResponse,
    markdown = false,
  ) => {
    setState(result.state)
    addMessage('assistant', result.reply, markdown)
    invalidateReview()
  }

  const invalidateReview = () => {
    setReview(null)
    setConfirmed(false)
  }

  const perform = async (
    action: () => Promise<void>,
  ) => {
    if (requestLock.current) return

    requestLock.current = true

    setBusy(true)
    setError('')
    setNotice('')
    invalidateReview()

    try {
      await action()
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : 'An unexpected error occurred.',
      )

      setState(null)
      invalidateReview()
    } finally {
      requestLock.current = false
      setBusy(false)
    }
  }

  // ---------------------------------
  // Authentication
  // ---------------------------------

  const performRef = useRef<(action: () => Promise<void>) => Promise<void>>(perform)

  const connect = (event: FormEvent) => {
    event.preventDefault()

    const accessToken = token.trim()

    if (!accessToken) return

    void perform(async () => {
      const health = await api.health()

      if (health.status !== 'ok') {
        throw new Error('Backend is not ready.')
      }

      const status = await api.status(accessToken)

      setToken(accessToken)
      setState(status)
      setConnected(true)
      setPage('Chat')
    })
  }

  useEffect(() => {
    const desktop = window.agentDesktop
    if (!desktop) return
    let cancelled = false
    void desktop.getConnection().then(({ token: accessToken }) => {
      if (cancelled) return
      setToken(accessToken)
      void performRef.current(async () => {
        const health = await api.health()
        if (health.status !== 'ok') throw new Error('Backend is not ready.')
        const status = await api.status(accessToken)
        setState(status)
        setConnected(true)
        setPage('Chat')
      })
    }).catch(error => {
      if (!cancelled) setError(error instanceof Error ? error.message : 'Desktop connection failed.')
    })
    return () => { cancelled = true }
  }, [])

  const disconnect = () => {
    if (requestLock.current) return

    setChatMode('agent')
    setLiveText(null)
    setStreamInfo(null)

    setProgressItems([])
    setConnected(false)
    setToken('')
    setState(null)
    setMessages([])
    setHistory([])
    setMemories([])
    setInput('')
    setNote('')
    setPage('Chat')
    setError('')
    setNotice('')
    invalidateReview()
  }

  // ---------------------------------
  // Navigation
  // ---------------------------------

  const loadHistory = async () => {
    const result = await api.history(token)
    setHistory(result.items)
  }

  const loadMemories = async () => {
    const result = await api.memories(token)
    setMemories(result.items)
  }

  const openPage = (nextPage: Page, projectWorkspaceId?: string) => {
    if (requestLock.current) return

    if (nextPage === 'Explorer') setExplorerProjectId(projectWorkspaceId || '')
    setPage(nextPage)
    setVisitedPages(previous => previous.includes(nextPage) ? previous : [...previous, nextPage])

    void perform(async () => {
      const status = await api.status(token)

      setState(status)

      if (nextPage === 'History') {
        await loadHistory()
      }

      if (nextPage === 'Memory') {
        await loadMemories()
      }
    })
  }

  const refreshStatus = () => {
    openPage(page)
  }

  // ---------------------------------
  // Chat and commands
  // ---------------------------------

  const sendMessage = (event: FormEvent) => {
    event.preventDefault()

    const message = input.trim()

    if (!message || busy || !state) return

    void perform(async () => {
      addMessage('user', message)
      setInput('')

      setStreamInfo(null)
      setProgressItems([])

      if (
        chatMode === 'stream' &&
        !message.startsWith('/')
      ) {
        let partial = ''

        setLiveText('')

        try {
          const result = await runCancellable(
            (id, onStart) => streamChat(
              token,
              message,
              text => {
                partial = text
                setLiveText(text)
              },
              id,
              onStart,
            ),
          )

          addMessage(
            'assistant',
            result.text,
            true,
            true,
          )

          setStreamInfo({
            metrics: result.metrics,
            chunks: result.chunks,
          })

        } catch (err) {

          const cancelled =
            err instanceof OperationCancelled

          if (partial.trim()) {

            addMessage(
              'assistant',
              partial + (
                cancelled
                  ? '\n\n[Stopped by user - partial response]'
                  : '\n\n[Incomplete response]'
              ),
              false,
              true,
            )

          } else if (cancelled) {

            addMessage(
              'assistant',
              'Generation stopped before text was returned.',
              false,
              true,
            )
          }

          if (!cancelled) {
            throw err
          }

        } finally {
          setLiveText(null)
        }

        setState(await api.status(token))

      } else {

        try {

          const response = message.startsWith('/')
            ? supportsProgress(message)
              ? await runCancellable(
                  (id, onStart) => runProgressCommand(
                    token,
                    message,
                    progress => {
                      setProgressItems(previous => [
                        ...previous,
                        progress,
                      ].slice(-30))
                    },
                    id,
                    onStart,
                  ),
                )
              : await api.command(token, message)
            : await api.chat(token, message)

          updateResponse(
            response,
            !message.startsWith('/'),
          )

        } catch (err) {

          if (!(err instanceof OperationCancelled)) {
            throw err
          }

          setProgressItems(previous => [
            ...previous,
            'Stop confirmed by the server.',
          ].slice(-30))

          addMessage(
            'assistant',
            'Operation stopped. Completed work is retained. '
            + 'Check the workflow status and pending approvals.',
          )

          setState(await api.status(token))
        }
      }
    })
  }

  const runCancellable = async <T,>(
    run: (
      id: string,
      onStart: () => void,
    ) => Promise<T>,
  ): Promise<T> => {

    const id = crypto.randomUUID()

    operationRef.current = id

    setActiveOperationId(null)
    setStopPending(false)
    setStopMessage('')

    try {

      return await run(id, () => {

        if (operationRef.current === id) {
          setActiveOperationId(id)
        }
      })

    } catch (err) {

      if (!(err instanceof OperationCancelled)) {

        // Best-effort cleanup after a network
        // or streaming protocol failure.
        // Never automatically retry the operation.

        try {
          await requestStop(token, id)
        } catch {
          // Server may be unavailable.
        }
      }

      throw err

    } finally {

      operationRef.current = null

      setActiveOperationId(null)
      setStopPending(false)
      setStopMessage('')
    }
  }

  const stopCurrent = async () => {

    const id = operationRef.current

    if (!id || !activeOperationId || stopPending) {
      return
    }

    setStopPending(true)
    setStopMessage('Requesting cancellation...')

    try {

      const accepted = await requestStop(token, id)

      if (operationRef.current !== id) {
        return
      }

      if (accepted) {

        setStopMessage(
          'Stop requested. Waiting for the worker to finish.',
        )

      } else {

        setStopPending(false)

        setStopMessage(
          'Operation may already have ended. '
          + 'Waiting for the final response.',
        )
      }

    } catch {

      if (operationRef.current === id) {

        setStopPending(false)

        setStopMessage(
          'Stop request failed. You can try Stop again.',
        )
      }
    }
  }

  const clearScreen = () => {
    setProgressItems([])
    setStreamInfo(null)
    setMessages([])
    setNotice('Chat display cleared. Saved history is unchanged.')
  }

  // ---------------------------------
  // Persistent memory
  // ---------------------------------

  const saveMemory = (event: FormEvent) => {
    event.preventDefault()

    const memory = note.trim()

    if (!memory || busy || !state) return

    void perform(async () => {
      const result = await api.remember(
        token,
        memory,
      )

      setMemories(result.items)
      setNote('')
      setNotice('Memory request completed. Check the saved list.')
    })
  }

  // ---------------------------------
  // Supervised approvals
  // ---------------------------------

  const inspectApproval = (
    kind: ApprovalKind,
    id: string,
  ) => {
    void perform(async () => {
      const command = kind === 'execution'
        ? '/runpending'
        : '/diff'

      const result = await api.command(
        token,
        command,
      )

      setState(result.state)

      const pending = getPending(
        result.state,
        kind,
      )

      if (pending?.id !== id) {
        throw new Error(
          'The pending proposal changed. Refresh and inspect it again.',
        )
      }

      setReview({
        kind,
        id,
        text: result.reply,
      })
    })
  }

  const approveAction = (
    kind: ApprovalKind,
    id: string,
  ) => {
    if (
      busy ||
      !confirmed ||
      review?.kind !== kind ||
      review.id !== id
    ) {
      return
    }

    void perform(async () => {
      // Recheck pending state immediately
      // before submitting the approval.

      const latest = await api.status(token)

      setState(latest)

      const pending = getPending(latest, kind)

      if (pending?.id !== id) {
        throw new Error(
          'Approval is outdated. Inspect the latest proposal.',
        )
      }

      const result = await api.approve(
        token,
        kind,
        id,
      )

      updateResponse(result)

      setPage('Chat')
    })
  }

  const pendingCount =
    Number(Boolean(state?.pending_execution)) +
    Number(Boolean(state?.pending_edit))

  const suggestions = [
    'Explain machine learning.',
    '/calc 25*48',
    '/system',
    '/rag What voltage does Cedar-731 use?',
  ]

  // ---------------------------------
  // Login page
  // ---------------------------------

  if (!connected) {
    return (
      <div className="login-page" data-theme={theme}>
        <form
          className="login-card"
          onSubmit={connect}
        >
          <div className="logo">AI</div>

          <h1>Personal AI Agent</h1>

          <p>Connect to your local AI server.</p>

          <label htmlFor="token">
            API Access Token
          </label>

          <input
            id="token"
            type="password"
            value={token}
            autoComplete="off"
            placeholder="Enter API access token"
            onChange={e =>
              setToken(e.target.value)
            }
            disabled={busy}
            required
          />

          <button
            type="submit"
            disabled={busy || !token.trim()}
          >
            {busy ? 'Connecting...' : 'Connect'}
          </button>

          {error && (
            <div
              className="error"
              role="alert"
            >
              {error}
            </div>
          )}

          <small>
            Local connection only. Your token is
            not saved by this application.
          </small>
        </form>
      </div>
    )
  }

  // ---------------------------------
  // Main application
  // ---------------------------------

  return (
    <div
      className={
        sidebarCollapsed
          ? 'app-layout sidebar-collapsed'
          : 'app-layout'
      }
      data-theme={theme}
    >

      <aside className="sidebar">

        <div className="brand">
          <div className="logo small">AI</div>

          <div>
            <strong>Personal AI Agent</strong>
            <small>Version 0.24</small>
          </div>
        </div>

        <div className="section-label">
          WORKSPACE
        </div>

        <nav className="workspace-nav">
          {pages.map(item => (
            <button
              key={item}
              className={
                page === item
                  ? 'nav-button active'
                  : 'nav-button'
              }
              disabled={busy}
              aria-current={
                page === item ? 'page' : undefined
              }
              onClick={() => openPage(item)}
            >
              <span>{item}</span>

              {item === 'Approvals' &&
                pendingCount > 0 && (
                  <span className="pending-count">
                    {pendingCount}
                  </span>
                )}
            </button>
          ))}
        </nav>

        {page === 'Chat' && (
          <button
            className="secondary"
            disabled={busy}
            onClick={clearScreen}
          >
            Clear screen
          </button>
        )}

        <div className="sidebar-bottom">

          <div className="section-label">
            LOCAL MODEL
          </div>

          <strong>
            {state?.model ?? 'Unknown'}
          </strong>

          <small>
            Ollama - Local inference
          </small>

          <small>
            Backend V{state?.version ?? 'Unknown'}
          </small>

          <button
            className="secondary"
            disabled={busy}
            onClick={disconnect}
          >
            Disconnect
          </button>

        </div>
      </aside>

      <main className="main">

        <header className="header">
          <button
            type="button"
            className="secondary sidebar-toggle"
            aria-expanded={!sidebarCollapsed}
            onClick={() =>
              setSidebarCollapsed(previous => !previous)
            }
          >
            {sidebarCollapsed ? 'Show menu' : 'Hide menu'}
          </button>
          <div>
            <strong>{page}</strong>
            <small>Personal Local AI Agent</small>
          </div>

          <div className="header-actions">
            <button
              type="button"
              className="secondary theme-toggle"
              onClick={toggleTheme}
            >
              {theme === 'dark' ? 'Light mode' : 'Dark mode'}
            </button>

            <span className={state ? 'online' : 'unknown'}>
              {state
                ? 'Connected'
                : 'Status unknown'}
            </span>

            <button
              className="secondary"
              disabled={busy}
              onClick={refreshStatus}
            >
              Refresh
            </button>

          </div>
        </header>

        {error && (
          <div className="error" role="alert">
            {error}

            <p>
              Refresh your agent status before
              retrying. Do not blindly retry
              an execution or edit request.
            </p>
          </div>
        )}

        {notice && (
          <div className="notice" role="status">
            {notice}
          </div>
        )}

        {busy && (
          <div className="processing-bar" role="status">
            AI Agent is processing...
          </div>
        )}

        {/* =========================
            CHAT PAGE
        ========================= */}

        {page === 'Chat' && (
          <>

            <section className="chat-content" ref={chatRef}>

              {messages.length === 0 && (
                <div className="welcome">

                  <div className="logo large">
                    AI
                  </div>

                  <h1>How can I help you?</h1>

                  <p>
                    Your personal, locally powered
                    AI assistant.
                  </p>

                  <div className="suggestions">
                    {suggestions.map(suggestion => (
                      <button
                        key={suggestion}
                        className="secondary"
                        disabled={busy || !state}
                        onClick={() =>
                          setInput(suggestion)
                        }
                      >
                        {suggestion}
                      </button>
                    ))}
                  </div>

                </div>
              )}

              {messages.map((message, index) => (
                <article
                  key={index}
                  className={`message ${message.role}`}
                >
                  <strong>
                    {message.role === 'user'
                      ? 'You'
                      : message.direct
                        ? 'AI Agent - Direct stream'
                        : 'AI Agent'}
                  </strong>

                  <MessageContent
                    content={message.content}
                    markdown={
                      message.role === 'assistant' &&
                      message.markdown === true
                    }
                  />
                </article>
              ))}


              {progressItems.length > 0 && (
                <section
                  className="live-progress-panel"
                  aria-label="Agent operation progress"
                >
                  <div className="live-progress-heading">
                    <strong>Agent operation progress</strong>

                    <small>
                      {busy
                        ? 'Running'
                        : error
                          ? 'Check agent status'
                          : 'Request ended'}
                    </small>
                  </div>

                  <ol
                    className="live-progress-list"
                    aria-live="polite"
                  >
                    {progressItems.map((item, index) => (
                      <li key={index}>
                        <span
                          className="progress-event-dot"
                          aria-hidden="true"
                        />

                        <span>{item}</span>
                      </li>
                    ))}
                  </ol>
                </section>
              )}

              {liveText !== null && (
                <article className="message assistant streaming-message">
                  <div className="stream-message-header">
                    <strong>AI Agent - Direct stream</strong>

                    <span className="stream-status">
                      Streaming
                    </span>
                  </div>

                  <div
                    className="plain-content"
                    aria-live="off"
                  >
                    {liveText || 'Waiting for the model...'}
                    <span
                      className="stream-cursor"
                      aria-hidden="true"
                    />
                  </div>
                </article>
              )}

              {streamInfo && (
                <section
                  className="stream-metrics"
                  aria-label="Streaming performance"
                >
                  <div className="stream-metrics-heading">
                    Streaming completed
                  </div>

                  <div className="stream-metrics-grid">
                    <div>
                      <small>First chunk (s)</small>
                      <strong>
                        {streamInfo.metrics.first_chunk_seconds ?? 'N/A'}
                      </strong>
                    </div>

                    <div>
                      <small>Tokens/sec</small>
                      <strong>
                        {streamInfo.metrics.tokens_per_second ?? 'N/A'}
                      </strong>
                    </div>

                    <div>
                      <small>Generated tokens</small>
                      <strong>
                        {streamInfo.metrics.eval_count ?? 'N/A'}
                      </strong>
                    </div>

                    <div>
                      <small>Elapsed (s)</small>
                      <strong>
                        {streamInfo.metrics.elapsed_seconds ?? 'N/A'}
                      </strong>
                    </div>
                  </div>

                  <small>
                    Chunks: {streamInfo.chunks}
                    {' | '}
                    Reason: {streamInfo.metrics.done_reason}
                  </small>
                </section>
              )}

            </section>

            {state?.workflow && (
  <details
    key={`${state.workflow.id}-${state.workflow.status}`}
    className="feature-panel workflow-panel"
    open={state.workflow.status === 'ACTIVE'}
  >
    <summary className="workflow-summary">
      <div className="workflow-summary-info">
        <strong>
          Workflow: {state.workflow.kind}
        </strong>

        <small>
          {state.workflow.status} -{' '}
          {state.workflow.step}/
          {state.workflow.total_steps}
        </small>
      </div>
    </summary>

    <div className="workflow-details">
      <p>
        File: {state.workflow.subject}
      </p>

      <p>
        Status: {state.workflow.status}
      </p>

      <progress
        value={state.workflow.step}
        max={state.workflow.total_steps || 1}
      />

      <small>
        Step {state.workflow.step}/
        {state.workflow.total_steps}
      </small>
    </div>
  </details>
)}

            {pendingCount > 0 && (
              <section className="warning approval-alert">

                <div>
                  <strong>
                    {pendingCount} pending approval(s)
                  </strong>

                  <p>
                    Nothing is automatically approved.
                  </p>
                </div>

                <button
                  className="secondary"
                  disabled={busy}
                  onClick={() => openPage('Approvals')}
                >
                  Review approvals
                </button>

              </section>
            )}

            <form
              className="composer"
              onSubmit={sendMessage}
            >

              <div className="chat-mode-selector">
                <div className="chat-mode-buttons">

                  <button
                    type="button"
                    className={
                      chatMode === 'agent'
                        ? 'mode-button selected'
                        : 'mode-button'
                    }
                    aria-pressed={chatMode === 'agent'}
                    disabled={busy}
                    onClick={() => setChatMode('agent')}
                  >
                    Agent
                  </button>

                  <button
                    type="button"
                    className={
                      chatMode === 'stream'
                        ? 'mode-button selected'
                        : 'mode-button'
                    }
                    aria-pressed={chatMode === 'stream'}
                    disabled={busy}
                    onClick={() => setChatMode('stream')}
                  >
                    Live stream
                  </button>

                  {activeOperationId && (
                    <button
                      type="button"
                      className="stop-operation-button"
                      disabled={stopPending}
                      onClick={() => {
                        void stopCurrent()
                      }}
                    >
                      {stopPending ? 'Stopping...' : 'Stop'}
                    </button>
                  )}

                </div>

                <small className="mode-description">
                  {chatMode === 'agent'
                    ? 'Full agent: memory, RAG and tools.'
                    : 'Direct, single-turn chat. Not saved to history.'}
                </small>

                {stopMessage && (
                  <small
                    className="stop-operation-message"
                    role="status"
                  >
                    {stopMessage}
                  </small>
                )}
              </div>

              <textarea
                rows={3}
                value={input}
                maxLength={2000}
                placeholder="Ask a question or enter a command..."
                disabled={busy || !state}
                onChange={e =>
                  setInput(e.target.value)
                }
                onKeyDown={e => {
                  if (
                    e.key === 'Enter' &&
                    !e.shiftKey &&
                    !e.nativeEvent.isComposing
                  ) {
                    e.preventDefault()
                    sendMessage(e)
                  }
                }}
              />

              <div className="composer-footer">

                <small>{input.length}/2000</small>

                <button
                  type="submit"
                  disabled={
                    busy || !input.trim() || !state
                  }
                >
                  {busy ? 'Processing...' : 'Send'}
                </button>

              </div>
            </form>

          </>
        )}

        {/* =========================
            HISTORY PAGE
        ========================= */}

        {page === 'History' && (
          <section className="feature-page">

            <div className="page-heading">
              <h1>Conversation history</h1>
              <p>
                View the latest conversations
                saved in your local database.
              </p>
            </div>

            <div className="summary-strip">
              <strong>{history.length}</strong>
              <span>Conversation records loaded</span>
            </div>

            {!busy && history.length === 0 && (
              <div className="feature-panel">
                No conversations loaded.
              </div>
            )}

            {history.map(item => (
              <article
                key={item.id}
                className="feature-panel"
              >

                <small>{item.created_at}</small>

                <h3>You</h3>

                <div className="preserve">
                  {item.user_text}
                </div>

                <div className="panel-divider" />

                <h3>AI Agent</h3>

                <div className="preserve">
                  {item.assistant_text}
                </div>

              </article>
            ))}

          </section>
        )}

        {page === 'Activity' && (
          <ActivityHistory token={token} selectedProjectId={selectedProjectId} onProjectChange={setSelectedProjectId} />
        )}

        {/* =========================
            MEMORY PAGE
        ========================= */}

        {page === 'Memory' && (
          <section className="feature-page">

            <div className="page-heading">
              <h1>Persistent memory</h1>
              <p>
                View and add information that
                your AI Agent can remember.
              </p>
            </div>

            <div className="summary-strip">
              <strong>{memories.length}</strong>
              <span>Saved memories</span>
            </div>

            <form
              className="feature-panel memory-form"
              onSubmit={saveMemory}
            >

              <h3>Add new memory</h3>

              <label htmlFor="memory-note">
                What should your AI remember?
              </label>

              <textarea
                id="memory-note"
                rows={4}
                value={note}
                maxLength={250}
                disabled={busy || !state}
                placeholder="Enter a memory..."
                onChange={e =>
                  setNote(e.target.value)
                }
              />

              <div className="composer-footer">

                <small>{note.length}/250</small>

                <button
                  type="submit"
                  disabled={
                    busy || !note.trim() || !state
                  }
                >
                  Save memory
                </button>

              </div>

            </form>

            {memories.map(item => (
              <article
                className="feature-panel memory-item"
                key={item.id}
              >

                <div className="memory-meta">
                  <small>Memory #{item.id}</small>
                  <small>{item.created_at}</small>
                </div>

                <p className="preserve">
                  {item.note}
                </p>

              </article>
            ))}

          </section>
        )}

        {/* =========================
            APPROVALS PAGE
        ========================= */}

        {page === 'Approvals' && (
          <section className="feature-page">

            <div className="page-heading">
              <h1>Execution approvals</h1>

              <p>
                Inspect proposed actions before
                authorizing any execution or edit.
              </p>
            </div>

            {!state && (
              <div className="warning">
                Agent status is unknown.
                Refresh before approving anything.
              </div>
            )}

            {state && pendingCount === 0 && (
              <div className="feature-panel empty-state">
                <div className="status-symbol">OK</div>
                <h2>No pending approvals</h2>
                <p>
                  New execution and edit proposals
                  will appear here.
                </p>
              </div>
            )}

            {(['execution', 'edit'] as ApprovalKind[])
              .map(kind => {

                const pending = getPending(
                  state,
                  kind,
                )

                if (!pending) return null

                const isReviewed =
                  review?.kind === kind &&
                  review.id === pending.id

                return (
                  <article
                    className="approval-panel"
                    key={kind}
                  >

                    <h2>Pending {kind}</h2>

                    <div className="detail-grid">

                      <span>File</span>
                      <strong>{pending.path}</strong>

                      <span>Approval ID</span>
                      <code>{pending.id}</code>

                      {'action' in pending &&
  typeof pending.action === 'string' && (
    <>
      <span>Action</span>
      <strong>{pending.action}</strong>
    </>
  )}

{'sha256' in pending &&
  typeof pending.sha256 === 'string' && (
    <>
      <span>SHA-256</span>
      <code>{pending.sha256}</code>
    </>
  )}

                    </div>

                    <button
                      className="secondary"
                      disabled={busy}
                      onClick={() =>
                        inspectApproval(
                          kind,
                          pending.id,
                        )
                      }
                    >
                      Inspect proposal
                    </button>

                    {isReviewed && review && (
                      <>

                        <h3>Proposal details</h3>

                        <pre>{review.text}</pre>

                        {kind === 'execution' && (
                          <div className="warning">
                            Inspect the actual source
                            file and its dependencies
                            in VS Code before running
                            Python code. A proposal
                            summary is not a complete
                            source review.
                          </div>
                        )}

                        <label className="approval-confirmation">

                          <input
                            type="checkbox"
                            checked={confirmed}
                            disabled={busy}
                            onChange={e =>
                              setConfirmed(
                                e.target.checked,
                              )
                            }
                          />

                          <span>
                            I have reviewed this
                            specific action, including
                            relevant files and
                            dependencies, and authorize
                            it to proceed.
                          </span>

                        </label>

                        <button
                          className="approve-button"
                          disabled={
                            busy || !confirmed
                          }
                          onClick={() =>
                            approveAction(
                              kind,
                              pending.id,
                            )
                          }
                        >
                          Approve {kind}
                        </button>

                      </>
                    )}

                  </article>
                )
              })}

            <div className="feature-panel">
              <h3>Cancel a pending action</h3>

              <p>
                Return to Chat and use the relevant
                command for your current task.
              </p>

              <div className="command-list">

                <code>/reject</code>
                <span>Reject a standalone execution</span>

                <code>/cancel</code>
                <span>Cancel a standalone edit</span>

                <code>/wfcancel</code>
                <span>Cancel an active workflow</span>

                <code>/taskcancel</code>
                <span>Cancel an active repair task</span>

              </div>

            </div>

          </section>
        )}

        {/* =========================
            PERFORMANCE PAGE
        ========================= */}

        {visitedPages.includes('Projects') && (
          <ProjectsOverview
            hidden={page !== 'Projects'}
            token={token}
            projectId={selectedProjectId}
            onProjectChange={setSelectedProjectId}
            onOpenConversations={projectId => {
              setSelectedProjectId(projectId)
              openPage('Workspace')
            }}
            onOpenKnowledge={projectId => {
              setSelectedProjectId(projectId)
              openPage('Knowledge')
            }}
            onOpenExplorer={projectId => {
              setSelectedProjectId(projectId)
              openPage('Explorer', projectId)
            }}
          />
        )}

        {visitedPages.includes('Workspace') && (
          <div className="page-cache" hidden={page !== 'Workspace'}>
            <ConversationWorkspace token={token} busy={busy} run={perform} initialProjectId={selectedProjectId} onProjectChange={id => setSelectedProjectId(id)} />
          </div>
        )}

        {visitedPages.includes('Knowledge') && (
          <div className="page-cache" hidden={page !== 'Knowledge'}>
            <KnowledgeLibrary token={token} busy={busy} run={perform} initialProjectId={selectedProjectId} onProjectChange={id => setSelectedProjectId(id)} />
          </div>
        )}

        {visitedPages.includes('Explorer') && (
          <div className="page-cache" hidden={page !== 'Explorer'}>
            <FileExplorer key={explorerProjectId} token={token} busy={busy} projectId={explorerProjectId||undefined} run={perform} />
          </div>
        )}

        {page === 'Performance' && (
          <PerformanceDashboard token={token} />
        )}

        {/* =========================
            SETTINGS PAGE
        ========================= */}

        {page === 'Settings' && (
          <section className="feature-page">

            <div className="page-heading">
              <h1>System settings</h1>
              <p>
                Inspect your local AI Agent configuration.
              </p>
            </div>

            <div className="stats-grid">

              <div className="stat-card">
                <small>Frontend</small>
                <strong>V0.24</strong>
              </div>

              <div className="stat-card">
                <small>Backend</small>
                <strong>
                  V{state?.version ?? 'Unknown'}
                </strong>
              </div>

              <div className="stat-card">
                <small>Model</small>
                <strong>
                  {state?.model ?? 'Unknown'}
                </strong>
              </div>

              <div className="stat-card">
                <small>Engine</small>
                <strong>
                  {state?.engine ?? 'Unknown'}
                </strong>
              </div>

              <div className="stat-card">
                <small>Mode</small>
                <strong>
                  {state?.mode ?? 'Unknown'}
                </strong>
              </div>

              <div className="stat-card">
                <small>Pending approvals</small>
                <strong>
                  {state ? pendingCount : 'Unknown'}
                </strong>
              </div>

            </div>

            <div className="feature-panel">

              <h3>Network configuration</h3>

              <div className="detail-grid">

                <span>Frontend</span>
                <code>127.0.0.1:5173</code>

                <span>Backend</span>
                <code>127.0.0.1:8000</code>

                <span>Authentication</span>
                <strong>Bearer token</strong>

                <span>Token storage in browser</span>
                <strong>Session memory only</strong>

                <span>Deployment</span>
                <strong>Local development</strong>

              </div>

            </div>

            <div className="feature-panel">

              <h3>Current agent state</h3>

              <pre>
                {JSON.stringify(state, null, 2)}
              </pre>

            </div>

          </section>
        )}

      </main>
    </div>
  )
}

export default App







