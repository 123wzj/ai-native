import io

import pytest
from PIL import Image
from pydantic import ValidationError

from ai_native.agent.model import Model, ModelError
from ai_native.runtime.package import COVER_LIMIT, cover_art
from ai_native.runtime.poster import Layer, demo_poster, poster_png
from ai_native.services.security import sha256
from test_arcade import execute, login, submit


@pytest.mark.parametrize('layer', [
    {'shape': 'rectangle', 'points': [[20, 20], [10, 10]], 'color': '#FFFFFF'},
    {'shape': 'polygon', 'points': [[10, 10], [20, 20]], 'color': '#FFFFFF'},
    {'shape': 'curve', 'points': [[10, 10], [20, 20], [30, 30]], 'color': '#FFFFFF'},
    {'shape': 'ellipse', 'points': [[10, 10], [20, 20]], 'color': 'url(https://invalid.test)'},
    {'shape': 'line', 'points': [[10, 10], [9999, 20]], 'color': '#FFFFFF'},
])
def test_rejects_unbounded_or_invalid_cover_layers(layer):
    with pytest.raises(ValidationError):
        Layer.model_validate(layer)


def test_cover_agent_receives_game_context_and_reference(app):
    class PosterFixture(Model):
        def poster(self, prompt, design, picture, seed):
            assert prompt == '原创海洋冒险'
            assert design['design']['title'] == prompt
            assert design['core_loop'] and design['objective']
            assert picture and picture.startswith(b'\x89PNG')
            return demo_poster(seed)

    client, db, store, config = app
    login(client)
    asset = client.post('/api/assets', files={'file': ('inspiration.png', cover_art(0), 'image/png')})
    task = submit(client, '原创海洋冒险', [asset.json()['asset_id']])
    execute(db, store, config, PosterFixture(config))
    detail = client.get(f'/api/jobs/{task}').json()
    assert detail['status'] == 'succeeded', detail
    draft = detail['draft']
    response = client.get(draft['cover_url'])
    assert response.status_code == 200 and response.headers['Content-Type'] == 'image/png'
    with Image.open(io.BytesIO(response.content)) as poster:
        assert poster.size == (800, 450)
    public_url = f'/api/games/{draft["game_id"]}/cover'
    assert client.get(public_url).status_code == 404
    report = client.get(draft['report_url']).json()
    assert report['cover']['sha256'] == sha256(response.content)
    assert report['cover']['source'] == 'fixture'
    assert client.post(draft['cover_url'].removesuffix('/cover') + '/publish').status_code == 200
    assert client.get(public_url).content == response.content
    assert client.post('/api/auth/logout').status_code == 204
    assert client.get(draft['cover_url']).status_code == 401
    login(client, 'poster-viewer@example.com')
    assert client.get(draft['cover_url']).status_code == 404


def test_failed_cover_model_captures_playable_page(app):
    class UnavailablePoster(Model):
        def poster(self, *args):
            raise ModelError('模型暂时不可用')

    client, db, store, config = app
    login(client)
    task = submit(client)
    execute(db, store, config, UnavailablePoster(config))
    detail = client.get(f'/api/jobs/{task}').json()
    assert detail['status'] == 'succeeded', detail
    draft = detail['draft']
    report = client.get(draft['report_url']).json()
    cover = client.get(draft['cover_url']).content
    assert report['cover']['source'] == 'screenshot'
    assert report['cover']['sha256'] == sha256(cover)
    assert len(cover) <= COVER_LIMIT
    with Image.open(io.BytesIO(cover)) as image:
        assert image.size == (800, 450)
    assert cover != poster_png(demo_poster(0))
