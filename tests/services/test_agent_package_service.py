"""Agent-authored artifact validation and lifecycle regression tests."""
import asyncio
import hashlib
import io
import json
import tarfile
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.agents.package_search.workspace import prepare
from app.config import settings
from app.services.agent_package_service import AgentPackageError, validate_agent_package
from app.services.package_search_chat_service import AgentJob, PackageSearchChatService


def write_archive(path, ini, payload=b'component', extra=None):
    with tarfile.open(path, 'w:gz') as tar:
        for name, data in [('si.ini', ini.encode()), ('new-payload', payload)]:
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
        if extra:
            info = tarfile.TarInfo(extra)
            info.type = tarfile.SYMTYPE
            info.linkname = '/etc/passwd'
            tar.addfile(info)


@pytest.fixture
def package_case(tmp_path):
    source = tmp_path / 'source.bin'
    source.write_bytes(b'component')
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    inputs = [{'upload_id': 'one', 'path': str(source), 'original_name': source.name,
               'size': source.stat().st_size, 'sha256': digest}]
    plan = {
        'project_code': 'project-not-in-catalog', 'version': '1.1.0.0', 'mode': 'full',
        'packet_attr': 4242, 'publisher': 'GalaxySpace', 'evidence': ['repo/updater.c:12 PacketAttr=4242;'],
        'components': [{'upload_id': 'one', 'component_key': 'new-type', 'output_name': 'new-payload',
                        'file_attr': 909, 'version': '1.2.30.12.202609170917', 'sha256': digest,
                        'evidence': ['repo/updater.c:14 ID=909;']}], 'excluded_inputs': [],
    }
    ini = ('Packet_Ver=V1.1.0.0;\nPacketAttr=4242;\nPublisher=GalaxySpace;\nFileNumInPacket=1;\n'
           'FileName_1=new-payload;\nFileAttr_1=909;\nFileVer_1=V1.2.30.12.202609170917;\n')
    plan_path = tmp_path / 'review.json'
    plan_path.write_text(json.dumps(plan))
    archive = tmp_path / 'release.tgz'
    write_archive(archive, ini)
    projects = [{'id': 8, 'project_code': plan['project_code'], 'project_name': 'New project'}]
    return SimpleNamespace(root=tmp_path, plan=plan, plan_path=plan_path, archive=archive,
                           inputs=inputs, projects=projects, ini=ini)


def validate(case):
    return validate_agent_package(case.root, 'review.json', 'release.tgz', inputs=case.inputs, projects=case.projects)


def test_unknown_business_ids_and_timestamp_versions_do_not_require_catalog(package_case):
    result = validate(package_case)
    assert result['components'][0]['version'] == '1.2.30.12.202609170917'
    assert result['packet_attr'] == 4242
    assert result['version'] == '1.1.0.0'
    assert result['execution'] == 'agent'


@pytest.mark.parametrize('status', ['cancelled', 'error'])
def test_empty_terminal_answer_has_visible_recovery_message(status):
    answer = PackageSearchChatService._format_agent_result(
        {'status': status, 'answer': '', 'packaging': True, 'error_kind': 'upstream'},
        question='package', context_meta={},
    )
    assert '## 配置管理员说明' in answer
    assert '当前对话' in answer
    assert '已完成本轮打包' not in answer
    if status == 'cancelled':
        assert '未发布整包' in answer


@pytest.mark.parametrize('fault', ['payload', 'ini', 'symlink', 'missing_input', 'duplicate_id', 'input_tamper', 'path_escape'])
def test_invalid_artifacts_are_rejected(package_case, fault):
    c = package_case
    if fault == 'payload':
        write_archive(c.archive, c.ini, b'changed')
    elif fault == 'ini':
        write_archive(c.archive, c.ini.replace('FileAttr_1=909', 'FileAttr_1=301'))
    elif fault == 'symlink':
        write_archive(c.archive, c.ini, extra='link')
    elif fault == 'missing_input':
        c.inputs.append({**c.inputs[0], 'upload_id': 'two'})
    elif fault == 'duplicate_id':
        c.plan['components'].append(dict(c.plan['components'][0]))
        c.plan_path.write_text(json.dumps(c.plan))
    elif fault == 'input_tamper':
        Path(c.inputs[0]['path']).write_bytes(b'changed')
    elif fault == 'path_escape':
        c.archive.unlink()
        c.archive.symlink_to(c.plan_path)
    with pytest.raises((AgentPackageError, ValueError)):
        validate(c)


