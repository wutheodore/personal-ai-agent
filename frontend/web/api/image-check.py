import base64
import binascii
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler

SPACE_ORIGIN = "https://galactus616-image-checker-newest-09-12-2026.hf.space"
PREDICT_URL = SPACE_ORIGIN + "/run/predict"
MAX_BODY_BYTES = 4_100_000
MAX_IMAGE_BYTES = 2_800_000
MAX_SPACE_RESPONSE_BYTES = 2_000_000
DEFAULT_ORIGINS = {"https://briseis.lol", "https://www.briseis.lol"}
IMAGE_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}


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


def _safe_name(value):
    value = str(value or "image").replace("\\", "/").split("/")[-1]
    value = re.sub(r"[^A-Za-z0-9._-]", "_", value)
    return value[:120] or "image.png"


def _analyze_image(name, mime_type, image):
    encoded = base64.b64encode(image).decode("ascii")
    body = json.dumps({
        "image": {
            "path": None,
            "url": f"data:{mime_type};base64,{encoded}",
            "size": len(image),
            "orig_name": name,
            "mime_type": mime_type,
            "is_stream": False,
            "meta": {"_type": "gradio.FileData"},
        }
    }).encode("utf-8")
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    hf_token = os.environ.get("HF_TOKEN", "").strip()
    if hf_token:
        headers["Authorization"] = f"Bearer {hf_token}"
    request = urllib.request.Request(
        PREDICT_URL,
        data=body,
        headers=headers,
        method="POST",
    )
    try:
        response_context = urllib.request.urlopen(request, timeout=240)
    except urllib.error.HTTPError as error:
        # This Space is public. Retry without a possibly stale or unrelated token
        # when Hugging Face rejects the authenticated request as unauthorized or
        # hides the route behind a 404. Keep the retry body and endpoint identical.
        if not hf_token or error.code not in (401, 403, 404):
            raise
        error.close()
        public_request = urllib.request.Request(
            PREDICT_URL,
            data=body,
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            method="POST",
        )
        response_context = urllib.request.urlopen(public_request, timeout=240)
    with response_context as response:
        raw = response.read(MAX_SPACE_RESPONSE_BYTES + 1)
    if len(raw) > MAX_SPACE_RESPONSE_BYTES:
        raise ValueError("Image Detector returned an unexpectedly large response.")
    return json.loads(raw.decode("utf-8"))

def _normalize_result(result):
    if isinstance(result, dict):
        analysis = result.get("output")
        classification = result.get("output_1")
        details = result.get("output_2")
    elif isinstance(result, list) and len(result) >= 3:
        analysis, classification, details = result[:3]
    else:
        raise ValueError("Image Detector returned an unexpected result format.")
    return {
        "analysis": analysis[:8_000] if isinstance(analysis, str) else "",
        "classification": classification if isinstance(classification, dict) else {},
        "details": details[:8_000] if isinstance(details, str) else "",
    }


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
        if self.path.split("?", 1)[0] != "/api/image-check":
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
            return self._send(413, {"error": "The image is too large. Keep it below 2.8 MB."})
        try:
            body = json.loads(self.rfile.read(length).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return self._send(400, {"error": "Invalid image request."})
        if not isinstance(body, dict):
            return self._send(400, {"error": "Invalid image request."})

        name = body.get("name")
        mime_type = body.get("mimeType")
        encoded = body.get("data")
        if not isinstance(name, str) or not isinstance(encoded, str):
            return self._send(400, {"error": "Choose a PNG, JPG, or WEBP image."})
        extension = os.path.splitext(name.lower())[1]
        expected_mime = IMAGE_TYPES.get(extension)
        if not expected_mime or mime_type != expected_mime:
            return self._send(400, {"error": "Image Detector accepts PNG, JPG, and WEBP images."})
        if len(encoded) > (MAX_IMAGE_BYTES * 4 // 3 + 8):
            return self._send(413, {"error": "The image is too large. Keep it below 2.8 MB."})
        try:
            image = base64.b64decode(encoded, validate=True)
        except (ValueError, binascii.Error):
            return self._send(400, {"error": "The image could not be read. Please select it again."})
        if not image or len(image) > MAX_IMAGE_BYTES:
            return self._send(413, {"error": "The image is empty or too large."})

        try:
            result = _normalize_result(_analyze_image(_safe_name(name), expected_mime, image))
            return self._send(200, result)
        except urllib.error.HTTPError as error:
            print(f"Image Detector request failed: HTTP {error.code}")
            if error.code in (401, 403):
                return self._send(502, {"error": "Image Detector denied the request. Check the Hugging Face Space access settings."})
            if error.code == 404:
                return self._send(502, {"error": "Hugging Face could not find or authorize the Image Detector Space. Check HF_TOKEN and Space access."})
            if error.code == 413:
                return self._send(413, {"error": "Image Detector rejected the image because it is too large."})
            if error.code == 422:
                return self._send(400, {"error": "Image Detector could not process this image. Try PNG, JPG, or WEBP."})
            if error.code == 429:
                return self._send(429, {"error": "Image Detector is rate-limited. Try again later."})
            return self._send(502, {"error": "Image Detector API request failed. Please try again."})
        except (urllib.error.URLError, TimeoutError, OSError):
            return self._send(502, {"error": "Could not reach the Image Detector Space. It may be starting; try again shortly."})
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
            return self._send(502, {"error": "Image Detector returned an unusable response. Please try again."})

    def do_GET(self):
        return self._send(405, {"error": "Use POST to check one PNG, JPG, or WEBP image."})

    def log_message(self, format, *args):
        return
