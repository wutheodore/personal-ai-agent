"""Run one bounded binary extraction at a time in an isolated Python process."""
import json
from pathlib import Path
import subprocess
import sys
import threading

BINARY_EXTENSIONS = {'.pdf', '.docx', '.pptx'}
MAX_BINARY_BYTES = 5 * 1024 * 1024
MAX_EXTRACTED_CHARS = 100_000
MAX_SECTIONS = 500
MAX_CHUNKS = 650
TIMEOUT_SECONDS = 30
_GATE = threading.BoundedSemaphore(1)

class ExtractionUnavailable(Exception): pass
class ExtractionLimit(Exception): pass


def extract_binary(extension, data):
    if extension not in BINARY_EXTENSIONS or not isinstance(data, bytes) or not data:
        raise ValueError('Invalid document.')
    if len(data) > MAX_BINARY_BYTES:
        raise ExtractionLimit()
    if not _GATE.acquire(blocking=False):
        raise ExtractionUnavailable()
    try:
        try:
            result = subprocess.run(
                [sys.executable, '-I', str(Path(__file__).with_name('document_extract_worker.py').resolve()), extension],
                input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                timeout=TIMEOUT_SECONDS, check=False,
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ExtractionUnavailable() from exc
        if result.returncode != 0 or len(result.stdout) > 1_500_000:
            raise ExtractionUnavailable()
        try:
            payload = json.loads(result.stdout)
            if payload.get('error') == 'limit':
                raise ExtractionLimit()
            if payload.get('error') == 'dependency':
                raise ExtractionUnavailable()
            if payload.get('error') == 'invalid':
                raise ValueError('Invalid or textless document.')
            sections = payload['sections']
            if not isinstance(sections, list) or not 1 <= len(sections) <= MAX_SECTIONS:
                raise ValueError('Invalid extraction result.')
            if any(not isinstance(s, list) or len(s) != 2 or not all(isinstance(v,str) and v.strip() for v in s) or len(s[0]) > 100 for s in sections):
                raise ValueError('Invalid extraction result.')
            if sum(len(s[1]) for s in sections) > MAX_EXTRACTED_CHARS:
                raise ExtractionLimit()
            return sections
        except (KeyError, TypeError, AttributeError, json.JSONDecodeError) as exc:
            raise ExtractionUnavailable() from exc
    finally:
        _GATE.release()