@pytest.mark.asyncio
@pytest.mark.parametrize('outcome', ['exception', 'error_result', 'cancelled'])
async def test_terminal_packaging_failure_is_persisted_and_reopenable(tmp_path, monkeypatch, outcome):
    monkeypatch.setattr(settings, 'code_repo_clone_base_dir', str(tmp_path / 'work'))
    ctx = prepare(question='package', session_id='failure-session')
    service = PackageSearchChatService()
    service._persist_job_result = AsyncMock()
    service._finalize_chat_run = AsyncMock()
    service._touch_context = lambda *args, **kwargs: None
    def run(*args):
        if outcome == 'exception':
            raise ValueError('bad release version')
        return {'status': 'cancelled' if outcome == 'cancelled' else 'error',
                'answer': 'cancelled' if outcome == 'cancelled' else 'provider failed', 'error_kind': 'upstream'}
    monkeypatch.setattr('app.agents.package_search.agent.PackageSearchAgent.run_sync', run)
    job = AgentJob(session_id='failure-session', task_id=ctx.task_id, context_meta={},
                   question='package', user_id='u', remember=True, started_at=time.monotonic(),
                   run_id='r', input_manifest={'inputs': [{'upload_id': 'one'}]})
    await service._run_job_async(job, ctx)
    service._persist_job_result.assert_awaited_once()
    assert job.answer
    assert job.done
    if outcome != 'cancelled':
        assert job.error
    service._finalize_chat_run.assert_awaited_once_with(job)


@pytest.mark.asyncio
async def test_workspace_failure_still_terminates_run(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, 'code_repo_clone_base_dir', str(tmp_path / 'work'))
    ctx = prepare(question='package', session_id='disk-failure')
    service = PackageSearchChatService()
    service._persist_job_result = AsyncMock(side_effect=OSError('disk full'))
    service._finalize_chat_run = AsyncMock()
    monkeypatch.setattr(service, '_revoke_packaging_authority', lambda *a, **kw: (_ for _ in ()).throw(OSError('disk full')))
    monkeypatch.setattr('app.agents.package_search.agent.PackageSearchAgent.run_sync',
                        lambda *a: {'status': 'error', 'answer': 'failed'})
    job = AgentJob(session_id='disk-failure', task_id=ctx.task_id, context_meta={},
                   question='package', user_id='u', remember=True, started_at=time.monotonic(),
                   input_manifest={'inputs': [{'upload_id': 'one'}]})
    await service._run_job_async(job, ctx)
    assert job.done and job.finished_at
    assert 'packaging_publisher' not in ctx.metadata
    service._finalize_chat_run.assert_awaited_once_with(job)


