import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler

SPACE_ORIGIN = "https://galactus616-image-generator.hf.space"
SPACE_RUN_URL = SPACE_ORIGIN + "/gradio_api/run/generate"
MAX_BODY_BYTES = 16_000
MAX_SPACE_RESPONSE_BYTES = 2_000_000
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


def _completed_result(raw):
    if len(raw) > MAX_SPACE_RESPONSE_BYTES:
        raise ValueError("The image service returned an unexpectedly large response.")

    event_name = ""
    data_lines = []
    for line in raw.decode("utf-8").splitlines():
        if line.startswith("event:"):
            event_name = line.partition(":")[2].strip()
        elif line.startswith("data:"):
            data_lines.append(line.partition(":")[2].strip())
        elif not line.strip() and event_name:
            if event_name == "complete":
                return json.loads("\n".join(data_lines))
            if event_name == "error":
                raise ValueError("The image service could not complete the request.")
            event_name = ""
            data_lines = []

    if event_name == "complete" and data_lines:
        return json.loads("\n".join(data_lines))
    raise ValueError("The image service returned no completed result.")



def _generate_image(prompt):
    request_body = json.dumps({
        "prompt": prompt.strip(),
        "negative_prompt": "",
        "model": "auto",
        "resolution": "auto",
        "aspect_ratio": "16:9",
        "scheduler": "auto",
        "steps": 0,
        "seed": -1,
    }).encode("utf-8")
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    hf_token = os.environ.get("HF_TOKEN", "").strip()
    if hf_token:
        headers["Authorization"] = "Bearer " + hf_token
    request = urllib.request.Request(
        SPACE_RUN_URL,
        data=request_body,
        headers=headers,
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=280) as response:
        raw = response.read(MAX_SPACE_RESPONSE_BYTES + 1)
    if len(raw) > MAX_SPACE_RESPONSE_BYTES:
        raise ValueError("The image service returned an unexpectedly large response.")
    return json.loads(raw.decode("utf-8"))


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
        except urllib.error.HTTPError as error:
            print(f"Image Generator request failed: HTTP {error.code}")
            upstream_error = error.read(4_096).decode("utf-8", errors="replace").lower()
            if "zerogpu" in upstream_error and any(word in upstream_error for word in ("limit", "quota", "exceeded")):
                return self._send(503, {"error": "The Hugging Face Image Generator has reached its ZeroGPU quota. Try again after it resets, or ask the Space owner to configure an HF_TOKEN in Briseis' Vercel environment."})
            if error.code in (401, 403):
                return self._send(502, {"error": "The Image Generator Space denied the request. Check the HF_TOKEN configured in Vercel."})
            if error.code == 429:
                return self._send(429, {"error": "The Image Generator is busy. Wait a moment and try again."})
            return self._send(502, {"error": "The Image Generator is temporarily unavailable. Please try again."})
        except (urllib.error.URLError, TimeoutError, OSError):
            return self._send(502, {"error": "Could not reach the Image Generator. The Space may be starting; try again shortly."})
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
            return self._send(502, {"error": "The Image Generator returned an unusable response. Please try again."})

    def do_GET(self):
        return self._send(405, {"error": "Use POST to generate an image."})

    def log_message(self, format, *args):
        return
