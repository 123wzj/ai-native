import json

from sqlalchemy import select

from ai_native.agent.model import Model, ModelError
from ai_native.config import Settings
from ai_native.db.models import Activity, Job
from ai_native.runtime.package import cover_art
from ai_native.services.audit import make_invite
from test_arcade import execute, login, submit


def register_role(client, role, email, **extra):
    data = {'email': email, 'password': 'role-test-passphrase', 'role': role}
    assert client.post('/api/auth/register', json=data | extra).status_code == 201
    assert client.post('/api/auth/login', json=data).json()['role'] == role


def test_invite_is_email_bound_single_use_and_roles_are_enforced(app):
    client, db, _, _ = app
    email = 'operator@example.com'
    data = {'email': email, 'password': 'role-test-passphrase', 'role': 'maintainer'}
    assert client.get('/api/ops').status_code == 401
    assert client.post('/api/auth/register', json=data).status_code == 403
    with db.begin() as session:
        token = make_invite(session, email)
    assert client.post('/api/auth/register', json=data | {'email': 'other@example.com', 'invite': token}).status_code == 403
    register_role(client, 'maintainer', email, invite=token)
    assert client.post('/api/auth/register', json=data | {'invite': token}).status_code == 403
    assert client.post('/api/auth/login', json=data | {'role': 'creator'}).status_code == 403
    assert client.get('/api/ops').status_code == 200
    assert client.post('/api/jobs', json={'prompt': 'game'}).status_code == 403
    client.post('/api/auth/logout')
    register_role(client, 'player', 'player@example.com')
    assert client.get('/api/ops').status_code == 403
    assert client.post('/api/jobs', json={'prompt': 'game'}).status_code == 403
    assert client.post('/api/assets', files={'file': ('art.png', cover_art(1), 'image/png')}).status_code == 403
    assert client.get('/api/games').status_code == 200


def test_operator_can_check_edit_quarantine_and_restore_valid_published_game(app):
    client, db, store, config = app
    login(client)
    task = submit(client)
    execute(db, store, config)
    draft = client.get(f'/api/jobs/{task}').json()['draft']
    game, version = draft['game_id'], draft['version_id']
    url = f'/api/ops/games/{game}/visibility'
    assert client.post(url, json={'action': 'quarantine', 'reason': 'manual_review'}).status_code == 403
    assert client.post(f'/api/games/{game}/versions/{version}/publish').status_code == 200
    play = client.get(f'/api/games/{game}/play').json()
    client.post('/api/auth/logout')
    with db.begin() as session:
        token = make_invite(session, 'qa-ops@example.com')
    register_role(client, 'maintainer', 'qa-ops@example.com', invite=token)
    path = f'/api/ops/versions/{version}'
    assert client.get(path).json()['state'] == 'valid'
    cover_key = draft['entry_key'].removesuffix('index.html') + 'cover.png'
    original_cover = store.get(cover_key)
    store.put(cover_key, b'invalid cover', 'image/png')
    assert client.get(path).json()['state'] == 'invalid'
    store.put(cover_key, original_cover, 'image/png')
    listing = {'title': '修订目录名', 'description': '修订的简介', 'tags': ['精选']}
    assert client.post(f'/api/ops/games/{game}/listing', json=listing).status_code == 200
    assert client.get('/api/games').json()[0]['title'] == listing['title']
    assert client.post(url, json={'action': 'quarantine', 'reason': 'invalid_bundle'}).status_code == 200
    assert client.get('/api/games').json() == []
    assert client.get(play['runtime_url']).status_code == 404
    event = {'event_token': play['event_token'], 'action': 'restart'}
    assert client.post('/api/runtime/actions', json=event).status_code == 404
    assert client.get(f'/api/games/{game}/cover').status_code == 404
    original = store.get(draft['entry_key'])
    store.put(draft['entry_key'], b'invalid artifact', 'text/html')
    assert client.get(path).json()['state'] == 'invalid'
    assert client.post(url, json={'action': 'restore', 'reason': 'verified'}).status_code == 409
    store.put(draft['entry_key'], original, 'text/html')
    assert client.post(url, json={'action': 'restore', 'reason': 'verified'}).status_code == 200
    assert client.get(f'/api/games/{game}/play').status_code == 200
    assert client.post('/api/runtime/actions', json=event).status_code == 204
    actions = {e['action'] for e in client.get(f'/api/ops/jobs/{task}').json()['timeline']}
    assert {'job.submit', 'game.publish', 'game.play', 'ops.inspect', 'ops.visibility', 'ops.listing',
            'play.restart'} <= actions


