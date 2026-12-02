import { useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { listFiles, searchFiles, previewFile, inspectFile, proposePythonRun, approvePythonRun, cancelPythonRun } from './explorer'
import type { DirectoryPage, FileEntry, FilePreview, SearchResult, Inspection, InspectionAction, PythonRunProposal, PythonRunResult } from './explorer'
import './explorer.css'
import CodingDraftEditor from './CodingDraftEditor'

type Props = {token:string;busy:boolean;projectId?:string;run:(action:()=>Promise<void>)=>Promise<void>}
const errorText=(e:unknown)=>e instanceof Error?e.message:'Explorer request failed.'
const displayTime=(value:string)=>new Date(value).toLocaleString()
const inspectionActions: {action:InspectionAction;label:string}[] = [
  {action:'explain',label:'Explain code'}, {action:'review',label:'Review code'},
  {action:'improve',label:'Suggest improvements'}, {action:'tests',label:'Suggest tests'},
]
function InspectionPanel({token,preview,busy,run}:{token:string;preview:FilePreview;busy:boolean;run:(action:()=>Promise<void>)=>Promise<void>}) {
  const [result,setResult]=useState<Inspection|null>(null)
  const [pending,setPending]=useState<InspectionAction|null>(null)
  const lock=useRef(false)
  async function inspect(action:InspectionAction) {
    if(busy||lock.current)return
    lock.current=true
    setResult(null);setPending(action)
    try {await run(async()=>setResult(await inspectFile(token,preview,action)))}
    finally {lock.current=false;setPending(null)}
  }
  return <section className="fe-inspection" aria-label="AI file inspection">
    <h3>AI file inspection</h3>
    <p>Local model · Read-only · First 4,000 UTF-8 bytes at most. No code is run, edited or saved to chat history. Review suggestions before using them.</p>
    <div className="fe-actions">{inspectionActions.map(item=><button key={item.action} disabled={busy||pending!==null||!preview.content.trim()} onClick={()=>void inspect(item.action)}>{item.label}</button>)}</div>
    {pending&&<p role="status">Inspecting with Ollama… The response appears when generation finishes.</p>}
    {result&&<div className="fe-inspection-result"><h3>{inspectionActions.find(item=>item.action===result.action)?.label}</h3><p>{result.path} · {result.analyzed_bytes.toLocaleString()} UTF-8 bytes analyzed{result.partial?' · Partial file; conclusions may be incomplete.':' · Full decoded text.'}</p><pre className="fe-inspection-text" tabIndex={0}>{result.reply}</pre></div>}
  </section>
}
export default function FileExplorer({token,busy,projectId,run}:Props) {
  const [directory,setDirectory]=useState<DirectoryPage|null>(null)
  const [folder,setFolder]=useState(projectId?'projects/'+projectId:'')
  const [input,setInput]=useState('')
  const [query,setQuery]=useState('')
  const [matches,setMatches]=useState<SearchResult|null>(null)
  const [preview,setPreview]=useState<FilePreview|null>(null)
  const [runProposal,setRunProposal]=useState<PythonRunProposal|null>(null)
  const [runApproved,setRunApproved]=useState(false)
  const [runResult,setRunResult]=useState<PythonRunResult|null>(null)
  const [testPreview,setTestPreview]=useState<FilePreview|null>(null)
  const [runningPython,setRunningPython]=useState(false)
  const [error,setError]=useState('')
  const [notice,setNotice]=useState('')
  const lock=useRef(false)
  async function act(action:()=>Promise<void>) {
    if(busy||lock.current)return
    lock.current=true
    try { await run(async()=>{setError('');setNotice('');try{await action()}catch(e){setError(errorText(e))}}) }
    finally { lock.current=false }
  }
  function navigate(path:string) { void act(async()=>{setFolder(path);setDirectory(null);setPreview(null);setInput('');setQuery('');setMatches(null);setDirectory(await listFiles(token,path,0,projectId))}) }
  function search(event:FormEvent) {
    event.preventDefault();const term=input.trim();if(!term)return
    void act(async()=>{setQuery(term);setMatches(null);setPreview(null);setMatches(await searchFiles(token,folder,term,projectId))})
  }
  function open(item:FileEntry) {
    if(item.kind==='directory'){navigate(item.path);return}
    void act(async()=>{setPreview(null);setPreview(await previewFile(token,item.path,projectId))})
  }
  function changePage(offset:number) {void act(async()=>{setDirectory(null);setPreview(null);setDirectory(await listFiles(token,folder,offset,projectId))})}
  async function copy(value:string,label:string) {
    if(busy||lock.current)return
    try{await navigator.clipboard.writeText(value);setNotice(`${label} copied.`);setError('')}
    catch{setError('Clipboard unavailable. Select and copy the text manually.');setNotice('')}
  }
  const runProposalStale=!!runProposal&&(!preview||preview.file.path!==runProposal.path||preview.truncated||preview.content!==runProposal.source)
  async function prepareRun(purpose:'python'|'test'='python'){
    if(!preview||preview.file.kind!=='file'||!preview.file.path.toLowerCase().endsWith('.py')||preview.truncated||runProposal)return
    await act(async()=>{setRunResult(null);setTestPreview(null);setRunApproved(false);setRunProposal(await proposePythonRun(token,preview,purpose))})
  }
  async function cancelRun(){
    if(!runProposal)return
    await act(async()=>{await cancelPythonRun(token,runProposal);setRunProposal(null);setRunApproved(false)})
  }
  async function approveRun(){
    if(!runProposal||!runApproved||runProposalStale)return
    setRunningPython(true)
    await act(async()=>{const result=await approvePythonRun(token,runProposal);setRunResult(result);setTestPreview(result.purpose==='test'?preview:null);setRunProposal(null);setRunApproved(false)})
    setRunningPython(false)
  }
  const items=query?matches?.items??[]:directory?.items??[]
  const parts=folder?folder.split('/'):[]
  return <section className="file-explorer" aria-label="Workspace File Explorer">
    <header className="fe-heading"><div><h1>{projectId?'Project Code Workspace':'Workspace File Explorer'}</h1><p>{projectId?'Browse files inside this project\'s isolated workspace.':'Browse approved text files in coding_workspace.'} Python draft saves and saved-file runs require separate explicit approval.</p></div><button disabled={busy} onClick={()=>navigate(folder)}>{directory||query?'Refresh folder':'Load folder'}</button></header>
    {error&&<p className="fe-error" role="alert">{error}</p>}{notice&&<p role="status">{notice}</p>}{busy&&<p role="status">Working…</p>}
    <nav className="fe-actions" aria-label="Folder breadcrumbs"><button disabled={busy} onClick={()=>navigate(projectId?'projects/'+projectId:'')}>{projectId?'Project workspace':'coding_workspace'}</button>{parts.map((part,i)=><button key={parts.slice(0,i+1).join('/')} disabled={busy} onClick={()=>navigate(parts.slice(0,i+1).join('/'))}>{part}</button>)}</nav>
    <div className="fe-grid">
      <div className="fe-panel"><h2>Files and folders</h2><div className="fe-actions"><button disabled={busy||!folder} onClick={()=>navigate(parts.slice(0,-1).join('/'))}>Up one folder</button></div>
      <form onSubmit={search} className="fe-form"><label>Search filenames<input value={input} maxLength={100} disabled={busy} onChange={e=>setInput(e.target.value)} placeholder="Name or extension"/></label><div className="fe-actions"><button type="submit" disabled={busy||!input.trim()}>Search</button><button type="button" disabled={busy} onClick={()=>navigate(folder)}>Clear</button></div></form>
      {query?<><h3>Matches for “{query}”</h3>{matches&&<p>{matches.items.length} matches shown · {matches.scanned} entries scanned{matches.truncated?' · Results limited; refine your search.':''}</p>}</>:directory?<p>{directory.total} visible entries · {directory.total?directory.offset+1:0}–{directory.offset+directory.items.length} shown</p>:<p>Click Load folder to browse.</p>}
      {items.length===0&&(query?matches!==null:directory!==null)&&<p>No matching visible entries.</p>}
      {items.map(item=><button className="fe-item" key={item.path} aria-pressed={preview?.file.path===item.path} disabled={busy} onClick={()=>open(item)}><strong>{item.kind==='directory'?'[Folder]':'[File]'} {item.name}</strong><small>{item.path}{item.size_bytes!==null?` · ${item.size_bytes.toLocaleString()} bytes`:''}</small></button>)}
      {!query&&directory&&<div className="fe-actions"><button disabled={busy||directory.offset===0} onClick={()=>changePage(Math.max(0,directory.offset-directory.limit))}>Previous</button><button disabled={busy||directory.offset+directory.items.length>=directory.total} onClick={()=>changePage(directory.offset+directory.limit)}>Next</button></div>}
      </div>
      <div className="fe-panel"><h2>File preview</h2>{preview?<><h3>{preview.file.name}</h3><p>{preview.file.path}</p><dl className="fe-meta"><dt>Size</dt><dd>{preview.file.size_bytes?.toLocaleString()} bytes</dd><dt>Modified</dt><dd>{displayTime(preview.file.modified_at)}</dd><dt>Access</dt><dd>Read-only</dd></dl><div className="fe-actions"><button disabled={busy} onClick={()=>void copy(preview.file.path,'Relative path')}>Copy path</button><button disabled={busy} onClick={()=>void copy(preview.content,'Preview text')}>Copy preview</button><button disabled={busy} onClick={()=>open(preview.file)}>Refresh preview</button></div>{preview.truncated&&<p role="status">Preview limited to the first {preview.preview_limit_bytes.toLocaleString()} bytes. Copy preview is not a full-file copy.</p>}<pre className="fe-code" tabIndex={0} aria-label="Read-only file contents">{preview.content||'(Empty file)'}</pre>
        {preview.file.path.toLowerCase().endsWith('.py')&&<section className="fe-run" aria-label="Approved Python execution"><h3>Run saved Python file</h3><p>Only the saved file shown in this preview can be proposed. Browser drafts and AI suggestions are never executed. Python runs with your local user permissions and is not sandboxed; run only code you have reviewed and trust. Execution times out after 30 seconds and captured output is capped at 12,000 bytes.</p>
          {!runProposal&&<button disabled={busy||preview.truncated||runningPython} onClick={()=>void prepareRun()}>Prepare run proposal</button>}
          <section aria-label="Dedicated test runner"><h4>Python Test Runner</h4><p>Select one saved Python test script (with its own unittest.main entry point). This runs the reviewed script, not automatic test discovery. Imported modules are not pinned. Results and repair suggestions are not proof of correctness.</p>{!runProposal&&<button disabled={busy||preview.truncated||runningPython} onClick={()=>void prepareRun('test')}>Prepare test run</button>}</section>
          {preview.truncated&&<p role="status">Refresh or choose a complete file smaller than the Explorer preview limit before proposing a run.</p>}
          {runProposal&&<div className="fe-run-review"><h4>Review exact saved version · {runProposal.purpose==='test'?'Test run':'Python run'}</h4><p>{runProposal.path} · SHA-256 {runProposal.sha256}</p><p>Preview SHA-256 {runProposal.preview_sha256} · interpreter source is the saved file shown below.</p>{runProposalStale&&<p className="fe-error" role="alert">The selected file or preview changed. Cancel this proposal and refresh the file.</p>}<pre className="fe-code" tabIndex={0} aria-label="Exact Python source proposed for execution">{runProposal.source||'(Empty file)'}</pre><label className="fe-run-approval"><input type="checkbox" checked={runApproved} disabled={busy||runProposalStale} onChange={e=>setRunApproved(e.target.checked)}/> I reviewed this exact saved version and approve running it once.</label><div className="fe-actions"><button disabled={busy||!runApproved||runProposalStale} onClick={()=>void approveRun()}>Approve and run</button><button disabled={busy} onClick={()=>void cancelRun()}>Cancel proposal</button></div><p>Nothing runs until you select the approval checkbox and press Approve and run. A running program cannot be stopped from this panel; the 30-second timeout will end it.</p></div>}
          {runningPython&&<p role="status">Running approved Python… No stop control is available while it runs; the timeout remains enforced.</p>}
          {runResult&&<section className="fe-run-result" aria-label="Python execution output"><h4>{runResult.purpose==='test'?'Test output':'Execution output'} · {runResult.status.replace('_',' ')}</h4><p>{runResult.path} · exit code {runResult.exit_code===null?'unavailable':runResult.exit_code} · {runResult.duration_seconds.toFixed(2)} seconds</p>{runResult.timed_out&&<p role="status">Execution exceeded 30 seconds and was stopped.</p>}{runResult.output_limited&&<p role="status">Output reached the 12,000 byte capture limit.</p>}{runResult.capture_incomplete&&<p role="status">Output capture did not finish completely.</p>}{runResult.purpose==='test'&&<div><p>Unittest-reported summary (not independently verified):</p>{runResult.test_summary?<p>{runResult.test_summary.total} tests · {runResult.test_summary.passed} passed · {runResult.test_summary.failed} failures · {runResult.test_summary.errors} errors · {runResult.test_summary.skipped} skipped · {runResult.test_summary.expected_failures} expected failures · {runResult.test_summary.unexpected_successes} unexpected successes{runResult.test_summary.total===0?' · No tests ran.':''}</p>:<p>Counts unavailable: no complete recognized unittest summary.</p>}<p>Repair is available for the same unchanged failed test script in the draft editor below.</p></div>}<button disabled={busy} onClick={()=>void copy(runResult.stdout+'\n'+runResult.stderr,'Execution output')}>Copy output</button><button disabled={busy} onClick={()=>{setRunResult(null);setTestPreview(null)}}>Clear results</button><h5>stdout</h5><pre className="fe-code" tabIndex={0}>{runResult.stdout||'(No stdout)'}</pre><h5>stderr</h5><pre className="fe-code" tabIndex={0}>{runResult.stderr||'(No stderr)'}</pre></section>}
        </section>}
        <InspectionPanel key={preview.file.path+preview.file.modified_at} token={token} preview={preview} busy={busy} run={act}/></>:<p>Select a supported text file to view its contents. Files are never executed here.</p>}<CodingDraftEditor repairResult={runResult?.purpose==='test'&&testPreview&&preview&&testPreview.file.path===preview.file.path&&testPreview.file.modified_at===preview.file.modified_at&&testPreview.content===preview.content&&!preview.truncated&&runResult.status==='failed'&&runResult.exit_code!==null?runResult:null} token={token} preview={preview} busy={busy} run={act} onSaved={async path=>{if(preview?.file.path===path){setPreview(null);setPreview(await previewFile(token,path,projectId))}}}/></div>
    </div>
  </section>
}

