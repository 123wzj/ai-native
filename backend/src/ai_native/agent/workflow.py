import json
import logging
from collections.abc import Callable
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import ValidationError

from ai_native.agent.campaign_flow import CampaignFlow, CampaignState
from ai_native.agent.model import Model, ModelError
from ai_native.runtime.creation import CreationPlan
from ai_native.runtime.package import COVER_LIMIT, GameDesign, PackageError, build_bundle, load_bundle, validate_entry
from ai_native.runtime.poster import poster_png, screenshot_png
from ai_native.runtime.verify import capture_cover, run_browser, verify_arcade, verify_creation
from ai_native.services.catalog import stable_id, upload_bundle
from ai_native.services.security import sha256
from ai_native.storage.s3 import ObjectStore, StorageError

log = logging.getLogger(__name__)


class State(CampaignState, TypedDict, total=False):
    job_id: str
    prompt: str
    asset_key: str | None
    seed: int
    attempt: int
    design: dict
    creation: dict
    generation_evidence: str
    candidate_key: str
    cover_key: str
    cover_evidence: dict
    feedback: str
    retry: bool
    validated: bool
    bundle_prefix: str
    draft: dict
    failure_code: str
    failure_summary: str


def graph(
    model: Model,
    storage: ObjectStore,
    saver,
    record: Callable[[str, int, str, str], None],
    verify_browser: bool,
):
    def picture(state: State) -> bytes | None:
        return storage.get(key) if (key := state.get('asset_key')) else None

    def fail(stage: str, attempt: int, code: str, summary: str) -> State:
        record(stage, attempt, 'failed', summary)
        return {'failure_code': code, 'failure_summary': summary}

    def plan(state: State) -> State:
        feedback = ''
        for attempt in range(1, 3):
            record('plan', attempt, 'running', '策划 Agent 正在梳理玩法、关卡结构和验收条件')
            try:
                spec = model.creation_plan(state['prompt'], picture(state), feedback)
            except ModelError as exc:
                feedback = str(exc)[:200]
                if attempt == 2:
                    return fail('plan', attempt, 'plan_failed', feedback)
                record('plan', attempt, 'failed', feedback)
                continue
            except StorageError:
                return fail('plan', attempt, 'storage_failed', '创意图片读取失败')
            summary = f'策划确定为{spec.structure_summary()}，目标为{spec.objective}'
            record('plan', attempt, 'succeeded', summary[:240])
            return {'creation': spec.model_dump(), 'design': spec.design.model_dump(), 'feedback': '',
                    'seed': int(sha256(state['prompt'].encode())[:8], 16)}
        raise AssertionError('unreachable')


    def generate(state: State) -> State:
        attempt = state.get('attempt', 0) + 1
        record(
            'generate',
            attempt,
            'running',
            '生成 Agent 正在编写游戏' if attempt == 1 else '生成 Agent 正在修复游戏',
        )
        try:
            design = GameDesign.model_validate(state['design'])
            args = state['seed'], picture(state), state.get('feedback', '')
            if spec := state.get('creation'):
                data = model.generate_from_spec(CreationPlan.model_validate(spec), *args).encode()
            else:
                data = model.generate(design, *args).encode()
            if len(data) > 2 * 1024 * 1024:
                # Send an invalid but small candidate through validation and repair.
                data = b''
            key = f'staging/{state["job_id"]}/{attempt}/{sha256(data)}.html'
            storage.put(key, data, 'text/html; charset=utf-8')
        except ModelError as exc:
            if attempt < 2:
                record('generate', attempt, 'failed', str(exc))
                return {'attempt': attempt, 'feedback': str(exc), 'retry': True}
            return fail('generate', attempt, 'generate_failed', str(exc))
        except StorageError:
            return fail('generate', attempt, 'storage_failed', '候选游戏入口无法保存')
        except ValidationError:
            return fail('generate', attempt, 'generate_failed', '玩法方案不符合格式')
        record('generate', attempt, 'succeeded', '已生成候选游戏入口')
        return {'candidate_key': key, 'attempt': attempt, 'retry': False, 'validated': False}

    def validate(state: State) -> State:
        attempt = state['attempt']
        record('validate', attempt, 'running', '检查游戏包、入口与浏览器操作')
        try:
            entry = storage.get(state['candidate_key']).decode()
            content = validate_entry(entry)
            digest = sha256(content)
            proof = None
            creation = state.get('creation')
            if creation and creation['runtime'] == 'arcade':
                result = verify_arcade(content)
                if result['errors']:
                    raise PackageError(result['errors'][0])
                proof = result['report']
                if not proof['passed'] or len(proof['runs']) != max(creation['level_count'], 1):
                    raise PackageError(proof.get('error', '生成的关卡数量不符合规格'))
            elif creation and (verify_browser or model.config.llm_mode == 'live'):
                result = verify_creation(content, CreationPlan.model_validate(creation))
                if result['errors']:
                    raise PackageError(result['errors'][0])
                proof = result['report']
                if not proof['passed']:
                    raise PackageError(proof['error'])
            elif verify_browser and run_browser(content, [{'code': 'Space'}]):
                raise PackageError('游戏启动或交互校验失败')
            base = f'staging/{state["job_id"]}/{attempt}/{digest}'
            if creation:
                key = base + '/generation-report.json'
                evidence = {'job_id': state['job_id'], 'generation_mode': model.generation_mode,
                            'creation': creation, 'playthrough': proof,
                            'artifact_sha256': digest}
                storage.put(key, json.dumps(evidence, ensure_ascii=False).encode(), 'application/json')
        except (PackageError, UnicodeError, ValidationError) as exc:
            message = str(exc) if isinstance(exc, PackageError) else '候选入口格式无效'
            if attempt < 2:
                record('validate', attempt, 'failed', message + '，将尝试修复一次')
                return {'retry': True, 'feedback': message}
            return fail('validate', attempt, 'validation_failed', message)
        except StorageError:
            return fail('validate', attempt, 'storage_failed', '无法读取或保存候选游戏包')
        summary = '浏览器已按策划验证关卡、玩法结果和重开' if proof else '游戏包通过结构和配置的运行验证'
        record('validate', attempt, 'succeeded', summary)
        result = {'validated': True, 'bundle_prefix': base}
        if creation:
            result['generation_evidence'] = key
        return result

    def read_validated_entry(state: State) -> bytes:
        entry = storage.get(state['candidate_key'])
        if sha256(entry) != state['bundle_prefix'].rsplit('/', 1)[-1]:
            raise PackageError('游戏入口与已验证版本不一致')
        return entry


    def cover(state: State) -> State:
        record('cover', 1, 'running', '封面 Agent 正在根据玩法、角色与场景创作海报')
        try:
            entry = read_validated_entry(state)
            creation = state.get('creation', {})
            campaign = state.get('campaign_plan', {})
            visual_context = {
                'design': state['design'],
                'core_loop': creation.get('core_loop'),
                'objective': creation.get('objective'),
                'level_examples': campaign.get('levels', [])[:3],
            }
            try:
                poster = model.poster(state['prompt'], visual_context, picture(state), state['seed'])
                data = poster_png(poster)
                source = model.generation_mode if model.generation_mode in {'fixture', 'curated'} else 'model'
                concept = poster.concept
            except (ModelError, PackageError):
                record('cover', 1, 'running', '封面绘制不可用，正在截取本游戏画面')
                data = screenshot_png(capture_cover(entry))
                source = 'screenshot'
                concept = '游戏画面截图'
            digest = sha256(data)
            key = f'staging/{state["job_id"]}/cover/{digest}.png'
            storage.put(key, data, 'image/png')
        except StorageError:
            return fail('cover', 1, 'storage_failed', '无法读取游戏素材或保存封面')
        except PackageError as exc:
            return fail('cover', 1, 'cover_failed', str(exc))
        record('cover', 1, 'succeeded', f'封面已生成 · {concept}')
        return {'cover_key': key, 'cover_evidence': {'source': source, 'concept': concept, 'sha256': digest}}


    def store(state: State) -> State:
        attempt = state['attempt']
        record('store', attempt, 'running', '上传不可变游戏版本')
        try:
            entry = read_validated_entry(state)
            cover_info = state.get('cover_evidence')
            if cover_info:
                cover_data = storage.get(state['cover_key'], COVER_LIMIT)
                if sha256(cover_data) != cover_info['sha256']:
                    raise PackageError('封面摘要不匹配')
                bundle = build_bundle(GameDesign.model_validate(state['design']), entry.decode(),
                                      cover_data, state['seed'])
            else:
                # Jobs already staged for storage before the cover node was introduced.
                base = state['bundle_prefix']
                bundle = load_bundle(entry, storage.get(base + '/cover.png'), storage.get(base + '/manifest.json'))
            game_id = stable_id('job-game:' + state['job_id'])
            identity = f'job-version:{state["job_id"]}:{attempt}:{bundle.manifest["artifact_sha256"]}'
            if cover_info:
                identity += ':' + cover_info['sha256']
            version_id = stable_id(identity)
            fields = upload_bundle(storage, game_id, version_id, bundle)
            for name in ('campaign', 'generation'):
                if evidence_key := state.get(f'{name}_evidence'):
                    final_evidence = fields['entry_key'].removesuffix('index.html') + f'{name}-report.json'
                    report = json.loads(storage.get(evidence_key))
                    if cover_info:
                        report['cover'] = cover_info
                    storage.put(final_evidence, json.dumps(report, ensure_ascii=False).encode(), 'application/json')
                    if name == 'generation':
                        record('report', attempt, 'succeeded', '已归档玩法规格与验收记录')
        except (StorageError, ValueError):
            return fail('store', attempt, 'storage_failed', '游戏产物保存失败')
        summary = '已保存玩法规格、验收报告和版本对象' if state.get('generation_evidence') else '已保存版本对象，等待确认元信息'
        record('store', attempt, 'succeeded', summary)
        log.info(
            'stored job_id=%s version_id=%s object_key=%s', state['job_id'], version_id, fields['entry_key']
        )
        return {'draft': {'game_id': game_id, 'version_id': version_id, 'fields': fields}}

    builder = StateGraph(State)
    for name, node in [('plan', plan), ('generate', generate), ('validate', validate), ('cover', cover), ('store', store)]:
        builder.add_node(name, node)
    CampaignFlow(model, storage, record).attach(builder)
    builder.add_edge(START, 'plan')

    def plan_route(state: State) -> str:
        if state.get('failure_code'):
            return 'stop'
        return 'campaign_plan' if state.get('creation', {}).get('runtime') == 'platformer' else 'generate'

    builder.add_conditional_edges(
        'plan', plan_route, {'stop': END, 'campaign_plan': 'campaign_plan', 'generate': 'generate'},
    )
    builder.add_conditional_edges(
        'generate',
        lambda s: 'stop' if s.get('failure_code') else 'retry' if s.get('retry') else 'validate',
        {'stop': END, 'retry': 'generate', 'validate': 'validate'},
    )

    def validated(state: State) -> str:
        if state.get('validated'):
            return 'cover'
        return 'retry' if state.get('retry') and not state.get('failure_code') else 'stop'

    builder.add_conditional_edges('validate', validated, {'cover': 'cover', 'retry': 'generate', 'stop': END})
    builder.add_conditional_edges('cover', lambda s: 'stop' if s.get('failure_code') else 'store',
                                  {'stop': END, 'store': 'store'})
    builder.add_edge('store', END)
    return builder.compile(checkpointer=saver)
