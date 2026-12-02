export type FileEntry = { name: string; path: string; kind: 'directory' | 'file'; size_bytes: number | null; modified_at: string }
export type DirectoryPage = { path: string; items: FileEntry[]; total: number; offset: number; limit: number }
export type SearchResult = { path: string; items: FileEntry[]; scanned: number; truncated: boolean }
export type FilePreview = { file: FileEntry; content: string; truncated: boolean; preview_limit_bytes: number }
export type TestSummary = {total:number;passed:number;failed:number;errors:number;skipped:number;expected_failures:number;unexpected_successes:number}
export type PythonRunProposal = {purpose?:'test';id:string;path:string;sha256:string;preview_sha256:string;source:string;timeout_seconds:number;max_output_bytes:number}
export type PythonRunResult = {purpose?:'test';test_summary?:TestSummary|null;id:string;path:string;status:'success'|'failed'|'timeout'|'output_limited'|'capture_incomplete';exit_code:number|null;duration_seconds:number;timed_out:boolean;output_limited:boolean;capture_incomplete:boolean;stdout:string;stderr:string;max_output_bytes:number}
export const PAGE_SIZE = 100
function object(v: unknown): Record<string, unknown> {
  if (!v || typeof v !== 'object' || Array.isArray(v)) throw new Error('Invalid Explorer response.')
  return v as Record<string, unknown>
}
function string(v: unknown): string { if (typeof v !== 'string') throw new Error('Invalid Explorer text.'); return v }
function integer(v: unknown): number { if (typeof v !== 'number' || !Number.isSafeInteger(v) || v < 0) throw new Error('Invalid Explorer number.'); return v }
function boolean(v: unknown): boolean { if (typeof v !== 'boolean') throw new Error('Invalid Explorer flag.'); return v }
function relative(v: unknown): string {
  const p = string(v)
if (
    p.length > 500 ||
    (p && p.split('/').some(part =>
        !part ||
        part === '.' ||
        part === '..' ||
        /[\\:<>"|?*]/.test(part) ||
        Array.from(part).some(char =>
            char.charCodeAt(0) < 32 ||
            char.charCodeAt(0) === 127
        )
    ))
) {
    throw new Error('Invalid relative workspace path.')
}
  return p
}
function entry(v: unknown): FileEntry {
  const o = object(v), p = relative(o.path), n = string(o.name), k = o.kind
  if (!p || p.split('/').pop() !== n || (k !== 'directory' && k !== 'file')) throw new Error('Invalid file entry.')
  const size = k === 'directory' ? null : integer(o.size_bytes)
  if (k === 'directory' && o.size_bytes !== null) throw new Error('Invalid directory size.')
  const modified = string(o.modified_at)
  if (!Number.isFinite(Date.parse(modified))) throw new Error('Invalid modification timestamp.')
  return {name:n,path:p,kind:k,size_bytes:size,modified_at:modified}
}
function entries(v: unknown, path: string, recursive: boolean): FileEntry[] {
  if (!Array.isArray(v) || v.length > PAGE_SIZE) throw new Error('Invalid Explorer list.')
  const seen = new Set<string>(), prefix = path ? `${path}/` : ''
  return v.map(value => {
    const e = entry(value), tail = e.path.slice(prefix.length)
    if (!e.path.startsWith(prefix) || !tail || (!recursive && tail.includes('/')) || seen.has(e.path)) throw new Error('Unexpected Explorer entry scope.')
    seen.add(e.path); return e
  })
}
async function request(token:string, endpoint:string, body?:object, timeout=20000, projectId?:string):Promise<unknown> {
  const apiRoot = projectId ? '/api/projects/' + encodeURIComponent(projectId) + '/workspace/explorer/' : '/api/explorer/'
  const response = await fetch(apiRoot + endpoint, { method:body?'POST':'GET', headers:{Authorization:`Bearer ${token}`,Accept:'application/json',...(body?{'Content-Type':'application/json'}:{})},body:body?JSON.stringify(body):undefined,cache:'no-store',credentials:'omit',redirect:'error',signal:AbortSignal.timeout(timeout) })
  if (!response.ok) {
    const messages:Record<number,string> = {401:'Authentication expired. Reconnect to the API.',403:'Path or file type denied.',404:'File or folder not found. Refresh the listing.',413:'Directory exceeds the scan limit.',422:'Invalid request or unsupported text encoding.',503:'Workspace temporarily unavailable.',409:'Agent busy, proposal changed or file preview is stale. Refresh the preview and review again.',502:'Local model inspection failed.'}
    throw new Error(messages[response.status]??`Explorer request failed: HTTP ${response.status}.`)
  }
  return response.json()
}

const sha256=async(text:string)=>Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(text))),b=>b.toString(16).padStart(2,'0')).join('')
export async function proposePythonRun(token:string,preview:FilePreview,purpose:'python'|'test'='python'):Promise<PythonRunProposal>{
  if(preview.file.kind!=='file'||!preview.file.path.toLowerCase().endsWith('.py')||preview.truncated)throw new Error('Select a complete preview of an existing Python file.')
  const previewHash=await sha256(preview.content)
  const o=object(await request(token,'run/propose',{path:preview.file.path,expected_preview_sha256:previewHash,modified_at:preview.file.modified_at,purpose}))
  const id=string(o.id),path=relative(o.path),digest=string(o.sha256),source=string(o.source),requestHash=string(o.preview_sha256),timeout=integer(o.timeout_seconds),outputLimit=integer(o.max_output_bytes)
  if(!/^[0-9a-f]{32}$/.test(id)||path!==preview.file.path||!/^[0-9a-f]{64}$/.test(digest)||requestHash!==previewHash||source!==preview.content||timeout!==30||outputLimit!==12000||(purpose==='test'?o.purpose!=='test':o.purpose!==undefined))throw new Error('Run proposal does not match the selected saved file. No code was executed.')
  return {id,path,sha256:digest,preview_sha256:requestHash,source,timeout_seconds:timeout,max_output_bytes:outputLimit,...(purpose==='test'?{purpose}: {})}
}
export async function approvePythonRun(token:string,proposal:PythonRunProposal):Promise<PythonRunResult>{
  const o=object(await request(token,'run/approve',{id:proposal.id,expected_sha256:proposal.sha256,confirmed:true},40000))
  const id=string(o.id),path=relative(o.path),status=o.status,exitCode=o.exit_code===null?null:o.exit_code,duration=o.duration_seconds
  const timedOut=boolean(o.timed_out),limited=boolean(o.output_limited),incomplete=boolean(o.capture_incomplete),stdout=string(o.stdout),stderr=string(o.stderr),maxBytes=integer(o.max_output_bytes)
  const expectedStatus=timedOut?'timeout':limited?'output_limited':incomplete?'capture_incomplete':exitCode===0?'success':'failed'
  if(id!==proposal.id||path!==proposal.path||status!==expectedStatus||(exitCode!==null&&(typeof exitCode!=='number'||!Number.isSafeInteger(exitCode)))||typeof duration!=='number'||!Number.isFinite(duration)||duration<0||new TextEncoder().encode(stdout+stderr).length>maxBytes||maxBytes!==12000)throw new Error('Execution result could not be verified. Check the saved file and refresh before retrying.')
  if(proposal.purpose==='test'?o.purpose!=='test':o.purpose!==undefined)throw new Error('Unexpected execution purpose.')
  const test_summary=proposal.purpose==='test'?parseTestSummary(o.test_summary,expectedStatus):undefined
  return {id,path,status:status as PythonRunResult['status'],exit_code:exitCode,duration_seconds:duration,timed_out:timedOut,output_limited:limited,capture_incomplete:incomplete,stdout,stderr,max_output_bytes:maxBytes,...(proposal.purpose==='test'?{purpose:proposal.purpose,test_summary}: {})}
}
export function parseTestSummary(value:unknown,status:string):TestSummary|null {
  if(value===null)return null
  if(status!=='success'&&status!=='failed')throw new Error('Incomplete test output cannot have verified counts.')
  const o=object(value)
  const summary={total:integer(o.total),passed:integer(o.passed),failed:integer(o.failed),errors:integer(o.errors),skipped:integer(o.skipped),expected_failures:integer(o.expected_failures),unexpected_successes:integer(o.unexpected_successes)}
  if(summary.total>999999||summary.total!==summary.passed+summary.failed+summary.errors+summary.skipped+summary.expected_failures+summary.unexpected_successes||(status==='success')!==(summary.failed+summary.errors+summary.unexpected_successes===0))throw new Error('Inconsistent unittest summary.')
  return summary
}
export async function cancelPythonRun(token:string,proposal:PythonRunProposal):Promise<void>{
  const o=object(await request(token,'run/cancel',{id:proposal.id}));if(o.id!==proposal.id||o.status!=='cancelled')throw new Error('Cancel response mismatch. Refresh the file before retrying.')
}
export async function listFiles(token:string,path='',offset=0,projectId?:string):Promise<DirectoryPage> {
  relative(path)
  if (!Number.isSafeInteger(offset)||offset<0||offset>3000) throw new Error('Invalid directory offset.')
  const o=object(await request(token,'files?'+new URLSearchParams({path,limit:String(PAGE_SIZE),offset:String(offset)}),undefined,20000,projectId))
  const items=entries(o.items,path,false), total=integer(o.total)
  if(o.path!==path||o.offset!==offset||o.limit!==PAGE_SIZE||total>3000||items.length!==Math.min(PAGE_SIZE,Math.max(0,total-offset))) throw new Error('Directory response mismatch. Refresh the listing.')
  return {path,items,total,offset,limit:PAGE_SIZE}
}
export async function searchFiles(token:string,path:string,query:string,projectId?:string):Promise<SearchResult> {
  relative(path); const term=query.trim()
  if(!term||term.length>100) throw new Error('Enter 1–100 search characters.')
  const o=object(await request(token,'search',{path,query:term,limit:PAGE_SIZE},20000,projectId))
  const scanned=integer(o.scanned), items=entries(o.items,path,true)
  if(o.path!==path||scanned>3000||items.length>scanned) throw new Error('Search response mismatch.')
  return {path,items,scanned,truncated:boolean(o.truncated)}
}
export async function previewFile(token:string,path:string,projectId?:string):Promise<FilePreview> {
  if(!relative(path)) throw new Error('Select a file.')
  const o=object(await request(token,'preview?'+new URLSearchParams({path}),undefined,20000,projectId))
  const file=entry(o.file), content=string(o.content), truncated=boolean(o.truncated), limit=integer(o.preview_limit_bytes)
  if(file.path!==path||file.kind!=='file'||limit!==65536||content.length>limit||new TextEncoder().encode(content).length>limit) throw new Error('Preview response mismatch.')
  return {file,content,truncated,preview_limit_bytes:limit}
}

