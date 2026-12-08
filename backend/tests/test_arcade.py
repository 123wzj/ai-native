import os
from datetime import timedelta
from uuid import uuid4

import pytest
from langgraph.checkpoint.sqlite import SqliteSaver
from sqlalchemy import select

from ai_native.agent.model import Model
from ai_native.config import Settings
from ai_native.db.models import Job, RuntimeIncident, Version, now
from ai_native.runtime.package import CSP, GameDesign, build_bundle, cover_art, fixture_entry
from ai_native.runtime.replay import replay
from ai_native.runtime.verify import run_browser
from ai_native.services import catalog, jobs
from ai_native.storage.s3 import StorageError
from ai_native.worker import Worker


def login(client, email='creator@example.com'):
    data = {'email': email, 'password': 'interactive-passphrase'}
    assert client.post('/api/auth/register', json=data).status_code == 201
    response = client.post('/api/auth/login', json=data)
    assert response.status_code == 200
    return response.json()['id']


def submit(client, text='可测试的星际巡游', assets=None):
    response = client.post('/api/jobs', json={'prompt': text, 'asset_ids': assets or []})
    assert response.status_code == 202
    return response.json()['job_id']


def execute(db, store, config, model=None):
    with SqliteSaver.from_conn_string(':memory:') as saver:
        assert Worker(config, db, store, model).run_one(saver)


def test_account_and_cross_owner_asset(app):
    client, _, _, _ = app
    assert client.post('/api/jobs', json={'prompt': 'game'}).status_code == 401
    login(client)
    assert client.get('/api/auth/me').json()['display_name'] == 'creator'
    assert client.post('/api/jobs', json={'prompt': ' ', 'asset_ids': []}).status_code == 422
    assert client.post('/api/assets', files={'file': ('bad.png', b'broken', 'image/png')}).status_code == 422
    response = client.post('/api/assets', files={'file': ('art.png', cover_art(0), 'image/png')})
    assert response.status_code == 201
    asset = response.json()['asset_id']
    task = submit(client, assets=[asset])
    assert client.get(f'/api/jobs/{task}').json()['asset_ids'] == [asset]
    assert client.post('/api/auth/logout').status_code == 204
    assert client.get('/api/auth/me').status_code == 401
    login(client, 'other@example.com')
    assert client.get(f'/api/jobs/{task}').status_code == 404
    assert client.post('/api/jobs', json={'prompt': 'game', 'asset_ids': [asset]}).status_code == 404


def test_generate_preview_publish_and_read_object(app):
    client, db, store, config = app
    login(client)
    task = submit(client)
    execute(db, store, config)
    detail = client.get(f'/api/jobs/{task}').json()
    assert detail['status'] == 'succeeded', detail
    assert [step['stage'] for step in detail['steps']] == ['plan', 'generate', 'validate', 'cover', 'store', 'report']
    draft = detail['draft']
    base = f'/api/games/{draft["game_id"]}/versions/{draft["version_id"]}'
    assert client.get('/api/games').json() == []
    preview = client.post(base + '/preview').json()
    entry = client.get(preview['runtime_url'])
    assert entry.headers['Content-Security-Policy'] == CSP
    assert 'data-game-root' in entry.text
    published = client.post(base + '/publish').json()
    assert client.post(base + '/publish').json() == published
    client.post('/api/auth/logout')
    assert client.post(base + '/preview').status_code == 401
    login(client, 'observer@example.com')
    assert client.post(base + '/preview').status_code == 404
    assert client.post(base + '/publish').status_code == 404
    card = client.get('/api/games').json()[0]
    assert card['version_id'] == draft['version_id']
    assert client.get(card['cover_url']).status_code == 200
    session = client.get(f'/api/games/{card["game_id"]}/play').json()
    assert client.get(session['runtime_url']).status_code == 200
    assert client.get('/runtime/' + session['event_token']).status_code == 404
    store.client.delete_object(Bucket=store.bucket, Key=draft['entry_key'])
    assert client.get(session['runtime_url']).status_code == 503


