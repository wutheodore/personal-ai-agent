import json
import http.client
import time

from typing import Iterator


MODEL_NAME = "qwen3:1.7b"

OLLAMA_HOST = "127.0.0.1"
OLLAMA_PORT = 11434

TEMPERATURE = 0.3
CONTEXT_LENGTH = 4096
MAX_OUTPUT_TOKENS = 1024
REQUEST_TIMEOUT = 180

MAX_LINE_BYTES = 262144
MAX_RESPONSE_CHARS = 100000


class StreamError(RuntimeError):
    pass


def parse_stream(
    response,
    stop_event=None,
) -> Iterator[dict]:

    total_chars = 0

    while True:

        if stop_event is not None and stop_event.is_set():
            return

        line = response.readline(
            MAX_LINE_BYTES + 1
        )

        if stop_event is not None and stop_event.is_set():
            return

        if not line:
            break

        if len(line) > MAX_LINE_BYTES:
            raise StreamError(
                "Streaming record is too large."
            )

        if not line.strip():
            continue

        try:
            record = json.loads(
                line.decode("utf-8")
            )

        except (UnicodeError, ValueError) as error:
            raise StreamError(
                "Invalid JSON streaming record."
            ) from error

        if not isinstance(record, dict):
            raise StreamError(
                "Unexpected streaming record."
            )

        if record.get("error"):
            raise StreamError(
                str(record["error"])
            )

        message = record.get("message", {})

        if not isinstance(message, dict):
            raise StreamError(
                "Invalid message structure."
            )

        if message.get("tool_calls"):
            raise StreamError(
                "Tool calls are not supported "
                "in this streaming engine yet."
            )

        content = message.get("content", "")

        if not isinstance(content, str):
            raise StreamError(
                "Invalid content type."
            )

        if content:

            total_chars += len(content)

            if total_chars > MAX_RESPONSE_CHARS:
                raise StreamError(
                    "Response size limit exceeded."
                )

            yield {
                "type": "delta",
                "text": content,
            }

        if record.get("done") is True:

            eval_count = record.get(
                "eval_count", 0
            )

            eval_duration = record.get(
                "eval_duration", 0
            )

            tokens_per_second = 0.0

            if (
                isinstance(eval_count, int)
                and isinstance(eval_duration, int)
                and eval_duration > 0
            ):
                tokens_per_second = (
                    eval_count
                    / (eval_duration / 1_000_000_000)
                )

            yield {
                "type": "done",
                "done_reason": record.get(
                    "done_reason", "unknown"
                ),
                "eval_count": eval_count,
                "total_duration_ns": record.get(
                    "total_duration", 0
                ),
                "tokens_per_second": round(
                    tokens_per_second, 2
                ),
            }

            return

    raise StreamError(
        "Stream ended without a completion record."
    )


class StreamingEngine:

    def stream_chat(
        self,
        messages: list[dict],
        stop_event=None,
    ) -> Iterator[dict]:

        payload = {
            "model": MODEL_NAME,
            "messages": messages,
            "stream": True,
            "think": False,
            "options": {
                "temperature": TEMPERATURE,
                "num_ctx": CONTEXT_LENGTH,
                "num_predict": MAX_OUTPUT_TOKENS,
            },
        }

        body = json.dumps(
            payload,
            ensure_ascii=False,
        ).encode("utf-8")

        connection = http.client.HTTPConnection(
            OLLAMA_HOST,
            OLLAMA_PORT,
            timeout=REQUEST_TIMEOUT,
        )

        started = time.perf_counter()
        first_chunk = None

        try:

            connection.request(
                "POST",
                "/api/chat",
                body=body,
                headers={
                    "Content-Type": "application/json",
                    "Accept": "application/x-ndjson",
                },
            )

            response = connection.getresponse()

            if response.status != 200:
                raise StreamError(
                    f"Ollama HTTP {response.status}"
                )

            for event in parse_stream(
                response,
                stop_event=stop_event,
            ):

                if event["type"] == "delta":

                    if first_chunk is None:

                        first_chunk = (
                            time.perf_counter()
                            - started
                        )

                elif event["type"] == "done":

                    event["first_chunk_seconds"] = (
                        round(first_chunk, 3)
                        if first_chunk is not None
                        else None
                    )

                    event["elapsed_seconds"] = round(
                        time.perf_counter() - started,
                        3,
                    )

                yield event

        except (
            OSError,
            http.client.HTTPException,
        ) as error:

            raise StreamError(
                f"Ollama connection failed: {error}"
            ) from error

        finally:
            connection.close()