export type InspectionAction = 'explain' | 'review' | 'improve' | 'tests'
export type Inspection = {path:string;action:InspectionAction;reply:string;analyzed_bytes:number;partial:boolean;preview_sha256:string}
export async function inspectFile(token:string, preview:FilePreview, action:InspectionAction):Promise<Inspection> {
  const path=relative(preview.file.path)
  if(!path||preview.file.kind!=='file'||!['explain','review','improve','tests'].includes(action)) throw new Error('Invalid inspection selection.')
  const bytes=new TextEncoder().encode(preview.content)
  const hash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),b=>b.toString(16).padStart(2,'0')).join('')
  const o=object(await request(token,'inspect',{path,action,expected_preview_sha256:hash},240000))
  const reply=string(o.reply), count=integer(o.analyzed_bytes), partial=boolean(o.partial)
  if(o.path!==path||o.action!==action||o.preview_sha256!==hash||!reply.trim()||reply.length>200000||count<1||count>Math.min(4000,bytes.length)||partial!==(preview.truncated||count<bytes.length)) throw new Error('Inspection response mismatch.')
  return {path,action,reply,analyzed_bytes:count,partial,preview_sha256:hash}
}

export type ProjectWorkspaceInfo = {
  project_id: string
  relative_path: string
  items: FileEntry[]
  item_count: number
  limit: number
}

export async function getProjectWorkspace(token:string,projectId:string,signal?:AbortSignal):Promise<ProjectWorkspaceInfo> {
  if(!/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/.test(projectId)) throw new Error('Invalid project ID.')
  const response=await fetch('/api/projects/'+encodeURIComponent(projectId)+'/workspace',{
    headers:{Authorization:'Bearer '+token,Accept:'application/json'},
    cache:'no-store',credentials:'omit',redirect:'error',
    signal:signal??AbortSignal.timeout(20000),
  })
  if(!response.ok) throw new Error('Project workspace request failed: HTTP '+response.status+'.')
  const o=object(await response.json()),prefix='projects/'+projectId
  if(o.project_id!==projectId||o.relative_path!==prefix||o.limit!==100) throw new Error('Project workspace response mismatch.')
  const items=entries(o.items,prefix,false),item_count=integer(o.item_count)
  if(item_count>3000||items.length!==Math.min(100,item_count)) throw new Error('Project workspace listing mismatch.')
  return {project_id:projectId,relative_path:prefix,items,item_count,limit:100}
}
