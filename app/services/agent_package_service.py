"""Validate Agent-authored packages without interpreting project business rules.

The Agent owns discovery, component mapping and byte construction. This boundary
only checks the review plan against uploaded bytes and the actual wire manifest.
There is deliberately no project catalog, version inference or ID lookup here.
"""

from __future__ import annotations

import hashlib
import json
import tarfile
from pathlib import Path
from typing import Any, BinaryIO

from app.config import settings
from app.services.full_package_service import canonical_json, sha256_file


class AgentPackageError(ValueError):
    pass


def workspace_file(workspace: Path, value: Any) -> Path:
    raw = Path(str(value or ""))
    candidate = raw if raw.is_absolute() else workspace / raw
    # Reject links before resolving as well as links in ancestor directories.
    if any(p.is_symlink() for p in (candidate, *candidate.parents)):
        raise AgentPackageError("Package paths must not contain symlinks")
    path = candidate.resolve()
    if workspace.resolve() not in path.parents or not path.is_file():
        raise AgentPackageError("Package file must exist inside this workspace")
    return path


def _text(value: Any, field: str, *, limit: int = 256) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise AgentPackageError(f"Missing or invalid {field}")
    value = value.strip()
    if any(ord(c) < 32 for c in value) or (field not in {"evidence", "exclusion reason"} and any(c in value for c in "=;\x7f")):
        raise AgentPackageError(f"Unsafe characters in {field}")
    return value


def _name(value: Any) -> str:
    name = _text(value, "output_name")
    if name in {".", ".."} or "/" in name or "\\" in name:
        raise AgentPackageError("Package members must have flat, safe names")
    return name


