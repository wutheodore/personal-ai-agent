export type DocumentInfo = { id:string; project_id:string; filename:string; byte_count:number; char_count:number; chunk_count:number; created_at:string; updated_at:string; archived:boolean }
export type Chunk = { chunk_number:number; section:string; content:string }
export type Match = Chunk & { document_id:string; filename:string }
export type Preview = { document:DocumentInfo; chunks:Chunk[] }
function obj(v:unknown):Record<string,unknown> { if (!v || typeof v !== 'object' || Array.isArray(v)) throw new Error('Invalid document response.'); return v as Record<string,unknown> }
function str(v:unknown):string { if(typeof v !== 'string') throw new Error('Invalid document text.'); return v }
function num(v:unknown):number { if(typeof v !== 'number' || !Number.isSafeInteger(v) || v<0) throw new Error('Invalid document number.'); return v }
function uuid(v:unknown):string { const id=str(v); if(!/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/.test(id)) throw new Error('Invalid ID.'); return id }
function document(v:unknown,project:string):DocumentInfo { const o=obj(v); if(o.project_id!==project || typeof o.archived!=='boolean') throw new Error('Document scope mismatch.'); return { id:uuid(o.id), project_id:project, filename:str(o.filename), byte_count:num(o.byte_count), char_count:num(o.char_count), chunk_count:num(o.chunk_count), created_at:str(o.created_at), updated_at:str(o.updated_at), archived:o.archived } }
function chunk(v:unknown):Chunk { const o=obj(v); const n=num(o.chunk_number); if(n===0) throw new Error('Invalid chunk number.'); return {chunk_number:n,section:str(o.section),content:str(o.content)} }
function array(v:unknown,max:number):unknown[] { if(!Array.isArray(v)||v.length>max) throw new Error('Invalid document list.'); return v }
const base=(project:string)=>`/api/projects/${uuid(project)}/documents`
export const LIST_LIMIT=25, CHUNK_LIMIT=20, SEARCH_LIMIT=20
async function request(token:string,path:string,method='GET',body?:BodyInit,contentType?:string,timeout=20000):Promise<unknown> {
  const response=await fetch(path,{method,headers:{Authorization:`Bearer ${token}`,Accept:'application/json',...(contentType?{'Content-Type':contentType}:{})},body,cache:'no-store',credentials:'omit',redirect:'error',signal:AbortSignal.timeout(timeout)})
  if(!response.ok) {
    const messages:Record<number,string>={401:'Authentication expired. Reconnect to the API.',404:'Project or document not found.',409:'Duplicate document or storage limit reached.',413:'Upload or extraction limit exceeded.',415:'Unsupported document format.',422:'Invalid filename, query or document. Encrypted or textless files are not supported.',503:'Document service busy or unavailable. Refresh before retrying.'}
    throw new Error(messages[response.status]??`Document request failed: HTTP ${response.status}.`)
  }
  return response.json()
}
export function validateFile(file:Pick<File,'name'|'size'>) {
  const ext=file.name.toLowerCase().split('.').pop()??''
  const binary=['pdf','docx','pptx'].includes(ext)
  if(!binary&&!['txt','md','csv','json','py'].includes(ext)) throw new Error('Unsupported file type.')
  if(!file.name.includes('.')||file.name.length>180||/[\\/:<>|?*"]/.test(file.name)||Array.from(file.name).some(c=>c.charCodeAt(0)<32||c.charCodeAt(0)===127)) throw new Error('Invalid filename.')
  if(file.size<=0||file.size>(binary?5*1024*1024:100000)) throw new Error('File is empty or exceeds the upload size limit.')
}
export async function listDocuments(token:string,project:string,archived:boolean,offset=0) {
  const o=obj(await request(token,`${base(project)}?archived=${archived}&limit=${LIST_LIMIT}&offset=${offset}`))
  return array(o.items,LIST_LIMIT).map(v=>{const d=document(v,project); if(d.archived!==archived) throw new Error('Archive filter mismatch.'); return d})
}
export async function uploadDocument(token:string,project:string,file:File) {
  validateFile(file)
  const d=document(await request(token,`${base(project)}?filename=${encodeURIComponent(file.name)}`,'POST',file,'application/octet-stream',90000),project)
  if(d.archived) throw new Error('Unexpected upload state.')
  return d
}
export async function getDocument(token:string,project:string,id:string,offset=0):Promise<Preview> {
  const o=obj(await request(token,`${base(project)}/${uuid(id)}?limit=${CHUNK_LIMIT}&offset=${offset}`)); const d=document(o.document,project)
  if(d.id!==id) throw new Error('Document ID mismatch.')
  const chunks=array(o.chunks,CHUNK_LIMIT).map(chunk)
  if(chunks.some((c,i)=>c.chunk_number!==offset+i+1||c.chunk_number>d.chunk_count)) throw new Error('Unexpected chunk sequence.')
  return {document:d,chunks}
}
export async function searchDocuments(token:string,project:string,query:string,offset=0):Promise<Match[]> {
  const term=query.trim(); if(!term||term.length>100) throw new Error('Enter 1–100 search characters.')
  const o=obj(await request(token,`${base(project)}/search`,'POST',JSON.stringify({query:term,limit:SEARCH_LIMIT,offset}),'application/json'))
  return array(o.items,SEARCH_LIMIT).map(v=>{const m=obj(v); return {...chunk(m),document_id:uuid(m.document_id),filename:str(m.filename)}})
}
export async function archiveDocument(token:string,project:string,id:string,archived:boolean) {
  const d=document(await request(token,`${base(project)}/${uuid(id)}/archive`,'PATCH',JSON.stringify({archived}),'application/json'),project)
  if(d.id!==id||d.archived!==archived) throw new Error('Archive response mismatch.')
  return d
}
