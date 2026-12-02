import sqlite3
import tempfile
import unittest
from contextlib import closing
from unittest.mock import patch
from pathlib import Path

from app.workspace.activity_history import ActivityHistory
from app.workspace.conversation_store import ConversationStore
from app.workspace.projects import create_project


class ActivityHistoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db_path = Path(self.temp.name) / "conversations.db"
        self.store = ConversationStore(self.db_path)
        self.activity = ActivityHistory(self.db_path)

    def test_migration_is_additive_and_activity_is_metadata_only(self):
        old_conversation = self.store.create("Existing conversation")
        project = create_project(self.store, "Fixture project")
        self.activity.migrate()
        self.activity.migrate()
        self.activity.record("task_plan", "proposed")
        self.activity.record("workflow_advance", "active", project_id=project["id"])
        with closing(sqlite3.connect(self.db_path)) as db, db:
            tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertTrue({"conversations", "conversation_turns", "projects", "activity_events"} <= tables)
            self.assertTrue(db.execute("SELECT id FROM conversations WHERE id=?", (old_conversation["id"],)).fetchone())
            columns = {row[1] for row in db.execute("PRAGMA table_info(activity_events)")}
            self.assertFalse({"prompt", "content", "token", "arguments", "traceback", "log"} & columns)
        all_events = self.activity.list()
        self.assertEqual(all_events["total"], 2)
        self.assertEqual(all_events["items"][0]["scope"], "project")
        self.assertEqual(self.activity.list(scope="global")["total"], 1)
        self.assertEqual(self.activity.list(scope="project", project_id=project["id"])["items"][0]["operation"], "workflow_advance")

    def test_event_validation_deduplication_and_bounded_pagination(self):
        self.store.create("Fixture")
        self.activity.migrate()
        self.assertTrue(self.activity.record("task_plan", "proposed", event_id="fixed-id"))
        self.assertFalse(self.activity.record("task_plan", "proposed", event_id="fixed-id"))
        self.assertFalse(self.activity.record("/plan secret prompt", "proposed"))
        self.assertTrue(self.activity.record("task_advance", "completed", relative_path="../../secret.py"))
        result = self.activity.list(limit=1, offset=0)
        self.assertEqual(result["total"], 2)
        self.assertEqual(len(result["items"]), 1)
        self.assertIsNone(result["items"][0]["relative_path"])
        self.assertEqual(result["retention_limit"], 5000)
        self.activity.record("task_advance", "completed", relative_path="config/api_token.txt")
        self.assertIsNone(self.activity.list(limit=1)["items"][0]["relative_path"])
        with patch("app.workspace.activity_history.MAX_EVENTS", 2):
            self.activity.record("task_advance", "completed")
            self.activity.record("task_advance", "completed")
            self.activity.record("task_advance", "completed")
            self.assertLessEqual(self.activity.list()["total"], 2)