def _number(value: Any, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 < value <= 0xFFFFFFFF:
        raise AgentPackageError(f"{field} must be a positive 32-bit integer")
    return value


def _evidence(value: Any) -> list[str]:
    if not isinstance(value, list) or not value or len(value) > 30:
        raise AgentPackageError("Cite source/manifest/code evidence for every decision")
    return [_text(item, "evidence", limit=4000) for item in value]


def _hash_stream(stream: BinaryIO) -> tuple[str, str]:
    digest = hashlib.sha256()
    legacy_md5 = hashlib.md5(usedforsecurity=False)
    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
        digest.update(chunk)
        legacy_md5.update(chunk)
    return digest.hexdigest(), legacy_md5.hexdigest()[:8]


def validate_agent_package(
    workspace: str | Path,
    plan_path: str,
    artifact_path: str,
    *,
    inputs: list[dict[str, Any]],
    projects: list[dict[str, Any]],
) -> dict[str, Any]:
    """Return a normalized immutable review snapshot, hashing without extraction."""
    root = Path(workspace).resolve()
    plan_file = workspace_file(root, plan_path)
    if plan_file.stat().st_size > 1024 * 1024:
        raise AgentPackageError("Review plan exceeds 1 MiB")
    raw = json.loads(plan_file.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise AgentPackageError("Review plan must be an object")
    code = _text(raw.get("project_code"), "project_code")
    project = next((p for p in projects if p.get("project_code") == code), None)
    if project is None:
        raise AgentPackageError("Select an enabled Configuration Manager project from task.json")
    artifact = workspace_file(root, artifact_path)
    if not artifact.name.endswith((".tgz", ".tar.gz")):
        raise AgentPackageError("Artifact must be a TGZ archive")
    if not 0 < artifact.stat().st_size <= int(settings.upload_max_size_mb) * 1024 * 1024:
        raise AgentPackageError("Artifact is empty or exceeds the upload limit")
    warnings = raw.get("publication_warnings", [])
    if not isinstance(warnings, list) or len(warnings) > 6:
        raise AgentPackageError("Provide at most six publication warnings")
    plan = {
        "schema_version": 1,
        "execution": "agent",
        "project_code": code,
        "project_repo_id": project.get("id"),
        "project_name": project.get("project_name") or code,
        "version": _text(raw.get("version"), "version"),
        "mode": _text(raw.get("mode"), "mode"),
        "packet_attr": _number(raw.get("packet_attr"), "PacketAttr"),
        "publisher": _text(raw.get("publisher"), "Publisher"),
        "evidence": _evidence(raw.get("evidence")),
        "publication_warnings": [_text(item, "publication warning", limit=200) for item in warnings],
        "artifact_path": str(artifact),
        "artifact_sha256": sha256_file(artifact),
        "artifact_size": artifact.stat().st_size,
    }
    if plan["mode"] not in {"full", "patch"}:
        raise AgentPackageError("mode must be full or patch")
    manifest = {str(item["upload_id"]): item for item in inputs}
    if not manifest or len(manifest) != len(inputs):
        raise AgentPackageError("Invalid staged input manifest")
    components = raw.get("components")
    if not isinstance(components, list) or not 1 <= len(components) <= 256:
        raise AgentPackageError("Provide 1..256 components")
    normalized = []
    used: set[str] = set()
    names: set[str] = {"si.ini"}
    attrs: set[int] = set()
    legacy = code == "oam_lx11ab" and plan["packet_attr"] in (1001, 1003)
    for item in components:
        if not isinstance(item, dict):
            raise AgentPackageError("Invalid component")
        upload_id = str(item.get("upload_id") or "")
        if upload_id not in manifest:
            raise AgentPackageError("Component references an unknown upload_id")
        name = _name(item.get("output_name"))
        script = (
            legacy and name == "script.txt" and plan["packet_attr"] == 1001
            and item.get("file_attr") is None
        )
        attr = None if script else _number(item.get("file_attr"), "FileAttr")
        targets = [] if script else [attr]
        if "file_attrs" in item:
            targets = item["file_attrs"]
            if not legacy or script or not isinstance(targets, list) or not 1 <= len(targets) <= 256:
                raise AgentPackageError("Invalid file_attrs")
            targets = [_number(value, "FileAttr") for value in targets]
            if targets[0] != attr:
                raise AgentPackageError("file_attr must match the first logical target")
        if name in names or attrs.intersection(targets) or len(set(targets)) != len(targets):
            raise AgentPackageError("Duplicate output name or FileAttr")
        names.add(name)
        attrs.update(targets)
        used.add(upload_id)
        digest = str(item.get("sha256") or "").lower()
        if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
            raise AgentPackageError("Each payload needs its SHA-256")
        normalized.append({
            "upload_id": upload_id,
            "component_key": _text(item.get("component_key"), "component_key"),
            "output_name": name,
            "file_attr": attr,
            **({"file_attrs": targets} if "file_attrs" in item else {}),
            "version": _text(item.get("version"), "component version"),
            "sha256": digest,
            "evidence": _evidence(item.get("evidence")),
        })
    excluded = raw.get("excluded_inputs", [])
    if not isinstance(excluded, list):
        raise AgentPackageError("excluded_inputs must be a list")
    exclusions = {}
    for item in excluded:
        if not isinstance(item, dict):
            raise AgentPackageError("Invalid exclusion")
        uid = str(item.get("upload_id") or "")
        if uid not in manifest or uid in used or uid in exclusions:
            raise AgentPackageError("Excluded input is unknown, included or duplicated")
        exclusions[uid] = _text(item.get("reason"), "exclusion reason", limit=2000)
    if used | exclusions.keys() != manifest.keys():
        raise AgentPackageError("Account for every uploaded file, including exclusions")
    plan["inputs"] = []
    for uid, item in manifest.items():
        source = workspace_file(root, item["path"])
        if source.stat().st_size != item["size"] or sha256_file(source) != item["sha256"]:
            raise AgentPackageError("Uploaded bytes changed since staging")
        plan["inputs"].append({
            "upload_id": uid, "original_name": item["original_name"],
            "path": str(source), "size": item["size"], "sha256": item["sha256"],
            "include": uid in used, "reason": exclusions.get(uid),
            "components": [c["component_key"] for c in normalized if c["upload_id"] == uid],
        })
    plan["components"] = normalized
    _validate_archive(artifact, plan)
    if sha256_file(artifact) != plan["artifact_sha256"]:
        raise AgentPackageError("Artifact changed during validation")
    plan["plan_hash"] = hashlib.sha256(canonical_json(plan).encode()).hexdigest()
    return plan


def _validate_archive(path: Path, plan: dict[str, Any]) -> None:
    components = {c["output_name"]: c for c in plan["components"]}
    expected = {"si.ini", *components}
    found: set[str] = set()
    total = 0
    ini = None
    checksums = {}
    # Streaming traversal avoids unbounded getmembers() allocation.
    with tarfile.open(path, "r|gz") as archive:
        for member in archive:
            if len(found) >= len(expected) or not member.isfile() or member.issparse():
                raise AgentPackageError("Unexpected, linked or non-regular archive member")
            name = _name(member.name)
            if name not in expected or name in found or member.size <= 0:
                raise AgentPackageError(f"Unexpected/duplicate/empty payload: {name}")
            found.add(name)
            total += member.size
            if total > 2 * 1024**3:
                raise AgentPackageError("Expanded package exceeds 2 GiB")
            stream = archive.extractfile(member)
            if stream is None:
                raise AgentPackageError("Unreadable archive member")
            if name == "si.ini":
                if member.size > 1024 * 1024:
                    raise AgentPackageError("si.ini exceeds 1 MiB")
                ini = {}
                for line in stream.read().decode("utf-8-sig").splitlines():
                    line = line.strip()
                    if not line or line.startswith(("#", ";")):
                        continue
                    if "=" not in line:
                        raise AgentPackageError("Invalid si.ini line")
                    key, value = line.split("=", 1)
                    key, value = key.strip(), value.strip().removesuffix(";")
                    if key in ini:
                        raise AgentPackageError(f"Duplicate si.ini key: {key}")
                    ini[key] = value
            else:
                digest, checksums[name] = _hash_stream(stream)
                if digest != components[name]["sha256"]:
                    raise AgentPackageError(f"Payload SHA-256 mismatch: {name}")
    if found != expected or ini is None:
        raise AgentPackageError("Archive is missing declared payloads or si.ini")
    if "PacketAtttir" in ini:
        _validate_legacy_manifest(plan, ini, checksums)
        return
    if any("file_attrs" in c or c["file_attr"] is None for c in components.values()):
        raise AgentPackageError("Logical targets require the legacy wire format")
    values = {
        "Packet_Ver": "V" + plan["version"].lstrip("Vv"),
        "PacketAttr": str(plan["packet_attr"]), "Publisher": plan["publisher"],
        "FileNumInPacket": str(len(components)),
    }
    declared_names = set()
    for index in range(1, len(components) + 1):
        name = ini.get(f"FileName_{index}")
        if name not in components or name in declared_names:
            raise AgentPackageError("si.ini payload mapping differs from review plan")
        declared_names.add(name)
        component = components[name]
        values[f"FileAttr_{index}"] = str(component["file_attr"])
        values[f"FileVer_{index}"] = "V" + component["version"].lstrip("Vv")
    for key, value in values.items():
        if ini.get(key) != value:
            raise AgentPackageError(f"si.ini {key} differs from review plan")


def _validate_legacy_manifest(plan: dict, ini: dict, checksums: dict) -> None:
    """The LX11 manifest counts logical destinations rather than tar members."""
    if plan["project_code"] != "oam_lx11ab" or plan["packet_attr"] not in (1001, 1003):
        raise AgentPackageError("Unexpected legacy manifest")
    expected = {
        "Packet_Ver": "V" + plan["version"].lstrip("Vv"),
        "PacketAtttir": str(plan["packet_attr"]),
        "Publisher": plan["publisher"],
    }
    index = 0
    for component in plan["components"]:
        name = component["output_name"]
        if name == "script.txt":
            if component["file_attr"] is not None:
                raise AgentPackageError("Legacy script.txt requires an install directive")
            expected["[script.txt"] = "/mnt/data/cfg/script.txt;]"
            continue
        for target in component.get("file_attrs", [component["file_attr"]]):
            index += 1
            expected[f"FileName_{index}"] = name
            expected[f"FileAttr_{index}"] = str(target)
            expected[f"FileVer_{index}"] = component["version"]
            expected[f"FileMD5_{index}"] = checksums[name]
    expected["FileNumInPacket"] = str(index)
    if not index or ini != expected:
        raise AgentPackageError("LX11 si.ini differs from the reviewed targets or payload checksums")


def publication_review(plan: dict[str, Any]) -> dict[str, Any]:
    """Project the validated plan onto the fields needed for publication."""
    return {
        "project_name": plan["project_name"],
        "project_code": plan["project_code"],
        "version": plan["version"],
        "mode": plan["mode"],
        "components": [
            {"name": c["component_key"], "version": c["version"]} for c in plan["components"]
        ],
        "warnings": plan.get("publication_warnings", []),
        "exclusions": [
            {"name": item["original_name"], "reason": item["reason"]}
            for item in plan["inputs"] if not item["include"]
        ],
    }


def review_questions(review: dict[str, Any]) -> list[dict[str, Any]]:
    """Keep the decision compatible with the existing confirmation transport."""
    overview = (f"{review['project_name']} ({review['project_code']}) | "
                f"{review['version']} | {review['mode']}")
    lines = [overview]
    lines.extend(f"{c['name']} · {c['version']}" for c in review["components"])
    lines.extend(f"异常 / Warning: {warning}" for warning in review["warnings"])
    lines.extend(f"排除 / Exclude: {item['name']} · {item['reason']}" for item in review["exclusions"])
    return [{
        "question": "\n".join(lines),
        "header": "发布确认", "multiSelect": False, "allow_custom": False,
        "options": [
            {"label": "确认 / Confirm", "description": "发布此软件包 / Publish this package"},
            {"label": "取消 / Cancel", "description": "不发布 / Do not publish"},
        ],
    }]
