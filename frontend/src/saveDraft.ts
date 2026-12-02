import type { CodingDraft } from './codingDraft'
export type SaveProposal = {id:string;path:string;original:string;proposed:string;original_sha256:string;proposed_sha256:string;expires_in_seconds:number;line_endings:'LF'|'CRLF';bom:boolean}
export type Saved = {id:string;path:string;status:'saved';sha256:string;backup_id:string}
const encoder=new TextEncoder()
async function hash(text:string,bom=false){return Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',encoder.encode((bom?'\uFEFF':'')+text))),b=>b.toString(16).padStart(2,'0')).join('')}
async function post(token:string,endpoint:string,body:object):Promise<Record<string,unknown>>{
  const response=await fetch(`/api/explorer/save/${endpoint}`,{method:'POST',headers:{Authorization:`Bearer ${token}`,Accept:'application/json','Content-Type':'application/json'},body:JSON.stringify(body),cache:'no-store',credentials:'omit',redirect:'error',signal:AbortSignal.timeout(30000)})
  if(!response.ok){const messages:Record<number,string>={401:'Authentication expired. Reconnect.',403:'File path or type denied.',404:'File not found.',409:'Proposal expired, file changed, or agent busy. Refresh and check the saved file before retrying.',422:'Invalid draft, unchanged source, unsupported encoding or Python syntax error.',503:'Filesystem unavailable.'};throw new Error(messages[response.status]??`Save request failed: HTTP ${response.status}.`)}
  const value:unknown=await response.json()
  if(!value||typeof value!=='object'||Array.isArray(value))throw new Error('Invalid save response.')
  return value as Record<string,unknown>
}
export async function proposeSave(token:string,draft:CodingDraft):Promise<SaveProposal>{
  const o=await post(token,'propose',{path:draft.path,expected_preview_sha256:await hash(draft.originalPreview),modified_at:draft.modifiedAt,draft:draft.text})
  if(typeof o.id!=='string'||!/^[0-9a-f]{32}$/.test(o.id)||o.path!==draft.path||o.original!==draft.original||o.proposed!==draft.text||o.expires_in_seconds!==600||(o.line_endings!=='LF'&&o.line_endings!=='CRLF')||typeof o.bom!=='boolean')throw new Error('Save proposal mismatch.')
  if(o.original_sha256!==await hash(draft.originalPreview,o.bom)||o.proposed_sha256!==await hash(o.line_endings==='CRLF'?draft.text.replace(/\n/g,'\r\n'):draft.text,o.bom))throw new Error('Save proposal hash mismatch.')
  return o as SaveProposal
}
export async function applySave(token:string,p:SaveProposal):Promise<Saved>{
  const o=await post(token,'apply',{id:p.id,expected_proposed_sha256:p.proposed_sha256,confirmed:true})
  if(o.id!==p.id||o.path!==p.path||o.status!=='saved'||o.sha256!==p.proposed_sha256||typeof o.backup_id!=='string'||!/^approved-save-[a-zA-Z0-9_-]+$/.test(o.backup_id))throw new Error('Save result could not be verified. Reload file before retrying.')
  return o as Saved
}
export async function cancelSave(token:string,p:SaveProposal){const o=await post(token,'cancel',{id:p.id});if(o.id!==p.id||o.status!=='cancelled')throw new Error('Cancel response mismatch.')}