@pytest.mark.asyncio
async def test_agent_invokes_publication_tool_and_records_real_model(package_case, monkeypatch):
    c = package_case
    monkeypatch.setattr(settings, 'code_repo_clone_base_dir', str(c.root / 'work'))
    monkeypatch.setattr(settings, 'disk_reserve_bytes', 0)
    ctx = SimpleNamespace(temp_dir=str(c.root), task_json_path=str(c.root / 'task.json'),
                          metadata={}, task_id='task', project_code='')
    Path(ctx.task_json_path).write_text('{}')
    service = PackageSearchChatService()
    service._persist_job_result = AsyncMock()
    service._finalize_chat_run = AsyncMock()
    service._touch_context = lambda *args, **kwargs: None
    service._save_context = lambda *args, **kwargs: None
    async def confirm(job, ctx, **kwargs):
        assert kwargs['review']['project_name'] == 'New project'
        assert kwargs['review']['components'][0]['name'] == 'new-type'
        assert kwargs['review']['warnings'] == []
        return [{'selected_labels': ['确认 / Confirm'], 'question_index': 0}]
    service._request_packaging_confirmation = confirm
    from app.services.raven_package_service import raven_package_service
    monkeypatch.setattr(raven_package_service, 'uploads_dir', c.root / 'published')
    monkeypatch.setattr(raven_package_service, 'metadata_file', c.root / 'index.json')
    monkeypatch.setattr(raven_package_service, 'data_dir', c.root)
    def run(self, ctx, *args):
        async def invoke():
            first = await ctx.metadata['packaging_publisher']('review.json', 'release.tgz')
            second = await ctx.metadata['packaging_publisher']('review.json', 'release.tgz')
            assert first['artifact']['package_id'] == second['artifact']['package_id']
        asyncio.run(invoke())
        return {'status': 'ok', 'answer': 'Agent built package', 'model': 'real-agent', 'engine': 'claude-agent-sdk'}
    monkeypatch.setattr('app.agents.package_search.agent.PackageSearchAgent.run_sync', run)
    job = AgentJob(session_id='s', task_id='task', context_meta={}, question='build', user_id='u',
                   remember=True, started_at=time.monotonic(), run_id='r',
                   input_manifest={'inputs': c.inputs}, project_catalog=c.projects)
    await service._run_job_async(job, ctx)
    assert job.error is None
    assert job.result['model'] == 'real-agent'
    assert len(job.artifacts) == 1
    assert list((c.root / 'published').glob('*.tgz'))


@pytest.mark.asyncio
async def test_changed_artifact_during_confirmation_never_publishes(package_case, monkeypatch):
    c = package_case
    service = PackageSearchChatService()
    ctx = SimpleNamespace(temp_dir=str(c.root))
    async def confirm(*args, **kwargs):
        write_archive(c.archive, c.ini, b'changed')
        return [{'selected_labels': ['确认 / Confirm']}]
    service._request_packaging_confirmation = confirm
    job = AgentJob(session_id='s', task_id='t', context_meta={}, question='build', user_id='u',
                   remember=True, started_at=time.monotonic(), run_id='r',
                   input_manifest={'inputs': c.inputs}, project_catalog=c.projects)
    with pytest.raises(AgentPackageError):
        await service._publish_agent_package(job, ctx, 'review.json', 'release.tgz', lambda e: None)
    assert not job.artifacts


def test_legacy_shared_payload_requires_matching_logical_ids_and_md5(package_case):
    c = package_case
    c.projects[0]['project_code'] = c.plan['project_code'] = 'oam_lx11ab'
    c.plan['packet_attr'] = 1001
    c.plan['components'][0].update(file_attrs=[909, 910])
    c.plan_path.write_text(json.dumps(c.plan))
    checksum = hashlib.md5(b'component', usedforsecurity=False).hexdigest()[:8]
    ini = ('Packet_Ver=V1.1.0.0;\nPacketAtttir=1001;\nPublisher=GalaxySpace;\nFileNumInPacket=2;\n')
    for index, attr in enumerate((909, 910), start=1):
        ini += (f'FileName_{index}=new-payload;\nFileAttr_{index}={attr};\n'
                f'FileVer_{index}=1.2.30.12.202609170917;\nFileMD5_{index}={checksum};\n')
    write_archive(c.archive, ini)
    assert validate(c)['components'][0]['file_attrs'] == [909, 910]
    for invalid in (ini.replace('910;', '909;'), ini.replace(checksum, 'bad'), ini.replace('PacketAtttir', 'PacketAttr')):
        write_archive(c.archive, invalid)
        with pytest.raises(AgentPackageError):
            validate(c)


