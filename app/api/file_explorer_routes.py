"""Read-only workspace explorer endpoints; authenticated by server.py."""
from typing import Literal
import time
from app.workspace.test_repair import summarize, suggest_repair
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from app.api.conversation_routes import no_cache
from app.workspace import file_explorer as explorer
from app.workspace.file_inspection import inspect_file, PreviewChanged
from app.workspace.code_suggestion import suggest_code_change, InvalidSuggestion
from app.workspace.conversation_chat import ConversationInferenceError

router = APIRouter(prefix='/api/explorer', tags=['Workspace Explorer'], dependencies=[Depends(no_cache)])

class SearchRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, str_strip_whitespace=True)
    query: str = Field(min_length=1, max_length=100)
    path: str = Field(default='', max_length=500)
    limit: int = Field(default=100, ge=1, le=100)


def execute(fn, *args):
    try:
        return fn(*args)
    except PermissionError:
        raise HTTPException(403, 'Workspace path or file type denied.') from None
    except (FileNotFoundError, NotADirectoryError):
        raise HTTPException(404, 'Workspace path not found.') from None
    except OverflowError:
        raise HTTPException(413, 'Directory exceeds scan limit.') from None
    except InvalidSuggestion:
        raise HTTPException(422, 'The generated suggestion is not valid bounded Python source.') from None
    except ValueError:
        raise HTTPException(422, 'Invalid path, query or unsupported text encoding.') from None
    except OSError:
        raise HTTPException(503, 'Workspace temporarily unavailable.') from None


@router.get('/files')
def list_files(path: str = Query('', max_length=500), limit: int = Query(100, ge=1, le=100), offset: int = Query(0, ge=0, le=3000)):
    return execute(explorer.list_directory, path, limit, offset)


@router.get('/preview')
def preview(path: str = Query(min_length=1, max_length=500)):
    return execute(explorer.preview_file, path)


@router.post('/search')
def search(payload: SearchRequest):
    return execute(explorer.search_files, payload.query, payload.path, payload.limit)

# AI inspection: same authenticated router and serialized model worker.

class InspectRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    path: str = Field(min_length=1, max_length=500)
    action: Literal['explain', 'review', 'improve', 'tests']
    expected_preview_sha256: str | None = Field(default=None, pattern=r'^[0-9a-f]{64}$')

@router.post('/inspect')
async def inspect(payload: InspectRequest, request: Request):
    def operation():
        try:
            return execute(inspect_file, payload.path, payload.action, payload.expected_preview_sha256)
        except PreviewChanged:
            raise HTTPException(409, 'File preview changed. Refresh and try again.') from None
        except ConversationInferenceError:
            raise HTTPException(502, 'Unable to complete local model inspection.') from None
    return await request.app.state.service.submit(operation)

# Browser draft saves: independent explicit approval, serialized with legacy tools.
from app.workspace.approved_save import manager as save_manager, SaveConflict

class SaveProposalRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    path: str = Field(min_length=1, max_length=500)
    expected_preview_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    modified_at: str = Field(min_length=1, max_length=64)
    draft: str = Field(max_length=65536)

class SaveApprovalRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    id: str = Field(pattern=r'^[0-9a-f]{32}$')
    expected_proposed_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    confirmed: bool

class SaveCancelRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    id: str = Field(pattern=r'^[0-9a-f]{32}$')


class PythonRunProposalRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    purpose: Literal['python', 'test'] = 'python'
    path: str = Field(min_length=1, max_length=500)
    expected_preview_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    modified_at: str = Field(min_length=1, max_length=64)


class PythonRunApprovalRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    id: str = Field(pattern=r'^[0-9a-f]{32}$')
    expected_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    confirmed: bool


class PythonRunCancelRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    id: str = Field(pattern=r'^[0-9a-f]{32}$')


def save_operation(service, fn, *args):
    state = service.state()
    if state.get('pending_execution') or state.get('pending_explorer_run') or state.get('pending_edit') or any(
        (state.get(key) or {}).get('status') == 'ACTIVE' for key in ('task', 'workflow')
    ):
        raise HTTPException(409, 'Finish or cancel the existing agent approval, task or workflow first.')
    try:
        return execute(fn, *args)
    except SaveConflict:
        raise HTTPException(409, 'Save proposal missing, expired, mismatched or file changed. Reload before trying again.') from None


def run_guard(service, allow_pending_execution=False):
    state = service.state()
    if ((not allow_pending_execution and state.get('pending_execution'))
            or (not allow_pending_execution and state.get('pending_explorer_run'))
            or state.get('pending_edit')
            or any((state.get(key) or {}).get('status') == 'ACTIVE' for key in ('task', 'workflow'))
            or save_manager.pending):
        raise HTTPException(409, 'Finish or cancel the existing approval, task or workflow first.')


