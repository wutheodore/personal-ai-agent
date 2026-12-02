import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import MessageContent from './MessageContent'
import { api } from './api'
import { requestStop } from './operation'
import { listChats, newChat, getChat, askAgent, streamConversation, renameChat, archiveChat, listProjects, newProject, renameProject, moveChat } from './conversations'
import type { Conversation, Snapshot, WorkspaceMode, Project } from './conversations'
import './workspace.css'

type Props = { token: string; busy: boolean; run: (action: () => Promise<void>) => Promise<void>; initialProjectId?: string; onProjectChange?: (id: string) => void }
const errorText = (error: unknown) => error instanceof Error ? error.message : 'Workspace request failed.'

export default function ConversationWorkspace({ token, busy, run, initialProjectId = '', onProjectChange = () => undefined }: Props) {
  const [chats, setChats] = useState<Conversation[]>([])
  const [projects, setProjects] = useState<Project[]>([])
  const [projectFilter, setProjectFilter] = useState(initialProjectId || 'all')
  const [projectTitle, setProjectTitle] = useState('')
  const [projectRename, setProjectRename] = useState<string | null>(null)
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null)
  const [loading, setLoading] = useState(true)
  const [more, setMore] = useState(false)
  const [title, setTitle] = useState('')
  const [archived, setArchived] = useState(false)
  const [searchInput, setSearchInput] = useState('')
  const [query, setQuery] = useState('')
  const [renameInput, setRenameInput] = useState<string | null>(null)
  const [input, setInput] = useState('')
  const [mode, setMode] = useState<WorkspaceMode>('scoped')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [needsRefresh, setNeedsRefresh] = useState(false)
  const [draft, setDraft] = useState<{ user: string; reply: string; status: string } | null>(null)
  const [activeId, setActiveId] = useState<string | null>(null)
  const [stopping, setStopping] = useState(false)
  const operation = useRef<string | null>(null)
  const locked = useRef(false)
  const stopLock = useRef(false)
  const offset = useRef(0)
  const bottom = useRef<HTMLDivElement>(null)
  const blocked = busy || loading

  useEffect(() => {
    const controller = new AbortController()
    const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(20000)])
    const scope = initialProjectId || 'all'
    Promise.all([listChats(token, 0, signal, false, '', scope), listProjects(token, signal)]).then(([items, folders]) => {
      if (controller.signal.aborted) return
      setProjects(folders); setChats(items); setProjectFilter(scope); setMore(items.length === 50); offset.current = items.length
    }).catch(err => {
      if (!controller.signal.aborted) setError(errorText(err))
    }).finally(() => { if (!controller.signal.aborted) setLoading(false) })
    return () => controller.abort()
  }, [token, initialProjectId])

  useEffect(() => { if (draft) bottom.current?.scrollIntoView({ block: 'nearest' }) }, [draft])

  async function refreshList(filter = archived, term = query, scope = projectFilter) {
    const items = await listChats(token, 0, undefined, filter, term, scope)
    setChats(items); setMore(items.length === 50); offset.current = items.length
  }
  async function act(action: () => Promise<void>) {
    if (blocked || locked.current) return
    locked.current = true
    try {
      await run(async () => {
        setError(''); setNotice('')
        try { await action() } catch (err) { setError(errorText(err)) }
      })
    } finally { locked.current = false }
  }
  function choose(id: string) {
    void act(async () => {
      const next = await getChat(token, id)
      setSnapshot(next); setRenameInput(null); setDraft(null); setInput(''); setNeedsRefresh(false)
    })
  }
  function create(event: FormEvent) {
    event.preventDefault()
    void act(async () => {
      const item = await newChat(token, title.trim() || 'New chat', projectFilter === 'all' || projectFilter === 'unassigned' ? null : projectFilter)
      setSnapshot({ conversation: item, turns: [] }); setDraft(null); setInput(''); setTitle(''); setNeedsRefresh(false)
      setRenameInput(null); setArchived(false); setQuery(''); setSearchInput('')
      setChats([]); setMore(false); offset.current = 0
      await refreshList(false, '')
      setNotice('Conversation created.')
    })
  }
  function refresh() {
    void act(async () => {
      // Confirm the worker is idle before clearing an uncertain send outcome.
      await api.status(token)
      setProjects(await listProjects(token))
      if (snapshot) setSnapshot(await getChat(token, snapshot.conversation.id))
      setRenameInput(null)
      await refreshList(); setDraft(null); setNeedsRefresh(false); setNotice('Saved history refreshed.')
    })
  }
  function older() {
    void act(async () => {
      if (!snapshot || !snapshot.turns.length) return
      const page = await getChat(token, snapshot.conversation.id, snapshot.turns[0].id)
      const existing = new Set(snapshot.turns.map(t => t.id))
      setSnapshot({ conversation: page.conversation, turns: [...page.turns.filter(t => !existing.has(t.id)), ...snapshot.turns] })
      if (!page.turns.length) setNotice('No older turns available.')
    })
  }
  function loadMore() {
    void act(async () => {
      const items = await listChats(token, offset.current, undefined, archived, query, projectFilter)
      offset.current += items.length
      setMore(items.length === 50)
      setChats(previous => { const ids = new Set(previous.map(c => c.id)); return [...previous, ...items.filter(c => !ids.has(c.id))] })
    })
  }
  function filterChats(filter: boolean, term: string) {
    void act(async () => {
      // Only commit a new filter after its list request succeeds.
      await refreshList(filter, term)
      setArchived(filter); setQuery(term); setSearchInput(term)
      setNotice(term ? 'Search results updated.' : 'Conversation list updated.')
    })
  }
  function selectProject(scope: string) {
    void act(async () => {
      await refreshList(archived, query, scope)
      setProjectFilter(scope); if (projects.some(p => p.id === scope)) onProjectChange(scope); setProjectRename(null)
      setNotice('Project filter updated.')
    })
  }
  function createFolder(event: FormEvent) {
    event.preventDefault()
    if (!projectTitle.trim()) return
    void act(async () => {
      const folder = await newProject(token, projectTitle.trim())
      setProjectTitle('')
      setProjects(await listProjects(token))
      await refreshList(false, '', folder.id)
      setProjectFilter(folder.id); onProjectChange(folder.id); setProjectRename(null); setArchived(false); setQuery(''); setSearchInput('')
      setNotice('Project created. New chats will be assigned here.')
    })
  }
  function changeProjectTitle(event: FormEvent) {
    event.preventDefault()
    if (projectRename === null || !projectRename.trim()) return
    const id = projectFilter
    void act(async () => {
      const folder = await renameProject(token, id, projectRename.trim())
      setProjects(previous => previous.map(p => p.id === id ? folder : p))
      setProjectRename(null); setNotice('Project renamed.')
      setProjects(await listProjects(token))
    })
  }
  function moveToProject(target: string) {
    if (!snapshot || needsRefresh) return
    const id = snapshot.conversation.id
    void act(async () => {
      const updated = await moveChat(token, id, target || null).catch(err => { setNeedsRefresh(true); throw err })
      setSnapshot(previous => previous?.conversation.id === id ? { ...previous, conversation: updated } : previous)
      setNotice('Conversation moved. Saved messages were retained.')
      await refreshList()
    })
  }
  function rename(event: FormEvent) {
    event.preventDefault()
    if (!snapshot || renameInput === null || !renameInput.trim() || needsRefresh) return
    const id = snapshot.conversation.id
    const name = renameInput.trim()
    void act(async () => {
      const updated = await renameChat(token, id, name).catch(err => { setNeedsRefresh(true); throw err })
      setSnapshot(previous => previous?.conversation.id === id ? { ...previous, conversation: updated } : previous)
      setRenameInput(null); setNotice('Conversation renamed.')
      await refreshList()
    })
  }
  function changeArchive() {
    if (!snapshot || needsRefresh) return
    const id = snapshot.conversation.id
    const target = !snapshot.conversation.archived
    if (target && !window.confirm('Archive this conversation? All saved messages will be retained.')) return
    void act(async () => {
      const updated = await archiveChat(token, id, target).catch(err => { setNeedsRefresh(true); throw err })
      setSnapshot(previous => previous?.conversation.id === id ? { ...previous, conversation: updated } : previous)
      setRenameInput(null); setDraft(null)
      setNotice(target ? 'Conversation archived. Restore it to continue chatting.' : 'Conversation restored.')
      await refreshList()
    })
  }
  async function stop() {
    const id = operation.current
    if (!id || !activeId || stopLock.current) return
    stopLock.current = true; setStopping(true); setNotice('Requesting cancellation…')
    try {
      const accepted = await requestStop(token, id)
      if (operation.current === id) setNotice(accepted ? 'Stop requested. Waiting for the worker.' : 'Operation may have ended. Waiting for confirmation.')
    } catch (err) {
      if (operation.current === id) { setNotice(errorText(err)); setStopping(false) }
    } finally { stopLock.current = false }
  }
  function send(event: FormEvent) {
    event.preventDefault()
    if (!snapshot || snapshot.conversation.archived || needsRefresh || !input.trim()) return
    const chatId = snapshot.conversation.id
    const message = input.trim()
    void act(async () => {
      let partial = ''
      let id: string | null = null
      setInput(''); setDraft({ user: message, reply: '', status: 'Waiting for response…' })
      try {
        const saved = mode === 'agent' ? { kind: 'result' as const, result: await askAgent(token, chatId, message) } : await (async () => {
          id = crypto.randomUUID(); operation.current = id
          return streamConversation(token, chatId, message, mode, id, {
            start: () => setActiveId(operation.current),
            delta: reply => { partial = reply; setDraft({ user: message, reply, status: 'Streaming…' }) },
            progress: status => setDraft({ user: message, reply: partial, status }),
          })
        })()
        if (saved.kind === 'cancelled') {
          setDraft({ user: message, reply: partial, status: 'Stopped — not saved.' }); setNotice('Cancellation confirmed.')
        } else {
          const t = saved.result.turn
          setSnapshot(previous => previous && previous.conversation.id === chatId ? { conversation: { ...previous.conversation, turn_count: previous.conversation.turn_count + 1, updated_at: t.created_at }, turns: [...previous.turns.filter(old => old.id !== t.id), t] } : previous)
          setDraft(null); setNotice('Conversation saved.')
        }
      } catch (err) {
        if (id) { try { await requestStop(token, id) } catch { /* best effort only */ } }
        setDraft({ user: message, reply: partial, status: 'Outcome unconfirmed — refresh saved history before retrying.' })
        setNeedsRefresh(true); throw err
      } finally { operation.current = null; setActiveId(null); setStopping(false) }
      // A list refresh failure must not relabel a confirmed saved response.
      try { await refreshList() } catch (err) { setError(errorText(err)) }
    })
  }
  const selected = snapshot?.conversation
  const currentProject = projects.find(p => p.id === projectFilter)
  const projectName = (id: string | null) => id === null ? 'Unassigned' : projects.find(p => p.id === id)?.title ?? 'Project unavailable' 
  const olderAvailable = Boolean(snapshot?.turns.length && snapshot.turns.length < snapshot.conversation.turn_count)
  return (
    <section className="conversation-workspace">
      <aside className="cw-sidebar">
        <h2>Projects</h2>
        <form className="cw-new" onSubmit={createFolder}>
          <input aria-label="New project name" placeholder="New project name" maxLength={80} value={projectTitle} disabled={blocked} onChange={e => setProjectTitle(e.target.value)} />
          <button type="submit" disabled={blocked || !projectTitle.trim()}>+ New project</button>
        </form>
        <label className="cw-project-select">Project folder
          <select aria-label="Filter conversations by project" value={projectFilter} disabled={blocked} onChange={e => selectProject(e.target.value)}>
            <option value="all">All conversations</option><option value="unassigned">Unassigned</option>
            {projects.map(p => <option key={p.id} value={p.id}>{p.title}</option>)}
          </select>
        </label>
        {currentProject && <button type="button" className="secondary" disabled={blocked} onClick={() => setProjectRename(currentProject.title)}>Rename project</button>}
        {projectRename !== null && <form className="cw-rename" onSubmit={changeProjectTitle}><label>Project name<input value={projectRename} maxLength={80} disabled={blocked} onChange={e => setProjectRename(e.target.value)} /></label><div className="cw-filter-tabs"><button type="submit" disabled={blocked || !projectRename.trim()}>Save name</button><button type="button" disabled={blocked} onClick={() => setProjectRename(null)}>Cancel</button></div></form>}
        <h2>Conversations</h2>
        <form onSubmit={create} className="cw-new">
          <input aria-label="New conversation title" maxLength={80} placeholder="New chat title (optional)" value={title} disabled={blocked} onChange={e => setTitle(e.target.value)} />
          <button type="submit" disabled={blocked}>+ New chat</button>
          <small>New chats: {currentProject?.title ?? 'Unassigned'}</small>
        </form>
        <div className="cw-filter-tabs" role="group" aria-label="Conversation archive filter">
          <button type="button" aria-pressed={!archived} disabled={blocked} onClick={() => filterChats(false, query)}>Active</button>
          <button type="button" aria-pressed={archived} disabled={blocked} onClick={() => filterChats(true, query)}>Archived</button>
        </div>
        <form className="cw-search" onSubmit={e => { e.preventDefault(); filterChats(archived, searchInput.trim()) }}>
          <input aria-label="Search saved titles and messages" placeholder="Search chats…" maxLength={100} value={searchInput} disabled={blocked} onChange={e => setSearchInput(e.target.value)} />
          <div className="cw-filter-tabs"><button type="submit" disabled={blocked || !searchInput.trim()}>Search</button><button type="button" disabled={blocked || (!query && !searchInput)} onClick={() => filterChats(archived, '')}>Clear</button></div>
        </form>
        {query && <small>Searching {archived ? 'archived' : 'active'} chats for: {query}</small>}
        <button type="button" className="secondary" disabled={blocked} onClick={refresh}>Refresh conversations</button>
        <div className="cw-list">
          {loading && <p>Loading conversations…</p>}
          {!loading && !chats.length && <p>{query ? 'No matching conversations.' : archived ? 'No archived conversations.' : 'No active conversations yet.'}</p>}
          {chats.map(chat => <button key={chat.id} type="button" className={`cw-chat-button${selected?.id === chat.id ? ' cw-selected' : ''}`} aria-current={selected?.id === chat.id ? 'page' : undefined} disabled={blocked} onClick={() => choose(chat.id)}><strong>{chat.title}</strong><small>{chat.turn_count} saved turns · {projectName(chat.project_id)}</small></button>)}
          {more && <button type="button" disabled={blocked} onClick={loadMore}>Load more chats</button>}
        </div>
        <small>For code execution, edits and approvals, use the original Chat page.</small>
      </aside>
      <div className="cw-main">
        {error && <p role="alert" className="cw-error">{error}</p>}
        {notice && <p role="status" className="cw-notice">{notice}</p>}
        {!selected ? <div className="cw-empty"><h2>Start a conversation</h2><p>Create a new chat or select a saved conversation.</p></div> : <>
          <header className="cw-heading"><div><h2>{selected.title}</h2><small>{projectName(selected.project_id)} · {selected.turn_count} saved turns{selected.archived ? ' · Archived' : ''}</small></div><div className="cw-management-actions"><button type="button" className="secondary" onClick={refresh} disabled={blocked}>Refresh history</button><button type="button" className="secondary" disabled={blocked || needsRefresh} onClick={() => setRenameInput(selected.title)}>Rename</button><button type="button" className="secondary" disabled={blocked || needsRefresh} onClick={changeArchive}>{selected.archived ? 'Restore' : 'Archive'}</button></div></header>
          <label className="cw-project-select cw-move">Move to project
            <select aria-label="Move conversation to project" value={selected.project_id ?? ''} disabled={blocked || needsRefresh} onChange={e => moveToProject(e.target.value)}>
              <option value="">Unassigned</option>{projects.map(p => <option key={p.id} value={p.id}>{p.title}</option>)}
            </select>
          </label>
          {renameInput !== null && <form className="cw-rename" onSubmit={rename}><label>Conversation title<input aria-label="Rename conversation" value={renameInput} maxLength={80} disabled={blocked} onChange={e => setRenameInput(e.target.value)} /></label><div className="cw-filter-tabs"><button type="submit" disabled={blocked || !renameInput.trim() || needsRefresh}>Save title</button><button type="button" disabled={blocked} onClick={() => setRenameInput(null)}>Cancel</button></div></form>}
          {selected.archived && <p className="cw-notice">Archived conversation — read-only until restored.</p>}
          <div className="cw-turns">
            {olderAvailable && <button type="button" className="secondary" disabled={blocked} onClick={older}>Load older messages</button>}
            {!snapshot?.turns.length && !draft && <p className="cw-empty">No messages yet.</p>}
            {snapshot?.turns.map(t => <div key={t.id} className="cw-turn"><article className="cw-message cw-user"><strong>You</strong><MessageContent content={t.user_text} markdown={false} /></article><article className="cw-message"><strong>AI Agent</strong><MessageContent content={t.assistant_text} markdown={!t.user_text.startsWith('/')} /></article></div>)}
            {draft && <div className="cw-turn"><article className="cw-message cw-user"><strong>You · unsaved</strong><MessageContent content={draft.user} markdown={false} /></article><article className="cw-message"><strong>{draft.status}</strong><MessageContent content={draft.reply} markdown={false} /></article></div>}
            <div ref={bottom} />
          </div>
          <form className="cw-composer" onSubmit={send}>
            <label>Mode <select value={mode} disabled={blocked} onChange={e => setMode(e.target.value as WorkspaceMode)}><option value="scoped">Scoped agent stream</option><option value="conversation">Conversation stream</option><option value="agent">Scoped agent (native tools)</option></select></label>
            <small>{mode === 'conversation' ? 'Selected conversation only. No slash commands or global notes.' : mode === 'scoped' ? 'Shared notes and RAG. Explicit /calc, /time, /system, /rag.' : 'Shared notes, RAG and native read-only tools. Complete response; Stop unavailable.'}</small>
            {needsRefresh && <p className="cw-error">Refresh history before retrying. The previous operation may already have been applied.</p>}
            <textarea aria-label="Conversation message" rows={3} maxLength={2000} value={input} disabled={blocked || needsRefresh || selected.archived} onChange={e => setInput(e.target.value)} placeholder="Continue your conversation…" />
            <div className="cw-actions"><small>{input.length}/2000</small>{activeId && <button className="cw-stop" type="button" disabled={stopping} onClick={() => void stop()}>{stopping ? 'Stopping…' : 'Stop'}</button>}<button type="submit" disabled={blocked || needsRefresh || selected.archived || !input.trim()}>Send</button></div>
          </form>
        </>}
      </div>
    </section>
  )
}
