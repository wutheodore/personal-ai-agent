import { useEffect, useState } from 'react'
import { api } from './api'
import type { ActivityItem, ActivityStatus } from './api'
import { listProjects } from './conversations'
import type { Project } from './conversations'
import './activity.css'

type Props = { token: string; selectedProjectId: string; onProjectChange: (id: string) => void }
const PAGE_SIZE = 50
const readable = (value: string) => value.replaceAll('_', ' ')
const errorText = (value: unknown) => value instanceof Error ? value.message : 'Activity history could not be loaded.'

export default function ActivityHistory({ token, selectedProjectId, onProjectChange }: Props) {
  const [projects, setProjects] = useState<Project[]>([])
  const [scope, setScope] = useState('all')
  const [category, setCategory] = useState('')
  const [outcome, setOutcome] = useState('')
  const [items, setItems] = useState<ActivityItem[]>([])
  const [total, setTotal] = useState(0)
  const [offset, setOffset] = useState(0)
  const [status, setStatus] = useState<ActivityStatus | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [projectError, setProjectError] = useState('')
  const [reload, setReload] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    listProjects(token, AbortSignal.any([controller.signal, AbortSignal.timeout(20000)]))
      .then(value => { if (!controller.signal.aborted) setProjects(value) })
      .catch(value => { if (!controller.signal.aborted) setProjectError(errorText(value)) })
    return () => controller.abort()
  }, [token])

  useEffect(() => {
    const controller = new AbortController()
    const params = new URLSearchParams({ scope, limit: String(PAGE_SIZE), offset: String(offset) })
    if (scope === 'project' && selectedProjectId) params.set('project_id', selectedProjectId)
    if (category) params.set('category', category)
    if (outcome) params.set('outcome', outcome)
    const activity = scope === 'project' && !selectedProjectId
      ? Promise.resolve({ items: [], total: 0, limit: PAGE_SIZE, offset, retention_limit: 5000 })
      : api.activity(token, params)
    Promise.all([activity, api.activityStatus(token)]).then(([result, live]) => {
      if (!controller.signal.aborted) { setItems(result.items); setTotal(result.total); setStatus(live); setError('') }
    }).catch(value => { if (!controller.signal.aborted) setError(errorText(value)) })
      .finally(() => { if (!controller.signal.aborted) setLoading(false) })
    return () => controller.abort()
  }, [token, scope, selectedProjectId, category, outcome, offset, reload])

  const change = (fn: () => void) => { setLoading(true); setOffset(0); fn() }
  const refresh = () => { setLoading(true); setReload(value => value + 1) }
  return <section className="feature-page activity-page">
    <div className="page-heading">
      <h1>Task and activity history</h1>
      <p>Recent metadata about supported task and workflow operations. This is not a complete audit log.</p>
    </div>
    <div className="activity-controls feature-panel">
      <label>Show
        <select value={scope} onChange={event => change(() => setScope(event.target.value))}>
          <option value="all">All activity</option><option value="project">Selected project</option>
          <option value="global">Global</option><option value="unassigned">Unassigned</option>
        </select>
      </label>
      <label>Project
        <select value={selectedProjectId} onChange={event => change(() => onProjectChange(event.target.value))}>
          <option value="">Choose a project</option>{projects.map(project => <option key={project.id} value={project.id}>{project.title}</option>)}
        </select>
      </label>
      <label>Category
        <select value={category} onChange={event => change(() => setCategory(event.target.value))}>
          <option value="">All categories</option><option value="task">Task</option><option value="workflow">Workflow</option><option value="approval">Approval</option><option value="workspace">Workspace</option>
        </select>
      </label>
      <label>Outcome
        <select value={outcome} onChange={event => change(() => setOutcome(event.target.value))}>
          <option value="">All outcomes</option>{['proposed','approved','completed','failed','cancelled','timeout','active','waiting_approval'].map(value => <option key={value} value={value}>{readable(value)}</option>)}
        </select>
      </label>
      <button className="secondary" disabled={loading} onClick={refresh}>Refresh</button>
    </div>
    {projectError && <div className="warning" role="alert">Project list: {projectError}</div>}
    <div className="summary-strip"><strong>{total}</strong><span>Matching recorded events</span></div>
    {status && <div className="activity-live feature-panel">
      <h2>Current status · read only</h2>
      <p>Task: {status.task ? `${readable(status.task.status)} · ${readable(status.task.stage)}` : 'No current task'}</p>
      <p>Workflow: {status.workflow ? `${readable(status.workflow.status)} · step ${status.workflow.step}/${status.workflow.total_steps}` : 'No current workflow'}</p>
      <small>Current state is separate from saved history. Nothing resumes or runs from this page.</small>
    </div>}
    {error && <div className="warning" role="alert">{error}</div>}
    {loading && <div className="feature-panel" role="status">Loading activity…</div>}
    {!loading && !error && items.length === 0 && <div className="feature-panel empty-state"><h2>No matching activity</h2><p>Recorded event counts appear here as supported operations are used.</p></div>}
    {!loading && items.map(item => <article className="feature-panel activity-item" key={item.event_id}>
      <div><strong>{readable(item.operation)}</strong><span className={`activity-outcome outcome-${item.outcome}`}>{readable(item.outcome)}</span></div>
      <p>{readable(item.category)} · {item.scope === 'project' ? (projects.find(project => project.id === item.project_id)?.title ?? 'Project') : readable(item.scope)}</p>
      {item.relative_path && <code>{item.relative_path}</code>}
      <small>{new Date(item.occurred_at).toLocaleString()}</small>
    </article>)}
    <div className="activity-pagination">
      <button className="secondary" disabled={loading || offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}>Previous</button>
      <span>{total ? `${offset + 1}–${Math.min(offset + items.length, total)} of ${total}` : '0 events'}</span>
      <button className="secondary" disabled={loading || offset + PAGE_SIZE >= total} onClick={() => setOffset(offset + PAGE_SIZE)}>Next</button>
    </div>
  </section>
}
