"""Authenticated project document library endpoints."""
import sqlite3
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool
from app.api.conversation_routes import no_cache
from app.workspace.conversation_store import ConversationStore, ProjectNotFound
from app.workspace import project_documents as docs

router = APIRouter(prefix='/api/projects/{project_id}/documents', tags=['Project documents'], dependencies=[Depends(no_cache)])
store = ConversationStore()

class SearchRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, str_strip_whitespace=True)
    query: str = Field(min_length=1, max_length=100)
    limit: int = Field(default=20, ge=1, le=50)
    offset: int = Field(default=0, ge=0, le=100000)

class ArchiveRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    archived: bool


def execute(function, *args):
    try:
        return function(store, *args)
    except (ProjectNotFound, docs.DocumentNotFound):
        raise HTTPException(404, 'Project or document not found.') from None
    except docs.DocumentConflict:
        raise HTTPException(409, 'Duplicate document or document limit reached.') from None
    except (docs.DocumentTooLarge, docs.ExtractionLimit):
        raise HTTPException(413, 'Document exceeds upload or extraction limits.') from None
    except docs.ExtractionUnavailable:
        raise HTTPException(503, 'Document extraction unavailable, busy or timed out.') from None
    except docs.UnsupportedDocument:
        raise HTTPException(415, 'Unsupported document type.') from None
    except ValueError:
        raise HTTPException(422, 'Invalid, encrypted, textless document, filename or query.') from None
    except sqlite3.Error:
        raise HTTPException(503, 'Document database unavailable.') from None


@router.post('', status_code=201)
async def upload_document(project_id: UUID, request: Request, filename: str = Query(min_length=1, max_length=180)):
    if request.headers.get('content-type', '').split(';', 1)[0].strip().lower() != 'application/octet-stream':
        raise HTTPException(415, 'Use application/octet-stream.')
    try:
        limit = docs.upload_limit(filename)
    except docs.UnsupportedDocument:
        raise HTTPException(415, 'Unsupported document type.') from None
    except ValueError:
        raise HTTPException(422, 'Invalid filename.') from None
    # Enforce the limit on received bytes even without Content-Length.
    declared = request.headers.get('content-length')
    if declared is not None:
        try:
            length = int(declared)
        except ValueError:
            raise HTTPException(400, 'Invalid Content-Length.') from None
        if length < 0:
            raise HTTPException(400, 'Invalid Content-Length.')
        if length > limit:
            raise HTTPException(413, 'Document exceeds upload limit.')
    body = bytearray()
    async for piece in request.stream():
        if len(body) + len(piece) > limit:
            raise HTTPException(413, 'Document exceeds upload limit.')
        body.extend(piece)
    return await run_in_threadpool(execute, docs.upload, str(project_id), filename, bytes(body))


@router.get('')
def list_documents(project_id: UUID, archived: bool = False, limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0, le=100000)):
    return {'items': execute(docs.list_documents, str(project_id), archived, limit, offset), 'limit': limit, 'offset': offset}


@router.post('/search')
def search_documents(project_id: UUID, payload: SearchRequest):
    return {'items': execute(docs.search, str(project_id), payload.query, payload.limit, payload.offset), 'limit': payload.limit, 'offset': payload.offset}


@router.get('/{document_id}')
def get_document(project_id: UUID, document_id: UUID, limit: int = Query(20, ge=1, le=50), offset: int = Query(0, ge=0, le=100000)):
    return execute(docs.get_document, str(project_id), str(document_id), limit, offset)


@router.patch('/{document_id}/archive')
def archive_document(project_id: UUID, document_id: UUID, payload: ArchiveRequest):
    return execute(docs.set_archived, str(project_id), str(document_id), payload.archived)
