import os
import secrets

from fastapi import Header
from app.api.cancellation import cancel_operation

from contextlib import asynccontextmanager

from fastapi import (
    FastAPI,
    APIRouter,
    Depends,
    HTTPException,
    Query,
    Request,
)

from fastapi.security import (
    HTTPBearer,
    HTTPAuthorizationCredentials,
)

from fastapi.middleware.trustedhost import (
    TrustedHostMiddleware,
)

from app.api.models import (
    ChatRequest,
    CommandRequest,
    ApprovalRequest,
    MemoryRequest,
    AgentResponse,
)

from app.api.service import AgentService
from app.workspace.activity_history import ActivityHistory


API_VERSION = "0.12"


# ==========================================
# APPLICATION LIFESPAN
# ==========================================

@asynccontextmanager
async def lifespan(app: FastAPI):

    token = os.environ.get(
        "AGENT_API_TOKEN",
        "",
    ).strip()

    if len(token) < 32:

        raise RuntimeError(
            "AGENT_API_TOKEN is missing or too short. "
            "Generate a secure token before "
            "starting the server."
        )

    app.state.api_token = token

    service = AgentService()

    try:

        print("=" * 55)
        print("PERSONAL LOCAL AI AGENT API V0.12")
        print("=" * 55)
        print("[API] Initializing local AI Agent")

        # conversation_store.database creates its additive base tables first.
        from app.api.conversation_routes import store as conversation_store
        with conversation_store.database():
            pass
        ActivityHistory().migrate()

        await service.start()

        app.state.service = service

        print("[API] Agent initialized successfully")
        print("[API] Authentication enabled")
        print("[API] Local development mode")
        print("=" * 55)

        yield

    finally:

        print("[API] Closing AI Agent")

        await service.close()

        print("[API] Shutdown complete")


# ==========================================
# CREATE FASTAPI APPLICATION
# ==========================================

app = FastAPI(
    title="Personal Local AI Agent",
    description=(
        "Local AI backend powered by Ollama, "
        "SQLite, RAG and supervised tools."
    ),
    version=API_VERSION,
    lifespan=lifespan,
)


# ==========================================
# LOCAL HOST VALIDATION
# ==========================================

app.add_middleware(
    TrustedHostMiddleware,
    allowed_hosts=[
        "127.0.0.1",
        "localhost",
    ],
    www_redirect=False,
)


# ==========================================
# TOKEN AUTHENTICATION
# ==========================================

bearer_scheme = HTTPBearer(
    auto_error=False,
)


async def require_token(
    request: Request,
    credentials: HTTPAuthorizationCredentials
    | None = Depends(bearer_scheme),
):

    if credentials is None:

        raise HTTPException(
            status_code=401,
            detail="API access token required.",
            headers={
                "WWW-Authenticate": "Bearer",
            },
        )

    expected_token = (
        request.app.state.api_token
    )

    provided_token = credentials.credentials

    valid = secrets.compare_digest(
        provided_token.encode("utf-8"),
        expected_token.encode("utf-8"),
    )

    if not valid:

        raise HTTPException(
            status_code=401,
            detail="Invalid API access token.",
            headers={
                "WWW-Authenticate": "Bearer",
            },
        )


# ==========================================
# PROTECTED API ROUTER
# ==========================================

router = APIRouter(
    prefix="/api",
    dependencies=[
        Depends(require_token),
    ],
)


def get_service(
    request: Request,
):

    return request.app.state.service


# ==========================================
# PUBLIC HEALTH CHECK
# ==========================================

@app.get(
    "/health",
    tags=["Health"],
)
async def health():

    return {
        "status": "ok",
        "version": API_VERSION,
    }


# ==========================================
# AGENT STATUS
# ==========================================

@router.get(
    "/status",
    tags=["Agent"],
)
async def agent_status(
    request: Request,
):

    service = get_service(request)

    return await service.submit(
        service.state,
    )


# ==========================================
# CHAT ENDPOINT
# ==========================================

@router.post(
    "/chat",
    response_model=AgentResponse,
    tags=["Chat"],
)
async def chat(
    body: ChatRequest,
    request: Request,
):

    service = get_service(request)

    return await service.submit(
        service.chat,
        body.message,
    )


# ==========================================
# COMMAND ENDPOINT
# ==========================================

@router.post(
    "/command",
    response_model=AgentResponse,
    tags=["Tools"],
)
async def command(
    body: CommandRequest,
    request: Request,
):

    service = get_service(request)

    return await service.submit(
        service.command,
        body.command,
    )


# ==========================================
# APPROVAL ENDPOINT
# ==========================================

@router.post(
    "/approve",
    response_model=AgentResponse,
    tags=["Approvals"],
)
async def approve(
    body: ApprovalRequest,
    request: Request,
):

    service = get_service(request)

    return await service.submit(
        service.approve,
        body.kind,
        body.approval_id,
    )


