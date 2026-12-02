import re
import threading

from fastapi import HTTPException
from fastapi.responses import StreamingResponse


_operations = {}
_lock = threading.Lock()

MAX_OPERATIONS = 32

OPERATION_ID_PATTERN = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-"
    r"[0-9a-f]{4}-[0-9a-f]{4}-"
    r"[0-9a-f]{12}$"
)


def validate_operation_id(operation_id):

    if not OPERATION_ID_PATTERN.fullmatch(operation_id):

        raise HTTPException(
            status_code=422,
            detail="Invalid operation ID.",
        )


def register_operation(operation_id, stop_event):

    # Older clients without an operation ID
    # can still use the streaming endpoints.

    if operation_id is None:
        return

    validate_operation_id(operation_id)

    with _lock:

        if operation_id in _operations:

            raise HTTPException(
                status_code=409,
                detail="Operation ID already exists.",
            )

        if len(_operations) >= MAX_OPERATIONS:

            raise HTTPException(
                status_code=503,
                detail="Too many active operations.",
            )

        _operations[operation_id] = stop_event


def finish_operation(operation_id, stop_event):

    if operation_id is None:
        return

    with _lock:

        if _operations.get(operation_id) is stop_event:

            del _operations[operation_id]


def cancel_operation(operation_id):

    validate_operation_id(operation_id)

    with _lock:

        stop_event = _operations.get(operation_id)

        if stop_event is None:

            raise HTTPException(
                status_code=404,
                detail="Operation is no longer active.",
            )

        stop_event.set()

    return {
        "operation_id": operation_id,
        "status": "cancellation_requested",
    }


class OperationStreamingResponse(StreamingResponse):

    def __init__(
        self,
        *args,
        stop_event,
        **kwargs,
    ):

        super().__init__(*args, **kwargs)

        self.stop_event = stop_event

    async def __call__(self, scope, receive, send):

        try:

            await super().__call__(
                scope,
                receive,
                send,
            )

        finally:

            self.stop_event.set()