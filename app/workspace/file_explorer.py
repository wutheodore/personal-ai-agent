"""Bounded, read-only inspection of the existing coding_workspace directory.
Not a sandbox against a hostile local process concurrently changing the filesystem.
"""
import codecs
import os
import stat
from datetime import datetime, timezone
from pathlib import Path, PureWindowsPath

from app.tools.file_tool import PROJECT_ROOT, ALLOWED_EXTENSIONS, is_blocked

ROOT = PROJECT_ROOT / 'coding_workspace'
MAX_SCAN = 3000
MAX_DEPTH = 20
MAX_PREVIEW_BYTES = 65536
EXTENSIONS = frozenset(ALLOWED_EXTENSIONS) | {'.tsx', '.jsx', '.sql', '.java', '.hpp', '.toml'}


def valid_part(part):
    return (bool(part) and part not in ('.', '..') and not is_blocked(part)
            and not part.endswith((' ', '.')) and not part.startswith(' ')
            and not any(c in '<>:"|?*\\/' or ord(c) < 32 or ord(c) == 127 for c in part)
            and not PureWindowsPath(part).is_reserved()
            and part.casefold() not in {'config.json', 'settings.json', 'id_rsa', 'id_ed25519', 'private_key', 'private-key'}
            and not any(s in part.casefold() for s in ('apikey', 'private_key', 'private-key', 'passwd')))


def parts(path):
    if not isinstance(path, str) or len(path) > 500:
        raise ValueError('Invalid path.')
    if path == '':
        return []
    result = path.split('/')
    if len(result) > MAX_DEPTH or not all(valid_part(p) for p in result):
        raise PermissionError('Path denied.')
    return result


def checked_info(path):
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise PermissionError('Links are not allowed.')
    if not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
        raise PermissionError('Unsupported file type.')
    if stat.S_ISREG(info.st_mode) and (info.st_nlink != 1 or path.suffix.lower() not in EXTENSIONS):
        raise PermissionError('Unsupported file type or hard link.')
    return info


def resolve(path, workspace_root=None):
    workspace_root = ROOT if workspace_root is None else workspace_root
    workspace_root = Path(workspace_root)
    components = parts(path)
    current = workspace_root
    info = checked_info(current)
    if not stat.S_ISDIR(info.st_mode):
        raise PermissionError('Workspace is not a directory.')
    for part in components:
        current = current / part
        info = checked_info(current)
    if not current.resolve().is_relative_to(workspace_root.resolve()):
        raise PermissionError('Path denied.')
    return current, info


def metadata(path, info, workspace_root=None):
    workspace_root = ROOT if workspace_root is None else workspace_root
    relative = path.relative_to(workspace_root).as_posix()
    directory = stat.S_ISDIR(info.st_mode)
    return {'name': path.name, 'path': relative, 'kind': 'directory' if directory else 'file',
            'size_bytes': None if directory else info.st_size,
            'modified_at': datetime.fromtimestamp(info.st_mtime, timezone.utc).isoformat()}


def children(folder, budget):
    with os.scandir(folder) as entries:
        for entry in entries:
            if budget[0] <= 0:
                budget[1] = True
                return
            budget[0] -= 1
            if not valid_part(entry.name):
                continue
            path = folder / entry.name
            try:
                info = checked_info(path)
            except (PermissionError, FileNotFoundError, OSError):
                continue
            yield path, info


def list_directory(path='', limit=100, offset=0, workspace_root=None):
    workspace_root = ROOT if workspace_root is None else workspace_root
    folder, info = resolve(path, workspace_root)
    if not stat.S_ISDIR(info.st_mode):
        raise ValueError('Expected a directory.')
    budget = [MAX_SCAN, False]
    items = [metadata(p, i, workspace_root) for p, i in children(folder, budget)
             if len(p.relative_to(workspace_root).as_posix()) <= 500 and len(p.relative_to(workspace_root).parts) <= MAX_DEPTH]
    # Refuse pagination of an incomplete listing rather than pretending it is stable.
    if budget[1]:
        raise OverflowError('Directory scan limit reached.')
    items.sort(key=lambda x: (x['kind'] != 'directory', x['name'].casefold(), x['name']))
    return {'path': path, 'items': items[offset:offset+limit], 'total': len(items),
            'offset': offset, 'limit': limit}


def search_files(query, path='', limit=100, workspace_root=None):
    workspace_root = ROOT if workspace_root is None else workspace_root
    query = query.strip().casefold()
    if not query or len(query) > 100:
        raise ValueError('Invalid query.')
    folder, info = resolve(path, workspace_root)
    if not stat.S_ISDIR(info.st_mode):
        raise ValueError('Expected a directory.')
    stack = [folder]
    budget = [MAX_SCAN, False]
    matches = []
    depth_limited = False
    while stack and budget[0] > 0:
        current = stack.pop()
        # Recheck every visited directory, including parents.
        relative = current.relative_to(workspace_root).as_posix() if current != workspace_root else ''
        try:
            current, current_info = resolve(relative, workspace_root)
            if not stat.S_ISDIR(current_info.st_mode):
                continue
            for p, i in children(current, budget):
                rel = p.relative_to(workspace_root)
                if len(rel.parts) > MAX_DEPTH or len(rel.as_posix()) > 500:
                    depth_limited = True
                    continue
                if query in p.name.casefold():
                    matches.append(metadata(p, i, workspace_root))
                if stat.S_ISDIR(i.st_mode):
                    if len(rel.parts) < MAX_DEPTH:
                        stack.append(p)
                    else:
                        depth_limited = True
        except (FileNotFoundError, PermissionError, NotADirectoryError):
            continue
    matches.sort(key=lambda x: (x['path'].casefold(), x['path']))
    return {'path': path, 'items': matches[:limit], 'scanned': MAX_SCAN-budget[0],
            'truncated': bool(stack or budget[1] or depth_limited or len(matches)>limit)}


def preview_file(path, workspace_root=None):
    workspace_root = ROOT if workspace_root is None else workspace_root
    target, before = resolve(path, workspace_root)
    if not stat.S_ISREG(before.st_mode):
        raise ValueError('Expected a file.')
    flags = os.O_RDONLY | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)
    fd = os.open(target, flags)
    try:
        actual = os.fstat(fd)
        # Check identity before reading. This reduces, but does not eliminate,
        # races on a directory controlled by another local process.
        _, after = resolve(path, workspace_root)
        if not stat.S_ISREG(actual.st_mode) or actual.st_nlink != 1 or not os.path.samestat(before, actual) or not os.path.samestat(after, actual):
            raise PermissionError('File changed during open.')
        with os.fdopen(fd, 'rb', closefd=False) as stream:
            raw = stream.read(MAX_PREVIEW_BYTES + 1)
        truncated = len(raw)>MAX_PREVIEW_BYTES
        data = raw[:MAX_PREVIEW_BYTES]
        try:
            text = codecs.getincrementaldecoder('utf-8-sig')('strict').decode(data, final=not truncated)
        except UnicodeError:
            raise ValueError('Preview requires UTF-8 text.') from None
        if any(ord(c)<32 and c not in '\t\r\n' or ord(c)==127 for c in text):
            raise ValueError('Preview requires plain text.')
        return {'file': metadata(target, actual, workspace_root), 'content': text, 'truncated': truncated,
                'preview_limit_bytes': MAX_PREVIEW_BYTES}
    finally:
        os.close(fd)
