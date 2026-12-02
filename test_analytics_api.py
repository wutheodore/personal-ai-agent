import sys
import json
import time
import http.client

from statistics import median


HOST = "127.0.0.1"

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8000

TOKEN = sys.stdin.readline().strip()

if len(TOKEN) != 64:
    raise SystemExit("Valid API access token required.")


def request(path, token=TOKEN):

    headers = {
        "Accept": "application/json",
    }

    if token is not None:
        headers["Authorization"] = f"Bearer {token}"

    connection = http.client.HTTPConnection(
        HOST,
        PORT,
        timeout=20,
    )

    started = time.perf_counter()

    try:

        connection.request(
            "GET",
            path,
            headers=headers,
        )

        response = connection.getresponse()

        body = response.read()

        elapsed_ms = (
            time.perf_counter() - started
        ) * 1000

        return (
            response.status,
            json.loads(body),
            elapsed_ms,
            response.getheader("Cache-Control", ""),
        )

    finally:
        connection.close()


def check(name, condition):

    if not condition:
        raise AssertionError(name)

    print(f"PASS: {name}")


def security_tests():

    for endpoint in [
        "/api/analytics/performance",
        "/api/analytics/gpu",
    ]:

        status, _, _, _ = request(
            endpoint,
            token=None,
        )

        check(
            f"{endpoint}: missing token rejected",
            status == 401,
        )

        status, _, _, _ = request(
            endpoint,
            token="invalid-test-token",
        )

        check(
            f"{endpoint}: invalid token rejected",
            status == 401,
        )

        status, data, _, cache = request(endpoint)

        check(
            f"{endpoint}: valid token accepted",
            status == 200,
        )

        check(
            f"{endpoint}: no-store response",
            "no-store" in cache.lower(),
        )

        check(
            f"{endpoint}: token not returned",
            TOKEN not in json.dumps(data),
        )


def history_tests():

    for limit in [0, -1, 2001, "invalid"]:

        status, _, _, _ = request(
            f"/api/analytics/performance?limit={limit}"
        )

        check(
            f"Invalid limit {limit} rejected",
            status == 422,
        )

    expected_fields = {
        "id",
        "created_at",
        "kind",
        "operation",
        "outcome",
        "duration_seconds",
        "first_chunk_seconds",
        "tokens_per_second",
        "generated_tokens",
    }

    for limit in [1, 20, 100, 2000]:

        status, data, _, _ = request(
            f"/api/analytics/performance?limit={limit}"
        )

        check(
            f"Valid limit {limit} accepted",
            status == 200,
        )

        records = data["records"]

        summary = data["summary"]

        check(
            f"Record limit {limit} respected",
            len(records) <= limit,
        )

        check(
            "Summary count matches records",
            summary["total_operations"] == len(records),
        )

        check(
            "Outcome totals are consistent",
            (
                summary["completed_operations"]
                + summary["cancelled_operations"]
                + summary["failed_operations"]
            ) == len(records),
        )

        check(
            "Only approved analytics fields returned",
            all(
                set(record) == expected_fields
                for record in records
            ),
        )


def benchmark(name, path, samples=5):

    times = []

    for _ in range(samples):

        status, _, elapsed, _ = request(path)

        if status != 200:

            raise RuntimeError(
                f"Benchmark failed: HTTP {status}"
            )

        times.append(elapsed)

    print(f"\n{name}")

    print(f"Samples: {len(times)}")
    print(f"Minimum: {min(times):.2f} ms")
    print(f"Median:  {median(times):.2f} ms")
    print(f"Maximum: {max(times):.2f} ms")


if __name__ == "__main__":

    print(f"\nTesting API on port {PORT}")

    print("\nAUTHENTICATION TESTS")
    security_tests()

    print("\nHISTORY VALIDATION TESTS")
    history_tests()

    print("\nAPI RESPONSE TIME BENCHMARK")

    benchmark(
        "Performance analytics - 100 records maximum",
        "/api/analytics/performance?limit=100",
    )

    benchmark(
        "Performance analytics - 2000 records maximum",
        "/api/analytics/performance?limit=2000",
    )

    benchmark(
        "GPU snapshot - cached or fresh",
        "/api/analytics/gpu",
    )

    print("\nALL API VALIDATION TESTS PASSED")
    