"""Bounded, project-scoped text library. No model calls or filesystem uploads."""
import hashlib
import sqlite3
import unicodedata
import uuid
from contextlib import contextmanager
from pathlib import PurePosixPath

from app.workspace.conversation_store import project_id_value, require_project, utc_now

from app.workspace.document_extraction import (BINARY_EXTENSIONS, MAX_BINARY_BYTES, MAX_CHUNKS,
    ExtractionLimit, ExtractionUnavailable, extract_binary)

MAX_UPLOAD_BYTES = 100_000
MAX_PROJECT_DOCUMENTS = 100
MAX_TOTAL_DOCUMENTS = 500
EXTENSIONS = {'.txt', '.md', '.csv', '.json', '.py'} | BINARY_EXTENSIONS
CHUNK_SIZE = 1000
OVERLAP = 150
METADATA = 'id, project_id, filename, byte_count, char_count, chunk_count, created_at, updated_at, archived'

class DocumentNotFound(Exception): pass
class DocumentConflict(Exception): pass
class DocumentTooLarge(Exception): pass
class UnsupportedDocument(Exception): pass


def validate_filename(filename):
    if not isinstance(filename, str):
        raise ValueError('Invalid filename.')
    filename = unicodedata.normalize('NFC', filename).strip()
    if (not 1 <= len(filename) <= 180 or filename in ('.', '..')
            or any(c in filename for c in '/\\:<>|?*"')
            or any(unicodedata.category(c).startswith('C') for c in filename)):
        raise ValueError('Invalid filename.')
    if PurePosixPath(filename).suffix.lower() not in EXTENSIONS:
        raise UnsupportedDocument()
    return filename


def upload_limit(filename):
    filename = validate_filename(filename)
    return MAX_BINARY_BYTES if PurePosixPath(filename).suffix.lower() in BINARY_EXTENSIONS else MAX_UPLOAD_BYTES


def decode_text(data):
    if not isinstance(data, bytes):
        raise ValueError('Invalid upload.')
    if len(data) > MAX_UPLOAD_BYTES:
        raise DocumentTooLarge()
    text = data.decode('utf-8-sig').replace('\r\n', '\n').replace('\r', '\n')
    if not text.strip() or any(ord(c) < 32 and c not in '\n\t' for c in text):
        raise ValueError('Empty or non-text document.')
    return text


def chunks(text):
    start = 0
    while start < len(text):
        end = min(start + CHUNK_SIZE, len(text))
        yield text[start:end]
        if end == len(text):
            break
        start = end - OVERLAP


@contextmanager
def database(store, project_id):
    project_id = project_id_value(project_id)
    with store.database() as conn:
        require_project(conn, project_id)
        conn.execute('''CREATE TABLE IF NOT EXISTS project_documents (
            id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id),
            filename TEXT NOT NULL, digest TEXT NOT NULL, byte_count INTEGER NOT NULL,
            char_count INTEGER NOT NULL, chunk_count INTEGER NOT NULL,
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
            archived INTEGER NOT NULL DEFAULT 0 CHECK(archived IN (0,1)),
            UNIQUE(project_id, digest))''')
        conn.execute('''CREATE TABLE IF NOT EXISTS project_document_chunks (
            document_id TEXT NOT NULL REFERENCES project_documents(id),
            chunk_number INTEGER NOT NULL, section TEXT NOT NULL, content TEXT NOT NULL,
            PRIMARY KEY(document_id, chunk_number))''')
        conn.execute('CREATE INDEX IF NOT EXISTS idx_project_documents_scope ON project_documents(project_id, archived, updated_at)')
        yield conn, project_id


def normalize(row):
    result = dict(row)
    result['archived'] = bool(result['archived'])
    return result


def find(conn, project_id, document_id):
    row = conn.execute(f'SELECT {METADATA} FROM project_documents WHERE project_id=? AND id=?', (project_id, document_id)).fetchone()
    if row is None:
        raise DocumentNotFound()
    return normalize(row)


