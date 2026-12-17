"""Restricted LX11 archive sink. Run separately with only the approved share mounted writable."""

import ctypes
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import socketserver
import tarfile
import tempfile

SOCKET = "/run/raven-package-writer/write.sock"
ROOT = Path("/export")
MAX_BYTES = 2 * 1024**3
NAME = re.compile(r"V\d+(?:\.\d+){3}(?:Firmware|_[a-zA-Z0-9_-]+)?\.tar\.gz")


def checksum(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify_archive(path, name):
    """Never extract. Accept only a flat upgrade archive with matching wire version."""
    names = set()
    total = 0
    with tarfile.open(path, "r|gz") as archive:
        for member in archive:
            total += member.size
            if (not member.isfile() or member.issparse() or member.size <= 0
                    or member.name != Path(member.name).name or member.name in names
                    or len(names) >= 256 or total > MAX_BYTES):
                raise ValueError("invalid archive member")
            names.add(member.name)
            if member.name == "si.ini":
                if member.size > 1024**2:
                    raise ValueError("oversized manifest")
                lines = archive.extractfile(member).read().decode("utf-8-sig").splitlines()
                version = re.match(r"V\d+(?:\.\d+){3}", name).group()
                if f"Packet_Ver={version};" not in lines:
                    raise ValueError("manifest version mismatch")
    if "si.ini" not in names or len(names) < 2:
        raise ValueError("missing si.ini or payload")


def move_exclusive(staged, dest):
    # RENAME_NOREPLACE is supported on the production CIFS mount.
    rename = getattr(ctypes.CDLL(None, use_errno=True), "renameat2", None)
    if rename is None:
        os.link(staged, dest)
        return
    if rename(-100, os.fsencode(staged), -100, os.fsencode(dest), 1):
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error))


def install(source, root, name, size, digest):
    if not NAME.fullmatch(name) or len(name) > 180 or not 0 < size <= MAX_BYTES:
        raise ValueError("invalid package name or size")
    if not re.fullmatch("[0-9a-f]{64}", digest):
        raise ValueError("invalid digest")
    target = tempfile.NamedTemporaryFile(dir=root, prefix=".raven-", delete=False)
    staged = Path(target.name)
    try:
        with target:
            remaining = size
            while remaining:
                data = source.read(min(remaining, 1024**2))
                if not data:
                    raise ValueError("incomplete package")
                target.write(data)
                remaining -= len(data)
            target.flush()
            os.fsync(target.fileno())
        if checksum(staged) != digest:
            raise ValueError("share checksum mismatch")
        verify_archive(staged, name)
        for candidate in (name, f"{name[:-7]}_{digest[:12]}.tar.gz"):
            dest = root / candidate
            try:
                move_exclusive(staged, dest)
                return candidate
            except FileExistsError:
                if (not dest.is_symlink() and dest.is_file()
                        and dest.stat().st_size == size and checksum(dest) == digest):
                    return candidate
        raise FileExistsError("both package names already exist")
    finally:
        staged.unlink(missing_ok=True)


class Handler(socketserver.StreamRequestHandler):
    timeout = 300

    def handle(self):
        try:
            header = json.loads(self.rfile.readline(1024))
            name = install(self.rfile, ROOT, header["name"], header["size"], header["sha256"])
            response = {"name": name, "sha256": header["sha256"]}
        except Exception:
            logging.exception("Package write failed")
            response = {"error": "package_write_failed"}
        self.wfile.write(json.dumps(response).encode() + b"\n")


if __name__ == "__main__":
    Path(SOCKET).unlink(missing_ok=True)
    with socketserver.UnixStreamServer(SOCKET, Handler) as server:
        os.chmod(SOCKET, 0o660)
        server.serve_forever()
