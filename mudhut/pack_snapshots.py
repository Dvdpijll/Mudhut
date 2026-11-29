"""Freeze packwiz manifests and metadata; jar downloads retain packwiz's hashes."""
import hashlib
import errno
import shutil
import tempfile
import tomllib
from pathlib import Path, PurePosixPath
from urllib.parse import unquote, urljoin, urlsplit

import requests

from . import outbound

MAX_FILE = 2 * 1024 * 1024
MAX_TOTAL = 32 * 1024 * 1024


def relative(name: str) -> str:
    decoded = unquote(name)
    p = PurePosixPath(decoded)
    if not name or p.is_absolute() or '..' in p.parts or '\\' in decoded or ':' in decoded or '?' in decoded or '#' in decoded:
        raise ValueError('Pack metadata paths must stay inside the pack')
    return str(p)


def _fetch(url: str) -> bytes:
    with outbound.get(url, timeout=15, stream=True) as response:
        response.raise_for_status()
        data = bytearray()
        for chunk in response.iter_content(65536):
            data.extend(chunk)
            if len(data) > MAX_FILE:
                raise ValueError('Pack metadata file is too large')
        return bytes(data)


def _verify(data: bytes, algorithm: str, expected: str) -> None:
    if algorithm not in ('sha256', 'sha512', 'sha1', 'md5'):
        raise ValueError(f'Unsupported pack metadata hash: {algorithm}')
    if hashlib.new(algorithm, data).hexdigest().lower() != expected.lower():
        raise ValueError('Pack changed while being downloaded, or metadata hash is invalid')


def freeze(url: str, root: Path) -> str:
    manifest = _fetch(url)
    pack = tomllib.loads(manifest.decode('utf-8'))
    index_name = relative(pack['index']['file'])
    index_data = _fetch(urljoin(url, index_name))
    _verify(index_data, pack['index']['hash-format'], pack['index']['hash'])
    index = tomllib.loads(index_data.decode('utf-8'))
    files = {'pack.toml': manifest, index_name: index_data}
    entries = index.get('files', [])
    if len(entries) > 2000:
        raise ValueError('Pack contains too many metadata files')
    for entry in entries:
        name = relative(entry['file'])
        if name in files:
            raise ValueError('Pack metadata has duplicate or reserved filenames')
        data = _fetch(urljoin(url, name))
        _verify(data, entry.get('hash-format', index['hash-format']), entry['hash'])
        files[name] = data
        if sum(map(len, files.values())) > MAX_TOTAL:
            raise ValueError('Pack metadata exceeds the snapshot size limit')
    digest = hashlib.sha256()
    for name, data in sorted(files.items()):
        digest.update(name.encode()+b'\0'+hashlib.sha256(data).digest())
    identity = digest.hexdigest()
    root.mkdir(parents=True, exist_ok=True)
    destination = root / identity
    if not destination.exists():
        stage = Path(tempfile.mkdtemp(prefix='.snapshot-', dir=root))
        try:
            for name, data in files.items():
                path = stage / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            try:
                stage.rename(destination)
            except OSError as e:
                if e.errno not in (errno.EEXIST, errno.ENOTEMPTY) or not destination.is_dir():
                    raise
        finally:
            if stage.exists():
                shutil.rmtree(stage)
    return identity
