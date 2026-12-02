"""Authenticated, project-scoped coding workspace routes."""
from fastapi import APIRouter, Depends, HTTPException, Query
from app.api.conversation_routes import no_cache, store
from app.workspace import file_explorer
from app.workspace.conversation_store import ProjectNotFound
from app.workspace.project_workspace import (
    project_inner_path,
    project_prefix,
    workspace_root,
)


router = APIRouter(
    prefix="/api/projects",
    tags=["Project workspace"],
    dependencies=[Depends(no_cache)],
)


def execute(fn, *args):
    try:
        return fn(*args)
    except ProjectNotFound:
        raise HTTPException(404, "Project not found.") from None
    except PermissionError:
        raise HTTPException(403, "Workspace path or file type denied.") from None
    except (FileNotFoundError, NotADirectoryError):
        raise HTTPException(404, "Workspace path not found.") from None
    except OverflowError:
        raise HTTPException(413, "Directory exceeds the scan limit.") from None
    except ValueError:
        raise HTTPException(422, "Invalid project, path or text encoding.") from None
    except OSError:
        raise HTTPException(503, "Workspace temporarily unavailable.") from None


def prefix_item(item, prefix):
    path = item["path"]
    item["path"] = prefix + ("/" + path if path else "")
    return item


@router.get("/{project_id}/workspace")
def get_project_workspace(project_id: str):
    root = execute(workspace_root, store, project_id)
    prefix = project_prefix(project_id)
    page = execute(file_explorer.list_directory, "", 100, 0, root)
    return {
        "project_id": project_id,
        "relative_path": prefix,
        "items": [prefix_item(item, prefix) for item in page["items"]],
        "item_count": page["total"],
        "limit": page["limit"],
    }


@router.get("/{project_id}/workspace/explorer/files")
def list_project_files(
    project_id: str,
    path: str = Query("", max_length=500),
    limit: int = Query(100, ge=1, le=100),
    offset: int = Query(0, ge=0, le=3000),
):
    root = execute(workspace_root, store, project_id)
    inner = execute(project_inner_path, project_id, path)
    result = execute(file_explorer.list_directory, inner, limit, offset, root)
    result["path"] = path or project_prefix(project_id)
    result["items"] = [prefix_item(item, project_prefix(project_id)) for item in result["items"]]
    return result


@router.get("/{project_id}/workspace/explorer/preview")
def preview_project_file(
    project_id: str,
    path: str = Query(min_length=1, max_length=500),
):
    root = execute(workspace_root, store, project_id)
    inner = execute(project_inner_path, project_id, path)
    result = execute(file_explorer.preview_file, inner, root)
    result["file"] = prefix_item(result["file"], project_prefix(project_id))
    return result


@router.post("/{project_id}/workspace/explorer/search")
def search_project_files(
    project_id: str,
    payload: dict,
):
    if set(payload) - {"path", "query", "limit"}:
        raise HTTPException(422, "Invalid project search.")
    path = payload.get("path", "")
    query = payload.get("query")
    limit = payload.get("limit", 100)
    if (not isinstance(path, str) or not isinstance(query, str)
            or not 1 <= len(query.strip()) <= 100
            or type(limit) is not int or not 1 <= limit <= 100):
        raise HTTPException(422, "Invalid project search.")
    root = execute(workspace_root, store, project_id)
    inner = execute(project_inner_path, project_id, path)
    result = execute(file_explorer.search_files, query, inner, limit, root)
    result["path"] = path or project_prefix(project_id)
    result["items"] = [prefix_item(item, project_prefix(project_id)) for item in result["items"]]
    return result
