import json
import sqlite3

from pathlib import Path
from contextlib import closing
from datetime import datetime, timezone


PROJECT_ROOT = Path(__file__).resolve().parents[2]

DATABASE_PATH = PROJECT_ROOT / "data" / "workflows.db"


class WorkflowStore:

    def __init__(self):

        DATABASE_PATH.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        self.initialize_database()

    def connect(self):

        conn = sqlite3.connect(
            str(DATABASE_PATH),
            timeout=10,
        )

        conn.row_factory = sqlite3.Row

        return conn

    @staticmethod
    def timestamp():

        return datetime.now(
            timezone.utc
        ).isoformat(timespec="seconds")

    # ==========================================
    # INITIALIZE DATABASE
    # ==========================================

    def initialize_database(self):

        with closing(self.connect()) as conn:

            with conn:

                conn.execute("""
                    CREATE TABLE IF NOT EXISTS workflows (
                        id TEXT PRIMARY KEY,
                        kind TEXT NOT NULL,
                        status TEXT NOT NULL,
                        report_json TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    )
                """)

    # ==========================================
    # SAVE WORKFLOW PROGRESS
    # ==========================================

    def save(self, workflow):

        data = json.dumps(
            workflow,
            ensure_ascii=False,
        )

        with closing(self.connect()) as conn:

            with conn:

                conn.execute(
                    """
                    INSERT INTO workflows (
                        id,
                        kind,
                        status,
                        report_json,
                        created_at,
                        updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?)

                    ON CONFLICT(id) DO UPDATE SET
                        status = excluded.status,
                        report_json = excluded.report_json,
                        updated_at = excluded.updated_at
                    """,
                    (
                        workflow["id"],
                        workflow["kind"],
                        workflow["status"],
                        data,
                        workflow["created_at"],
                        self.timestamp(),
                    ),
                )

    # ==========================================
    # RETRIEVE A SAVED WORKFLOW
    # ==========================================

    def get(self, workflow_id):

        with closing(self.connect()) as conn:

            row = conn.execute(
                """
                SELECT report_json
                FROM workflows
                WHERE id = ?
                """,
                (workflow_id,),
            ).fetchone()

        if row is None:
            return None

        return json.loads(
            row["report_json"]
        )

    # ==========================================
    # RETRIEVE LATEST WORKFLOW
    # ==========================================

    def latest(self):

        with closing(self.connect()) as conn:

            row = conn.execute("""
                SELECT report_json
                FROM workflows
                ORDER BY updated_at DESC, rowid DESC
                LIMIT 1
            """).fetchone()

        if row is None:
            return None

        return json.loads(
            row["report_json"]
        )

    # ==========================================
    # LIST PREVIOUS WORKFLOWS
    # ==========================================

    def list_workflows(self, limit=20):

        with closing(self.connect()) as conn:

            rows = conn.execute(
                """
                SELECT
                    id,
                    kind,
                    status,
                    created_at,
                    updated_at
                FROM workflows
                ORDER BY updated_at DESC, rowid DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()

        return [
            dict(row) for row in rows
        ]