def test_model_attempts_are_bounded_and_audited_without_message_content(app, monkeypatch):
    client, db, store, config = app
    config = config.model_copy(update={'llm_mode': 'live', 'llm_base_url': 'https://model.example/v1',
                                       'llm_model': 'qa-model', 'model_call_limit': 1,
                                       'llm_api_key': Settings(llm_api_key='unlogged-test-key').llm_api_key})
    model = Model(config)
    calls = []

    def completion(url, headers, messages):
        calls.append(url)
        return {'choices': [{'message': {'content': 'private-response-input'}}]}

    monkeypatch.setattr(model, '_completion', completion)
    login(client)
    prompt = 'private-prompt-input'
    task = submit(client, prompt)
    execute(db, store, config, model)
    assert len(calls) == 1
    assert client.get(f'/api/jobs/{task}').json()['status'] == 'failed'
    with db() as session:
        events = session.scalars(select(Activity).where(Activity.job_id == task).order_by(Activity.id)).all()
        assert [row.action for row in events] == ['job.submit', 'model.start', 'model.finish', 'model.parse']
        assert events[-1].data['result'] == 'rejected'
        exposed = json.dumps([row.data for row in events])
        assert all(value not in exposed for value in (prompt, 'private-response-input', 'unlogged-test-key'))
    client.post('/api/auth/logout')
    with db.begin() as session:
        token = make_invite(session, 'retry@example.com')
    register_role(client, 'maintainer', 'retry@example.com', invite=token)
    path = f'/api/ops/jobs/{task}/retry'
    new = client.post(path)
    assert new.status_code == 202
    assert client.post(path).json()['job_id'] == new.json()['job_id']
    with db() as session:
        assert session.get(Job, new.json()['job_id']).retry_of == task
        assert session.get(Job, task).status == 'failed'


def test_cleartext_external_model_is_refused_before_network(monkeypatch):
    import pytest

    model = Model(Settings(llm_mode='live', llm_model='qa', llm_api_key='test-key',
                           llm_base_url='http://model.example/v1', allow_insecure_model_http=True))
    monkeypatch.setattr(model, '_completion', lambda *args: pytest.fail('cleartext request was sent'))
    with pytest.raises(ModelError, match='HTTPS'):
        model.call('qa', {'creative_idea': 'game'})


def test_request_size_and_queue_budgets(app):
    client, _, _, _ = app
    login(client)
    result = client.post('/api/jobs', content=b'x' * 32769)
    assert result.status_code == 413 and result.json()['code'] == 'request_too_large'
    for _ in range(3):
        assert client.post('/api/jobs', json={'prompt': 'single game'}).status_code == 202
    assert client.post('/api/jobs', json={'prompt': 'blocked'}).status_code == 429


def test_maintenance_queues_and_holds_are_independent(app):
    client, db, store, config = app
    login(client)
    job = submit(client)
    execute(db, store, config)
    draft = client.get(f'/api/jobs/{job}').json()['draft']
    game, version = draft['game_id'], draft['version_id']
    content = f'/api/ops/content/{game}/decision'
    package = f'/api/ops/packages/{version}/decision'
    assert client.post(f'/api/games/{game}/versions/{version}/publish').status_code == 200
    play = client.get(f'/api/games/{game}/play').json()
    for path in ('/api/ops/content', '/api/ops/packages', '/api/ops/tasks', f'/api/ops/content/{game}/cover'):
        assert client.get(path).status_code == 403
    assert client.post(content, json={'action': 'quarantine', 'reason': 'unsafe_content'}).status_code == 403
    assert client.post(package, json={'action': 'quarantine'}).status_code == 403
    client.post('/api/auth/logout')
    with db.begin() as session:
        token = make_invite(session, 'separate-ops@example.com')
    register_role(client, 'maintainer', 'separate-ops@example.com', invite=token)

    assert [item['game_id'] for item in client.get('/api/ops/content').json()['games']] == [game]
    assert [item['id'] for item in client.get('/api/ops/packages').json()['versions']] == [version]
    assert client.get('/api/ops/tasks').json()['jobs'] == []
    assert [item['id'] for item in client.get('/api/ops/tasks?status=all').json()['jobs']] == [job]
    assert client.post(content, json={'action': 'quarantine', 'reason': 'invalid_bundle'}).status_code == 422
    assert client.post(content, json={'action': 'quarantine', 'reason': 'unsafe_content'}).status_code == 200
    assert client.get(f'/api/ops/content/{game}/cover').status_code == 200
    assert client.post(package, json={'action': 'quarantine'}).json() == {
        'visibility': 'quarantined', 'content_hold': 'unsafe_content', 'package_hold_version_id': version,
    }
    assert client.get(play['runtime_url']).status_code == 404
    assert client.post(f'/api/ops/games/{game}/visibility',
                       json={'action': 'restore', 'reason': 'verified'}).status_code == 409
    assert client.post(content, json={'action': 'restore', 'reason': 'verified'}).json() == {
        'visibility': 'quarantined', 'content_hold': None, 'package_hold_version_id': version,
    }
    assert client.get('/api/games').json() == []
    original = store.get(draft['entry_key'])
    store.put(draft['entry_key'], b'broken', 'text/html')
    assert client.post(package, json={'action': 'restore'}).status_code == 409
    store.put(draft['entry_key'], original, 'text/html')
    assert client.post(content, json={'action': 'quarantine', 'reason': 'manual_review'}).status_code == 200
    assert client.post(package, json={'action': 'restore'}).json() == {
        'visibility': 'quarantined', 'content_hold': 'manual_review', 'package_hold_version_id': None,
    }
    assert client.get(f'/api/games/{game}/play').status_code == 404
    assert client.post(content, json={'action': 'restore', 'reason': 'verified'}).json()['visibility'] == 'active'
    assert client.get(f'/api/games/{game}/play').status_code == 200
    events = client.get(f'/api/ops/versions/{version}').json()['timeline']
    assert {event['data']['category'] for event in events if event['action'] == 'ops.visibility'} == {
        'content', 'package',
    }
