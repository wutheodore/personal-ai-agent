import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { listProjects } from './conversations'
import type { Project } from './conversations'
import { listDocuments, uploadDocument, getDocument, searchDocuments, archiveDocument, validateFile, LIST_LIMIT, SEARCH_LIMIT } from './documents'
import type { DocumentInfo, Match, Preview } from './documents'
import './knowledge.css'

type Props={token:string;busy:boolean;run:(action:()=>Promise<void>)=>Promise<void>;initialProjectId?:string;onProjectChange?:(id:string)=>void}
const errorText=(e:unknown)=>e instanceof Error?e.message:'Knowledge request failed.'
const unique=<T,>(items:T[],key:(item:T)=>string)=>Array.from(new Map(items.map(item=>[key(item),item])).values())
export default function KnowledgeLibrary({token,busy,run,initialProjectId='',onProjectChange=()=>undefined}:Props) {
  const [projects,setProjects]=useState<Project[]>([])
  const [project,setProject]=useState(initialProjectId)
  const [archived,setArchived]=useState(false)
  const [docs,setDocs]=useState<DocumentInfo[]>([])
  const [preview,setPreview]=useState<Preview|null>(null)
  const [matches,setMatches]=useState<Match[]>([])
  const [input,setInput]=useState('')
  const [query,setQuery]=useState('')
  const [file,setFile]=useState<File|null>(null)
  const [loading,setLoading]=useState(true)
  const [error,setError]=useState('')
  const [notice,setNotice]=useState('')
  const [more,setMore]=useState(false)
  const [searchMore,setSearchMore]=useState(false)
  const fileInput=useRef<HTMLInputElement>(null)
  const locked=useRef(false)
  const listOffset=useRef(0)
  const searchOffset=useRef(0)
  const disabled=busy||loading
  useEffect(()=>{
    const controller=new AbortController()
    listProjects(token,AbortSignal.any([controller.signal,AbortSignal.timeout(20000)])).then(items=>{if(!controller.signal.aborted)setProjects(items)}).catch(e=>{if(!controller.signal.aborted)setError(errorText(e))}).finally(()=>{if(!controller.signal.aborted)setLoading(false)})
    return ()=>controller.abort()
  },[token])
  async function act(action:()=>Promise<void>){
    if(disabled||locked.current)return
    locked.current=true
    try { await run(async()=>{setError('');setNotice('');try{await action()}catch(e){setError(errorText(e))}}) } finally {locked.current=false}
  }
  function clearFile(){setFile(null);if(fileInput.current)fileInput.current.value=''}
  function clearSearch(){setInput('');setQuery('');setMatches([]);setSearchMore(false);searchOffset.current=0}
  function clearList(){setDocs([]);setMore(false);listOffset.current=0}
  async function load(id:string,filter:boolean){const items=await listDocuments(token,id,filter);setDocs(items);listOffset.current=items.length;setMore(items.length===LIST_LIMIT)}
  function selectProject(id:string){if(id!==project&&file&&!window.confirm('Discard the selected upload before changing projects?'))return;onProjectChange(id);void act(async()=>{setProject(id);setArchived(false);clearList();clearSearch();clearFile();setPreview(null);if(id)await load(id,false)})}
  function changeFilter(filter:boolean){void act(async()=>{setArchived(filter);clearList();clearSearch();setPreview(null);clearFile();await load(project,filter)})}
  function refresh(){void act(async()=>{const items=await listProjects(token);setProjects(items);clearList();clearSearch();setPreview(null);clearFile();if(project&&items.some(p=>p.id===project))await load(project,archived);else setProject('');setNotice('Library refreshed.')})}
  function upload(event:FormEvent){event.preventDefault();if(!file||!project||archived)return;void act(async()=>{validateFile(file);const item=await uploadDocument(token,project,file);clearFile();clearList();clearSearch();setPreview(null);setNotice(`Uploaded ${item.filename}.`);await load(project,false);setPreview(await getDocument(token,project,item.id))})}
  function search(event:FormEvent){event.preventDefault();if(!project||archived||!input.trim())return;void act(async()=>{const term=input.trim();setPreview(null);setQuery(term);setMatches([]);setSearchMore(false);searchOffset.current=0;const items=await searchDocuments(token,project,term);setMatches(items);searchOffset.current=items.length;setSearchMore(items.length===SEARCH_LIMIT)})}
  function open(id:string){void act(async()=>{setPreview(null);setPreview(await getDocument(token,project,id))})}
  function moreDocs(){void act(async()=>{const items=await listDocuments(token,project,archived,listOffset.current);listOffset.current+=items.length;setDocs(old=>unique([...old,...items],d=>d.id));setMore(items.length===LIST_LIMIT)})}
  function moreMatches(){void act(async()=>{const items=await searchDocuments(token,project,query,searchOffset.current);searchOffset.current+=items.length;setMatches(old=>unique([...old,...items],m=>`${m.document_id}:${m.chunk_number}`));setSearchMore(items.length===SEARCH_LIMIT)})}
  function moreChunks(){if(!preview)return;void act(async()=>{const next=await getDocument(token,project,preview.document.id,preview.chunks.length);setPreview({document:next.document,chunks:[...preview.chunks,...next.chunks]})})}
  function toggleArchive(){if(!preview)return;const d=preview.document;if(!window.confirm(`${d.archived?'Restore':'Archive'} ${d.filename}? Saved text will be retained.`))return;void act(async()=>{await archiveDocument(token,project,d.id,!d.archived);setPreview(null);clearList();clearSearch();setNotice(d.archived?'Document restored.':'Document archived.');await load(project,archived)})}
  return <section className="knowledge-library" aria-label="Knowledge Library">
    <header className="kl-heading"><div><h1>Knowledge Library</h1><p>Upload and inspect documents in a project. Ask about them using /projectrag in Workspace.</p></div><button disabled={disabled} onClick={refresh}>Refresh library</button></header>
    {error&&<p className="kl-error" role="alert">{error} Refresh the library before retrying an uncertain upload or archive request.</p>}
    {notice&&<p role="status">{notice}</p>}{disabled&&<p role="status">Working…</p>}
    <label className="kl-field">Project<select value={project} onChange={e=>selectProject(e.target.value)} disabled={disabled}><option value="">Choose a project</option>{projects.map(p=><option value={p.id} key={p.id}>{p.title}</option>)}</select></label>{initialProjectId&&project!==initialProjectId&&<p role="status">The Projects overview has selected another project. <button type="button" className="secondary" disabled={disabled} onClick={()=>selectProject(initialProjectId)}>Use that project</button></p>}
    {!project?<p>Choose an existing project. Create projects in Workspace if needed.</p>:<div className="kl-grid">
      <div className="kl-panel"><h2>Documents</h2><div className="kl-actions"><button disabled={disabled} aria-pressed={!archived} onClick={()=>changeFilter(false)}>Active</button><button disabled={disabled} aria-pressed={archived} onClick={()=>changeFilter(true)}>Archived</button></div>
      {!archived&&<><form className="kl-form" onSubmit={upload}><label className="kl-field">Choose document<input ref={fileInput} type="file" accept=".pdf,.docx,.pptx,.txt,.md,.csv,.json,.py" disabled={disabled} onChange={e=>{setFile(e.target.files?.[0]??null);setError('')}}/></label><small>PDF/Word/PowerPoint ≤ 5 MiB. Text ≤ 100,000 bytes. One file at a time. Only extracted text is saved.</small><button disabled={disabled||!file} type="submit">Upload document</button></form>
      <form className="kl-form" onSubmit={search}><label className="kl-field">Search document text<input value={input} maxLength={100} disabled={disabled} onChange={e=>setInput(e.target.value)} placeholder="Keyword or identifier"/></label><div className="kl-actions"><button type="submit" disabled={disabled||!input.trim()}>Search</button><button type="button" disabled={disabled} onClick={clearSearch}>Clear</button></div></form></>}
      {query?<><h3>Matches for “{query}”</h3>{matches.length===0&&<p>No matching excerpts loaded.</p>}{matches.map(m=><button className="kl-item" key={`${m.document_id}:${m.chunk_number}`} disabled={disabled} onClick={()=>open(m.document_id)}><strong>{m.filename}</strong><small>{m.section} · chunk {m.chunk_number}</small><span className="kl-excerpt">{m.content}</span></button>)}{searchMore&&<button disabled={disabled} onClick={moreMatches}>More matches</button>}</>:<>{docs.length===0&&<p>No documents loaded.</p>}{docs.map(d=><button key={d.id} className="kl-item" aria-pressed={preview?.document.id===d.id} disabled={disabled} onClick={()=>open(d.id)}><strong>{d.filename}</strong><small>{d.chunk_count} chunks · {d.byte_count.toLocaleString()} bytes</small></button>)}{more&&<button disabled={disabled} onClick={moreDocs}>More documents</button>}</>}
      </div>
      <div className="kl-panel"><h2>Extracted text preview</h2>{preview?<><div className="kl-heading"><div><h3>{preview.document.filename}</h3><small>{preview.document.archived?'Archived':'Active'} · {preview.document.char_count.toLocaleString()} characters</small></div><button disabled={disabled} onClick={toggleArchive}>{preview.document.archived?'Restore':'Archive'}</button></div><p>Showing {preview.chunks.length} of {preview.document.chunk_count} chunks</p>{preview.chunks.map(c=><article className="kl-chunk" key={c.chunk_number}><strong>{c.section} · chunk {c.chunk_number}</strong><pre>{c.content}</pre></article>)}{preview.chunks.length<preview.document.chunk_count&&<button disabled={disabled} onClick={moreChunks}>Load more chunks</button>}</>:<p>Select a document or search result to read its extracted text.</p>}</div>
    </div>}
  </section>
}
