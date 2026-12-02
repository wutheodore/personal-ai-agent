import json
import os
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler

MODEL = "qwen3.7-flash"
MAX_BODY_BYTES = 16_000
MAX_MESSAGES = 10
MAX_MESSAGE_CHARS = 4_000
MAX_TOTAL_CHARS = 12_000
MAX_OUTPUT_TOKENS = 400
SYSTEM_PROMPT = (
    "You are Briseis, a helpful personal AI assistant. "
    "Answer clearly and accurately. If you are unsure, say so. "
    "Do not claim to have performed actions you did not perform."
)
DEFAULT_ORIGINS = {"https://briseis.lol", "https://www.briseis.lol"}


class handler(BaseHTTPRequestHandler):
    def _send(self, status, payload):
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        if self.path.split("?", 1)[0] != "/api/chat":
            return self._send(404, {"error": "Not found."})

        origin = self.headers.get("Origin", "").rstrip("/")
        configured = os.environ.get("BRISEIS_ALLOWED_ORIGINS", "")
        allowed = {
            item.strip().rstrip("/")
            for item in configured.split(",")
            if item.strip()
        } or DEFAULT_ORIGINS
        if origin not in allowed:
            return self._send(403, {"error": "This website origin is not allowed."})

        content_type = self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
        if content_type != "application/json":
            return self._send(415, {"error": "Send a JSON request."})

        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return self._send(400, {"error": "Invalid request size."})
        if length < 1 or length > MAX_BODY_BYTES:
            return self._send(413, {"error": "Message is too large."})

        api_key = os.environ.get("DASHSCOPE_API_KEY", "").strip()
        base_url = os.environ.get("DASHSCOPE_BASE_URL", "").strip().rstrip("/")
        if not api_key or not base_url:
            return self._send(503, {"error": "The AI service has not been connected yet."})

        parsed = urllib.parse.urlparse(base_url)
        hostname = (parsed.hostname or "").lower()
        is_singapore_workspace = hostname.endswith(".ap-southeast-1.maas.aliyuncs.com")
        is_singapore_dashscope = hostname == "dashscope-intl.aliyuncs.com"
        if (
            parsed.scheme != "https"
            or parsed.path.rstrip("/") != "/compatible-mode/v1"
            or not (is_singapore_workspace or is_singapore_dashscope)
        ):
            return self._send(500, {"error": "The Qwen endpoint configuration is invalid."})

        try:
            raw = self.rfile.read(length)
            body = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return self._send(400, {"error": "Invalid JSON request."})

        incoming = body.get("messages") if isinstance(body, dict) else None
        if not isinstance(incoming, list) or not incoming or len(incoming) > MAX_MESSAGES:
            return self._send(400, {"error": "Send up to 10 chat messages."})

        messages = []
        total_chars = 0
        for item in incoming:
            if not isinstance(item, dict) or item.get("role") not in ("user", "assistant"):
                return self._send(400, {"error": "Invalid chat message."})
            content = item.get("content")
            if not isinstance(content, str):
                return self._send(400, {"error": "Invalid chat message."})
            content = content.strip()
            if not content or len(content) > MAX_MESSAGE_CHARS:
                return self._send(400, {"error": "Each message must be between 1 and 4000 characters."})
            total_chars += len(content)
            if total_chars > MAX_TOTAL_CHARS:
                return self._send(413, {"error": "The conversation is too long. Start a new chat."})
            messages.append({"role": item["role"], "content": content})

        if messages[-1]["role"] != "user":
            return self._send(400, {"error": "The latest chat message must be from you."})

        payload = {
            "model": MODEL,
            "messages": [{"role": "system", "content": SYSTEM_PROMPT}, *messages],
            "enable_thinking": False,
            "stream": False,
            "temperature": 0.3,
            "max_tokens": MAX_OUTPUT_TOKENS,
        }
        request = urllib.request.Request(
            base_url + "/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": "Bearer " + api_key,
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=35) as response:
                result = json.loads(response.read().decode("utf-8"))
            reply = result["choices"][0]["message"]["content"]
            if not isinstance(reply, str) or not reply.strip():
                return self._send(502, {"error": "Qwen returned no answer. Please try again."})
            return self._send(200, {"reply": reply.strip()})
        except urllib.error.HTTPError:
            return self._send(502, {"error": "The Qwen request failed. Please check the service setup."})
        except (urllib.error.URLError, TimeoutError, KeyError, IndexError, TypeError, ValueError):
            return self._send(502, {"error": "Qwen is temporarily unavailable. Please try again."})

    def do_GET(self):
        return self._send(405, {"error": "Use POST to send a chat message."})

    def log_message(self, format, *args):
        # Avoid logging request bodies or provider credentials.
        return