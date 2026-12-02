from app.api.performance import measure_operation
import asyncio
import threading

from fastapi import HTTPException
from app.api.cancellation import (
    register_operation,
    finish_operation,
    OperationStreamingResponse,
)

from app.api.streaming_routes import encode_event


PROGRESS_COMMANDS = frozenset({
    "/calc",
    "/system",
    "/read",
    "/check",
    "/review",
    "/rag",
    "/websearch",
    "/papers",
    "/wfnext",
    "/wfauto",
})

MAX_WORKFLOW_STEPS = 12


def normalize_result(result):

    if hasattr(result, "model_dump"):
        result = result.model_dump(mode="json")

    if not isinstance(result, dict):
        raise RuntimeError("Invalid command result.")

    if not isinstance(result.get("reply"), str):
        raise RuntimeError("Invalid command reply.")

    if not isinstance(result.get("state"), dict):
        raise RuntimeError("Invalid agent state.")

    return result


def has_pending_action(state):

    return bool(
        state.get("pending_execution")
        or state.get("pending_edit")
    )


def workflow_progress(
    service,
    publish,
    stop_event,
):

    state = service.state()

    replies = []

    for _ in range(MAX_WORKFLOW_STEPS):

        if stop_event.is_set():
            return None

        workflow = state.get("workflow")

        if (
            not workflow
            or workflow.get("status") != "ACTIVE"
        ):

            if not replies:
                replies.append(
                    "No active workflow to advance."
                )

            break

        if has_pending_action(state):

            publish({
                "type": "progress",
                "message": (
                    "Workflow paused: "
                    "explicit approval required."
                ),
            })

            replies.append(
                "Workflow paused for user approval."
            )

            break

        task = state.get("task")

        if (
            isinstance(task, dict)
            and task.get("status") == "ACTIVE"
        ):
            raise RuntimeError(
                "An active repair task blocks "
                "workflow execution."
            )

        step = workflow.get("step")
        total = workflow.get("total_steps")

        if (
            not isinstance(step, int)
            or not isinstance(total, int)
            or not 0 <= step < total
            or total > MAX_WORKFLOW_STEPS
        ):
            raise RuntimeError(
                "Invalid workflow step information."
            )

        workflow_id = workflow.get("id")

        publish({
            "type": "progress",
            "message": (
                f"Starting workflow step "
                f"{step + 1}/{total}"
            ),
        })

        # Use the existing command interface.
        # This preserves the original workflow
        # validation and approval logic.

        if stop_event.is_set():
            return None

        result = normalize_result(
            service.command("/wfnext")
        )

        replies.append(result["reply"])

        state = result["state"]
        updated = state.get("workflow")

        if (
            not updated
            or updated.get("id") != workflow_id
        ):
            raise RuntimeError(
                "Unexpected workflow state change."
            )

        new_step = updated.get("step")
        status = updated.get("status")

        publish({
            "type": "progress",
            "message": (
                f"Workflow progress: "
                f"{new_step}/{total} | {status}"
            ),
        })

        if has_pending_action(state):

            publish({
                "type": "progress",
                "message": (
                    "Waiting for your approval. "
                    "Nothing is automatically approved."
                ),
            })

            break

        if status != "ACTIVE":
            break

        if new_step == step:

            publish({
                "type": "progress",
                "message": (
                    "Workflow made no further progress. "
                    "Automatic advancement stopped."
                ),
            })

            break

    else:

        publish({
            "type": "progress",
            "message": "Workflow step limit reached.",
        })

    if stop_event.is_set():
        return None

    workflow = state.get("workflow") or {}

    return {
        "reply": (
            "\n\n".join(replies)
            + "\n\nWorkflow status: "
            + str(workflow.get("status", "NONE"))
        ),
        "state": state,
    }


