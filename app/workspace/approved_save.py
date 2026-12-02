"""Explicit one-shot browser draft approval. Not a sandbox against hostile local races."""
import codecs
import hashlib
import io
import os
import secrets
import stat
import tempfile
import threading
import time
import tokenize
from dataclasses import dataclass
from pathlib import Path

from app.workspace import file_explorer as explorer

MAX_BYTES = 65536
TTL = 600
MAX_PENDING = 16
BACKUP_ROOT = explorer.ROOT.parent / 'backups'

class SaveConflict(Exception):
    pass


def sha(data):
    return hashlib.sha256(data).hexdigest()


def plain(text):
    if any((ord(c) < 32 and c not in '\t\r\n') or ord(c) == 127 for c in text):
        raise ValueError('Plain text required.')
    try:
        return text.encode('utf-8')
    except UnicodeError:
        raise ValueError('Invalid UTF-8 text.') from None


def norm(text):
    return text.replace('\r\n', '\n').replace('\r', '\n')


def signature(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_mode, info.st_nlink)


def snapshot(path):
    target, before = explorer.resolve(path)
    if not stat.S_ISREG(before.st_mode) or target.suffix.lower() != '.py':
        raise PermissionError('Only existing Python files can be saved.')
    fd = os.open(target, os.O_RDONLY | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0))
    try:
        actual = os.fstat(fd)
        # Compare stable file identity across path-based and handle-based queries.
        # On Windows, st_ctime_ns can differ between lstat() and fstat() for the
        # same file, so full metadata signatures are only compared within the
        # same query type below.
        if (not stat.S_ISREG(actual.st_mode) or actual.st_nlink != 1
                or not os.path.samestat(before, actual)):
            raise SaveConflict('File changed during open.')
        with os.fdopen(fd, 'rb', closefd=False) as stream:
            raw = stream.read(MAX_BYTES + 1)
        _, after = explorer.resolve(path)
        if (signature(actual) != signature(os.fstat(fd))
                or not os.path.samestat(actual, after)):
            raise SaveConflict('File changed during read.')
    finally:
        os.close(fd)
    if len(raw) > MAX_BYTES:
        raise ValueError('File exceeds save limit.')
    try:
        text = raw.decode('utf-8-sig')
    except UnicodeError:
        raise ValueError('File is not UTF-8.') from None
    plain(text)
    return target, actual, raw, text


def encode_candidate(raw, original, draft):
    if '\r' in draft or len(plain(draft)) > MAX_BYTES:
        raise ValueError('Draft must be bounded LF text.')
    if draft == norm(original):
        raise ValueError('Draft is unchanged.')
    stripped = original.replace('\r\n', '')
    if '\r' in stripped or ('\r\n' in original and '\n' in stripped):
        raise ValueError('Mixed or legacy line endings are not supported for saving.')
    result = draft.replace('\n', '\r\n') if '\r\n' in original else draft
    candidate = (codecs.BOM_UTF8 if raw.startswith(codecs.BOM_UTF8) else b'') + plain(result)
    if len(candidate) > MAX_BYTES:
        raise ValueError('Encoded file exceeds save limit.')
    try:
        encoding, _ = tokenize.detect_encoding(io.BytesIO(candidate).readline)
        if codecs.lookup(encoding).name not in ('utf-8','utf-8-sig'):
            raise ValueError('Only UTF-8 Python source is supported.')
        compile(candidate, '<workspace draft>', 'exec', dont_inherit=True)
    except (SyntaxError, UnicodeError, LookupError, RecursionError, OverflowError):
        raise ValueError('Draft must be valid UTF-8 Python syntax.') from None
    return candidate


@dataclass(frozen=True)
class Proposal:
    id: str
    path: str
    signature: tuple
    original: bytes
    candidate: bytes
    expires: float


class SaveManager:
    def __init__(self):
        self.pending = {}
        self.lock = threading.Lock()

    def prune(self):
        for key in list(self.pending):
            if self.pending[key].expires <= time.monotonic():
                del self.pending[key]

    def propose(self, path, expected_preview_sha256, modified_at, draft):
        with self.lock:
            self.prune()
            if len(self.pending) >= MAX_PENDING:
                raise SaveConflict('Too many pending proposals; cancel one or wait for expiry.')
            target, info, raw, original = snapshot(path)
            if sha(original.encode('utf-8')) != expected_preview_sha256 or explorer.metadata(target, info)['modified_at'] != modified_at:
                raise SaveConflict('Original preview changed. Reload before proposing.')
            candidate = encode_candidate(raw, original, draft)
            p = Proposal(secrets.token_hex(16), path, signature(info), raw, candidate, time.monotonic()+TTL)
            self.pending[p.id] = p
            return {'id':p.id, 'path':path, 'original':norm(original), 'proposed':draft,
                    'original_sha256':sha(raw), 'proposed_sha256':sha(candidate), 'expires_in_seconds':TTL,
                    'line_endings':'CRLF' if '\r\n' in original else 'LF', 'bom':raw.startswith(codecs.BOM_UTF8)}

    def cancel(self, proposal_id):
        with self.lock:
            self.prune()
            # Idempotent; never changes files.
            self.pending.pop(proposal_id, None)
            return {'id':proposal_id, 'status':'cancelled'}

    def apply(self, proposal_id, expected_proposed_sha256, confirmed):
        if confirmed is not True:
            raise ValueError('Explicit approval required.')
        with self.lock:
            self.prune()
            p = self.pending.get(proposal_id)
            if p is None or sha(p.candidate) != expected_proposed_sha256:
                raise SaveConflict('Proposal expired, missing or mismatched.')
            # Consume before attempting a write; no retries/replays of a save.
            del self.pending[proposal_id]
            target, info, raw, _ = snapshot(p.path)
            if raw != p.original or signature(info) != p.signature:
                raise SaveConflict('File changed after proposal. Nothing saved.')
            BACKUP_ROOT.mkdir(exist_ok=True)
            backup_info = BACKUP_ROOT.lstat()
            if not stat.S_ISDIR(backup_info.st_mode) or getattr(backup_info,'st_file_attributes',0)&stat.FILE_ATTRIBUTE_REPARSE_POINT:
                raise PermissionError('Backup directory denied.')
            folder = Path(tempfile.mkdtemp(prefix='approved-save-',dir=BACKUP_ROOT))
            backup = folder / 'original.py'
            with backup.open('xb') as stream:
                stream.write(raw); stream.flush(); os.fsync(stream.fileno())
            # Metadata maps this snapshot to the original relative file.
            import json
            with (folder/'snapshot.json').open('x',encoding='utf-8') as stream:
                json.dump({'path':p.path,'original_sha256':sha(raw),'proposed_sha256':sha(p.candidate)},stream)
                stream.flush(); os.fsync(stream.fileno())
            fd, temporary = tempfile.mkstemp(prefix='.approved-save-',suffix='.tmp',dir=target.parent)
            try:
                with os.fdopen(fd,'wb') as stream:
                    stream.write(p.candidate); stream.flush(); os.fsync(stream.fileno())
                os.chmod(temporary,stat.S_IMODE(info.st_mode))
                _, last, current, _ = snapshot(p.path)
                if current != p.original or signature(last) != p.signature:
                    raise SaveConflict('File changed before replacement. Nothing saved.')
                os.replace(temporary,target)
            finally:
                Path(temporary).unlink(missing_ok=True)
            return {'id':p.id,'path':p.path,'status':'saved','sha256':sha(p.candidate), 'backup_id':folder.name}

manager = SaveManager()
