import base64
import binascii
import json
import os
import re
import urllib.error
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler

MAX_BODY_BYTES = 4_100_000
MAX_AUDIO_BYTES = 2_800_000
SPACE_URL = "https://nobinai-voice-hecker.hf.space/predict"
DEFAULT_ORIGINS = {"https://briseis.lol", "https://www.briseis.lol"}
AUDIO_TYPES = {
    ".wav": "audio/wav",
    ".mp3": "audio/mp3",
    ".ogg": "audio/ogg",
    ".mp4": "video/mp4",
}

def _safe_name(value):
    value = str(value or "audio").replace("\\", "/").split("/")[-1]
    value = re.sub(r"[^A-Za-z0-9._-]", "_", value)
    return value[:120] or "audio"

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
        if self.path.split("?", 1)[0] != "/api/voice-check":
            return self._send(404, {"error": "Not found."})

        origin = self.headers.get("Origin", "").strip().lower().rstrip("/")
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
        if origin not in allowed:
            return self._send(403, {"error": "This website origin is not allowed."})

        if self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower() != "application/json":
            return self._send(415, {"error": "Send a JSON request."})
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return self._send(400, {"error": "Invalid request size."})
        if length < 1 or length > MAX_BODY_BYTES:
            return self._send(413, {"error": "The audio file is too large. Keep it below 2.8 MB."})
        try:
            body = json.loads(self.rfile.read(length).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return self._send(400, {"error": "Invalid JSON request."})
        if not isinstance(body, dict):
            return self._send(400, {"error": "Invalid audio request."})

        name = body.get("name")
        mime_type = body.get("mimeType")
        encoded = body.get("data")
        if not isinstance(name, str) or not isinstance(encoded, str):
            return self._send(400, {"error": "Choose a WAV, MP3, OGG, or MP4 file."})
        extension = os.path.splitext(name.lower())[1]
        expected_mime = AUDIO_TYPES.get(extension)
        if not expected_mime or mime_type != expected_mime:
            return self._send(400, {"error": "Voice Checker accepts WAV, MP3, OGG, and MP4 files."})
        if len(encoded) > (MAX_AUDIO_BYTES * 4 // 3 + 8):
            return self._send(413, {"error": "The audio file is too large. Keep it below 2.8 MB."})
        try:
            audio = base64.b64decode(encoded, validate=True)
        except (ValueError, binascii.Error):
            return self._send(400, {"error": "The audio file could not be read. Please select it again."})
        if not audio or len(audio) > MAX_AUDIO_BYTES:
            return self._send(413, {"error": "The audio file is empty or too large."})

        boundary = "----BriseisVoiceCheck" + uuid.uuid4().hex
        filename = _safe_name(name).encode("ascii")
        mime = expected_mime.encode("ascii")
        multipart = (
            b"--" + boundary.encode("ascii") + b"\r\n"
            + b'Content-Disposition: form-data; name="file"; filename="' + filename + b'"\r\n'
            + b"Content-Type: " + mime + b"\r\n\r\n"
            + audio + b"\r\n--" + boundary.encode("ascii") + b"--\r\n"
        )
        headers = {
            "Content-Type": "multipart/form-data; boundary=" + boundary,
            "Accept": "application/json",
        }
        api_key = os.environ.get("VOICE_CHECKER_API_KEY", "").strip()
        if api_key:
            headers["x-api-key"] = api_key
        request = urllib.request.Request(SPACE_URL, data=multipart, headers=headers, method="POST")

        try:
            with urllib.request.urlopen(request, timeout=40) as response:
                raw = response.read().decode("utf-8", errors="replace")
            try:
                result = json.loads(raw)
            except json.JSONDecodeError:
                result = raw.strip()
            if result in (None, ""):
                return self._send(502, {"error": "Voice Checker returned an empty result."})
            return self._send(200, {
                "result": result,
                "model": "voice-checker-josjis",
                "note": "The model analyzes up to 2 seconds of audio. Its confidence is not calibrated; use the result as an indication, not proof.",
            })
        except urllib.error.HTTPError as error:
            print(f"Voice Checker request failed: HTTP {error.code}")
            if error.code in (401, 403):
                return self._send(502, {"error": "Voice Checker denied the request. The model owner may need to provide an access key."})
            if error.code == 413:
                return self._send(413, {"error": "Voice Checker rejected the audio because it is too large."})
            if error.code == 422:
                return self._send(400, {"error": "Voice Checker could not process this file. Try WAV, MP3, OGG, or MP4 with an audio track."})
            if error.code == 429:
                return self._send(429, {"error": "Voice Checker is temporarily rate-limited. Try again later."})
            return self._send(502, {"error": "Voice Checker is temporarily unavailable. Please try again later."})
        except (urllib.error.URLError, TimeoutError, OSError):
            return self._send(502, {"error": "Could not reach Voice Checker. Please try again later."})

    def do_GET(self):
        return self._send(405, {"error": "Use POST to analyze one WAV, MP3, OGG, or MP4 file."})

    def log_message(self, format, *args):
        return
