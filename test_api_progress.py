import sys
import json
import time
import http.client


HOST = "127.0.0.1"

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8000

TOKEN = sys.stdin.readline().strip()

if len(TOKEN) != 64:
    raise SystemExit("Valid API token required.")


def request(path, body=None, token=TOKEN):

    connection = http.client.HTTPConnection(
        HOST,
        PORT,
        timeout=240,
    )

    headers = {}

    if token is not None:
        headers["Authorization"] = f"Bearer {token}"

    if body is not None:
        headers["Content-Type"] = "application/json"

    try:

        connection.request(
            "POST" if body is not None else "GET",
            path,
            body=(
                json.dumps(body).encode("utf-8")
                if body is not None
                else None
            ),
            headers=headers,
        )

        response = connection.getresponse()

        return response.status, response.read().decode("utf-8")

    finally:
        connection.close()


def check_status(name, expected, actual):

    if actual != expected:
        raise AssertionError(
            f"{name}: expected {expected}, got {actual}"
        )

    print(f"PASS: {name} - HTTP {actual}")


def run_progress(command):

    connection = http.client.HTTPConnection(
        HOST,
        PORT,
        timeout=240,
    )

    started = time.perf_counter()

    events = []
    result = None

    print(f"\nCOMMAND: {command}")

    try:

        connection.request(
            "POST",
            "/api/command/progress",
            body=json.dumps({
                "command": command
            }).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {TOKEN}",
                "Content-Type": "application/json",
                "Accept": "application/x-ndjson",
            },
        )

        response = connection.getresponse()

        check_status(
            "Progress request",
            200,
            response.status,
        )

        if "application/x-ndjson" not in response.getheader(
            "Content-Type", ""
        ):
            raise AssertionError("Invalid content type.")

        while True:

            line = response.readline()

            if not line:
                break

            if not line.strip():
                continue

            event = json.loads(line.decode("utf-8"))

            if result is not None:
                raise AssertionError(
                    "Unexpected event after result."
                )

            events.append(event)

            elapsed = time.perf_counter() - started

            if event["type"] == "start":

                print(
                    f"[{elapsed:.2f}s] Started",
                    flush=True,
                )

            elif event["type"] == "progress":

                print(
                    f"[{elapsed:.2f}s] "
                    f"{event['message']}",
                    flush=True,
                )

            elif event["type"] == "result":

                result = event

                print("\nFINAL REPLY:")
                print(result["reply"])

            elif event["type"] == "error":

                raise RuntimeError(event["message"])

            else:
                raise AssertionError(
                    "Unknown event type."
                )

    finally:
        connection.close()

    if (
        not events
        or events[0]["type"] != "start"
        or result is None
    ):
        raise AssertionError(
            "Incomplete progress stream."
        )

    return result, events


def main():

    endpoint = "/api/command/progress"

    print("AUTHENTICATION AND SAFETY")

    for name, token, expected in [
        ("Missing token", None, 401),
        ("Invalid token", "invalid-token", 401),
    ]:

        status, _ = request(
            endpoint,
            {"command": "/calc 25*48"},
            token,
        )

        check_status(name, expected, status)

    for command in [
        "/approve 12345678",
        "/apply 12345678",
        "/run python test_demo.py",
        "/unknowncommand",
    ]:

        status, _ = request(
            endpoint,
            {"command": command},
        )

        check_status(
            f"Blocked: {command}",
            400,
            status,
        )

    status, body = request("/api/status")

    check_status("Existing API status", 200, status)

    state = json.loads(body)

    if (
        state.get("pending_execution")
        or state.get("pending_edit")
        or (state.get("workflow") or {}).get("status") == "ACTIVE"
        or (state.get("task") or {}).get("status") == "ACTIVE"
    ):
        raise RuntimeError(
            "Finish the current task before testing."
        )

    print("\nCALCULATOR TEST")

    result, _ = run_progress("/calc 25*48")

    assert "1200" in result["reply"]

    print("PASS: Calculator returned 1200")

    print("\nWORKFLOW TEST")

    status, body = request(
        "/api/command",
        {"command": "/workflow inspect demo.py"},
    )

    check_status("Workflow creation", 200, status)

    created = json.loads(body)

    workflow = created["state"]["workflow"]

    assert workflow["status"] == "ACTIVE"
    assert workflow["kind"] == "inspect"
    assert workflow["step"] == 0

    result, events = run_progress("/wfauto")

    state = result["state"]
    workflow = state["workflow"]

    assert workflow["status"] == "COMPLETED"
    assert workflow["step"] == 3
    assert workflow["total_steps"] == 3

    started_steps = [
        event for event in events
        if event.get("message", "").startswith(
            "Starting workflow step "
        )
    ]

    finished_steps = [
        event for event in events
        if event.get("message", "").startswith(
            "Workflow progress: "
        )
    ]

    assert len(started_steps) == 3
    assert len(finished_steps) == 3

    assert not state.get("pending_execution")
    assert not state.get("pending_edit")

    print("PASS: All three workflow steps reported")

    status, _ = request("/api/status")

    check_status(
        "Service available after workflow",
        200,
        status,
    )

    print("\nALL LIVE PROGRESS TESTS PASSED")


if __name__ == "__main__":
    main()