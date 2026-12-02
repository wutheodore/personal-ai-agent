import unittest
import subprocess

from unittest.mock import patch

from app.api.analytics import (
    summarize_measurements,
)

from app.api.gpu_monitor import (
    parse_gpu_csv,
    query_gpu,
    get_gpu_snapshot,
)


class AnalyticsTests(unittest.TestCase):

    def test_empty_summary(self):

        result = summarize_measurements([])

        self.assertEqual(
            result["total_operations"], 0
        )

        self.assertIsNone(
            result["completion_rate_percent"]
        )

        self.assertIsNone(
            result["avg_tokens_per_second"]
        )

    def test_operation_outcomes(self):

        records = [
            {
                "kind": "stream",
                "outcome": "completed",
                "duration_seconds": 4.0,
                "first_chunk_seconds": 0.5,
                "tokens_per_second": 40.0,
                "generated_tokens": 100,
            },
            {
                "kind": "stream",
                "outcome": "cancelled",
                "duration_seconds": 1.0,
            },
            {
                "kind": "command",
                "outcome": "completed",
                "duration_seconds": 1.0,
            },
            {
                "kind": "command",
                "outcome": "failed",
                "duration_seconds": 2.0,
            },
        ]

        result = summarize_measurements(records)

        self.assertEqual(
            result["total_operations"], 4
        )

        self.assertEqual(
            result["completion_rate_percent"],
            50.0,
        )

        self.assertEqual(
            result["cancellation_rate_percent"],
            25.0,
        )

        self.assertEqual(
            result["failure_rate_percent"],
            25.0,
        )

        self.assertEqual(
            result["avg_duration_seconds"],
            2.0,
        )

        self.assertEqual(
            result["avg_tokens_per_second"],
            40.0,
        )

        self.assertEqual(
            result["total_generated_tokens"],
            100,
        )

    def test_missing_metrics(self):

        records = [
            {
                "kind": "command",
                "outcome": "completed",
                "duration_seconds": 1.0,
            }
        ]

        result = summarize_measurements(records)

        self.assertIsNone(
            result["avg_first_chunk_seconds"]
        )

        self.assertIsNone(
            result["avg_tokens_per_second"]
        )

        self.assertIsNone(
            result["total_generated_tokens"]
        )

    def test_gpu_csv(self):

        output = (
            "0, NVIDIA GeForce RTX 3050, "
            "75, 2048, 4096, 65\n"
        )

        devices = parse_gpu_csv(output)

        self.assertEqual(len(devices), 1)

        gpu = devices[0]

        self.assertEqual(
            gpu["utilization_percent"], 75.0
        )

        self.assertEqual(
            gpu["memory_percent"], 50.0
        )

        self.assertEqual(
            gpu["temperature_c"], 65.0
        )

    def test_unsupported_gpu_metrics(self):

        output = (
            "0, NVIDIA GPU, "
            "N/A, N/A, 4096, N/A\n"
        )

        gpu = parse_gpu_csv(output)[0]

        self.assertIsNone(
            gpu["utilization_percent"]
        )

        self.assertIsNone(
            gpu["memory_percent"]
        )

        self.assertIsNone(
            gpu["temperature_c"]
        )

    def test_multiple_gpus(self):

        output = (
            "0, NVIDIA GPU 1, 10, 1024, 4096, 45\n"
            "1, NVIDIA GPU 2, 20, 2048, 8192, 55\n"
        )

        devices = parse_gpu_csv(output)

        self.assertEqual(
            len(devices), 2
        )

        self.assertEqual(
            devices[1]["memory_total_mib"],
            8192.0,
        )

    def test_missing_nvidia_smi(self):

        with patch(
            "app.api.gpu_monitor.find_nvidia_smi",
            return_value=None,
        ):

            result = query_gpu()

        self.assertFalse(
            result["available"]
        )

        self.assertEqual(
            result["devices"], []
        )

    def test_gpu_timeout(self):

        with patch(
            "app.api.gpu_monitor.find_nvidia_smi",
            return_value="nvidia-smi.exe",
        ), patch(
            "app.api.gpu_monitor.subprocess.run",
            side_effect=subprocess.TimeoutExpired(
                cmd="nvidia-smi",
                timeout=5,
            ),
        ):

            result = query_gpu()

        self.assertFalse(
            result["available"]
        )

    def test_gpu_cache(self):

        snapshot = {
            "available": True,
            "sampled_at": "test",
            "devices": [],
            "message": None,
        }

        with patch(
            "app.api.gpu_monitor._cache", None
        ), patch(
            "app.api.gpu_monitor._cache_time", 0.0
        ), patch(
            "app.api.gpu_monitor.query_gpu",
            return_value=snapshot,
        ) as query:

            get_gpu_snapshot()
            get_gpu_snapshot()

            self.assertEqual(
                query.call_count, 1
            )


if __name__ == "__main__":

    unittest.main(verbosity=2)