import sys
import json
import uuid
import time
import http.client
import threading

from app.api.progress_routes import workflow_progress


HOST = "127.0.0.1"

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8000

TOKEN = sys.stdin.readline().strip()

if len(TOKEN) != 64:
    raise SystemExit("Valid API token required.")


def request(path, token=TOKEN, method="GET"):

    connection = http.client.HTTPConnection(
        HOST,
        PORT,
        timeout=240,
    )

    headers = {}

    if token is not None:
        headers["Authorization"] = f"Bearer {token}"

    try:

        connection.request(
            method,
            path,
            headers=headers,
        )

        response = connection.getresponse()

        return response.status, response.read()

    finally:
        connection.close()


def check(name, actual, expected):

    if actual != expected:

        raise AssertionError(
            f"{name}: expected {expected}, "
            f"received {actual}"
        )

    print(f"PASS: {name} - {actual}")


def test_security():

    operation_id = str(uuid.uuid4())

    path = (
        f"/api/operations/{operation_id}/cancel"
    )

    status, _ = request(
        path,
        token=None,
        method="POST",
    )

    check("Missing token", status, 401)

    status, _ = request(
        path,
        token="invalid-token",
        method="POST",
    )

    check("Invalid token", status, 401)

    status, _ = request(
        path,
        method="POST",
    )

    check("Unknown operation", status, 404)

    status, _ = request(
        "/api/operations/invalid/cancel",
        method="POST",
    )

    check("Invalid operation ID", status, 422)


def test_workflow_boundary():

    stop_event = threading.Event()

    class FakeService:

        def __init__(self):
            self.calls = 0

        def state(self):

            return {
                "workflow": {
                    "id": "test-workflow",
                    "status": "ACTIVE",
                    "step": self.calls,
                    "total_steps": 3,
                },
                "pending_execution": None,
                "pending_edit": None,
                "task": None,
            }

        def command(self, command):

            assert command == "/wfnext"

            self.calls += 1

            return {
                "reply": "Test step completed.",
                "state": self.state(),
            }

    service = FakeService()

    def publish(event):

        if event.get("message", "").startswith(
            "Workflow progress: "
        ):

            stop_event.set()

    result = workflow_progress(
        service,
        publish,
        stop_event,
    )

    assert service.calls == 1
    assert result is None

    print(
        "PASS: Cancellation prevents "
        "the next workflow step"
    )


def test_live_cancellation():

    operation_id = str(uuid.uuid4())

    cancel_path = (
        f"/api/operations/{operation_id}/cancel"
    )

    connection = http.client.HTTPConnection(
        HOST,
        PORT,
        timeout=240,
    )

    body = json.dumps({
        "message": (
            "Write a detailed 800-word explanation "
            "of artificial intelligence, including "
            "examples, applications and limitations."
        )
    }).encode("utf-8")

    stop_sent = False
    cancelled = False
    terminal = None
    chunks = 0

    started = time.perf_counter()

    try:

        connection.request(
            "POST",
            "/api/chat/stream",
            body=body,
            headers={
                "Authorization": f"Bearer {TOKEN}",
                "Content-Type": "application/json",
                "Accept": "application/x-ndjson",
                "X-Agent-Operation-ID": operation_id,
            },
        )

        response = connection.getresponse()

        check(
            "Authenticated stream",
            response.status,
            200,
        )

        while True:

            line = response.readline()

            if not line:
                break

            if not line.strip():
                continue

            event = json.loads(line.decode("utf-8"))
            event_type = event["type"]

            if event_type == "start":

                print("Generation started.")

            elif event_type == "delta":

                print(
                    event["text"],
                    end="",
                    flush=True,
                )

                chunks += 1

                if chunks == 5 and not stop_sent:

                    print("\nRequesting cancellation...")

                    status, _ = request(
                        cancel_path,
                        method="POST",
                    )

                    check(
                        "Cancellation accepted",
                        status,
                        202,
                    )

                    stop_sent = True

            elif event_type == "cancelled":

                cancelled = True
                terminal = event_type

                print("\nOperation stopped.")

            elif event_type == "done":

                terminal = event_type

            elif event_type == "error":

                raise RuntimeError(
                    event.get("message", "Stream failed.")
                )

    finally:
        connection.close()

    if not stop_sent or not cancelled:

        raise AssertionError(
            "Cancellation was not confirmed. "
            f"Terminal event: {terminal}. "
            "The generation may have completed "
            "before the stop request arrived."
        )

    print("Text chunks:", chunks)

    print(
        "Total elapsed:",
        round(time.perf_counter() - started, 3),
        "seconds",
    )

    status, _ = request("/api/status")

    check(
        "Worker available after cancellation",
        status,
        200,
    )

    status, _ = request(
        cancel_path,
        method="POST",
    )

    check(
        "Finished operation cannot be cancelled",
        status,
        404,
    )


if __name__ == "__main__":

    print("\nCANCELLATION SECURITY TESTS")

    test_security()

    print("\nWORKFLOW BOUNDARY TEST")

    test_workflow_boundary()

    print("\nLIVE OLLAMA CANCELLATION TEST")

    test_live_cancellation()

    print("\nALL CANCELLATION TESTS PASSED")