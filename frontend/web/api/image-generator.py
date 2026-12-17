import json
import os
import re
import urllib.parse
from http.server import BaseHTTPRequestHandler

SPACE_ORIGIN = "https://galactus616-image-generator.hf.space"
MAX_BODY_BYTES = 16_000
DEFAULT_ORIGINS = {"https://briseis.lol", "https://www.briseis.lol"}


def _allowed_origins():
    configured = os.environ.get("BRISEIS_ALLOWED_ORIGINS", "")
    allowed = {
        item.strip().lower().rstrip("/")
        for item in configured.split(",")
        if item.strip()
    } or set(DEFAULT_ORIGINS)
    for variable in ("VERCEL_URL", "VERCEL_BRANCH_URL"):
        hostname = os.environ.get(variable, "").strip().lower().rstrip(".")
        if re.fullmatch(r"[a-z0-9.-]+\.vercel\.app", hostname):
            allowed.add("https://" + hostname)
    return allowed


def _image_url(payload):
    if isinstance(payload, dict):
        candidates = payload.get("data", payload.get("output", [payload]))
    else:
        candidates = payload
    if not isinstance(candidates, list):
        candidates = [candidates]

    for candidate in candidates:
        if isinstance(candidate, str):
            if re.fullmatch(r"data:image/(?:png|jpeg|webp);base64,[A-Za-z0-9+/]*={0,2}", candidate, re.IGNORECASE):
                return candidate
            if candidate.startswith("https://"):
                parsed = urllib.parse.urlparse(candidate)
                if parsed.hostname == urllib.parse.urlparse(SPACE_ORIGIN).hostname:
                    return candidate
            continue
        if not isinstance(candidate, dict):
            continue
        mime = candidate.get("mime_type")
        if mime and not str(mime).lower().startswith("image/"):
            continue
        url = candidate.get("url")
        if isinstance(url, str) and url.strip():
            inline = _image_url(url.strip()) if url.strip().lower().startswith("data:image/") else None
            if inline:
                return inline
            resolved = urllib.parse.urljoin(SPACE_ORIGIN + "/", url.strip())
            parsed = urllib.parse.urlparse(resolved)
            if parsed.scheme == "https" and parsed.hostname == urllib.parse.urlparse(SPACE_ORIGIN).hostname:
                return resolved
        path = candidate.get("path")
        if isinstance(path, str) and path.strip():
            file_path = urllib.parse.quote(path.strip(), safe="/")
            return SPACE_ORIGIN + "/gradio_api/file=" + file_path
    return None


def _generate_image(prompt):
    from gradio_client import Client

    client = Client(
        "Galactus616/Image_Generator",
        token=os.environ["HF_TOKEN"].strip(),
        download_files=False,
        verbose=False,
        analytics_enabled=False,
    )
    outputs = client.predict(
        prompt.strip(), "", "auto", "auto", "16:9", "auto", 0, -1,
        api_name="/generate",
    )
    if not isinstance(outputs, (tuple, list)) or not outputs:
        raise ValueError("The image service returned no image.")
    return {"output": outputs[0]}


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
        if self.path.split("?", 1)[0] != "/api/image-generator":
            return self._send(404, {"error": "Not found."})
        origin = self.headers.get("Origin", "").strip().lower().rstrip("/")
        if origin not in _allowed_origins():
            return self._send(403, {"error": "This website origin is not allowed."})
        if self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower() != "application/json":
            return self._send(415, {"error": "Send a JSON request."})
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return self._send(400, {"error": "Invalid request size."})
        if length < 1 or length > MAX_BODY_BYTES:
            return self._send(413, {"error": "The image request is too large."})
        try:
            body = json.loads(self.rfile.read(length).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return self._send(400, {"error": "Invalid JSON request."})
        if not isinstance(body, dict):
            return self._send(400, {"error": "Invalid image request."})

        prompt = body.get("prompt")
        if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 2000:
            return self._send(400, {"error": "Enter a prompt of up to 2,000 characters."})

        hf_token = os.environ.get("HF_TOKEN", "").strip()
        if not hf_token:
            return self._send(503, {"error": "The Image Generator is not configured yet. Ask the Briseis administrator to finish its server setup."})
        try:
            result = _generate_image(prompt)
            image_url = _image_url(result)
            if not image_url:
                return self._send(502, {"error": "The image service did not return a displayable image. Please try again."})
            return self._send(200, {"imageUrl": image_url})
        except Exception as error:
            # Gradio can report errors through several transport and app exception types.
            # Avoid logging tokens, prompts, or raw upstream responses.
            print(f"Image Generator request failed: {type(error).__name__}")
            detail = str(error).lower()
            if "zerogpu" in detail and any(word in detail for word in ("limit", "quota", "exceeded")):
                return self._send(503, {"error": "Hugging Face ZeroGPU quota is currently unavailable. Please try again later."})
            return self._send(502, {"error": "The Image Generator could not complete the request. Please try again."})

    def do_GET(self):
        return self._send(405, {"error": "Use POST to generate an image."})

    def log_message(self, format, *args):
        return
