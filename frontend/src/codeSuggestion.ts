import type { CodingDraft } from './codingDraft'
import { normalizeLines, utf8Bytes } from './codingDraft'
import type { FilePreview } from './explorer'

export const MAX_INSTRUCTION_CHARS = 2000
export const MAX_MODEL_INPUT_BYTES = 10000
export type CodeSuggestion = { path:string; suggestion:string; source_preview_sha256:string; draft_sha256:string; suggestion_sha256:string; input_bytes:number; suggestion_bytes:number }

async function digest(text:string) {
  return Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(text))),b=>b.toString(16).padStart(2,'0')).join('')
}

export async function suggestCodeChange(token:string, preview:FilePreview, draft:CodingDraft, instruction:string,executionId?:string):Promise<CodeSuggestion> {
  if(utf8Bytes(draft.text)>MAX_MODEL_INPUT_BYTES)throw new Error('For this local model, AI suggestions support drafts up to 10,000 UTF-8 bytes. The draft remains unchanged.')
  const requestHash=await digest(preview.content)
  const response=await fetch(executionId?'/api/explorer/tests/repair':'/api/explorer/suggest',{method:'POST',headers:{Authorization:`Bearer ${token}`,Accept:'application/json','Content-Type':'application/json'},body:JSON.stringify({path:draft.path,expected_preview_sha256:requestHash,modified_at:draft.modifiedAt,draft:draft.text,...(executionId?{execution_id:executionId}:{instruction})}),cache:'no-store',credentials:'omit',redirect:'error',signal:AbortSignal.timeout(240000)})
  if(!response.ok){const messages:Record<number,string>={401:'Authentication expired. Reconnect.',403:'This file path or type is not allowed.',404:'File not found. Refresh the preview.',409:'The selected file changed or the agent is busy. Refresh the file before trying again.',413:'The selected file exceeds the size limit.',422:'The instruction or generated Python suggestion is invalid.',502:'The local model could not generate a suggestion.',503:'The workspace is temporarily unavailable.'};throw new Error(messages[response.status]??`Suggestion request failed: HTTP ${response.status}.`)}
  const value:unknown=await response.json()
  if(!value||typeof value!=='object'||Array.isArray(value))throw new Error('Invalid suggestion response.')
  const result=value as Record<string,unknown>, text=result.suggestion
  if((executionId&&result.execution_id!==executionId)||typeof text!=='string'||!text.trim()||utf8Bytes(text)>65536||result.path!==draft.path||result.source_preview_sha256!==requestHash||result.draft_sha256!==await digest(draft.text)||result.suggestion_sha256!==await digest(text)||result.input_bytes!==utf8Bytes(draft.text)||result.suggestion_bytes!==utf8Bytes(text))throw new Error('Suggestion response did not match the selected draft. No changes were applied.')
  return {...result,suggestion:normalizeLines(text)} as CodeSuggestion
}
