import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler

DEFAULT_MODEL = "gemini-3.8-flash"
MAX_BODY_BYTES = 16_000
MAX_MESSAGES = 10
MAX_MESSAGE_CHARS = 4_000
MAX_TOTAL_CHARS = 12_000
MAX_OUTPUT_TOKENS = 400
SYSTEM_PROMPT = (
    "You are Briseis, a helpful personal AI assistant. "
    "Answer clearly and accurately. If you are unsure, say so. "
    "Do not claim to have performed actions you did not perform. "
    "Use web sources for recent or changing facts when Google Search is enabled. "
    "If live search is unavailable, say when you cannot verify up-to-date information."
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

        origin = self.headers.get("Origin", "").strip().lower().rstrip("/")
        configured = os.environ.get("BRISEIS_ALLOWED_ORIGINS", "")
        allowed = {
            item.strip().lower().rstrip("/")
            for item in configured.split(",")
            if item.strip()
        } or set(DEFAULT_ORIGINS)

        # Vercel provides exact hostnames for each deployment and branch preview.
        # Allow only those project-assigned .vercel.app URLs; do not wildcard the domain.
        for variable in ("VERCEL_URL", "VERCEL_BRANCH_URL"):
            hostname = os.environ.get(variable, "").strip().lower().rstrip(".")
            if re.fullmatch(r"[a-z0-9.-]+\.vercel\.app", hostname):
                allowed.add("https://" + hostname)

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

        api_key = os.environ.get("GEMINI_API_KEY", "").strip()
        if not api_key:
            return self._send(503, {"error": "Gemini is not configured yet. Add GEMINI_API_KEY in Vercel."})

        search_grounding = os.environ.get("GEMINI_SEARCH_GROUNDING", "").strip().lower() in {"1", "true", "yes", "on"}

        model = os.environ.get("GEMINI_MODEL", DEFAULT_MODEL).strip()
        if not model or not re.fullmatch(r"[A-Za-z0-9._-]+", model):
            return self._send(500, {"error": "The Gemini model setting is invalid."})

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
            messages.append({
                "role": "model" if item["role"] == "assistant" else "user",
                "parts": [{"text": content}],
            })

        if messages[-1]["role"] != "user":
            return self._send(400, {"error": "The latest chat message must be from you."})

        system_prompt = SYSTEM_PROMPT
        if search_grounding:
            system_prompt += " Google Search is available: use it for current events, dates, officeholders, prices, laws, and other facts that may have changed. Base current claims on the search results and do not invent citations."
        else:
            system_prompt += " You do not have live web search for this request; be transparent when a question depends on current or changing facts."

        payload = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": messages,
            "generationConfig": {
                "temperature": 0.3,
                "maxOutputTokens": MAX_OUTPUT_TOKENS,
            },
        }
        if search_grounding:
            payload["tools"] = [{"googleSearch": {}}]

        model_path = urllib.parse.quote(model, safe="._-")
        request = urllib.request.Request(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model_path}:generateContent",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "x-goog-api-key": api_key,
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=35) as response:
                result = json.loads(response.read().decode("utf-8"))
            candidates = result.get("candidates") or []
            candidate = candidates[0] if candidates else {}
            parts = candidate.get("content", {}).get("parts", [])
            reply = "".join(
                part.get("text", "")
                for part in parts
                if isinstance(part, dict) and isinstance(part.get("text"), str)
            ).strip()
            if not reply:
                return self._send(502, {"error": "Gemini returned no text. Please try again."})
            grounding = candidate.get("groundingMetadata") or {}
            sources = []
            seen_urls = set()
            for chunk in grounding.get("groundingChunks", []):
                web = chunk.get("web") if isinstance(chunk, dict) else None
                uri = web.get("uri", "") if isinstance(web, dict) else ""
                parsed_uri = urllib.parse.urlsplit(uri)
                if parsed_uri.scheme not in ("http", "https") or not parsed_uri.netloc or uri in seen_urls:
                    continue
                seen_urls.add(uri)
                sources.append({
                    "url": uri,
                    "title": str(web.get("title") or parsed_uri.netloc)[:200],
                })
                if len(sources) >= 5:
                    break
            search_entry = grounding.get("searchEntryPoint") or {}
            search_suggestions = search_entry.get("renderedContent", "") if isinstance(search_entry, dict) else ""
            return self._send(200, {
                "reply": reply,
                "sources": sources,
                "searchSuggestions": search_suggestions if isinstance(search_suggestions, str) else "",
            })
        except urllib.error.HTTPError as error:
            provider_status = ""
            try:
                error_body = json.loads(error.read().decode("utf-8"))
                provider_status = str(error_body.get("error", {}).get("status", ""))
            except (UnicodeDecodeError, json.JSONDecodeError, AttributeError):
                pass

            # Log only status metadata; never log the API key or submitted chat.
            print(f"Gemini API request failed: HTTP {error.code} {provider_status}".strip())
            if error.code == 429 or provider_status == "RESOURCE_EXHAUSTED":
                if search_grounding:
                    return self._send(429, {"error": "Google Search grounding needs active Google billing and available Gemini quota. Check Google billing and API usage limits."})
                return self._send(429, {"error": "Gemini's usage limit was reached. Check your Google AI Studio usage limits or try again later."})
            if error.code in (401, 403):
                return self._send(502, {"error": "Gemini rejected the API key. Check that GEMINI_API_KEY is valid and the Gemini API is enabled."})
            if error.code == 400:
                return self._send(502, {"error": "Gemini rejected the request. Check the model setting and try again."})
            return self._send(502, {"error": "Gemini is temporarily unavailable. Please try again later."})
        except (urllib.error.URLError, TimeoutError, KeyError, IndexError, TypeError, ValueError):
            return self._send(502, {"error": "Gemini is temporarily unavailable. Please try again later."})

    def do_GET(self):
        return self._send(405, {"error": "Use POST to send a chat message."})

    def log_message(self, format, *args):
        # Avoid logging request bodies or provider credentials.
        return