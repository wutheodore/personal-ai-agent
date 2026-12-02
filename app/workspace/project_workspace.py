"""Safe per-project coding workspace folders."""
from pathlib import Path

from app.tools.file_tool import PROJECT_ROOT
from app.workspace.conversation_store import (
    ProjectNotFound,
    project_id_value,
    require_project,
)
from app.workspace import file_explorer


DEFAULT_CODING_ROOT = PROJECT_ROOT / "coding_workspace"


def project_prefix(project_id):
    return "projects/" + project_id_value(project_id)


def project_inner_path(project_id, path):
    prefix = project_prefix(project_id)
    if path in ("", prefix):
        return ""
    if isinstance(path, str) and path.startswith(prefix + "/"):
        return path[len(prefix) + 1:]
    raise PermissionError("Path is outside the selected project workspace.")


def workspace_root(store, project_id, coding_root=None):
    project_id = project_id_value(project_id)
    with store.database() as connection:
        require_project(connection, project_id)

    base = Path(coding_root or DEFAULT_CODING_ROOT)
    base_info = file_explorer.checked_info(base)
    if not base_info or not base.is_dir():
        raise PermissionError("Coding workspace is not a directory.")

    projects = base / "projects"
    if not projects.exists():
        projects.mkdir()
    projects_info = file_explorer.checked_info(projects)
    if not projects_info or not projects.is_dir():
        raise PermissionError("Project folder is not a directory.")

    target = projects / project_id
    if not target.exists():
        target.mkdir()
    target_info = file_explorer.checked_info(target)
    if not target_info or not target.is_dir():
        raise PermissionError("Project workspace is not a directory.")

    if not target.resolve().is_relative_to(projects.resolve()):
        raise PermissionError("Project workspace escaped its root.")
    return target
