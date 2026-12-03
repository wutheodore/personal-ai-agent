import base64
import binascii
import io
import json
import os
import re
import zipfile
import xml.etree.ElementTree as ET
from http.server import BaseHTTPRequestHandler

MAX_BODY_BYTES = 4_000_000
MAX_FILE_BYTES = 2_800_000
MAX_TEXT_CHARS = 80_000
MAX_OFFICE_EXPANDED_BYTES = 20_000_000
MAX_PDF_PAGES = 300

MIME_TYPES = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".csv": "text/csv",
}


def _xml_values(root, suffix):
    return [node.text or "" for node in root.iter() if node.tag.endswith(suffix)]


def _office_text(filename, data):
    extension = os.path.splitext(filename.lower())[1]
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, OSError):
        raise ValueError("That Office file is damaged or uses an unsupported format.")

    with archive:
        infos = [info for info in archive.infolist() if not info.is_dir()]
        if sum(info.file_size for info in infos) > MAX_OFFICE_EXPANDED_BYTES:
            raise ValueError("The expanded Office file is too large to read safely.")
        names = {info.filename for info in infos}
        pieces = []
        if extension == ".docx":
            if "word/document.xml" not in names:
                raise ValueError("This is not a valid .docx file.")
            root = ET.fromstring(archive.read("word/document.xml"))
            pieces = [
                "\n".join(_xml_values(paragraph, "}t"))
                for paragraph in root.iter()
                if paragraph.tag.endswith("}p")
            ]
        elif extension == ".pptx":
            slides = [name for name in names if re.fullmatch(r"ppt/slides/slide\d+\.xml", name)]
            slides.sort(key=lambda name: int(re.search(r"slide(\d+)", name).group(1)))
            if not slides:
                raise ValueError("This is not a valid .pptx file.")
            for number, name in enumerate(slides, 1):
                root = ET.fromstring(archive.read(name))
                pieces.append("Slide " + str(number) + ": " + " ".join(_xml_values(root, "}t")))
        else:
            sheet_names = [name for name in names if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", name)]
            sheet_names.sort(key=lambda name: int(re.search(r"sheet(\d+)", name).group(1)))
            if not sheet_names:
                raise ValueError("This is not a valid .xlsx file.")
            shared = []
            if "xl/sharedStrings.xml" in names:
                shared_root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
                shared = [
                    "".join(_xml_values(item, "}t"))
                    for item in shared_root.iter()
                    if item.tag.endswith("}si")
                ]
            for number, name in enumerate(sheet_names, 1):
                root = ET.fromstring(archive.read(name))
                rows = []
                for cell in (node for node in root.iter() if node.tag.endswith("}c")):
                    address = cell.attrib.get("r", "")
                    kind = cell.attrib.get("t", "")
                    value_node = next((node for node in cell if node.tag.endswith("}v")), None)
                    if kind == "inlineStr":
                        value = "".join(_xml_values(cell, "}t"))
                    elif value_node is not None:
                        value = value_node.text or ""
                        if kind == "s":
                            try:
                                value = shared[int(value)]
                            except (ValueError, IndexError):
                                value = ""
                    else:
                        value = ""
                    if value:
                        rows.append((address + ": " if address else "") + value)
                pieces.append("Sheet " + str(number) + ":\n" + "\n".join(rows))

        text = "\n".join(piece for piece in pieces if piece).strip()
        if not text:
            raise ValueError("No readable text was found in that Office file.")
        return text[:MAX_TEXT_CHARS]


def _extract_text(filename, data):
    extension = os.path.splitext(filename.lower())[1]
    if extension in (".txt", ".md", ".csv"):
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise ValueError("Text files must use UTF-8 encoding.")
        if not text.strip():
            raise ValueError("No readable text was found in that file.")
        return text[:MAX_TEXT_CHARS]

    if extension in (".docx", ".pptx", ".xlsx"):
        try:
            return _office_text(filename, data)
        except (ET.ParseError, zipfile.BadZipFile, RuntimeError, KeyError, OSError, EOFError):
            raise ValueError("That Office file is damaged or could not be read.")

    if extension == ".pdf":
        if not data.startswith(b"%PDF-"):
            raise ValueError("That file does not appear to be a valid PDF.")
        try:
            from pypdf import PdfReader
        except ImportError:
            raise ValueError("PDF text extraction is not available right now. Please try again later.")
        try:
            reader = PdfReader(io.BytesIO(data), strict=False)
            if len(reader.pages) > MAX_PDF_PAGES:
                raise ValueError("PDFs in the knowledge base can contain up to 300 pages.")
            text = "\n".join(page.extract_text() or "" for page in reader.pages)
        except ValueError:
            raise
        except Exception:
            raise ValueError("The PDF is encrypted, damaged, or could not be read.")
        if not text.strip():
            raise ValueError("No selectable text was found. Scanned PDFs need OCR before they can be searched.")
        return text[:MAX_TEXT_CHARS]

    raise ValueError("Supported knowledge files: PDF, DOCX, PPTX, XLSX, TXT, MD, and CSV.")


def _allowed_origin(origin):
    origin = origin.strip().lower().rstrip("/")
    configured = os.environ.get("BRISEIS_ALLOWED_ORIGINS", "")
    allowed = {
        item.strip().lower().rstrip("/")
        for item in configured.split(",")
        if item.strip()
    } or {"https://briseis.lol", "https://www.briseis.lol"}
    for variable in ("VERCEL_URL", "VERCEL_BRANCH_URL"):
        hostname = os.environ.get(variable, "").strip().lower().rstrip(".")
        if re.fullmatch(r"[a-z0-9.-]+\.vercel\.app", hostname):
            allowed.add("https://" + hostname)
    return origin in allowed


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
        if self.path.split("?", 1)[0] != "/api/knowledge":
            return self._send(404, {"error": "Not found."})
        if not _allowed_origin(self.headers.get("Origin", "")):
            return self._send(403, {"error": "This website origin is not allowed."})
        content_type = self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
        if content_type != "application/json":
            return self._send(415, {"error": "Send a JSON request."})
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return self._send(400, {"error": "Invalid request size."})
        if length < 1 or length > MAX_BODY_BYTES:
            return self._send(413, {"error": "The document is too large. Keep it below 2.8 MB."})
        try:
            body = json.loads(self.rfile.read(length).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return self._send(400, {"error": "Invalid JSON request."})
        if not isinstance(body, dict):
            return self._send(400, {"error": "Invalid document."})

        name = body.get("name")
        encoded = body.get("data")
        mime_type = body.get("mimeType")
        if not isinstance(name, str) or not name or len(name) > 180 or not isinstance(encoded, str):
            return self._send(400, {"error": "Invalid document."})
        extension = os.path.splitext(name.lower())[1]
        if MIME_TYPES.get(extension) != mime_type:
            return self._send(400, {"error": "This file type is not supported in the knowledge base."})
        if len(encoded) > (MAX_FILE_BYTES * 4 // 3 + 8):
            return self._send(413, {"error": "The document is too large. Keep it below 2.8 MB."})
        try:
            data = base64.b64decode(encoded, validate=True)
        except (ValueError, binascii.Error):
            return self._send(400, {"error": "The document could not be read. Please select it again."})
        if not data or len(data) > MAX_FILE_BYTES:
            return self._send(413, {"error": "The document is too large. Keep it below 2.8 MB."})
        try:
            text = _extract_text(name, data)
        except ValueError as error:
            return self._send(400, {"error": str(error)})
        return self._send(200, {"text": text, "characters": len(text)})

    def do_GET(self):
        return self._send(405, {"error": "Use POST to extract a knowledge-base document."})

    def log_message(self, format, *args):
        # Never log the document body or extracted text.
        return
