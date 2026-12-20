import inspect
import json
import os
import re
import urllib.parse
from http.server import BaseHTTPRequestHandler

SPACE_ORIGIN = "https://galactus616-image-generator.hf.space"
MAX_BODY_BYTES = 32_000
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


class ImageServiceError(Exception):
    def __init__(self, stage, cause):
        super().__init__("Image service request failed.")
        self.stage = stage
        self.cause = cause


def _generator_settings(value):
    if value is None:
        return {"negative_prompt": "", "model": "sdxl", "resolution": "1024",
                "aspect_ratio": "16:9", "scheduler": "auto", "steps": 25, "seed": -1}
    if not isinstance(value, dict):
        raise ValueError("Invalid settings.")
    choices = {
        "model": {"auto", "sdxl", "sd15"},
        "resolution": {"auto", "512", "1024", "hd", "ultra_hd"},
        "aspect_ratio": {"16:9", "9:16"},
        "scheduler": {"auto", "DPM++ 2M Karras", "Euler A", "Euler", "DDIM", "UniPC"},
    }
    settings = {}
    defaults = {"model": "auto", "resolution": "auto", "aspect_ratio": "16:9", "scheduler": "auto"}
    for key, allowed in choices.items():
        item = value.get(key, defaults[key])
        if not isinstance(item, str) or item not in allowed:
            raise ValueError("Invalid " + key + ".")
        settings[key] = item
    negative = value.get("negative_prompt", "")
    if not isinstance(negative, str) or len(negative) > 2000:
        raise ValueError("Invalid negative prompt.")
    settings["negative_prompt"] = negative.strip()
    for key, default, low, high in (("steps", 0, 0, 50), ("seed", -1, -1, 4294967295)):
        item = value.get(key, default)
        if type(item) is not int or not low <= item <= high:
            raise ValueError("Invalid " + key + ".")
        settings[key] = item
    return settings


def _generate_image(prompt, settings):
    try:
        from gradio_client import Client

        parameters = inspect.signature(Client).parameters
        options = {"download_files": False, "verbose": False}
        if "token" in parameters:
            options["token"] = os.environ["HF_TOKEN"].strip()
        elif "hf_token" in parameters:
            options["hf_token"] = os.environ["HF_TOKEN"].strip()
        else:
            raise RuntimeError("The Gradio client does not support token authentication.")
        if "analytics_enabled" in parameters:
            options["analytics_enabled"] = False
        if "httpx_kwargs" in parameters:
            options["httpx_kwargs"] = {"timeout": 240.0}
        client = Client("Galactus616/Image_Generator", **options)
    except Exception as error:
        raise ImageServiceError("connection", error) from error

    try:
        outputs = client.predict(
            prompt.strip(), settings["negative_prompt"], settings["model"], settings["resolution"],
            settings["aspect_ratio"], settings["scheduler"], settings["steps"], settings["seed"],
            api_name="/generate",
        )
        if not isinstance(outputs, (tuple, list)) or not outputs:
            raise ValueError("The image service returned no image.")
        return {"output": outputs[0]}
    except Exception as error:
        raise ImageServiceError("generation", error) from error


def _image_service_error_message(error):
    cause = error.cause
    detail = str(cause).lower()
    if "zerogpu" in detail and any(word in detail for word in ("limit", "quota", "exceeded")):
        return "Hugging Face ZeroGPU quota is currently unavailable. Please try again later."
    if any(word in detail for word in ("unauthorized", "forbidden", "invalid token", "401", "403")):
        return "Hugging Face rejected the server token. Check HF_TOKEN in Vercel."
    if any(word in detail for word in ("timed out", "timeout")):
        return "The Hugging Face request timed out. Please try again later."
    if "api_name" in detail or "cannot find a function" in detail:
        return "The Hugging Face Space does not expose the expected generate API."
    kind = type(cause).__name__
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,60}", kind):
        kind = "Error"
    return f"Image Generator failed during {error.stage} ({kind}). Please try again."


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

        try:
            settings = _generator_settings(body.get("settings"))
        except ValueError as error:
            return self._send(400, {"error": str(error)})

        hf_token = os.environ.get("HF_TOKEN", "").strip()
        if not hf_token:
            return self._send(503, {"error": "The Image Generator is not configured yet. Ask the Briseis administrator to finish its server setup."})
        try:
            result = _generate_image(prompt, settings)
            image_url = _image_url(result)
            if not image_url:
                return self._send(502, {"error": "The image service did not return a displayable image. Please try again."})
            return self._send(200, {"imageUrl": image_url})
        except ImageServiceError as error:
            # Log the failure category without exposing credentials or prompts.
            print(f"Image Generator {error.stage} failed: {type(error.cause).__name__}")
            return self._send(502, {"error": _image_service_error_message(error)})

    def do_GET(self):
        return self._send(405, {"error": "Use POST to generate an image."})

    def log_message(self, format, *args):
        return
