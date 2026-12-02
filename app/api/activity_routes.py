"""Authenticated, read-only activity history endpoints."""
import sqlite3

from fastapi import APIRouter, HTTPException, Query, Request, Response
from app.workspace.activity_history import ActivityHistory
from app.workspace.conversation_store import project_id_value

router = APIRouter(prefix="/api/activity", tags=["Activity history"])
history = ActivityHistory()


@router.get("")
def list_activity(
    response: Response,
    scope: str = Query("all", pattern="^(all|project|global|unassigned)$"),
    project_id: str | None = Query(None, max_length=36),
    category: str | None = Query(None, pattern="^(task|workflow|approval|workspace)$"),
    outcome: str | None = Query(None, pattern="^(proposed|approved|completed|failed|cancelled|timeout|active|waiting_approval)$"),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0, le=100000),
):
    response.headers["Cache-Control"] = "no-store"
    try:
        if scope == "project" and project_id is None:
            raise ValueError("Select a project.")
        if project_id is not None:
            project_id = project_id_value(project_id)
        return history.list(scope=scope, project_id=project_id, category=category, outcome=outcome, limit=limit, offset=offset)
    except ValueError:
        raise HTTPException(422, "Invalid activity filter.") from None
    except sqlite3.Error:
        raise HTTPException(503, "Activity history is temporarily unavailable.") from None


@router.get("/status")
async def activity_status(request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    request_state = await request.app.state.service.submit(request.app.state.service.state)
    task = request_state.get("task")
    workflow = request_state.get("workflow")
    return {
        "task": ({"id": task.get("id"), "status": task.get("status"), "stage": task.get("stage")} if task else None),
        "workflow": ({"id": workflow.get("id"), "status": workflow.get("status"), "step": workflow.get("step"), "total_steps": workflow.get("total_steps")} if workflow else None),
    }
