import sqlite3

from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    Response,
)

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
)

from app.workspace.conversation_store import (
    ConversationStore,
    ConversationNotFound,
    ConversationArchived,
    ProjectNotFound, ProjectConflict, ProjectScopeChanged,
)


def no_cache(response: Response):

    response.headers["Cache-Control"] = "no-store"


router = APIRouter(
    prefix="/api/conversations",
    tags=["Conversations"],
    dependencies=[Depends(no_cache)],
)

store = ConversationStore()


class TitleRequest(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        strict=True,
        str_strip_whitespace=True,
    )

    title: str = Field(
        min_length=1,
        max_length=80,
    )


class CreateConversationRequest(TitleRequest):
    project_id: str | None = Field(default=None, max_length=36)


class ArchiveRequest(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        strict=True,
    )

    archived: bool


def execute(function, *args, **kwargs):

    try:

        return function(*args, **kwargs)

    except ProjectNotFound:
        raise HTTPException(status_code=404, detail="Project not found.")

    except ProjectScopeChanged:
        raise HTTPException(status_code=409, detail="Conversation project changed; no turn saved.")

    except ProjectConflict:
        raise HTTPException(status_code=409, detail="Project name already exists or project limit reached.")

    except ConversationNotFound:

        raise HTTPException(
            status_code=404,
            detail="Conversation not found.",
        )

    except ConversationArchived:

        raise HTTPException(
            status_code=409,
            detail="Conversation is archived.",
        )

    except ValueError:

        raise HTTPException(
            status_code=422,
            detail="Invalid conversation request.",
        )

    except sqlite3.Error:

        raise HTTPException(
            status_code=503,
            detail="Conversation database unavailable.",
        )


@router.post("", status_code=201)
def create_conversation(payload: CreateConversationRequest):

    return execute(
        store.create,
        payload.title, project_id=payload.project_id,
    )


@router.get("")
def list_conversations(
    archived: bool = False,
    limit: int = Query(
        default=50,
        ge=1,
        le=100,
    ),
    offset: int = Query(
        default=0,
        ge=0,
        le=100000,
    ),
    project: str = Query(default="all", max_length=36),
):

    items = execute(
        store.list_conversations,
        archived=archived,
        limit=limit,
        offset=offset, project=project,
    )

    return {
        "items": items,
        "limit": limit,
        "offset": offset,
    }


@router.get("/{conversation_id}")
def get_conversation(
    conversation_id: UUID,
    limit: int = Query(
        default=50,
        ge=1,
        le=100,
    ),
    before_id: int | None = Query(
        default=None,
        ge=1,
        le=9223372036854775807,
    ),
):

    return execute(
        store.get,
        str(conversation_id),
        limit=limit,
        before_id=before_id,
    )


@router.patch("/{conversation_id}/title")
def rename_conversation(
    conversation_id: UUID,
    payload: TitleRequest,
):

    return execute(
        store.rename,
        str(conversation_id),
        payload.title,
    )


@router.patch("/{conversation_id}/archive")
def archive_conversation(
    conversation_id: UUID,
    payload: ArchiveRequest,
):

    return execute(
        store.set_archived,
        str(conversation_id),
        payload.archived,
    )

# ==========================================
# PHASE 7D.1B - CONVERSATION-AWARE CHAT
# ==========================================

from fastapi import Request

from app.workspace.conversation_chat import (
    chat_in_conversation,
    ConversationInferenceError,
)


class ConversationChatRequest(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        strict=True,
        str_strip_whitespace=True,
    )

    message: str = Field(
        min_length=1,
        max_length=2000,
    )


@router.post("/{conversation_id}/chat")
async def conversation_chat(
    conversation_id: UUID,
    payload: ConversationChatRequest,
    request: Request,
):

    service = request.app.state.service

    def run_chat():

        try:

            return execute(
                chat_in_conversation,
                store,
                str(conversation_id),
                payload.message,
            )

        except ConversationInferenceError:

            raise HTTPException(
                status_code=502,
                detail=(
                    "Conversation model generation failed. "
                    "No completed turn was saved."
                ),
            )

    return await service.submit(run_chat)

# ==========================================
# PHASE 7D.1B.2A - PERSISTENT STREAMING
# ==========================================

from fastapi import Header

from app.api.conversation_stream import (
    create_conversation_stream,
)


@router.post("/{conversation_id}/stream")
async def conversation_stream(
    conversation_id: UUID,
    payload: ConversationChatRequest,
    request: Request,
    operation_id: str = Header(
        ...,
        alias="X-Agent-Operation-ID",
    ),
):

    return await create_conversation_stream(
        request.app.state.service,
        store,
        str(conversation_id),
        payload.message,
        operation_id,
    )

# PHASE 7D.1B.2 - SCOPED READ-ONLY AGENT
from app.workspace.scoped_agent import scoped_chat


@router.post('/{conversation_id}/agent')
async def scoped_conversation_agent(
    conversation_id: UUID,
    payload: ConversationChatRequest,
    request: Request,
):
    service = request.app.state.service

    def run_chat():
        legacy = service.agent
        try:
            return execute(
                scoped_chat,
                store,
                str(conversation_id),
                payload.message,
                memory=legacy.memory,
                kb=legacy.kb,
                needs_knowledge=legacy.needs_knowledge,
                auto_enabled=legacy.auto_enabled,
            )
        except ConversationInferenceError as error:
            raise HTTPException(
                status_code=502,
                detail='Scoped generation failed. No completed turn was saved.',
            ) from error

    return await service.submit(run_chat)


# PHASE 7D.1B.2 - SCOPED STREAMING
@router.post('/{conversation_id}/agent/stream')
async def scoped_conversation_stream(
    conversation_id: UUID,
    payload: ConversationChatRequest,
    request: Request,
    operation_id: str = Header(..., alias="X-Agent-Operation-ID"),
):
    return await create_conversation_stream(
        request.app.state.service, store, str(conversation_id),
        payload.message, operation_id, scoped=True,
    )


# PHASE 7D.1D - LOCAL CONVERSATION SEARCH
from app.workspace.conversation_search import search_conversations


class SearchRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, str_strip_whitespace=True)
    query: str = Field(min_length=1, max_length=100)
    archived: bool = False
    limit: int = Field(default=50, ge=1, le=100)
    offset: int = Field(default=0, ge=0, le=100000)
    project: str = Field(default="all", max_length=36)


@router.post('/search')
def search_saved_conversations(payload: SearchRequest):
    return {
        'items': execute(search_conversations, store, payload.query,
                         archived=payload.archived, limit=payload.limit, offset=payload.offset, project=payload.project),
        'limit': payload.limit,
        'offset': payload.offset,
    }


# PHASE 7D.2 - PROJECT MANAGEMENT
from app.workspace.projects import list_projects, create_project, rename_project, move_conversation

project_router = APIRouter(prefix='/api/projects', tags=['Projects'], dependencies=[Depends(no_cache)])


class ProjectAssignment(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    project_id: str | None = Field(max_length=36)


@project_router.get('')
def projects_list():
    return {'items': execute(list_projects, store)}


@project_router.post('', status_code=201)
def projects_create(payload: TitleRequest):
    return execute(create_project, store, payload.title)


@project_router.patch('/{project_id}/title')
def projects_rename(project_id: UUID, payload: TitleRequest):
    return execute(rename_project, store, str(project_id), payload.title)


@router.patch('/{conversation_id}/project')
def conversation_move(conversation_id: UUID, payload: ProjectAssignment):
    return execute(move_conversation, store, str(conversation_id), payload.project_id)
