export const MAX_DRAFT_BYTES = 65536
export type DraftSource = {file:{path:string;kind:'file'|'directory';modified_at:string};content:string;truncated:boolean}
export type CodingDraft = {path:string;modifiedAt:string;original:string;originalPreview:string;text:string;normalizedLineEndings:boolean}
export const utf8Bytes = (text:string) => new TextEncoder().encode(text).length
export const normalizeLines = (text:string) => text.replace(/\r\n?/g,'\n')
export const isDirty = (draft:CodingDraft) => draft.text !== draft.original
export function startDraft(source:DraftSource):CodingDraft {
  if(source.file.kind!=='file'||!source.file.path||source.truncated) throw new Error('A complete text file preview is required to start a draft.')
  if(utf8Bytes(source.content)>MAX_DRAFT_BYTES) throw new Error('File exceeds the draft size limit.')
  const original=normalizeLines(source.content)
  return {path:source.file.path,modifiedAt:source.file.modified_at,original,originalPreview:source.content,text:original,normalizedLineEndings:original!==source.content}
}
export function updateDraft(draft:CodingDraft,text:string):CodingDraft {
  const next=normalizeLines(text)
  if(utf8Bytes(next)>MAX_DRAFT_BYTES) throw new Error('Draft exceeds 65,536 UTF-8 bytes. The previous text was retained.')
  return {...draft,text:next}
}
export function resetDraft(draft:CodingDraft):CodingDraft { return {...draft,text:draft.original} }
export function lineCount(text:string):number { return text.length?text.split('\n').length:0 }
