import hashlib
import ipaddress
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler

SPACE_ORIGIN = "https://galactus616-image-generator.hf.space"
SPACE_RUN_URL = SPACE_ORIGIN + "/run/generate"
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



def _quota_setting(name, default, maximum):
    try:
        value = int(os.environ.get(name, str(default)))
    except (TypeError, ValueError):
        value = default
    return max(1, min(value, maximum))


def _client_ip():
    # Vercel appends the connecting client address to X-Forwarded-For.
    forwarded = [part.strip() for part in self.headers.get("X-Forwarded-For", "").split(",")]
    for candidate in reversed(forwarded):
        try:
            return str(ipaddress.ip_address(candidate))
        except ValueError:
            continue
    return None


_RATE_LIMIT_SCRIPT = """
local minute_count = tonumber(redis.call('GET', KEYS[1]) or '0')
local user_day_count = tonumber(redis.call('GET', KEYS[2]) or '0')
local global_day_count = tonumber(redis.call('GET', KEYS[3]) or '0')
if minute_count >= tonumber(ARGV[1]) then return {0, 1} end
if user_day_count >= tonumber(ARGV[2]) then return {0, 2} end
if global_day_count >= tonumber(ARGV[3]) then return {0, 3} end
minute_count = redis.call('INCR', KEYS[1])
user_day_count = redis.call('INCR', KEYS[2])
global_day_count = redis.call('INCR', KEYS[3])
if minute_count == 1 then redis.call('EXPIRE', KEYS[1], tonumber(ARGV[4])) end
if user_day_count == 1 then redis.call('EXPIRE', KEYS[2], tonumber(ARGV[5])) end
if global_day_count == 1 then redis.call('EXPIRE', KEYS[3], tonumber(ARGV[5])) end
return {1, 0}
"""


def _check_generation_quota(client_ip):
    redis_url = (
        os.environ.get("UPSTASH_REDIS_REST_URL")
        or os.environ.get("KV_REST_API_URL")
        or ""
    ).strip().rstrip("/")
    redis_token = (
        os.environ.get("UPSTASH_REDIS_REST_TOKEN")
        or os.environ.get("KV_REST_API_TOKEN")
        or ""
    ).strip()
    if not redis_url or not redis_token:
        raise RuntimeError("Shared rate-limit storage is not configured.")

    ip_digest = hashlib.sha256(client_ip.encode("utf-8")).hexdigest()[:32]
    now = __import__("datetime").datetime.now(__import__("datetime").timezone.utc)
    day = now.strftime("%Y%m%d")
    minute = now.strftime("%Y%m%d%H%M")
    keys = [
        "{imagegen}:minute:" + ip_digest + ":" + minute,
        "{imagegen}:userday:" + ip_digest + ":" + day,
        "{imagegen}:globalday:" + day,
    ]
    command = [
        "EVAL",
        _RATE_LIMIT_SCRIPT,
        "3",
        *keys,
        str(_quota_setting("IMAGEGEN_MAX_PER_IP_PER_MINUTE", 1, 20)),
        str(_quota_setting("IMAGEGEN_MAX_PER_IP_PER_DAY", 5, 100)),
        str(_quota_setting("IMAGEGEN_MAX_GLOBAL_PER_DAY", 20, 10000)),
        "120",
        "172800",
    ]
    request = urllib.request.Request(
        redis_url,
        data=json.dumps(command).encode("utf-8"),
        headers={
            "Authorization": "Bearer " + redis_token,
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=5) as response:
        payload = json.loads(response.read(16_384).decode("utf-8"))
    result = payload.get("result") if isinstance(payload, dict) else None
    if not isinstance(result, list) or len(result) != 2:
        raise RuntimeError("Shared rate-limit storage returned an invalid result.")
    return bool(result[0]), int(result[1])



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
        client_ip = _client_ip(self)
        if not client_ip:
            return self._send(503, {"error": "Briseis could not verify the request source. Please try again later."})
        try:
            allowed, reason = _check_generation_quota(client_ip)
        except (urllib.error.URLError, TimeoutError, OSError, RuntimeError, ValueError, json.JSONDecodeError):
            print("Image Generator shared rate limiter is unavailable.")
            return self._send(503, {"error": "Image generation is temporarily paused because shared quota protection is unavailable. Please try again later."})
        if not allowed:
            if reason == 1:
                return self._send(429, {"error": "Please wait one minute before generating another image."})
            if reason == 2:
                return self._send(429, {"error": "You have reached today's image generation limit. Please try again tomorrow."})
            return self._send(429, {"error": "Briseis has reached today's shared image generation limit. Please try again tomorrow."})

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