def test_repair_only_once(app):
    class OneRepair(Model):
        def generate(self, design, seed, picture, feedback):
            return super().generate(design, seed, picture, feedback) if feedback else '<broken>'

    client, db, store, config = app
    login(client)
    task = submit(client)
    execute(db, store, config, OneRepair(config))
    payload = client.get(f'/api/jobs/{task}').json()
    assert payload['status'] == 'succeeded', payload
    validations = [step for step in payload['steps'] if step['stage'] == 'validate']
    assert [(item['attempt'], item['state']) for item in validations] == [(1, 'failed'), (2, 'succeeded')]


def test_failed_write_does_not_publish(app, monkeypatch):
    client, db, store, config = app
    login(client)
    task = submit(client)
    upload = store.put

    def fail_final(key, data, content_type):
        if key.startswith('games/'):
            raise StorageError('test object failure')
        upload(key, data, content_type)

    monkeypatch.setattr(store, 'put', fail_final)
    execute(db, store, config)
    result = client.get(f'/api/jobs/{task}').json()
    assert result['status'] == 'failed'
    assert result['failure']['stage'] == 'store'
    assert result['draft'] is None
    assert client.get('/api/games').json() == []


def test_checkpoint_recovery_after_metadata_commit_gap(app, monkeypatch, tmp_path):
    client, db, store, config = app
    login(client)
    task = submit(client)
    from ai_native import worker as module

    real_finalize = module.finalize
    worker = Worker(config, db, store)
    path = str(tmp_path / 'recovery.sqlite3')

    def interrupted(*args):
        raise RuntimeError('fault injection: process lost after graph commit')

    monkeypatch.setattr(module, 'finalize', interrupted)
    with SqliteSaver.from_conn_string(path) as saver:
        with pytest.raises(RuntimeError, match='fault injection'):
            worker.run_one(saver)
    with db.begin() as session:
        job = session.get(Job, task)
        old_epoch = job.lease_epoch
        job.lease_until = now() - timedelta(seconds=2)
    monkeypatch.setattr(module, 'finalize', real_finalize)
    with SqliteSaver.from_conn_string(path) as saver:
        assert worker.run_one(saver)
    with db.begin() as session:
        assert len(session.scalars(select(Version).where(Version.generation_job_id == task)).all()) == 1
        job = session.get(Job, task)
        assert job.status == 'succeeded' and job.lease_epoch == old_epoch + 1
        with pytest.raises(jobs.LeaseLost):
            jobs.renew(session, task, old_epoch, 45)


def test_event_and_fixed_version_browser_replay(app):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        from pathlib import Path

        if not Path(os.getenv('ARCADE_BROWSER_EXECUTABLE', pw.chromium.executable_path)).exists():
            pytest.skip('Playwright Chromium is unavailable')
    client, db, store, _ = app
    owner = login(client)
    design = GameDesign(
        title='故障测试', description='固定测试版本', controls='按空格', tags=['Test'], mechanic='fixture'
    )
    entry = fixture_entry(design, 1, fault=True)
    game_id, version_id = str(uuid4()), str(uuid4())
    fields = catalog.upload_bundle(store, game_id, version_id, build_bundle(design, entry, cover_art(0)))
    with db.begin() as session:
        catalog.save_draft(session, owner, game_id, version_id, fields)
        catalog.publish(session, owner, game_id, version_id)
    session = client.get(f'/api/games/{game_id}/play').json()
    errors = run_browser(entry.encode(), [{'code': 'Space'}])
    assert any('known collection fault' in error for error in errors), errors
    payload = {
        'event_token': session['event_token'],
        'event_id': str(uuid4()),
        'type': 'error',
        'stage': 'play',
        'summary': errors[0],
        'inputs': [{'frame': 1, 'code': 'Space'}],
        'viewport': [720, 480],
    }
    response = client.post('/api/runtime/events', json=payload)
    assert response.status_code == 202
    assert client.post('/api/runtime/events', json=payload).json() == response.json()
    with db() as session:
        incident = session.get(RuntimeIncident, response.json()['incident_id'])
        assert incident.game_version_id == version_id
        assert replay(store, incident.replay_context_key) == 'reproduced'


