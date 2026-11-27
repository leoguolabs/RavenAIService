"""Immutable desktop stdio MCP releases stored with RavenAIService data."""

import base64
import hashlib
import os
import stat
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated, BinaryIO, Literal

from cryptography.hazmat.primitives.serialization import load_pem_private_key
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from app.config import settings

PACKAGE_ID_PATTERN = r"^[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?$"
VERSION_PATTERN = r"^(?:0|[1-9][0-9]{0,5})\.(?:0|[1-9][0-9]{0,5})\.(?:0|[1-9][0-9]{0,5})$"
MAX_BUNDLE_BYTES = 256 * 1024 * 1024
MANIFEST_NAME = "manifest.json"
MAX_MANIFEST_BYTES = 32 * 1024
Target = Literal["darwin-arm64", "darwin-x64", "win32-arm64", "win32-x64", "linux-arm64", "linux-x64"]


class PackageManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    format: Literal[1]
    id: Annotated[str, StringConstraints(pattern=PACKAGE_ID_PATTERN)]
    version: Annotated[str, StringConstraints(pattern=VERSION_PATTERN)]
    target: Target
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    description: Annotated[str, StringConstraints(max_length=2000)] = ""
    release_notes: Annotated[str, StringConstraints(max_length=4000)] = ""

    @property
    def executable(self) -> str:
        return "server.exe" if self.target.startswith("win32-") else "server"


class McpRelease(PackageManifest):
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    size: int = Field(gt=0, le=MAX_BUNDLE_BYTES)
    published_at: datetime
    signature: str | None = None

    def signed_payload(self) -> bytes:
        return f"{self.id}\n{self.target}\n{self.version}\n{self.sha256}\n{self.size}".encode("ascii")


class InvalidBundle(ValueError):
    pass


class McpCatalog:
    def __init__(self, root: Path, signing_key: Path | None = None):
        self.root = root
        self.signing_key = signing_key

    def publish(self, source: BinaryIO) -> McpRelease:
        self.root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".upload-", dir=self.root) as staging_dir:
            staging = Path(staging_dir)
            archive = staging / "bundle.zip"
            digest = hashlib.sha256()
            size = 0
            with archive.open("wb") as output:
                while chunk := source.read(1024 * 1024):
                    size += len(chunk)
                    if size > MAX_BUNDLE_BYTES:
                        raise InvalidBundle("Bundle exceeds 256 MiB")
                    digest.update(chunk)
                    output.write(chunk)
            manifest = self._read_manifest(archive)
            release = McpRelease(
                **manifest.model_dump(),
                sha256=digest.hexdigest(),
                size=size,
                published_at=datetime.now(timezone.utc),
            )
            if self.signing_key:
                key = load_pem_private_key(self.signing_key.read_bytes(), password=None)
                if not isinstance(key, Ed25519PrivateKey):
                    raise ValueError("MCP release signing requires an Ed25519 private key")
                release.signature = base64.b64encode(key.sign(release.signed_payload())).decode("ascii")
            destination = self._directory(release.id, release.target, release.version)
            destination.parent.mkdir(parents=True, exist_ok=True)
            (staging / "release.json").write_text(release.model_dump_json(), encoding="utf-8")
            try:
                staging.rename(destination)
            except OSError as exc:
                if destination.exists():
                    raise FileExistsError(release.version) from exc
                raise
        return release

    def list_releases(self, target: Target | None = None, *, latest: bool = False) -> list[McpRelease]:
        releases = [
            McpRelease.model_validate_json(path.read_bytes())
            for path in self.root.glob(f"*/{target or '*'}/*/release.json")
            if (path.parent / "bundle.zip").is_file() and not path.parts[-4].startswith(".")
        ]
        releases.sort(key=lambda item: tuple(map(int, item.version.split("."))), reverse=True)
        if latest:
            by_package: dict[tuple[str, str], McpRelease] = {}
            for release in releases:
                by_package.setdefault((release.id, release.target), release)
            return sorted(by_package.values(), key=lambda item: (item.name.casefold(), item.target))
        return sorted(releases, key=lambda item: (item.id, item.target))

    def archive(self, package_id: str, target: Target, version: str) -> Path:
        return self._directory(package_id, target, version) / "bundle.zip"

    def _directory(self, package_id: str, target: Target, version: str) -> Path:
        return self.root / package_id / target / version

    @staticmethod
    def _read_manifest(archive: Path) -> PackageManifest:
        try:
            with zipfile.ZipFile(archive) as bundle:
                entries = bundle.infolist()
                if len(entries) != 2 or MANIFEST_NAME not in bundle.namelist():
                    raise InvalidBundle("Bundle must contain manifest.json and one executable")
                metadata = bundle.getinfo(MANIFEST_NAME)
                if metadata.file_size > MAX_MANIFEST_BYTES:
                    raise InvalidBundle("Manifest exceeds 32 KiB")
                manifest = PackageManifest.model_validate_json(bundle.read(metadata))
                if sorted(bundle.namelist()) != sorted([MANIFEST_NAME, manifest.executable]):
                    raise InvalidBundle(f"Expected executable {manifest.executable}")
                for entry in entries:
                    file_type = stat.S_IFMT(entry.external_attr >> 16)
                    if not 0 < entry.file_size <= MAX_BUNDLE_BYTES or file_type not in (0, stat.S_IFREG):
                        raise InvalidBundle("Bundle entries must be non-empty regular files")
                    if entry.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                        raise InvalidBundle("Bundle must use stored or deflated ZIP entries")
                if bundle.testzip() is not None:
                    raise InvalidBundle("Bundle checksum verification failed")
                return manifest
        except (zipfile.BadZipFile, KeyError, ValidationError, RuntimeError, NotImplementedError) as exc:
            raise InvalidBundle("Invalid ZIP bundle or manifest") from exc


def get_mcp_catalog() -> McpCatalog:
    root = Path(settings.base_dir) / settings.raven_data_dir / "mcp-catalog"
    signing_key = os.environ.get("RAVEN_MCP_CATALOG_SIGNING_KEY_FILE")
    return McpCatalog(root, Path(signing_key) if signing_key else None)
