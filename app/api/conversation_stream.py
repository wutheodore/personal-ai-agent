import asyncio
import sqlite3
import threading
import time
import logging

from contextlib import closing

from fastapi import HTTPException

from app.core.streaming import StreamingEngine
from app.api.performance import save_measurement
from app.workspace.scoped_agent import parse_message, COMMANDS
from app.workspace.scoped_stream import prepare_scoped_stream

from app.api.streaming_routes import encode_event

from app.api.cancellation import (
    register_operation,
    finish_operation,
    OperationStreamingResponse,
)

from app.workspace.conversation_store import (
    ConversationNotFound,
    ConversationArchived,
    ProjectScopeChanged,
)

from app.workspace.conversation_chat import (
    validate_message,
    build_context,
    MAX_HISTORY_TURNS,
    MAX_REPLY_CHARS,
)


MAX_EVENTS = 4096


def cancelled_result():

    return {
        "type": "cancelled",
        "message": (
            "Conversation generation stopped. "
            "No completed turn was saved."
        ),
    }


def stream_worker(
    store,
    conversation_id,
    message,
    publish,
    stop_event,
    engine_factory=StreamingEngine,
    *,
    legacy=None,
):

    try:

        if legacy is None:
            message = validate_message(message)
            command, argument = "", ""
        else:
            message, command, argument = parse_message(message)

        snapshot = store.get(
            conversation_id,
            limit=MAX_HISTORY_TURNS,
        )

        if snapshot["conversation"]["archived"]:

            raise ConversationArchived()

        publish({
            "type": "start",
            "mode": "conversation" if legacy is None else "scoped",
            "conversation_id": conversation_id,
        })

        if stop_event.is_set():
            return cancelled_result()

        route = "chat"
        footer = ""
        immediate_reply = None
        if legacy is None:
            context = build_context(snapshot["turns"], message)
        else:
            route, context, immediate_reply, footer = prepare_scoped_stream(
                snapshot, message, command, argument, legacy, stop_event, publish, store=store,
            )
        if stop_event.is_set():
            return cancelled_result()

        if immediate_reply is not None:
            # Tool output is a completed result, not fabricated token deltas.
            return commit_result(store, conversation_id, message, immediate_reply,
                                 {}, stop_event, route if legacy is not None else None,
                                 project_id=snapshot["conversation"].get("project_id"))

        engine = engine_factory()

        chunks = []

        total_chars = 0

        event_count = 0

        completed = False

        metrics = {}

        with closing(
            engine.stream_chat(
                context,
                stop_event=stop_event,
            )
        ) as stream:

            for event in stream:

                if stop_event.is_set():

                    return cancelled_result()

                event_count += 1

                if event_count > MAX_EVENTS:

                    raise RuntimeError(
                        "Too many stream events."
                    )

                event_type = event.get("type")

                if event_type == "delta":

                    text = event.get("text")

                    if not isinstance(text, str):

                        raise RuntimeError(
                            "Invalid model output."
                        )

                    total_chars += len(text)

                    if total_chars > MAX_REPLY_CHARS:

                        raise RuntimeError(
                            "Model output exceeded limit."
                        )

                    chunks.append(text)

                    publish({
                        "type": "delta",
                        "text": text,
                    })

                elif event_type == "done":

                    metrics = {
                        key: event.get(key)
                        for key in (
                            "eval_count",
                            "tokens_per_second",
                            "first_chunk_seconds",
                            "elapsed_seconds",
                            "done_reason",
                        )
                    }

                    completed = True

                    break

                else:

                    raise RuntimeError(
                        "Unexpected model event."
                    )

        if stop_event.is_set():

            return cancelled_result()

        if not completed:

            raise RuntimeError(
                "Model stream ended before completion."
            )

        reply = "".join(chunks).strip()

        if not reply:

            raise RuntimeError(
                "Model returned an empty response."
            )

        reply += footer
        if footer and not stop_event.is_set():
            publish({"type": "delta", "text": footer})
        return commit_result(store, conversation_id, message, reply, metrics,
                             stop_event, route if legacy is not None else None,
                             project_id=snapshot["conversation"].get("project_id"))

    except ConversationNotFound:

        raise HTTPException(
            status_code=404,
            detail="Conversation not found.",
        )

    except ConversationArchived:

        raise HTTPException(
            status_code=409,
            detail="Conversation is archived.",
        )

    except ProjectScopeChanged:
        raise HTTPException(status_code=409, detail="Conversation project changed; no turn saved.")

    except ValueError:

        raise HTTPException(
            status_code=422,
            detail="Invalid conversation request.",
        )

    except sqlite3.Error:

        raise HTTPException(
            status_code=503,
            detail="Conversation database unavailable.",
        )


