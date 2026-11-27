import asyncio
import base64
import hashlib
import io
import json
import zipfile

import pytest
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.api import mcp_catalog
from app.models.database import Base, get_db
from app.models.user import User
from app.security.user_auth import user_auth_manager
from app.services.mcp_catalog import McpCatalog, McpRelease, get_mcp_catalog

TARGET = "darwin-arm64"
ENDPOINT = "/api/v1/mcp-catalog"
ADMIN = "/admin/mcp-catalog/releases"


def archive(version="1.0.0", target=TARGET, extra=None):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as bundle:
        bundle.writestr("manifest.json", json.dumps({
            "format": 1, "id": "lx10-satellite", "target": target, "version": version,
            "name": "LX10 Satellite OAM",
        }))
        bundle.writestr("server.exe" if target.startswith("win32") else "server", "MCP executable")
        if extra:
            bundle.writestr(extra, "unexpected entry")
    return buffer.getvalue()


@pytest.fixture
def catalog_client(tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'users.db'}")
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    publisher = Ed25519PrivateKey.generate()
    signing_key = tmp_path / "catalog.pem"
    signing_key.write_bytes(publisher.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()))
    catalog = McpCatalog(tmp_path / "catalog", signing_key)

    async def seed():
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with sessions() as session:
            session.add_all([
                User(id=role, username=role, display_name=role, role=role, password_hash="unused")
                for role in ("admin", "user")
            ])
            await session.commit()

    async def database():
        async with sessions() as session:
            yield session

    asyncio.run(seed())
    app = FastAPI()
    app.include_router(mcp_catalog.admin_router)
    app.include_router(mcp_catalog.client_router)
    app.dependency_overrides[get_db] = database
    app.dependency_overrides[get_mcp_catalog] = lambda: catalog
    auth = {
        role: {"Authorization": f"Bearer {user_auth_manager.issue_token(role, role)[0]}"}
        for role in ("admin", "user")
    }
    with TestClient(app) as client:
        yield client, auth, publisher
    asyncio.run(engine.dispose())


def test_published_releases_are_signed_platform_specific_and_immutable(catalog_client):
    client, auth, publisher = catalog_client
    assert client.get(ENDPOINT, params={"target": TARGET}).status_code == 401

    published_payloads = {}
    for version, target in (("1.9.0", TARGET), ("1.10.0", TARGET), ("2.0.0", "win32-x64")):
        payload = archive(version, target)
        published_payloads[version] = payload
        published = client.post(ADMIN, headers=auth["admin"], files={"file": ("bundle.zip", payload)})
        assert published.status_code == 201, published.text
        release = McpRelease.model_validate(published.json())
        assert release.sha256 == hashlib.sha256(payload).hexdigest()
        publisher.public_key().verify(base64.b64decode(release.signature), release.signed_payload())
        duplicate = client.post(ADMIN, headers=auth["admin"], files={"file": ("bundle.zip", payload)})
        assert duplicate.status_code == 409

    compatible = client.get(ENDPOINT, params={"target": TARGET}, headers=auth["user"])
    assert compatible.status_code == 200
    assert [entry["version"] for entry in compatible.json()] == ["1.10.0"]
    visible = client.get(ENDPOINT, headers=auth["user"])
    assert {(entry["target"], entry["version"]) for entry in visible.json()} == {
        (TARGET, "1.10.0"), ("win32-x64", "2.0.0")
    }
    download = client.get(f"{ENDPOINT}/lx10-satellite/{TARGET}/1.10.0/download", headers=auth["user"])
    assert download.status_code == 200
    assert download.content == published_payloads["1.10.0"]
    assert len(client.get(ADMIN, headers=auth["admin"]).json()) == 3


def test_rejected_publications_are_never_listed(catalog_client):
    client, auth, _ = catalog_client
    assert client.post(ADMIN, headers=auth["user"], files={"file": ("valid.zip", archive())}).status_code == 403
    for invalid in (b"not a zip", archive(extra="../outside"), archive(version="v1"), archive(target="invalid")):
        assert client.post(ADMIN, headers=auth["admin"], files={"file": ("bad.zip", invalid)}).status_code == 422
    assert client.get(ENDPOINT, params={"target": TARGET}, headers=auth["user"]).json() == []
