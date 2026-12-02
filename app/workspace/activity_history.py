"""Metadata-only local activity history; not a comprehensive audit log."""
import sqlite3
import uuid
from contextlib import closing
from pathlib import Path

from app.workspace.conversation_store import DB_PATH, project_id_value, utc_now

MAX_EVENTS = 5000
MAX_PAGE = 100
CATEGORIES = {"task", "workflow", "approval", "workspace"}
OUTCOMES = {"proposed", "approved", "completed", "failed", "cancelled", "timeout", "active", "waiting_approval"}
OPERATIONS = {
    "task_plan", "task_advance", "task_redo", "task_replace", "task_cancel",
    "workflow_create", "workflow_advance", "workflow_auto", "workflow_cancel",
    "execution_approval", "edit_approval", "workspace_save", "workspace_run",
}


class ActivityHistory:
    def __init__(self, db_path=DB_PATH):
        self.db_path = Path(db_path)

    def connect(self):
        connection = sqlite3.connect(self.db_path, timeout=5)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        return connection

    def migrate(self):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("""CREATE TABLE IF NOT EXISTS activity_events (
                event_id TEXT PRIMARY KEY,
                occurred_at TEXT NOT NULL,
                project_id TEXT NULL REFERENCES projects(id) ON DELETE SET NULL,
                scope TEXT NOT NULL CHECK(scope IN ('project','global','unassigned')),
                category TEXT NOT NULL,
                operation TEXT NOT NULL,
                outcome TEXT NOT NULL,
                relative_path TEXT NULL,
                CHECK(length(category) <= 24), CHECK(length(operation) <= 32),
                CHECK(relative_path IS NULL OR length(relative_path) <= 240)
            )""")
            db.execute("CREATE INDEX IF NOT EXISTS idx_activity_project_time ON activity_events(project_id, occurred_at DESC, event_id DESC)")
            db.execute("CREATE INDEX IF NOT EXISTS idx_activity_scope_time ON activity_events(scope, occurred_at DESC, event_id DESC)")
            db.execute("CREATE INDEX IF NOT EXISTS idx_activity_category_time ON activity_events(category, occurred_at DESC, event_id DESC)")
            db.execute("""CREATE TRIGGER IF NOT EXISTS trg_activity_unassign_deleted_project
                AFTER UPDATE OF project_id ON activity_events
                WHEN OLD.project_id IS NOT NULL AND NEW.project_id IS NULL
                BEGIN UPDATE activity_events SET scope='unassigned' WHERE event_id=NEW.event_id; END""")

    def record(self, operation, outcome, *, category=None, project_id=None, relative_path=None, event_id=None):
        if operation not in OPERATIONS or outcome not in OUTCOMES:
            return False
        scope = "unassigned"
        if project_id:
            try:
                project_id = project_id_value(project_id)
            except ValueError:
                return False
            scope = "project"
        else:
            project_id = None
            scope = "global"
        if relative_path is not None:
            parts = Path(relative_path.replace("\\", "/")).parts if isinstance(relative_path, str) else ()
            sensitive_name = any(
                part.lower() == ".env"
                or any(marker in part.lower() for marker in ("token", "secret", "credential"))
                or part.lower().endswith((".pem", ".key", ".p12", ".pfx"))
                for part in parts
            )
            if (not isinstance(relative_path, str) or len(relative_path) > 240
                    or relative_path.startswith(("/", "\\")) or ".." in parts
                    or sensitive_name):
                relative_path = None
        if event_id is not None and (not isinstance(event_id, str) or not 1 <= len(event_id) <= 64):
            return False
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if project_id and db.execute("SELECT 1 FROM projects WHERE id=?", (project_id,)).fetchone() is None:
                project_id, scope = None, "unassigned"
            db.execute("INSERT OR IGNORE INTO activity_events(event_id,occurred_at,project_id,scope,category,operation,outcome,relative_path) VALUES(?,?,?,?,?,?,?,?)",
                       (event_id or str(uuid.uuid4()), utc_now(), project_id, scope, category or operation.split("_",1)[0], operation, outcome, relative_path))
            db.execute("DELETE FROM activity_events WHERE event_id IN (SELECT event_id FROM activity_events ORDER BY occurred_at DESC,event_id DESC LIMIT -1 OFFSET ?)", (MAX_EVENTS,))
            return db.total_changes > 0

    def list(self, *, scope="all", project_id=None, category=None, outcome=None, limit=50, offset=0):
        if not 1 <= limit <= MAX_PAGE or not 0 <= offset <= 100000:
            raise ValueError("Invalid activity pagination.")
        if scope not in {"all", "project", "global", "unassigned"}:
            raise ValueError("Invalid activity scope.")
        clauses, params = [], []
        if scope != "all": clauses.append("scope=?"); params.append(scope)
        if project_id:
            clauses.append("project_id=?"); params.append(project_id_value(project_id))
        if category:
            if category not in CATEGORIES: raise ValueError("Invalid activity category.")
            clauses.append("category=?"); params.append(category)
        if outcome:
            if outcome not in OUTCOMES: raise ValueError("Invalid activity outcome.")
            clauses.append("outcome=?"); params.append(outcome)
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        with closing(self.connect()) as db, db:
            total = db.execute("SELECT COUNT(*) FROM activity_events" + where, params).fetchone()[0]
            items = [dict(row) for row in db.execute("SELECT event_id,occurred_at,project_id,scope,category,operation,outcome,relative_path FROM activity_events" + where + " ORDER BY occurred_at DESC,event_id DESC LIMIT ? OFFSET ?", (*params, limit, offset))]
            return {"items": items, "total": total, "limit": limit, "offset": offset, "retention_limit": MAX_EVENTS}
