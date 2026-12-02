import { useEffect, useRef, useState } from 'react'
import type { FilePreview, PythonRunResult } from './explorer'
import { MAX_DRAFT_BYTES, isDirty, lineCount, resetDraft, startDraft, updateDraft, utf8Bytes } from './codingDraft'
import type { CodingDraft } from './codingDraft'
import { proposeSave, applySave, cancelSave } from './saveDraft'
import type { SaveProposal } from './saveDraft'
import { suggestCodeChange, MAX_INSTRUCTION_CHARS } from './codeSuggestion'
import type { CodeSuggestion } from './codeSuggestion'
import { diffLines } from './codingDiff'
import './codingDraft.css'

async function hashDraft(text:string){return Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(text))),b=>b.toString(16).padStart(2,'0')).join('')}
type Props={repairResult?:PythonRunResult|null;token:string;preview:FilePreview|null;busy:boolean;run:(action:()=>Promise<void>)=>Promise<void>;onSaved:(path:string)=>Promise<void>}
export default function CodingDraftEditor({token,preview,busy,run,onSaved,repairResult}:Props) {
  const [draft,setDraft]=useState<CodingDraft|null>(null)
  const [message,setMessage]=useState('')
  const [error,setError]=useState('')
  const [proposal,setProposal]=useState<SaveProposal|null>(null)
  const [approved,setApproved]=useState(false)
  const [instruction,setInstruction]=useState('')
  const [suggestion,setSuggestion]=useState<{value:CodeSuggestion;base:CodingDraft;restore:boolean;executionId?:string}|null>(null)
  const lock=useRef(false)
  const dirty=draft!==null&&isDirty(draft)
  useEffect(()=>{
    if(!dirty)return
    function protect(event:BeforeUnloadEvent){event.preventDefault();event.returnValue=''}
    window.addEventListener('beforeunload',protect)
    return ()=>window.removeEventListener('beforeunload',protect)
  },[dirty])
  function openDraft(){
    if(suggestion)return
    if(!preview||busy||dirty||proposal)return
    try{setDraft(startDraft(preview));setError('');setMessage('Draft opened. Original file is unchanged.')}
    catch(e){setError(e instanceof Error?e.message:'Could not open draft.');setMessage('')}
  }
  function edit(text:string){
    if(!draft||busy||proposal||suggestion)return
    try{setDraft(updateDraft(draft,text));setError('');setMessage('')}
    catch(e){setError(e instanceof Error?e.message:'Could not edit draft.');setMessage('')}
  }
  function reset(){
    if(!draft||busy||proposal)return
    if(dirty&&!window.confirm('Reset all draft changes to the original preview?'))return
    setDraft(resetDraft(draft));setError('');setMessage('Draft reset. No disk changes.')
  }
  function close(){
    if(busy||proposal||suggestion)return
    if(dirty&&!window.confirm('Discard this unsaved draft?'))return
    setDraft(null);setMessage('Draft closed. No disk changes.');setError('')
  }
  async function copy(){
    if(!draft||busy)return
    try{await navigator.clipboard.writeText(draft.text);setMessage('Draft text copied.');setError('')}
    catch{setError('Clipboard unavailable. Select and copy the draft manually.');setMessage('')}
  }
  const different=draft&&preview&&draft.path!==preview.file.path
  const changed=draft&&preview&&draft.path===preview.file.path&&(draft.modifiedAt!==preview.file.modified_at||preview.truncated||draft.originalPreview!==preview.content)
  const canPropose=!!draft&&dirty&&!!preview&&!different&&!changed&&!preview.truncated&&draft.path.toLowerCase().endsWith('.py')&&!proposal&&!suggestion
  const suggestionInput=draft?.text??''
  const suggestionStale=!!suggestion&&(!preview||preview.file.path!==suggestion.value.path||preview.file.modified_at!==suggestion.base.modifiedAt||preview.content!==suggestion.base.originalPreview||suggestionInput!==suggestion.base.text||(suggestion.executionId!==undefined&&repairResult?.id!==suggestion.executionId))
  async function generateSuggestion(repair=false){
    if(!preview||preview.file.kind!=='file'||!preview.file.path.toLowerCase().endsWith('.py')||preview.truncated||busy||proposal||suggestion||(!repair&&!instruction.trim())||(repair&&(!repairResult||dirty)))return
    const restore=draft===null
    let base:CodingDraft
    try{base=draft??startDraft(preview)}catch(e){setError(e instanceof Error?e.message:'Could not prepare the draft.');return}
    if(base.path!==preview.file.path||base.modifiedAt!==preview.file.modified_at||base.originalPreview!==preview.content){setError('The selected preview changed. Refresh it before generating a suggestion.');return}
    void operation(async()=>{
      if(restore)setDraft(base)
      const executionId=repair?repairResult?.id:undefined
      const value=await suggestCodeChange(token,preview,base,instruction,executionId)
      if(value.path!==base.path||value.draft_sha256!==await hashDraft(base.text))throw new Error('The response no longer matches this draft. No changes were applied.')
      setSuggestion({value,base,restore,executionId});setMessage('Suggestion ready. Review the diff, then accept it into the browser draft or reject it. No disk changes.')
    })
  }
  async function acceptSuggestion(){
    if(!suggestion||suggestionStale||busy||proposal)return
    try{setDraft(updateDraft(suggestion.base,suggestion.value.suggestion));setSuggestion(null);setError('');setMessage('Suggestion accepted into the browser draft. The file is unchanged; use the existing save proposal and approval steps when ready.')}
    catch(e){setError(e instanceof Error?e.message:'Suggestion exceeds the draft limit.');setMessage('')}
  }
  function rejectSuggestion(){if(!suggestion||busy)return;setSuggestion(null);if(suggestion.restore)setDraft(null);setError('');setMessage('Suggestion rejected. The draft was not changed.')}
  async function operation(fn:()=>Promise<void>){
    if(busy||lock.current)return
    lock.current=true
    try{await run(async()=>{setError('');setMessage('');try{await fn()}catch(e){setError(e instanceof Error?e.message:'Save request failed. Reload and verify the file.')}})}
    finally{lock.current=false}
  }
  function requestProposal(){if(!draft||!canPropose)return;void operation(async()=>{setProposal(await proposeSave(token,draft));setApproved(false);setMessage('Proposal created. No disk changes. Review both versions below.')})}
  function cancel(){if(!proposal)return;void operation(async()=>{await cancelSave(token,proposal);setProposal(null);setApproved(false);setMessage('Proposal cancelled. Draft retained; verify disk if a previous save result was uncertain.')})}
  function apply(){if(!proposal||!approved||different||changed||!preview)return;void operation(async()=>{
    try{const result=await applySave(token,proposal);setProposal(null);setApproved(false);setDraft(null);setMessage(`Saved ${result.path}. Original bytes backed up in backups/${result.backup_id}/original.py.`);try{await onSaved(result.path)}catch{setError('Save succeeded; reload the file to refresh its preview.')}}
    catch(e){setApproved(false);throw new Error((e instanceof Error?e.message:'Save failed.')+' Do not retry blindly. Check the actual saved file; cancel the old proposal before creating another.',{cause:e})}
  })}
  return <section className="cd-panel" aria-label="Coding draft editor">
    <h3>Coding draft editor</h3>
    <p>Drafts are in browser memory until explicitly approved. Existing Python files only; no execution. Copy your draft before leaving Explorer; navigation away, refresh or closing the tab can lose it. Only complete text previews can start a draft.</p>
    <div className="fe-actions"><button disabled={busy||!preview||preview.truncated||dirty||!!proposal} onClick={openDraft}>{draft?'Open selected file as draft':'Start draft from selected file'}</button></div>
    {preview?.truncated&&<p>Truncated previews cannot be opened as drafts.</p>}
    {error&&<p className="fe-error" role="alert">{error}</p>}{message&&<p role="status">{message}</p>}
    {preview?.file.kind==='file'&&preview.file.path.toLowerCase().endsWith('.py')&&<section className="cd-ai" aria-label="AI code suggestion">
      <h4>Optional AI code suggestion</h4>{repairResult&&<div className="cd-suggestion"><h4>AI Repair Assistant</h4><p>Use the most recent failed run for this unchanged test script. Review its output before sending up to 2,400 UTF-8 bytes of logs to your local model. Do not send secrets. Repairs are suggestions only; review tests and expected assertions carefully.</p><button disabled={busy||dirty||!!proposal||!!suggestion||preview.truncated||!!different||!!changed} onClick={()=>void generateSuggestion(true)}>Analyze failure and suggest repair</button>{dirty&&<p>Reset or discard unrelated unsaved edits before repairing the tested version.</p>}</div>}<p>Uses the selected complete Python preview and your current browser draft (up to 10,000 UTF-8 bytes for the local model). The local model returns a suggestion only; it does not save, execute or add the code to chat history.</p>
      <label className="cd-label">What should the code change do?<textarea value={instruction} maxLength={MAX_INSTRUCTION_CHARS} disabled={busy||!!proposal||!!suggestion||preview.truncated} onChange={e=>setInstruction(e.target.value)} placeholder="Describe one specific change" /></label>
      <p>{instruction.length.toLocaleString()} / {MAX_INSTRUCTION_CHARS.toLocaleString()} characters</p>
      <button disabled={busy||!!proposal||!!suggestion||preview.truncated||!instruction.trim()} onClick={()=>void generateSuggestion()}>Generate AI draft suggestion</button>
      {suggestion&&<div className="cd-suggestion"><h4>Review AI suggestion</h4><p>Input draft compared with suggestion · {suggestion.value.suggestion_bytes.toLocaleString()} UTF-8 bytes</p>{suggestionStale&&<p className="fe-error" role="alert">The selected file or draft changed. Reject this suggestion and refresh before generating another.</p>}
        <div className="cd-diff" role="list" aria-label="Line-by-line code diff">{diffLines(suggestion.base.text,suggestion.value.suggestion).map((row,index)=><div className={`cd-diff-row cd-${row.kind}`} role="listitem" key={`${index}-${row.kind}`}><span aria-hidden="true">{row.kind==='added'?'+':row.kind==='removed'?'−':' '}</span><pre>{row.text||' '}</pre></div>)}</div>
        <details><summary>Full input draft</summary><pre className="fe-code" tabIndex={0}>{suggestion.base.text||'(Empty file)'}</pre></details><details><summary>Full AI suggestion</summary><pre className="fe-code" tabIndex={0}>{suggestion.value.suggestion||'(Empty file)'}</pre></details>
        <div className="fe-actions"><button disabled={busy||suggestionStale||!!proposal} onClick={()=>void acceptSuggestion()}>Accept into browser draft</button><button disabled={busy} onClick={rejectSuggestion}>Reject suggestion</button></div><p>Accepting changes only the browser draft. It does not write to disk. The existing proposal and explicit save approval are still required.</p>
      </div>}
    </section>}
    {draft&&<><div className="cd-header"><strong>{draft.path}</strong><span role="status">{dirty?'Unsaved changes':'Unchanged draft'}</span></div>
      {different&&<p role="status">A different file is selected. This draft still belongs to {draft.path}. Reset or discard the draft before replacing it.</p>}
      {changed&&<p role="status">The selected file preview differs from the draft baseline. Copy or discard this draft before opening a fresh one.</p>}
      <p>Draft uses LF line endings.{draft.normalizedLineEndings?' The preview’s original line endings were normalized.':''}</p>
      <label className="cd-label">Editable source<textarea className="cd-textarea" value={draft.text} disabled={busy||!!proposal||!!suggestion} spellCheck={false} autoCapitalize="off" autoCorrect="off" onChange={e=>edit(e.target.value)}/></label>
      <p>{lineCount(draft.text).toLocaleString()} lines · {utf8Bytes(draft.text).toLocaleString()} / {MAX_DRAFT_BYTES.toLocaleString()} UTF-8 bytes</p>
      <div className="fe-actions"><button disabled={busy} onClick={()=>void copy()}>Copy draft</button><button disabled={busy||!dirty||!!proposal} onClick={reset}>Reset draft</button><button disabled={busy||!!proposal} onClick={close}>Discard draft</button></div>
      <details className="cd-original"><summary>Original preview (LF-normalized)</summary><pre className="fe-code" tabIndex={0}>{draft.original||'(Empty file)'}</pre></details>
      <div className="fe-actions"><button disabled={busy||!canPropose} onClick={requestProposal}>Prepare save proposal</button></div>
      {!draft.path.toLowerCase().endsWith('.py')&&<p>Approved saving is currently available only for existing Python files.</p>}
      {proposal&&<section className="cd-panel" aria-label="Review save proposal"><h3>Review save proposal</h3><p>{proposal.path} · expires in 10 minutes from creation · {proposal.line_endings}{proposal.bom?' · UTF-8 BOM':''}</p><p>Original SHA-256: <code>{proposal.original_sha256}</code></p><p>Proposed SHA-256: <code>{proposal.proposed_sha256}</code></p><h4>Original source</h4><pre className="fe-code" tabIndex={0}>{proposal.original||'(Empty file)'}</pre><h4>Proposed source</h4><pre className="fe-code" tabIndex={0}>{proposal.proposed||'(Empty file)'}</pre><label><input type="checkbox" checked={approved} disabled={busy} onChange={e=>setApproved(e.target.checked)}/> I reviewed both versions and authorize replacing this file.</label><div className="fe-actions"><button disabled={busy||!approved||!!different||!!changed||!preview} onClick={apply}>Approve and save</button><button disabled={busy} onClick={cancel}>Cancel proposal</button></div><p>Saving creates an exact-byte backup. It does not run the file.</p></section>}
      <p>AI inspection above still analyzes the saved file preview, not this draft.</p>
    </>}
  </section>
}