@pytest.mark.asyncio
async def test_shared_release_staging_is_project_bound_and_preserves_paths(tmp_path, monkeypatch):
    from app.services.package_share import open_components, requested_share

    root = tmp_path / '灵犀11A' / '3.0.0.2-Raven'
    root.mkdir(parents=True)
    monkeypatch.setenv('RAVEN_PACKAGE_SHARE_PATH', str(root))
    monkeypatch.setenv('RAVEN_PACKAGE_SHARE_PROJECT', 'oam_lx11ab')
    monkeypatch.setattr(settings, 'disk_reserve_bytes', 0)
    question = f'用 {root}/ 这个路径下的组件包打一个固件包'
    assert requested_share(question, 'oam_lx11ab') == root
    for request in (
        f'用 {root}下面的散件打一个 V3.0.0.255 电性件软件全量包',
        f'请用 {root} 下的组件试打 V3.0.0.2 的电性件和正样件两个软件全量包',
    ):
        assert requested_share(request, 'oam_lx11ab') == root
        with pytest.raises(ValueError):
            requested_share(request, 'another_project')
    assert requested_share(f'查看 {root} 中 V3.0.0.2 的电性件软件全量包', 'oam_lx11ab') is None
    assert requested_share(f'查看 {root}', 'oam_lx11ab') is None
    assert requested_share(f'打包 {root}/../other', 'oam_lx11ab') is None
    with pytest.raises(ValueError):
        requested_share(question, 'another_project')
    (root / 'V3.0.0.2.tar.gz').write_bytes(b'previous')
    (root / '历史').mkdir()
    for name in ('V3.0.0.2.tar.gz', 'V3.0.0.255Firmware.tar.gz', 'V3.0.0.2_zhengyang.tar.gz'):
        (root / '历史' / name).write_bytes(b'previous')
    for folder in ['正样件', '电性件']:
        (root / folder).mkdir()
        (root / folder / 'fpga.bin').write_bytes(folder.encode())
        (root / folder / '._fpga.bin').write_bytes(b'junk')
    uploads = open_components(root, 10, question)
    ctx = SimpleNamespace(task_id='test', task_json_path=tmp_path / 'task.json', temp_dir=tmp_path)
    manifest = await PackageSearchChatService()._stage_uploaded_inputs(ctx, uploads, run_id='build', shared=True)
    assert {r['source_relative_path'] for r in manifest['inputs']} == {'正样件/fpga.bin', '电性件/fpga.bin'}
    assert len({r['sha256'] for r in manifest['inputs']}) == 2
    selected = open_components(root, 10, question + '，参考 V3.0.0.2.tar.gz')
    try:
        assert [f.filename for f in selected if f.filename.endswith('.tar.gz')] == ['V3.0.0.2.tar.gz']
    finally:
        for upload in selected:
            await upload.close()
    (root / 'escape.bin').symlink_to(tmp_path / 'task.json')
    with pytest.raises(OSError):
        open_components(root, 10, question)


def test_smb_build_routes_are_project_scoped(tmp_path, monkeypatch):
    from urllib.parse import quote
    from app.services.package_share import requested_route, open_components

    uri = "smb://samba00.yinhe.local/private.nr_xy/灵犀10AB/V1.0.0.3"
    monkeypatch.setenv("RAVEN_PACKAGE_SHARE_ROUTES", json.dumps([
        {"uri": uri, "project": "oam_lx10", "path": str(tmp_path), "folders": "OAM,协议栈,other"}
    ]))
    for folder in ["OAM", "协议栈", "other"]:
        (tmp_path / folder).mkdir()
        (tmp_path / folder / "a.tgz").write_bytes(b"component")
    question = uri + " 请你打一个软件补丁包，只打OAM和协议栈"
    route = requested_route(question, "oam_lx10")
    assert route.root == tmp_path
    assert requested_route(quote(uri, safe="/:") + "/ 打包", "oam_lx10") == route
    assert requested_route(uri + " 查一下已有版本", "oam_lx10") is None
    for path, project in [(uri, "oam_lx11ab"), (uri + "/../x", "oam_lx10"), (uri + "9", "oam_lx10")]:
        with pytest.raises(ValueError):
            requested_route(path + " 打一个补丁包", project)
    files = open_components(route.root, 10, question, route.folders)
    try:
        assert {item.filename for item in files} == {"OAM/a.tgz", "协议栈/a.tgz"}
    finally:
        for item in files:
            item.file.close()
