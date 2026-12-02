import sqlite3
import tempfile
import threading
import unittest

from pathlib import Path
from unittest.mock import patch
from contextlib import closing

from app.api.performance import (
    initialize_database,
    save_measurement,
    get_recent_measurements,
    measure_operation,
)

from app.api.analytics import summarize_measurements


class AnalyticsPersistenceTests(unittest.TestCase):

    def setUp(self):

        self.temp_dir = tempfile.TemporaryDirectory()

        self.db_path = (
            Path(self.temp_dir.name)
            / "performance_test.db"
        )

        initialize_database(self.db_path)

    def tearDown(self):

        self.temp_dir.cleanup()

    def save(self, operation="/calc", outcome="completed"):

        save_measurement(
            kind="command",
            operation=operation,
            outcome=outcome,
            duration_seconds=0.1,
            db_path=self.db_path,
        )

    def records(self):

        return get_recent_measurements(
            limit=2000,
            db_path=self.db_path,
        )

    def test_database_integrity(self):

        self.save()

        with closing(
            sqlite3.connect(self.db_path)
        ) as connection:

            result = connection.execute(
                "PRAGMA integrity_check"
            ).fetchone()[0]

        self.assertEqual(result, "ok")

    def test_persistence_after_reopen(self):

        self.save("/calc")
        self.save("/review")

        before = self.records()

        initialize_database(self.db_path)

        after = self.records()

        self.assertEqual(before, after)

    def test_record_retention(self):

        # Temporarily use a five-record limit.
        # The real database retains 2,000 records.

        with patch(
            "app.api.performance.MAX_RECORDS",
            5,
        ):

            for index in range(12):

                self.save(f"/test{index}")

        records = self.records()

        self.assertEqual(len(records), 5)

        self.assertEqual(
            records[0]["operation"],
            "/test11",
        )

        self.assertEqual(
            records[-1]["operation"],
            "/test7",
        )

    def test_command_argument_privacy(self):

        self.save(
            "/review PRIVATE_FILE_SECRET_123.py"
        )

        self.assertEqual(
            self.records()[0]["operation"],
            "/review",
        )

        self.assertNotIn(
            "PRIVATE_FILE_SECRET_123",
            str(self.records()),
        )

    def test_stream_content_privacy(self):

        terminal = {
            "type": "done",
            "eval_count": 100,
            "tokens_per_second": 50.0,
            "reply": "PRIVATE_RESPONSE_SECRET_456",
        }

        measure_operation(
            lambda: "PRIVATE_RESPONSE_SECRET_456",
            kind="stream",
            operation="PRIVATE_PROMPT_SECRET_789",
            stop_event=threading.Event(),
            terminal=terminal,
            db_path=self.db_path,
        )

        records = self.records()

        self.assertEqual(
            records[0]["operation"],
            "direct",
        )

        self.assertNotIn(
            "PRIVATE_RESPONSE_SECRET_456",
            str(records),
        )

        self.assertNotIn(
            "PRIVATE_PROMPT_SECRET_789",
            str(records),
        )

    def test_outcome_statistics(self):

        self.save(outcome="completed")
        self.save(outcome="completed")
        self.save(outcome="cancelled")
        self.save(outcome="failed")

        result = summarize_measurements(
            self.records()
        )

        self.assertEqual(
            result["total_operations"], 4
        )

        self.assertEqual(
            result["completion_rate_percent"], 50.0
        )

        self.assertEqual(
            result["cancellation_rate_percent"], 25.0
        )

        self.assertEqual(
            result["failure_rate_percent"], 25.0
        )

    def test_missing_token_metrics(self):

        self.save()

        result = summarize_measurements(
            self.records()
        )

        self.assertIsNone(
            result["avg_tokens_per_second"]
        )

        self.assertIsNone(
            result["total_generated_tokens"]
        )

    def test_monitoring_failure_isolated(self):

        with patch(
            "app.api.performance.save_measurement",
            side_effect=sqlite3.OperationalError(
                "Simulated database failure"
            ),
        ):

            result = measure_operation(
                lambda: "Agent operation completed",
                kind="stream",
                operation="direct",
                stop_event=threading.Event(),
                terminal={"type": "done"},
                db_path=self.db_path,
            )

        self.assertEqual(
            result,
            "Agent operation completed",
        )


if __name__ == "__main__":

    unittest.main(verbosity=2)