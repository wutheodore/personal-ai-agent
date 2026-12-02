import json
import urllib.request
import urllib.error

from app.config import (
    OLLAMA_URL,
    MODEL_NAME,
    TEMPERATURE,
    CONTEXT_LENGTH,
    MAX_OUTPUT_TOKENS,
    REQUEST_TIMEOUT,
)


class OllamaEngine:
    def __init__(self, model=MODEL_NAME):
        self.model = model

    def chat_message(self, messages, tools=None, think=False):
        payload = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "think": think,
            "options": {
                "temperature": 0 if tools else TEMPERATURE,
                "num_ctx": CONTEXT_LENGTH,
                "num_predict": MAX_OUTPUT_TOKENS,
            },
        }

        if tools:
            payload["tools"] = tools

        request = urllib.request.Request(
            OLLAMA_URL,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )

        try:
            with urllib.request.urlopen(
                request,
                timeout=REQUEST_TIMEOUT
            ) as response:
                result = json.loads(
                    response.read().decode("utf-8")
                )

                return result["message"]

        except urllib.error.HTTPError as error:
            details = error.read().decode(
                "utf-8", errors="replace"
            )
            raise RuntimeError(
                f"Ollama HTTP error: {details}"
            ) from error

        except urllib.error.URLError as error:
            raise RuntimeError(
                f"Cannot connect to Ollama: {error}"
            ) from error

        except TimeoutError as error:
            raise RuntimeError(
                "Ollama request timed out."
            ) from error

    def chat(self, messages):
        message = self.chat_message(messages)
        return message.get("content", "")