import hashlib
import io
import tarfile

import pytest

from app.services.package_share_writer import install

NAME = "V3.0.0.2Firmware.tar.gz"


def archive(data=b"payload", member="m3.bin"):
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as tar:
        for name, content in [(member, data), ("si.ini", b"Packet_Ver=V3.0.0.2;\n")]:
            header = tarfile.TarInfo(name)
            header.size = len(content)
            tar.addfile(header, io.BytesIO(content))
    return out.getvalue()


def write(root, data, name=NAME):
    return install(io.BytesIO(data), root, name, len(data), hashlib.sha256(data).hexdigest())


def test_exclusive_write_reuse_and_collision(tmp_path):
    original = archive()
    assert write(tmp_path, original) == NAME
    assert write(tmp_path, original) == NAME
    changed = archive(b"changed")
    other = write(tmp_path, changed)
    assert other != NAME and write(tmp_path, changed) == other
    assert (tmp_path / NAME).read_bytes() == original
    assert (tmp_path / other).read_bytes() == changed
    assert len(list(tmp_path.iterdir())) == 2


def test_no_partial_package_or_path_escape(tmp_path):
    data = archive()
    for name in ("../" + NAME, "V3.0.0.3Firmware.tar.gz", "script.sh"):
        with pytest.raises(ValueError):
            write(tmp_path, data, name)
    with pytest.raises(ValueError):
        write(tmp_path, archive(member="../m3.bin"))
    for size in (len(data), len(data) + 1):
        with pytest.raises(ValueError):
            install(io.BytesIO(data), tmp_path, NAME, size, "0" * 64)
    assert not list(tmp_path.iterdir())


@pytest.mark.asyncio
@pytest.mark.parametrize("writer_available", [True, False])
async def test_trial_delivery_precedes_cleanup(tmp_path, monkeypatch, writer_available):
    import json
    import socketserver
    import threading
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from app.agents.log_analysis import mcp_tools
    from app.services import package_share_writer as writer
    from app.services import package_search_chat_service as chat

    root = tmp_path / "share"
    root.mkdir()
    task = tmp_path / "task.json"
    task.write_text("{}")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(writer, "SOCKET", "test.sock")
    monkeypatch.setattr(writer, "ROOT", root)
    ctx = SimpleNamespace(
        temp_dir=tmp_path, metadata={}, task_json_path=task, task_id="task", project_code="project"
    )
    source = {"project_code": "project", "commit_sha": "abc", "tags": {"release": "abc"}}
    clone = AsyncMock(return_value=source)
    monkeypatch.setattr(mcp_tools, "clone_project_repo_payload", clone)
    job = chat.AgentJob(
        session_id="s", task_id="task", context_meta={}, question="试打，不发布",
        user_id=None, remember=False, started_at=0, run_id="current",
        project_catalog=[{"project_code": "project"}],
        share_root=root, input_manifest={"inputs": [{"source_relative_path": "M3/a.bin"}]},
    )
    data = archive()

    def build(self, context, *args):
        assert "packaging_publisher" not in context.metadata
        plan = json.loads(task.read_text())
        assert plan["build_source"] == source
        assert plan["share_dry_run"]
        folder = tmp_path / plan["share_output"]
        folder.mkdir(parents=True)
        (folder / NAME).write_bytes(data)
        return {"status": "ok", "answer": "已试打"}

    monkeypatch.setattr(chat.PackageSearchAgent, "run_sync", build)
    service = chat.PackageSearchChatService()
    monkeypatch.setattr(service, "_persist_job_result", AsyncMock())
    monkeypatch.setattr(service, "_finalize_chat_run", AsyncMock())
    monkeypatch.setattr(service, "_touch_context", lambda *args, **kwargs: None)
    if writer_available:
        with socketserver.UnixStreamServer(writer.SOCKET, writer.Handler) as server:
            thread = threading.Thread(target=server.handle_request, daemon=True)
            thread.start()
            await service._run_job_async(job, ctx)
            thread.join(timeout=2)
        assert job.result["status"] == "ok"
        assert not job.artifacts and not job.error
        assert str(root / NAME) in job.answer
        assert (root / NAME).read_bytes() == data
    else:
        await service._run_job_async(job, ctx)
        assert job.error == "package_write_failed"
        assert not list(root.iterdir())
    clone.assert_awaited_once_with(
        project_code="project", workspace_dir=str(tmp_path),
        primary_project_code="project", agent_key="package_search",
    )
    assert not (tmp_path / "package_plan").exists()
