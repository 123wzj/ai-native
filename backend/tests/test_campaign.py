import json

import pytest

from ai_native.agent import campaign_flow
from ai_native.agent.model import Model
from ai_native.runtime.campaign import Brief, CampaignPlan, LevelBatch, LevelLayout
from ai_native.runtime.creation import CreationPlan
from ai_native.services.security import sha256
from test_arcade import execute, login, submit


PATTERNS = [
    ('stairs', 'relay', 'gap'),
    ('relay', 'bridge', 'rush'),
    ('bridge', 'patrol', 'relay'),
    ('rush', 'relay', 'stairs'),
    ('relay', 'gap', 'stairs'),
    ('relay', 'stairs', 'patrol'),
    ('gap', 'relay', 'bridge'),
    ('stairs', 'bridge', 'relay', 'rush'),
    ('rush', 'gap', 'patrol', 'relay'),
    ('bridge', 'rush', 'stairs', 'relay'),
]


class CampaignFixture(Model):
    def __init__(self, config, count=10):
        super().__init__(config)
        self.count = count
        self.generated = []

    def creation_plan(self, prompt, picture, feedback=''):
        return CreationPlan(
            design=self.plan(prompt, picture), mode='single' if self.count == 1 else 'multi',
            level_count=self.count, runtime='platformer', core_loop='跑跳并收集继电器',
            objective='到达终点', failure_rule='掉落则返回检查点',
        )

    def campaign_plan(self, prompt, picture, feedback='', creation=None):
        assert creation.level_count == self.count
        return CampaignPlan(
            title='回放测试', description='跨过断层并启动继电器',
            levels=[Brief(
                name=f'关卡 {i}', focus=f'组合挑战 {i}', theme='azure',
                route_choice='绕高台带护盾过关', test_goal='退出时检查护盾状态',
                difficulty=[1, 1, 2, 2, 3, 3, 3, 4, 5, 5][i-1], required=list(kinds),
            ) for i, kinds in enumerate(PATTERNS[:self.count], 1)],
        )

    def campaign_levels(self, plan, numbers, prior, feedback='', rejected=None):
        self.generated.append(numbers)
        if rejected is not None:
            assert numbers == [3]
            assert '第 3 关' in feedback
            assert rejected.sections[0].intensity == 3
            assert set(prior) == set(range(1, 11)) - {3}
        return LevelBatch(layouts=[LevelLayout(sections=[
            {'kind': kind, 'intensity': 2 if rejected or i >= 9 else (i-1) % 3 + 1}
            for kind in PATTERNS[i-1]
        ]) for i in numbers])


def test_complex_campaign_repairs_one_level_and_replays_all(app, monkeypatch, tmp_path):
    client, db, store, config = app
    compile_level = campaign_flow.compile_level

    def with_defect(brief, layout, number):
        level = compile_level(brief, layout, number)
        if number == 3 and layout.sections[0].intensity == 3:
            # Controlled regression: the broken layout revision omits the required relay.
            level['items'] = [item for item in level['items'] if item[2] != 'relay']
        return level

    monkeypatch.setattr(campaign_flow, 'compile_level', with_defect)
    login(client)
    job = submit(client, '做一款可以收集护盾并跨关的原创十关横版游戏')
    execute(db, store, config, CampaignFixture(config))
    detail = client.get(f'/api/jobs/{job}').json()
    assert detail['status'] == 'succeeded', detail
    stages = [(step['stage'], step['state']) for step in detail['steps']]
    assert stages[-5:] == [
        ('integrate', 'failed'), ('repair', 'succeeded'), ('integrate', 'succeeded'),
        ('cover', 'succeeded'), ('store', 'succeeded'),
    ]
    draft = detail['draft']
    response = client.get(draft['report_url'])
    assert response.status_code == 200
    evidence = response.json()
    assert evidence['generation_mode'] == 'fixture'
    assert evidence['artifact_sha256'] == sha256(store.get(draft['entry_key']))
    first, failed, passed = [json.loads(store.get(key)) for key in evidence['checks']]
    assert first['report']['won'] and len(first['levels']) == 1
    assert failed['report']['failedLevel'] == 3
    assert [i for i, (a, b) in enumerate(zip(failed['levels'], passed['levels'], strict=True), 1) if a != b] == [3]
    assert evidence['repairs'][0]['before'] == failed['levels'][2]
    assert evidence['repairs'][0]['after'] == passed['levels'][2]
    proof = evidence['playthrough']
    assert proof['won'] and len(proof['runs']) == 10 and proof['runs'][-1]['won']
    assert proof['routes']['direct']['shield'] == 0 and proof['routes']['alternate']['shield'] == 1
    assert proof['runs'][1]['enteredWithShield'] == 1
    assert proof['recovery']['deathInputs'] and proof['recovery']['resumeInputs']
    assert proof['recovery']['deaths'] == 1
    (tmp_path / 'campaign-repair.json').write_bytes(response.content)
    route = f'/api/games/{draft["game_id"]}/versions/{draft["version_id"]}'
    assert client.post(route + '/publish').status_code == 200
    assert client.get('/api/games').json()[0]['version_id'] == draft['version_id']
    assert client.post('/api/auth/logout').status_code == 204
    assert client.get(draft['report_url']).status_code == 401
    login(client, 'other-creator@example.com')
    assert client.get(draft['report_url']).status_code == 404


@pytest.mark.parametrize(('prompt', 'count', 'batches'), [
    ('不要做十关，只做一关横版跳跃。', 1, [[1]]),
    ('做一个三关的横版战役。', 3, [[1], [2, 3]]),
])
def test_platform_generation_uses_spec_level_count(app, prompt, count, batches):
    client, db, store, config = app
    login(client)
    job = submit(client, prompt)
    model = CampaignFixture(config, count)
    execute(db, store, config, model)
    detail = client.get(f'/api/jobs/{job}').json()
    assert detail['status'] == 'succeeded', detail
    assert model.generated == batches
    assert f'{"单关" if count == 1 else "3 关"}' in detail['steps'][0]['summary']
    report = client.get(detail['draft']['report_url']).json()
    assert report['creation']['level_count'] == count
    assert len(report['plan']['levels']) == len(report['level_refs']) == len(report['playthrough']['runs']) == count
    assert report['playthrough']['won']
