import json

import pytest
from pydantic import ValidationError

from ai_native.agent.model import Model
from ai_native.runtime.arcade import CONTROLS
from ai_native.runtime.showcase import demo_game
from ai_native.runtime.creation import CreationPlan, Playtest
from ai_native.services.security import sha256
from test_arcade import execute, login, submit


def game_spec(config, count):
    return CreationPlan(
        design=Model(config).plan('拼图试炼', None), level_count=count, runtime='html',
        mode='multi' if count > 1 else 'single' if count == 1 else 'stageless',
        core_loop='点亮拼图', objective='解决拼图并进入下一关', failure_rule='允许重新尝试',
        playtest=Playtest(expected='won' if count else 'progress', actions=[
            {'action': 'click', 'target': 'solve', 'repeat': max(1, count)},
        ]),
    )


@pytest.mark.parametrize('changes', [
    {'mode': 'single', 'level_count': 10}, {'runtime': 'platformer', 'playtest': None},
    {'level_count': '0'}, {'playtest': None}, {'mode': 'multi', 'level_count': 21},
])
def test_creation_contract_rejects_invalid_combinations(app, changes):
    *_, config = app
    plan = game_spec(config, 0).model_dump() | changes
    with pytest.raises(ValidationError):
        CreationPlan.model_validate(plan)


def puzzle_html(count, skip=False):
    initial_level = int(count > 0)
    advance = 2 if skip else 1
    return f'''<!doctype html><main data-game-root data-game-phase="playing" data-game-level-count="{count}"
    data-game-level="{initial_level}" data-game-progress="0"><button data-game-action="solve">解谜</button>
    <output>0</output></main><script>
    const root = document.querySelector('main');
    root.querySelector('button').onclick = () => {{
        if (root.dataset.gamePhase === 'won') return;
        const level = Number(root.dataset.gameLevel);
        root.dataset.gameProgress = Number(root.dataset.gameProgress) + 1;
        root.querySelector('output').value = root.dataset.gameProgress;
        if ({count} === 0) return;
        if (level < {count}) root.dataset.gameLevel = Math.min({count}, level + {advance});
        else root.dataset.gamePhase = 'won';
    }};
    </script>'''


@pytest.mark.parametrize('count', [0, 1, 3])
def test_html_uses_same_plan_to_generate_repair_and_verify(app, count):
    client, db, store, config = app
    spec = game_spec(config, count)
    received = []

    class HtmlFixture(Model):
        def creation_plan(self, prompt, picture, feedback=''):
            return spec

        def generate_from_spec(self, approved, seed, picture, feedback):
            assert approved == spec
            received.append(feedback)
            # A syntactically valid game is rejected if it skips an intended stage.
            return puzzle_html(count, skip=not feedback and count == 3)

    login(client)
    job = submit(client, '做拼图，关卡要求按上文。')
    config = config.model_copy(update={'verify_browser': True})
    execute(db, store, config, HtmlFixture(config))
    detail = client.get(f'/api/jobs/{job}').json()
    assert detail['status'] == 'succeeded', detail
    if count == 3:
        assert len(received) == 2 and '全部 3 关' in received[1]
    else:
        assert received == ['']
    draft = detail['draft']
    report = client.get(draft['report_url']).json()
    assert report['creation']['level_count'] == count
    assert report['playthrough']['visited_levels'] == list(range(1, count + 1))
    assert report['playthrough']['restarted']
    assert sha256(store.get(draft['entry_key'])) == report['artifact_sha256']


def test_models_get_schema_and_generation_receives_approved_intent(app, monkeypatch):
    *_, config = app
    config = config.model_copy(update={'llm_mode': 'live'})
    model = Model(config)
    plan = game_spec(config.model_copy(update={'llm_mode': 'fixture'}), 1)
    plan = plan.model_copy(update={'runtime': 'arcade', 'arcade_genre': 'puzzle', 'playtest': None})
    plan.design.controls = CONTROLS['puzzle']
    _, rules = demo_game('gates')
    rules = rules.model_copy(update={'boards': rules.boards[:1]})
    prompt = '原本想十关，改成只要一关的拼图。'

    def reply(role, task, picture):
        if 'creative_idea' in task:
            assert task['creative_idea'] == prompt
            assert 'level_count' in role and '被后文替换' in role
            return json.dumps(plan.model_dump())
        assert task['spec']['level_count'] == 1
        assert task['spec']['core_loop'] == plan.core_loop
        return rules.model_dump_json()

    monkeypatch.setattr(model, 'call', reply)
    approved = model.creation_plan(prompt, None)
    assert approved == plan
    assert model.generate_from_spec(approved, 0, None, '').startswith('<!doctype html>')