@router.post('/run/propose')
async def propose_python_run(payload: PythonRunProposalRequest, request: Request):
    service = request.app.state.service
    runner = service.agent.runner
    def operation():
        run_guard(service)
        try:
            proposal = runner.propose_workspace_python(payload.path, payload.expected_preview_sha256, payload.modified_at)
            if payload.purpose == 'test':
                runner.pending['test_run'] = True
                proposal['purpose'] = 'test'
            return proposal
        except RuntimeError as exc:
            raise HTTPException(409, str(exc)) from None
    return await service.submit(operation)


@router.post('/run/approve')
async def approve_python_run(payload: PythonRunApprovalRequest, request: Request):
    service = request.app.state.service
    runner = service.agent.runner
    def operation():
        run_guard(service, allow_pending_execution=True)
        pending = runner.pending
        if (pending is None or pending.get('id') != payload.id
                or pending.get('action') != 'python'
                or pending.get('sha256') != payload.expected_sha256
                or pending.get('workspace_signature') is None):
            raise HTTPException(409, 'Run approval missing, mismatched or expired. Refresh and review again.')
        if payload.confirmed is not True:
            raise HTTPException(422, 'Explicit approval is required.')
        runner.approve(payload.id, confirmed=True)
        result = runner.last_result
        if result is None or result.get('id') != payload.id:
            raise HTTPException(409, 'Execution result could not be verified.')
        if pending.get('test_run') is True:
            result['test_run'] = True
            result['test_signature'] = pending['workspace_signature']
            result['test_completed_at'] = time.monotonic()
        status = ('timeout' if result['timed_out'] else 'output_limited' if result['output_limited'] else 'capture_incomplete' if result['capture_incomplete'] else 'success' if result['exit_code'] == 0 else 'failed')
        return {'id':result['id'], 'path':result['path'], 'status':status,
                'exit_code':result['exit_code'], 'duration_seconds':result['elapsed'],
                'timed_out':result['timed_out'], 'output_limited':result['output_limited'],
                'capture_incomplete':result['capture_incomplete'], 'stdout':result['stdout'], 'stderr':result['stderr'],
                'max_output_bytes':12000,
                **({'purpose':'test','test_summary':summarize(result)} if result.get('test_run') else {})}
    return await service.submit(operation)


@router.post('/run/cancel')
async def cancel_python_run(payload: PythonRunCancelRequest, request: Request):
    service = request.app.state.service
    runner = service.agent.runner
    def operation():
        pending = runner.pending
        if pending is None or pending.get('id') != payload.id or pending.get('workspace_signature') is None:
            raise HTTPException(409, 'Run proposal no longer exists. Refresh before retrying.')
        runner.reject()
        return {'id':payload.id, 'status':'cancelled'}
    return await service.submit(operation)

@router.post('/save/propose')
async def propose_save(payload: SaveProposalRequest, request: Request):
    service = request.app.state.service
    return await service.submit(lambda: save_operation(service, save_manager.propose, payload.path,
        payload.expected_preview_sha256, payload.modified_at, payload.draft))

@router.post('/save/apply')
async def apply_save(payload: SaveApprovalRequest, request: Request):
    service = request.app.state.service
    return await service.submit(lambda: save_operation(service, save_manager.apply, payload.id,
        payload.expected_proposed_sha256, payload.confirmed))

@router.post('/save/cancel')
async def cancel_save(payload: SaveCancelRequest, request: Request):
    return await request.app.state.service.submit(lambda: save_manager.cancel(payload.id))


class SuggestRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    path: str = Field(min_length=1, max_length=500)
    expected_preview_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    modified_at: str = Field(min_length=1, max_length=64)
    draft: str = Field(max_length=65536)
    instruction: str = Field(min_length=1, max_length=2000)


@router.post('/suggest')
async def suggest_code(payload: SuggestRequest, request: Request):
    def operation():
        try:
            return execute(suggest_code_change, payload.path, payload.expected_preview_sha256,
                           payload.modified_at, payload.draft, payload.instruction)
        except PreviewChanged:
            raise HTTPException(409, 'File preview changed. Refresh before suggesting.') from None
        except InvalidSuggestion:
            raise HTTPException(422, 'The generated suggestion is not valid bounded Python source.') from None
        except ConversationInferenceError:
            raise HTTPException(502, 'Unable to complete local model suggestion.') from None
    return await request.app.state.service.submit(operation)


class RepairRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    execution_id: str = Field(pattern=r'^[0-9a-f]{32}$')
    path: str = Field(min_length=1, max_length=500)
    expected_preview_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    modified_at: str = Field(min_length=1, max_length=64)
    draft: str = Field(max_length=65536)


@router.post('/tests/repair')
async def repair_test(payload: RepairRequest, request: Request):
    service = request.app.state.service
    def operation():
        run_guard(service)
        try:
            return execute(suggest_repair, service.agent.runner.last_result, payload.execution_id,
                           payload.path, payload.expected_preview_sha256, payload.modified_at, payload.draft)
        except PreviewChanged:
            raise HTTPException(409, 'Test result or saved source is stale. Run the reviewed test again.') from None
        except ConversationInferenceError:
            raise HTTPException(502, 'Unable to generate local repair suggestion.') from None
    return await service.submit(operation)