def upload(store, project_id, filename, data):
    filename = validate_filename(filename)
    if not isinstance(data, bytes):
        raise ValueError('Invalid upload.')
    if len(data) > upload_limit(filename):
        raise DocumentTooLarge()
    extension = PurePosixPath(filename).suffix.lower()
    if extension in BINARY_EXTENSIONS:
        # Reject missing projects before expensive parsing; recheck on insert.
        with database(store, project_id):
            pass
        extracted = extract_binary(extension, data)
        digest = hashlib.sha256(data).hexdigest()
    else:
        text = decode_text(data)
        extracted = [('Text document', text)]
        digest = hashlib.sha256(text.encode('utf-8')).hexdigest()
    char_count = sum(len(text) for _, text in extracted)
    sections = [(label, piece) for label, text in extracted for piece in chunks(text)]
    if len(sections) > MAX_CHUNKS:
        raise ExtractionLimit()
    document_id = str(uuid.uuid4())
    with database(store, project_id) as (conn, project_id):
        conn.execute('BEGIN IMMEDIATE')
        if (conn.execute('SELECT COUNT(*) FROM project_documents WHERE project_id=?', (project_id,)).fetchone()[0] >= MAX_PROJECT_DOCUMENTS
                or conn.execute('SELECT COUNT(*) FROM project_documents').fetchone()[0] >= MAX_TOTAL_DOCUMENTS):
            raise DocumentConflict()
        timestamp = utc_now()
        try:
            conn.execute('''INSERT INTO project_documents VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0)''',
                         (document_id, project_id, filename, digest, len(data), char_count, len(sections), timestamp, timestamp))
        except sqlite3.IntegrityError as exc:
            raise DocumentConflict() from exc
        conn.executemany('INSERT INTO project_document_chunks VALUES (?, ?, ?, ?)',
                         [(document_id, i, label, content) for i, (label, content) in enumerate(sections, 1)])
        return find(conn, project_id, document_id)


def list_documents(store, project_id, archived=False, limit=50, offset=0):
    with database(store, project_id) as (conn, project_id):
        return [normalize(row) for row in conn.execute(f'''SELECT {METADATA} FROM project_documents
            WHERE project_id=? AND archived=? ORDER BY updated_at DESC,id DESC LIMIT ? OFFSET ?''',
            (project_id, int(archived), limit, offset))]


def get_document(store, project_id, document_id, limit=20, offset=0):
    with database(store, project_id) as (conn, project_id):
        conn.execute('BEGIN')
        doc = find(conn, project_id, document_id)
        excerpts = [dict(row) for row in conn.execute('''SELECT chunk_number, section, content FROM project_document_chunks
            WHERE document_id=? ORDER BY chunk_number LIMIT ? OFFSET ?''', (document_id, limit, offset))]
        return {'document': doc, 'chunks': excerpts, 'limit': limit, 'offset': offset}


def set_archived(store, project_id, document_id, archived):
    with database(store, project_id) as (conn, project_id):
        conn.execute('BEGIN IMMEDIATE')
        find(conn, project_id, document_id)
        conn.execute('UPDATE project_documents SET archived=?, updated_at=? WHERE project_id=? AND id=?',
                     (int(archived), utc_now(), project_id, document_id))
        return find(conn, project_id, document_id)


def search(store, project_id, query, limit=20, offset=0):
    query = query.strip()
    if not 1 <= len(query) <= 100:
        raise ValueError('Search query must contain 1 to 100 characters.')
    with database(store, project_id) as (conn, project_id):
        conn.create_function('casefold', 1, str.casefold)
        return [dict(row) for row in conn.execute('''SELECT d.id AS document_id, d.filename, c.chunk_number, c.section, c.content
            FROM project_documents d JOIN project_document_chunks c ON c.document_id=d.id
            WHERE d.project_id=? AND d.archived=0 AND instr(casefold(c.content), ?) > 0
            ORDER BY d.updated_at DESC, d.id DESC, c.chunk_number LIMIT ? OFFSET ?''',
            (project_id, query.casefold(), limit, offset))]
