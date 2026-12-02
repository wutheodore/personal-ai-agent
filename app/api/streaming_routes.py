from app.api.performance import measure_operation
import asyncio
import json
import threading

from contextlib import closing

from fastapi import HTTPException
from app.api.cancellation import (
    register_operation,
    finish_operation,
    OperationStreamingResponse,
)

from app.core.streaming import StreamingEngine


MAX_STREAM_EVENTS = 4096


def encode_event(event: dict) -> bytes:

    return (
        json.dumps(
            event,
            ensure_ascii=False,
            allow_nan=False,
        ) + "\n"
    ).encode("utf-8")


async def create_stream_response(
    service,
    message: str,
    operation_id: str | None = None,
):

    message = message.strip()

    if not message:

        raise HTTPException(
            status_code=422,
            detail="Message cannot be empty.",
        )

    if message.startswith("/"):

        raise HTTPException(
            status_code=400,
            detail=(
                "Slash commands must use "
                "the /api/command endpoint."
            ),
        )

    loop = asyncio.get_running_loop()

    events = asyncio.Queue()

    stop_event = threading.Event()

    measurement = {}

    def publish(event: dict):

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

    # This function runs on the existing
    # AgentService worker thread.

    def generate_impl():

        if stop_event.is_set():
            return

        engine = StreamingEngine()

        messages = [
            {
                "role": "system",
                "content": (
                    "You are a helpful personal AI "
                    "assistant. Answer clearly and "
                    "accurately. You are in direct "
                    "conversation mode. You have no "
                    "access to tools, documents or "
                    "stored conversation history."
                ),
            },
            {
                "role": "user",
                "content": message,
            },
        ]

        publish({
            "type": "start",
            "mode": "direct",
        })

        event_count = 0

        with closing(
            engine.stream_chat(
                messages,
                stop_event=stop_event,
            )
        ) as stream:

            for event in stream:

                if stop_event.is_set():
                    return

                event_count += 1

                if event_count > MAX_STREAM_EVENTS:

                    raise RuntimeError(
                        "Streaming event limit exceeded."
                    )

                publish(event)

    # Reuse the existing AgentService submit method
    # so streaming follows the same busy-state rules
    # as normal chat, commands and approvals.

    def generate():

        return measure_operation(
            generate_impl,
            kind="stream",
            operation="direct",
            stop_event=stop_event,
            terminal=measurement,
        )

    register_operation(operation_id, stop_event)

    task = asyncio.create_task(
        service.submit(generate)
    )

    def on_finished(completed_task):

        # Retrieve exceptions even when the client
        # has already disconnected.

        if not completed_task.cancelled():
            completed_task.exception()

        finish_operation(operation_id, stop_event)
        events.put_nowait(None)

    task.add_done_callback(on_finished)

    # Wait until the worker accepts the request.
    # A busy-service error can therefore still
    # return an ordinary HTTP 409 response.

    try:

        first_event = await events.get()

        if first_event is None:

            if task.cancelled():

                raise HTTPException(
                    status_code=503,
                    detail="Streaming request cancelled.",
                )

            task.result()

            raise HTTPException(
                status_code=500,
                detail="Stream could not be started.",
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

                if event.get("type") == "done":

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