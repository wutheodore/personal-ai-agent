import unittest
import threading
import tempfile

from pathlib import Path

from app.api.performance import (
    initialize_database,
    get_recent_measurements,
    save_measurement,
    measure_operation,
)


class PerformanceTests(unittest.TestCase):

    def setUp(self):

        self.temp_dir = tempfile.TemporaryDirectory()

        self.db_path = (
            Path(self.temp_dir.name)
            / "test_performance.db"
        )

        initialize_database(self.db_path)

    def tearDown(self):

        self.temp_dir.cleanup()

    def records(self):

        return get_recent_measurements(
            db_path=self.db_path
        )

    def test_empty_database(self):

        self.assertEqual(
            self.records(),
            [],
        )

    def test_completed_stream(self):

        save_measurement(
            kind="stream",
            operation="direct",
            outcome="completed",
            duration_seconds=4.2,
            metrics={
                "first_chunk_seconds": 0.5,
                "tokens_per_second": 45.2,
                "eval_count": 150,
            },
            db_path=self.db_path,
        )

        record = self.records()[0]

        self.assertEqual(
            record["outcome"],
            "completed",
        )

        self.assertEqual(
            record["generated_tokens"],
            150,
        )

        self.assertEqual(
            record["tokens_per_second"],
            45.2,
        )

    def test_command_privacy(self):

        save_measurement(
            kind="command",
            operation="/review private_file.py",
            outcome="completed",
            duration_seconds=2.0,
            db_path=self.db_path,
        )

        record = self.records()[0]

        self.assertEqual(
            record["operation"],
            "/review",
        )

        self.assertNotIn(
            "private_file.py",
            str(record),
        )

        self.assertIsNone(
            record["generated_tokens"],
        )

    def test_cancelled_operation(self):

        stop_event = threading.Event()

        def operation():
            stop_event.set()

        measure_operation(
            operation,
            kind="stream",
            operation="direct",
            stop_event=stop_event,
            terminal={},
            db_path=self.db_path,
        )

        self.assertEqual(
            self.records()[0]["outcome"],
            "cancelled",
        )

    def test_failed_operation(self):

        def operation():
            raise RuntimeError("Test failure")

        with self.assertRaises(RuntimeError):

            measure_operation(
                operation,
                kind="command",
                operation="/review",
                stop_event=threading.Event(),
                terminal={},
                db_path=self.db_path,
            )

        self.assertEqual(
            self.records()[0]["outcome"],
            "failed",
        )

    def test_completed_worker(self):

        terminal = {}

        def operation():

            terminal.update({
                "type": "done",
                "eval_count": 120,
                "tokens_per_second": 40.0,
            })

            return "Finished"

        result = measure_operation(
            operation,
            kind="stream",
            operation="direct",
            stop_event=threading.Event(),
            terminal=terminal,
            db_path=self.db_path,
        )

        self.assertEqual(
            result,
            "Finished",
        )

        record = self.records()[0]

        self.assertEqual(
            record["outcome"],
            "completed",
        )

        self.assertEqual(
            record["generated_tokens"],
            120,
        )

    def test_invalid_metrics(self):

        save_measurement(
            kind="stream",
            operation="direct",
            outcome="completed",
            duration_seconds=1.0,
            metrics={
                "tokens_per_second": float("nan"),
                "first_chunk_seconds": -1,
                "eval_count": "invalid",
            },
            db_path=self.db_path,
        )

        record = self.records()[0]

        self.assertIsNone(
            record["tokens_per_second"],
        )

        self.assertIsNone(
            record["first_chunk_seconds"],
        )

        self.assertIsNone(
            record["generated_tokens"],
        )

    def test_persistence(self):

        save_measurement(
            kind="command",
            operation="/calc",
            outcome="completed",
            duration_seconds=0.01,
            db_path=self.db_path,
        )

        initialize_database(self.db_path)

        self.assertEqual(
            len(self.records()),
            1,
        )


if __name__ == "__main__":

    unittest.main(verbosity=2)