def test_live_adapter_sends_two_distinct_roles_and_picture(monkeypatch):
    import json

    import httpx

    design = GameDesign(
        title='模型接口测试', description='独立策划输出', controls='按空格', tags=['创作'], mechanic='test'
    )
    entry = fixture_entry(design, 19)
    calls = []

    def complete(url, *, timeout, headers, json):
        calls.append((url, json['messages']))
        body = design.model_dump_json() if len(calls) == 1 else entry
        return httpx.Response(
            200, json={'choices': [{'message': {'content': body}}]}, request=httpx.Request('POST', url)
        )

    monkeypatch.setattr(httpx, 'post', complete)
    model = Model(
        Settings(
            llm_mode='live',
            llm_base_url='https://model.example.invalid/v1',
            llm_model='contract-test',
            llm_api_key='test-only-key',
        )
    )
    picture = cover_art(2)
    assert model.plan('test prompt', picture) == design
    assert model.generate(design, 19, picture, 'validation feedback') == entry
    assert len(calls) == 2 and calls[0][1][0]['content'] != calls[1][1][0]['content']
    assert all(call[0] == 'https://model.example.invalid/v1/chat/completions' for call in calls)
    assert all(
        call[1][1]['content'][1]['image_url']['url'].startswith('data:image/jpeg;base64,') for call in calls
    )
    data = json.loads(calls[1][1][1]['content'][0]['text'])
    assert data['validation_feedback'] == 'validation feedback' and data['seed'] == 19


def test_live_planner_retries_incompatible_field_types_once(monkeypatch):
    import json

    design = GameDesign(
        title='潮汐灯塔',
        description='夜海中的三座灯塔',
        controls='点击灯塔或按空格',
        tags=['街机', '灯塔'],
        mechanic='点亮三座灯塔即获胜',
    )
    invalid = design.model_dump() | {
        'controls': {'space': '点亮'},
        'mechanic': {'win': '三座全亮'},
        'tags': ['一', '二', '三', '四', '五', '六'],
    }
    replies = iter((json.dumps(invalid), design.model_dump_json()))
    calls = []
    picture = cover_art(3)

    def call(role, task, image):
        calls.append((role, dict(task), image))
        return next(replies)

    model = Model(Settings(llm_mode='live'))
    monkeypatch.setattr(model, 'call', call)
    assert model.plan('用参考图做一款灯塔游戏', picture) == design
    assert len(calls) == 2
    assert 'JSON Schema' in calls[0][0]
    assert all(call_data[2] == picture for call_data in calls)
    assert all(field in calls[1][1]['schema_feedback'] for field in ('controls', 'mechanic', 'tags'))


def test_metadata_constraint_failure_keeps_objects_private(app, monkeypatch):
    from sqlalchemy.exc import IntegrityError

    client, db, store, config = app
    login(client)
    task = submit(client)

    def fail_metadata(*args):
        raise IntegrityError('test write', {}, ValueError('version write rejected'))

    monkeypatch.setattr(jobs, 'save_draft', fail_metadata)
    execute(db, store, config)
    result = client.get(f'/api/jobs/{task}').json()
    assert result['status'] == 'failed'
    assert result['failure']['code'] == 'metadata_failed'
    assert result['draft'] is None
    assert client.get('/api/games').json() == []
    contents = store.client.list_objects_v2(Bucket=store.bucket, Prefix='games/')['Contents']
    assert {item['Key'].rsplit('/', 1)[-1] for item in contents} == {
        'index.html', 'manifest.json', 'cover.png', 'generation-report.json',
    }
    assert client.get(f'/api/jobs/{task}/report').status_code == 404
