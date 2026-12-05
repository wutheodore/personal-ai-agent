import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler

SPACE_ORIGIN = "https://arpthef-ai-generate-image.hf.space"
SPACE_URL = SPACE_ORIGIN + "/run/generate"
MAX_BODY_BYTES = 16_000
DEFAULT_ORIGINS = {"https://briseis.lol", "https://www.briseis.lol"}
ALLOWED_MODELS = {"sdxl", "sd15"}
ALLOWED_SIZES = {512, 768, 1024}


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
    output = payload.get("output") if isinstance(payload, dict) else None
    candidates = output if isinstance(output, list) else [output]
    for candidate in candidates:
        if not isinstance(candidate, dict):
            continue
        mime = candidate.get("mime_type")
        if mime and not str(mime).lower().startswith("image/"):
            continue
        url = candidate.get("url")
        if isinstance(url, str) and url.strip():
            resolved = urllib.parse.urljoin(SPACE_ORIGIN + "/", url.strip())
            parsed = urllib.parse.urlparse(resolved)
            if parsed.scheme == "https" and parsed.hostname == urllib.parse.urlparse(SPACE_ORIGIN).hostname:
                return resolved
        path = candidate.get("path")
        if isinstance(path, str) and path.strip():
            file_path = urllib.parse.quote(path.strip(), safe="/")
            return SPACE_ORIGIN + "/gradio_api/file=" + file_path
    return None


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
        negative_prompt = body.get("negative_prompt", "")
        model = body.get("model", "sdxl")
        width = body.get("width", 512)
        height = body.get("height", 512)
        steps = body.get("steps", 20)
        seed = body.get("seed", 3)
        if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 2000:
            return self._send(400, {"error": "Enter a prompt of up to 2,000 characters."})
        if not isinstance(negative_prompt, str) or len(negative_prompt) > 2000:
            return self._send(400, {"error": "The negative prompt must be 2,000 characters or fewer."})
        if not isinstance(model, str) or model not in ALLOWED_MODELS:
            return self._send(400, {"error": "Choose SDXL or SD 1.5."})
        if type(width) is not int or width not in ALLOWED_SIZES or type(height) is not int or height not in ALLOWED_SIZES:
            return self._send(400, {"error": "Image width and height must be 512, 768, or 1,024."})
        if type(steps) is not int or not 10 <= steps <= 50:
            return self._send(400, {"error": "Steps must be between 10 and 50."})
        if type(seed) is not int or not 0 <= seed <= 2_147_483_647:
            return self._send(400, {"error": "Seed must be a whole number from 0 to 2,147,483,647."})

        request_body = json.dumps({
            "prompt": prompt.strip(),
            "negative_prompt": negative_prompt.strip(),
            "model": model,
            "width": width,
            "height": height,
            "steps": steps,
            "seed": seed,
        }).encode("utf-8")
        request = urllib.request.Request(
            SPACE_URL,
            data=request_body,
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=40) as response:
                raw = response.read(2_000_001)
            if len(raw) > 2_000_000:
                return self._send(502, {"error": "The image service returned an unexpectedly large response."})
            try:
                result = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                return self._send(502, {"error": "The image service returned an unreadable response."})
            image_url = _image_url(result)
            if not image_url:
                return self._send(502, {"error": "The image service did not return a displayable image. Please try again."})
            return self._send(200, {"imageUrl": image_url, "model": model, "width": width, "height": height, "seed": seed})
        except urllib.error.HTTPError as error:
            print(f"Image Generator request failed: HTTP {error.code}")
            if error.code in (401, 403):
                return self._send(502, {"error": "The Image Generator Space denied the request."})
            if error.code == 422:
                return self._send(400, {"error": "The Image Generator could not process these settings."})
            if error.code == 429:
                return self._send(429, {"error": "The Image Generator is busy. Wait a moment and try again."})
            return self._send(502, {"error": "The Image Generator is temporarily unavailable. Please try again."})
        except (urllib.error.URLError, TimeoutError, OSError):
            return self._send(502, {"error": "Could not reach the Image Generator. The Space may be starting; try again shortly."})

    def do_GET(self):
        return self._send(405, {"error": "Use POST to generate an image."})

    def log_message(self, format, *args):
        return
