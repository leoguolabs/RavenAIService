"""Read a single operator-mounted release directory for Configuration Manager."""

import os
import re
import stat
from pathlib import Path

from fastapi import UploadFile


def requested_share(question: str, project_code: str) -> Path | None:
    configured = os.getenv("RAVEN_PACKAGE_SHARE_PATH", "").rstrip("/")
    if not configured or not re.search(
        re.escape(configured) + r"/?(?=$|下(?:面)?的|里面|中的|目录|路径|[\s，。；、！？”’》)）`'\";,!?])", question
    ):
        return None
    # Versions and multiple hardware variants can separate the verb from the package type.
    if not re.search(
        r"制包|(?:打|生成|制作|组).{0,12}包"
        r"|(?:打|生成|制作|构建|组装)[^，。；！？,;!?\n]{0,64}(?:软件|固件|全量|补丁)包"
        r"|\b(build|pack|package|repack)\b",
        question,
        re.I,
    ):
        return None
    if not project_code or project_code != os.getenv("RAVEN_PACKAGE_SHARE_PROJECT"):
        raise ValueError("该共享目录未授权给当前项目 / Share unavailable for this project")
    root = Path(configured)
    if not root.is_absolute() or ".." in root.parts or root == Path("/"):
        raise ValueError("无效的共享目录 / Invalid release directory")
    return root


def open_components(root: Path, max_files: int, question: str) -> list[UploadFile]:
    """Pin regular files without following symlinks, retaining their source paths."""
    files = []
    configured = os.getenv("RAVEN_PACKAGE_SHARE_COMPONENT_DIRS", "")
    selected_dirs = {d.strip() for d in configured.split(",") if d.strip()}
    try:
        if not root.is_dir() or root.resolve() != root:
            raise ValueError("共享目录不可用 / Share is unavailable")
        for folder, dirs, names, fd in os.fwalk(root, follow_symlinks=False, onerror=_raise_io):
            dirs[:] = sorted(d for d in dirs if not d.startswith("."))
            if Path(folder) == root and selected_dirs:
                dirs[:] = [d for d in dirs if d in selected_dirs]
            for name in sorted(names):
                if name.startswith((".", "~$")):
                    continue
                relative = (Path(folder) / name).relative_to(root)
                if not _is_component(relative, question):
                    continue
                if len(files) >= max_files:
                    raise ValueError("共享目录组件过多 / Too many shared inputs")
                handle = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
                source = os.fdopen(handle, "rb")
                if not stat.S_ISREG(os.fstat(handle).st_mode):
                    source.close()
                    raise ValueError("不支持的组件类型 / Invalid component file")
                files.append(UploadFile(file=source, filename=str(relative)))
        if not files:
            raise ValueError("共享目录中没有可用组件 / No component inputs found")
        return files
    except BaseException:
        for upload in files:
            upload.file.close()
        raise


def _raise_io(error: OSError) -> None:
    raise error


def _is_component(path: Path, question: str) -> bool:
    # Prior releases and patches can also be nested in a results folder.
    # Only an explicit relative path may opt such an archive back in.
    name = path.name.lower()
    if name.endswith((".tgz", ".tar.gz", ".zip")):
        release = re.fullmatch(r"v\d+(?:\.\d+){3}(?:firmware|_[\w-]+)?\.(?:tar\.gz|tgz|zip)", name)
        if len(path.parts) == 1 or release:
            reference = re.escape(path.as_posix())
            return bool(re.search(rf"(?<![\w./-]){reference}(?![\w./-])", question, re.ASCII))
        return True
    return name == "script.txt" or path.suffix.lower() in {
        ".bin", ".bsp", ".img", ".ssbl", ".deb", ".itb", ".bit",
    }


def save_package(workspace: Path, artifact: Path, root: Path, expected_digest: str = "") -> dict:
    """Only send a regular workspace file. The writer chooses the destination basename."""
    import hashlib
    import json
    import socket

    from app.services.agent_package_service import workspace_file
    from app.services.package_share_writer import MAX_BYTES, NAME, SOCKET

    path = workspace_file(workspace, artifact)
    if not NAME.fullmatch(path.name):
        raise ValueError("Invalid shared archive name")
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as src:
        info = os.fstat(src.fileno())
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= MAX_BYTES or info.st_nlink != 1:
            raise ValueError("Invalid shared archive")
        digest = hashlib.file_digest(src, "sha256").hexdigest()
        if expected_digest and expected_digest != digest:
            raise ValueError("Published package changed")
        src.seek(0)
        header = {"name": path.name, "size": info.st_size, "sha256": digest}
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(300)
            client.connect(SOCKET)
            client.sendall(json.dumps(header).encode() + b"\n")
            client.sendfile(src, count=info.st_size)
            with client.makefile("rb") as response:
                saved = json.loads(response.readline(1024))
        if saved.get("sha256") != digest or saved.get("name") not in {
            path.name, f"{path.name[:-7]}_{digest[:12]}.tar.gz"
        }:
            raise ValueError("Shared package not verified")
        return {"path": str(root / saved["name"]), "sha256": digest, "size": info.st_size}
