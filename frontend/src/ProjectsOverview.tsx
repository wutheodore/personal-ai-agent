import { useEffect, useState } from 'react'
import { api } from './api'
import type { AgentState } from './api'
import { listProjects, listChats } from './conversations'
import type { Conversation, Project } from './conversations'
import { listDocuments } from './documents'
import type { DocumentInfo } from './documents'
import { getProjectWorkspace } from './explorer'
import type { ProjectWorkspaceInfo } from './explorer'
import './projects.css'

type Props = {
  hidden: boolean
  token: string
  projectId: string
  onProjectChange: (id: string) => void
  onOpenConversations: (id: string) => void
  onOpenKnowledge: (id: string) => void
  onOpenExplorer: (id: string) => void
}
const errorText=(error:unknown)=>error instanceof Error?error.message:'Project dashboard request failed.'
function date(value:string){const parsed=new Date(value);return Number.isNaN(parsed.getTime())?'Date unavailable':parsed.toLocaleString()}

export default function ProjectsOverview({hidden,token,projectId,onProjectChange,onOpenConversations,onOpenKnowledge,onOpenExplorer}:Props){
  const [projects,setProjects]=useState<Project[]>([])
  const [conversations,setConversations]=useState<Conversation[]>([])
  const [documents,setDocuments]=useState<DocumentInfo[]>([])
  const [workspace,setWorkspace]=useState<ProjectWorkspaceInfo|null>(null)
  const [projectActivityTotal,setProjectActivityTotal]=useState<number|null>(null)
  const [agentStatus,setAgentStatus]=useState<AgentState|null>(null)
  const [archived,setArchived]=useState(false)
  const [loadingProjects,setLoadingProjects]=useState(true)
  const [error,setError]=useState('')
  const [summaryFailure,setSummaryFailure]=useState<{key:string;message:string}|null>(null)
  const [loadedSummaryKey,setLoadedSummaryKey]=useState('')
  const selected=projects.find(p=>p.id===projectId)
  const selectedId=selected?.id
  const summaryKey=selectedId?selectedId+':'+archived:''
  const summaryError=summaryFailure?.key===summaryKey?summaryFailure.message:''
  const loadingSummary=Boolean(selectedId&&loadedSummaryKey!==summaryKey&&!summaryError)

  useEffect(()=>{
    const controller=new AbortController()
    listProjects(token,AbortSignal.any([controller.signal,AbortSignal.timeout(20000)]))
      .then(items=>{if(!controller.signal.aborted)setProjects(items)})
      .catch(e=>{if(!controller.signal.aborted)setError(errorText(e))})
      .finally(()=>{if(!controller.signal.aborted)setLoadingProjects(false)})
    return()=>controller.abort()
  },[token])

  useEffect(()=>{
    if(!selectedId)return
    const controller=new AbortController()
    const key=selectedId+':'+archived
    const activityParams=new URLSearchParams({scope:'project',project_id:selectedId,limit:'1'})
    Promise.all([
      listChats(token,0,AbortSignal.any([controller.signal,AbortSignal.timeout(20000)]),archived,'',selectedId),
      listDocuments(token,selectedId,archived),
      getProjectWorkspace(token,selectedId,controller.signal),
      api.activity(token,activityParams),
      api.status(token),
    ]).then(([chats,docs,projectWorkspace,activity,status])=>{
      if(!controller.signal.aborted){
        setConversations(chats)
        setDocuments(docs)
        setWorkspace(projectWorkspace)
        setProjectActivityTotal(activity.total)
        setAgentStatus(status)
        setSummaryFailure(null)
        setLoadedSummaryKey(key)
      }
    }).catch(e=>{if(!controller.signal.aborted)setSummaryFailure({key,message:errorText(e)})})
    return()=>controller.abort()
  },[token,selectedId,archived])

  async function refresh(){
    setError('')
    setLoadingProjects(true)
    try{
      const items=await listProjects(token,AbortSignal.timeout(20000))
      setProjects(items)
      if(projectId&&!items.some(p=>p.id===projectId))onProjectChange('')
    }catch(e){setError(errorText(e))}
    finally{setLoadingProjects(false)}
  }

  const pendingApprovals=Number(Boolean(agentStatus?.pending_execution))+Number(Boolean(agentStatus?.pending_edit))
  return <section className="projects-overview" hidden={hidden} aria-label="Unified Project Dashboard">
    <header className="po-heading"><div><p className="po-kicker">V0.25 verification in progress</p><h1>Project Dashboard</h1><p>Project files, conversations, knowledge, and activity for the selected workspace.</p></div><button className="secondary" disabled={loadingProjects} onClick={()=>void refresh()}>Refresh dashboard</button></header>
    {error&&<p className="po-error" role="alert">{error}</p>}
    <label className="po-select">Selected project
      <select value={projectId} disabled={loadingProjects} onChange={e=>{setArchived(false);onProjectChange(e.target.value)}}>
        <option value="">Choose a project</option>{projects.map(p=><option value={p.id} key={p.id}>{p.title}</option>)}
      </select>
    </label>
    {loadingProjects&&<p role="status">Loading projects…</p>}
    {!loadingProjects&&!projects.length&&<div className="po-empty"><h2>No projects yet</h2><p>Create a project in Conversation Workspace, then it will appear here.</p><button onClick={()=>onOpenConversations('')}>Open Conversation Workspace</button></div>}
    {!selected&&projects.length>0&&<div className="po-empty"><h2>Select a project</h2><p>Your project dashboard will appear here.</p></div>}
    {selected&&<div className="po-content">
      <section className="po-card">
        <div className="po-card-heading"><div><h2>{selected.title}</h2><small>Project overview · project-scoped details</small></div><div className="po-actions"><button onClick={()=>onOpenConversations(selected.id)}>Open conversations</button><button className="secondary" onClick={()=>onOpenKnowledge(selected.id)}>Open project knowledge</button><button className="secondary" onClick={()=>onOpenExplorer(selected.id)}>Open project code</button></div></div>
        <dl className="po-meta"><div><dt>Created</dt><dd>{date(selected.created_at)}</dd></div><div><dt>Last updated</dt><dd>{date(selected.updated_at)}</dd></div></dl>
      </section>
      {summaryError&&<p className="po-error" role="alert">{summaryError} Use Refresh dashboard to retry.</p>}
      {loadingSummary&&<p role="status">Loading project dashboard…</p>}
      {!loadingSummary&&!summaryError&&loadedSummaryKey===summaryKey&&<>
        <div className="po-section-heading"><h2>Project dashboard</h2><div className="po-actions"><button className={archived?'secondary':''} aria-pressed={!archived} onClick={()=>setArchived(false)}>Active content</button><button className={archived?'':'secondary'} aria-pressed={archived} onClick={()=>setArchived(true)}>Archived content</button></div></div>
        <div className="po-grid">
          <section className="po-card"><div className="po-card-heading"><div><h3>Code workspace</h3><small>Isolated folder for this project</small></div></div>
            <p><code>{workspace?.relative_path}</code></p><p>{workspace?.item_count??0} items at the workspace root.</p>
            {!workspace?.item_count&&<p className="po-muted">No project code files yet.</p>}
            <button className="secondary" onClick={()=>onOpenExplorer(selected.id)}>Browse project files</button>
          </section>
          <section className="po-card"><div className="po-card-heading"><div><h3>{archived?'Archived':'Active'} conversations</h3><small>Selected project</small></div><button className="secondary" onClick={()=>onOpenConversations(selected.id)}>Open</button></div>
            <p>{conversations.length} conversations loaded · {conversations.reduce((sum,chat)=>sum+chat.turn_count,0)} saved turns.</p>
            {!conversations.length&&<p className="po-muted">{archived?'No archived conversations in this project.':'No conversations in this project yet.'}</p>}
            <ul>{conversations.slice(0,5).map(chat=><li key={chat.id}><span>{chat.title}</span><small>{chat.turn_count} saved turns</small></li>)}</ul>
            {conversations.length>5&&<p className="po-muted">Showing 5 of up to 50 loaded conversations.</p>}
          </section>
          <section className="po-card"><div className="po-card-heading"><div><h3>{archived?'Archived':'Active'} knowledge</h3><small>Selected project documents</small></div><button className="secondary" onClick={()=>onOpenKnowledge(selected.id)}>Open</button></div>
            <p>{documents.length} documents loaded · {documents.reduce((sum,doc)=>sum+doc.chunk_count,0)} text chunks.</p>
            {!documents.length&&<p className="po-muted">{archived?'No archived documents in this project.':'No documents in this project yet.'}</p>}
            <ul>{documents.slice(0,5).map(doc=><li key={doc.id}><span>{doc.filename}</span><small>{doc.chunk_count} text chunks</small></li>)}</ul>
            {documents.length>5&&<p className="po-muted">Showing 5 of the loaded documents.</p>}
          </section>
          <section className="po-card"><div className="po-card-heading"><div><h3>Recent activity</h3><small>Project-scoped metadata</small></div></div>
            <p>{projectActivityTotal??0} retained activity events for this project.</p>
            <p className="po-muted">Activity records contain operation metadata, not conversation text.</p>
          </section>
          <section className="po-card"><div className="po-card-heading"><div><h3>Local agent status</h3><small>Global device status</small></div></div>
            <p>{agentStatus?agentStatus.model+' · '+agentStatus.engine:'Status unavailable'}</p>
            <p>{pendingApprovals} pending approval{pendingApprovals===1?'':'s'}.</p>
            <p className="po-muted">Model and approval status apply to the local agent, not just this project.</p>
          </section>
        </div>
        <section className="po-card">
          <h3>Project coding context</h3>
          <p>Code browsing, preview, search, and approved draft saves stay inside <code>{workspace?.relative_path}</code>. The global Explorer remains available separately. AI code inspection reads only the file you select.</p>
        </section>
      </>}
    </div>}
  </section>
}
