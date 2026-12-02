import sys
import json
import time
import http.client


HOST = "127.0.0.1"

PORT = (
    int(sys.argv[1])
    if len(sys.argv) > 1
    else 8000
)

# Receive the token through standard input.
# Do not print it or place it in the command line.

TOKEN = sys.stdin.readline().strip()

if len(TOKEN) != 64:

    raise SystemExit(
        "A valid local API token is required."
    )


def request(
    path,
    body=None,
    token=None,
):

    connection = http.client.HTTPConnection(
        HOST,
        PORT,
        timeout=240,
    )

    headers = {
        "Accept": "application/json",
    }

    if token is not None:

        headers["Authorization"] = (
            f"Bearer {token}"
        )

    method = "GET"

    data = None

    if body is not None:

        method = "POST"

        data = json.dumps(
            body
        ).encode("utf-8")

        headers["Content-Type"] = (
            "application/json"
        )

    try:

        connection.request(
            method,
            path,
            body=data,
            headers=headers,
        )

        response = connection.getresponse()

        status = response.status

        result = response.read().decode(
            "utf-8",
            errors="replace",
        )

        return status, result

    finally:
        connection.close()


def check_status(
    name,
    expected,
    actual,
):

    if expected != actual:

        raise AssertionError(
            f"{name}: expected HTTP "
            f"{expected}, received {actual}"
        )

    print(f"PASS: {name} - HTTP {actual}")


def security_tests():

    print("\nAUTHENTICATION AND VALIDATION")
    print("-" * 50)

    body = {
        "message": "Hello"
    }

    status, _ = request(
        "/api/chat/stream",
        body,
    )

    check_status(
        "Missing token",
        401,
        status,
    )

    status, _ = request(
        "/api/chat/stream",
        body,
        "invalid-token",
    )

    check_status(
        "Invalid token",
        401,
        status,
    )

    status, _ = request(
        "/api/chat/stream",
        {"message": ""},
        TOKEN,
    )

    check_status(
        "Empty message",
        422,
        status,
    )

    status, _ = request(
        "/api/chat/stream",
        {"message": "/approve 12345678"},
        TOKEN,
    )

    check_status(
        "Slash command rejected",
        400,
        status,
    )

    status, _ = request(
        "/api/chat/stream",
        {
            "message": "Hello",
            "unexpected": True,
        },
        TOKEN,
    )

    check_status(
        "Unexpected field rejected",
        422,
        status,
    )

    status, _ = request(
        "/api/status",
        token=TOKEN,
    )

    check_status(
        "Existing API status",
        200,
        status,
    )


def live_stream_test():

    print("\nLIVE AUTHENTICATED STREAM")
    print("-" * 50)

    connection = http.client.HTTPConnection(
        HOST,
        PORT,
        timeout=240,
    )

    payload = {
        "message": (
            "Explain machine learning, supervised "
            "learning and unsupervised learning "
            "in approximately 200 words."
        ),
    }

    started = time.perf_counter()

    chunks = 0
    completed = False
    started_event = False
    metrics = None

    try:

        connection.request(
            "POST",
            "/api/chat/stream",
            body=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {TOKEN}",
                "Content-Type": "application/json",
                "Accept": "application/x-ndjson",
            },
        )

        response = connection.getresponse()

        check_status(
            "Authenticated stream",
            200,
            response.status,
        )

        content_type = response.getheader(
            "Content-Type", ""
        )

        if "application/x-ndjson" not in content_type:

            raise AssertionError(
                f"Unexpected content type: {content_type}"
            )

        print("Content type:", content_type)
        print()

        while True:

            line = response.readline()

            if not line:
                break

            if not line.strip():
                continue

            event = json.loads(
                line.decode("utf-8")
            )

            event_type = event.get("type")

            if event_type == "start":

                if started_event:
                    raise AssertionError(
                        "Duplicate start event."
                    )

                started_event = True

                print("Stream accepted.\n")

            elif event_type == "delta":

                if not started_event or completed:

                    raise AssertionError(
                        "Unexpected text event."
                    )

                print(
                    event["text"],
                    end="",
                    flush=True,
                )

                chunks += 1

            elif event_type == "done":

                if completed or not started_event:

                    raise AssertionError(
                        "Unexpected completion event."
                    )

                completed = True
                metrics = event

            elif event_type == "error":

                raise RuntimeError(
                    event.get(
                        "message",
                        "Streaming failed.",
                    )
                )

            else:

                raise AssertionError(
                    f"Unknown event: {event_type}"
                )

    finally:
        connection.close()

    if (
        not started_event
        or not completed
        or chunks < 2
    ):

        raise AssertionError(
            "Streaming test was incomplete."
        )

    print("\n\n" + "=" * 50)
    print("STREAMING RESULTS")
    print("=" * 50)

    print("Port:", PORT)
    print("Text chunks:", chunks)

    print(
        "First model chunk:",
        metrics.get("first_chunk_seconds"),
        "seconds",
    )

    print(
        "Generated tokens:",
        metrics.get("eval_count"),
    )

    print(
        "Tokens per second:",
        metrics.get("tokens_per_second"),
    )

    print(
        "Total client elapsed:",
        round(time.perf_counter() - started, 3),
        "seconds",
    )

    print(
        "Completion reason:",
        metrics.get("done_reason"),
    )

    status, _ = request(
        "/api/status",
        token=TOKEN,
    )

    check_status(
        "Service available after streaming",
        200,
        status,
    )


if __name__ == "__main__":

    security_tests()

    live_stream_test()

    print("\nALL API STREAMING TESTS PASSED")