async def create_progress_response(
    service,
    command: str,
    operation_id: str | None = None,
):

    command = command.strip()

    if not command:
        raise HTTPException(
            status_code=422,
            detail="Command cannot be empty.",
        )

    name = command.split(maxsplit=1)[0]

    if name not in PROGRESS_COMMANDS:

        raise HTTPException(
            status_code=400,
            detail=(
                "This command does not support "
                "the progress endpoint."
            ),
        )

    if name == "/wfauto" and command != "/wfauto":

        raise HTTPException(
            status_code=400,
            detail="/wfauto does not accept arguments.",
        )

    loop = asyncio.get_running_loop()

    events = asyncio.Queue()
    stop_event = threading.Event()

    measurement = {}

    def publish(event):

        if not stop_event.is_set():

            if event.get("type") in ("done", "result"):

                measurement.update({
                    key: event.get(key)
                    for key in (
                        "type",
                        "first_chunk_seconds",
                        "tokens_per_second",
                        "eval_count",
                    )
                })

            loop.call_soon_threadsafe(
                events.put_nowait,
                event,
            )

    def run_command_impl():

        if stop_event.is_set():
            return

        publish({
            "type": "start",
            "mode": "command",
            "command": name,
        })

        if name == "/wfauto":

            result = workflow_progress(
                service,
                publish,
                stop_event,
            )

        else:

            publish({
                "type": "progress",
                "message": f"Running {name}",
            })

            if stop_event.is_set():
                return

            result = normalize_result(
                service.command(command)
            )

            publish({
                "type": "progress",
                "message": (
                    f"{name} returned a response."
                ),
            })

        if (
            result is not None
            and not stop_event.is_set()
        ):

            publish({
                "type": "result",
                "reply": result["reply"],
                "state": result["state"],
            })

    # The operation occupies the existing agent
    # worker for the entire workflow.

    def run_command():

        return measure_operation(
            run_command_impl,
            kind="command",
            operation=name,
            stop_event=stop_event,
            terminal=measurement,
        )

    register_operation(operation_id, stop_event)

    task = asyncio.create_task(
        service.submit(run_command)
    )

    def on_finished(completed_task):

        if not completed_task.cancelled():
            completed_task.exception()

        finish_operation(operation_id, stop_event)
        events.put_nowait(None)

    task.add_done_callback(on_finished)

    try:

        first_event = await events.get()

        if first_event is None:

            if task.cancelled():
                raise HTTPException(
                    status_code=503,
                    detail="Progress request cancelled.",
                )

            task.result()

            raise HTTPException(
                status_code=500,
                detail="Progress stream could not start.",
            )

    except BaseException:

        stop_event.set()
        raise


    async def response_body():

        terminal_event = None

        try:

            yield encode_event(first_event)

            while True:

                try:

                    event = await asyncio.wait_for(
                        events.get(),
                        timeout=1.0,
                    )

                except asyncio.TimeoutError:

                    # Blank-line heartbeat.
                    yield b"\n"
                    continue

                if event is None:

                    if (
                        task.cancelled()
                        or task.exception() is not None
                    ):

                        yield encode_event({
                            "type": "error",
                            "message": (
                                "Operation failed. "
                                "Refresh agent status."
                            ),
                        })

                    elif terminal_event is not None:

                        # A completed result wins if
                        # cancellation arrives too late.
                        yield encode_event(terminal_event)

                    elif stop_event.is_set():

                        yield encode_event({
                            "type": "cancelled",
                            "message": (
                                "Operation stopped. "
                                "Completed work is retained."
                            ),
                        })

                    else:

                        yield encode_event({
                            "type": "error",
                            "message": (
                                "Stream ended without a result."
                            ),
                        })

                    break

                if event.get("type") == "result":

                    # Send completion only after
                    # the worker has actually finished.
                    terminal_event = event

                else:

                    yield encode_event(event)

        finally:

            stop_event.set()

    return OperationStreamingResponse(
        response_body(),
        stop_event=stop_event,
        media_type="application/x-ndjson",
        headers={
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "X-Accel-Buffering": "no",
        },
    )