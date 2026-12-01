"""Log extraction must leave login and the sidebar responsive on one API loop."""

import asyncio
import io
import json
import threading
import zipfile

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.agents.log_analysis import workspace
from app.api import ai_chat, users
from app.config import settings
from app.models.database import Base, get_db
from app.services.log_analysis_chat_service import LogAnalysisChatService
from app.services.log_service import log_service


def small_zip():
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        archive.writestr("metadata.json", "{}")
        archive.writestr("trace.log", "x" * 64)
    return data.getvalue()


@pytest.mark.asyncio
@pytest.mark.parametrize("count", [1, 2])
async def test_login_and_sidebar_respond_during_workspace_extraction(tmp_path, monkeypatch, count):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'test.db'}")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)

    async def session():
        async with sessions() as db:
            yield db
            await db.commit()

    monkeypatch.setattr(settings, "code_repo_clone_base_dir", str(tmp_path))
    monkeypatch.setattr(settings, "ai_analysis_max_extract_bytes", 64)
    monkeypatch.setattr(log_service, "logs_storage_path", tmp_path)
    monkeypatch.setattr(ai_chat, "log_analysis_chat_service", LogAnalysisChatService())
    app = FastAPI()
    app.include_router(ai_chat.router, prefix="/api/v1/ai-chat")
    app.include_router(users.router)
    app.dependency_overrides[get_db] = session
    loop = asyncio.get_running_loop()
    started, release = asyncio.Event(), threading.Event()
    extract = workspace._extract_zip

    def slow_extract(*args):
        loop.call_soon_threadsafe(started.set)
        assert release.wait(5), "extractor blocked the API event loop"
        return extract(*args)

    monkeypatch.setattr(workspace, "_extract_zip", slow_extract)
    prefix = "/api/v1/ai-chat/log-analysis"
    credentials = {"username": "upload-test", "password": "test-password-123"}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        registered = await client.post("/api/v1/users/auth/register", json={**credentials, "email": "upload@example.test"})
        assert registered.status_code == 201, registered.text
        headers = {"Authorization": "Bearer " + registered.json()["data"]["token"]}
        limits = await client.get(f"{prefix}/upload-limits", headers=headers)
        assert limits.json() == {"max_extract_bytes": 64}
        form = {"session_id": "test-session", "message": "analyze"}
        files = [("files", (f"logs-{i}.zip", small_zip(), "application/zip")) for i in range(count)]
        upload = asyncio.create_task(client.post(f"{prefix}/stream", data=form, files=files, headers=headers))
        try:
            await asyncio.wait_for(started.wait(), 4)
            login, sidebar, duplicate = await asyncio.wait_for(asyncio.gather(
                client.post("/api/v1/users/auth/login", json=credentials),
                client.get("/api/v1/users/chat-sessions", headers=headers),
                client.post(f"{prefix}/stream", data=form, files=files, headers=headers),
            ), 3)
            assert (login.status_code, sidebar.status_code) == (200, 200)
            assert '"workspace_preparing"' in duplicate.text
            assert not upload.done()
        finally:
            release.set()
            result = await upload
            await engine.dispose()
        events = [json.loads(line[6:]) for line in result.text.splitlines() if line.startswith("data: ")]
        assert events[-1]["reason"] == "archive_too_large"


def test_oversized_zip_rejected_before_writing_first_entry(tmp_path):
    path = tmp_path / "test.zip"
    path.write_bytes(small_zip())
    output = tmp_path / "output"
    output.mkdir()
    with pytest.raises(workspace.WorkspaceExtractTooLarge):
        workspace._extract_zip(path, output, 64)
    assert not list(output.iterdir())


@pytest.mark.asyncio
async def test_disconnected_upload_discards_only_unpublished_workspace(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from fastapi import UploadFile
    from app.services import log_analysis_chat_service as chat_module

    monkeypatch.setattr(settings, "code_repo_clone_base_dir", str(tmp_path))
    service = LogAnalysisChatService()
    monkeypatch.setattr(service, "_inject_repo_info", lambda ctx: None)
    before, release = asyncio.Event(), threading.Event()
    cleaned = asyncio.Event()
    loop = asyncio.get_running_loop()
    original_prepare = chat_module.prepare
    original_cleanup = chat_module.cleanup

    def paused_prepare(*args, **kwargs):
        loop.call_soon_threadsafe(before.set)
        assert release.wait(5)
        return original_prepare(*args, **kwargs)

    def observed_cleanup(ctx):
        original_cleanup(ctx)
        loop.call_soon_threadsafe(cleaned.set)

    monkeypatch.setattr(chat_module, "prepare", paused_prepare)
    monkeypatch.setattr(chat_module, "cleanup", observed_cleanup)
    archive = tmp_path / "sample.zip"
    archive.write_bytes(small_zip())
    record = SimpleNamespace(id="one", archive_path=str(archive), original_filename=archive.name)
    monkeypatch.setattr(log_service, "upload_log", AsyncMock(return_value=record))
    monkeypatch.setattr(log_service, "get_by_id", AsyncMock(return_value=record))
    request = asyncio.create_task(service._create_context_from_upload(
        db=AsyncMock(), session_id="disconnected", question="inspect",
        files=[UploadFile(filename=archive.name, file=io.BytesIO())], user=None,
    ))
    try:
        await asyncio.wait_for(before.wait(), 3)
        request.cancel()
        with pytest.raises(asyncio.CancelledError):
            await request
    finally:
        release.set()
    await asyncio.wait_for(cleaned.wait(), 3)
    assert not service._context_file("disconnected").exists()
    assert set(tmp_path.iterdir()) == {service.registry_dir, archive}