def commit_result(store, conversation_id, message, reply, metrics, stop_event, route=None, *, project_id=None):
    if not isinstance(reply, str) or not reply.strip() or len(reply) > MAX_REPLY_CHARS:
        raise RuntimeError("Invalid completed response.")
    reply = reply.strip()
    if stop_event.is_set():
        return cancelled_result()
    saved = (store.append_turn(conversation_id, message, reply, expected_project_id=project_id)
             if route == "project_rag" else store.append_turn(conversation_id, message, reply))
    # A successful commit wins over a late cancellation.
    result = {
        "type": "result", "conversation_id": conversation_id, "reply": reply,
        "turn": {**saved, "user_text": message, "assistant_text": reply},
        "metrics": metrics,
    }
    if route is not None:
        result["route"] = route
    return result


def recorded_worker(store, conversation_id, message, publish, stop_event,
                    *, legacy=None, engine_factory=StreamingEngine, db_path=None):
    started_at = time.perf_counter()
    accepted = False
    result = None
    def track(event):
        nonlocal accepted
        if event.get("type") == "start":
            accepted = True
        publish(event)
    try:
        result = stream_worker(store, conversation_id, message, track, stop_event,
                               engine_factory, legacy=legacy)
        return result
    finally:
        if accepted:
            kind, operation = "stream", "conversation" if legacy is None else "scoped"
            if legacy is not None:
                command = parse_message(message)[1]
                if command in COMMANDS:
                    kind, operation = "command", command
            outcome = {"result": "completed", "cancelled": "cancelled"}.get(
                (result or {}).get("type"), "failed")
            metrics = (result or {}).get("metrics", {}) if outcome == "completed" else {}
            try:
                options = {} if db_path is None else {"db_path": db_path}
                save_measurement(kind, operation, outcome,
                                 time.perf_counter() - started_at, metrics, **options)
            except Exception as error:
                logging.getLogger(__name__).warning(
                    "Conversation performance recording failed: %s", type(error).__name__)


async def create_conversation_stream(
    service,
    store,
    conversation_id,
    message,
    operation_id,
    *,
    scoped=False,
):

    loop = asyncio.get_running_loop()

    events = asyncio.Queue()

    stop_event = threading.Event()

    def publish(event):

        loop.call_soon_threadsafe(
            events.put_nowait,
            event,
        )

    def run():

        return recorded_worker(
            store,
            conversation_id,
            message,
            publish,
            stop_event,
            legacy=service.agent if scoped else None,
        )

    register_operation(
        operation_id,
        stop_event,
    )

    task = asyncio.create_task(
        service.submit(run)
    )

    def finished(future):

        # Retrieve the exception to avoid
        # unhandled task warnings.

        if not future.cancelled():

            future.exception()

        finish_operation(
            operation_id,
            stop_event,
        )

        events.put_nowait(None)

    task.add_done_callback(finished)

    try:

        first_event = await events.get()

        if first_event is None:

            # Validation or worker-busy errors
            # remain ordinary HTTP errors.

            await task

            raise HTTPException(
                status_code=500,
                detail="Stream did not start.",
            )

    except BaseException:

        stop_event.set()

        raise

    async def response_body():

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

                    try:

                        result = task.result()

                        yield encode_event(result)

                    except Exception:

                        yield encode_event({
                            "type": "error",
                            "message": (
                                "Conversation operation failed. "
                                "Refresh conversation history "
                                "before retrying."
                            ),
                        })

                    break

                yield encode_event(event)

        finally:

            stop_event.set()

    return OperationStreamingResponse(
        response_body(),
        stop_event=stop_event,
        media_type="application/x-ndjson",
        headers={
            "Cache-Control": "no-store",
            "X-Accel-Buffering": "no",
        },
    )