# ==========================================
# HISTORY ENDPOINT
# ==========================================

@router.get(
    "/history",
    tags=["Memory"],
)
async def history(
    request: Request,
    limit: int = Query(
        default=10,
        ge=1,
        le=50,
    ),
):

    service = get_service(request)

    return await service.submit(
        service.history,
        limit,
    )


# ==========================================
# GET SAVED MEMORIES
# ==========================================

@router.get(
    "/memories",
    tags=["Memory"],
)
async def memories(
    request: Request,
):

    service = get_service(request)

    return await service.submit(
        service.memories,
    )


# ==========================================
# SAVE MEMORY
# ==========================================

@router.post(
    "/memories",
    tags=["Memory"],
)
async def remember(
    body: MemoryRequest,
    request: Request,
):

    service = get_service(request)

    return await service.submit(
        service.remember,
        body.note,
    )


# ==========================================
# REGISTER API ROUTES
# ==========================================

app.include_router(router)

# ==========================================
# PHASE 7C.2 - AUTHENTICATED STREAMING API
# ==========================================

from fastapi import Depends, Request

from app.api.streaming_routes import (
    create_stream_response,
)


@app.post(
    "/api/chat/stream",
    dependencies=[Depends(require_token)],
)
async def chat_stream(
    payload: ChatRequest,
    request: Request,
    operation_id: str | None = Header(
        default=None,
        alias="X-Agent-Operation-ID",
    ),
):

    service = request.app.state.service

    return await create_stream_response(
        service,
        payload.message,
        operation_id=operation_id,
    )

# ==========================================
# PHASE 7C.4 - LIVE COMMAND PROGRESS
# ==========================================

from app.api.models import CommandRequest

from app.api.progress_routes import (
    create_progress_response,
)


@app.post(
    "/api/command/progress",
    dependencies=[Depends(require_token)],
)
async def command_progress(
    payload: CommandRequest,
    request: Request,
    operation_id: str | None = Header(
        default=None,
        alias="X-Agent-Operation-ID",
    ),
):

    service = request.app.state.service

    return await create_progress_response(
        service,
        payload.command,
        operation_id=operation_id,
    )

# ==========================================
# PHASE 7C.5 - OPERATION CANCELLATION
# ==========================================

@app.post(
    "/api/operations/{operation_id}/cancel",
    dependencies=[Depends(require_token)],
    status_code=202,
)
async def stop_operation(operation_id: str):

    return cancel_operation(operation_id)

# ==========================================
# PHASE 7C.6B - PERFORMANCE ANALYTICS
# ==========================================

import sqlite3

from fastapi import Query, Response

from app.api.analytics import (
    get_performance_analytics,
)

from app.api.gpu_monitor import (
    get_gpu_snapshot,
)


@app.get(
    "/api/analytics/performance",
    dependencies=[Depends(require_token)],
)
def performance_analytics(
    response: Response,
    limit: int = Query(
        default=100,
        ge=1,
        le=2000,
    ),
):

    response.headers["Cache-Control"] = "no-store"

    try:

        return get_performance_analytics(
            limit=limit
        )

    except sqlite3.Error:

        raise HTTPException(
            status_code=503,
            detail=(
                "Performance database is "
                "temporarily unavailable."
            ),
        )


@app.get(
    "/api/analytics/gpu",
    dependencies=[Depends(require_token)],
)
def gpu_analytics(response: Response):

    response.headers["Cache-Control"] = "no-store"

    return get_gpu_snapshot()

# ==========================================
# PHASE 7D.1A - CONVERSATION MANAGEMENT
# ==========================================

from app.api.conversation_routes import (
    router as conversation_router,
)

app.include_router(
    conversation_router,
    dependencies=[Depends(require_token)],
)

# PHASE 7D.2 - PROJECT MANAGEMENT
from app.api.conversation_routes import project_router

app.include_router(project_router, dependencies=[Depends(require_token)])

# PHASE 7D.3A - PROJECT DOCUMENT LIBRARY
from app.api.document_routes import router as document_router

app.include_router(document_router, dependencies=[Depends(require_token)])

# PHASE 7D.4A - READ-ONLY WORKSPACE EXPLORER
from app.api.file_explorer_routes import router as explorer_router
app.include_router(explorer_router, dependencies=[Depends(require_token)])

# PHASE 7D.6D - METADATA-ONLY TASK AND ACTIVITY HISTORY
from app.api.activity_routes import router as activity_router
app.include_router(activity_router, dependencies=[Depends(require_token)])

# PHASE 7D.6B - PROJECT-BOUND CODING WORKSPACES
from app.api.project_workspace_routes import router as project_workspace_router
app.include_router(project_workspace_router, dependencies=[Depends(require_token)])

