import json
import logging
from collections.abc import Callable
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import ValidationError

from ai_native.agent.model import Model, ModelError
from ai_native.runtime.package import GameDesign, PackageError, build_bundle, cover_art, load_bundle
from ai_native.runtime.verify import run_browser
from ai_native.services.catalog import stable_id, upload_bundle
from ai_native.services.security import sha256
from ai_native.storage.s3 import ObjectStore, StorageError

log = logging.getLogger(__name__)


class State(TypedDict, total=False):
    job_id: str
    prompt: str
    asset_key: str | None
    seed: int
    attempt: int
    design: dict
    candidate_key: str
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
        record('plan', 1, 'running', '策划 Agent 正在理解创意和素材')
        try:
            design = model.plan(state['prompt'], picture(state))
        except (ModelError, StorageError) as exc:
            return fail('plan', 1, 'plan_failed', str(exc))
        record('plan', 1, 'succeeded', '已确定玩法、目标和操作方式')
        return {'design': design.model_dump(), 'seed': int(sha256(state['prompt'].encode())[:8], 16)}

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
            data = model.generate(design, state['seed'], picture(state), state.get('feedback', '')).encode()
            if len(data) > 2 * 1024 * 1024:
                # Send an invalid but small candidate through validation and repair.
                data = b''
            key = f'staging/{state["job_id"]}/{attempt}/{sha256(data)}.html'
            storage.put(key, data, 'text/html; charset=utf-8')
        except (ModelError, StorageError, ValidationError):
            return fail('generate', attempt, 'generate_failed', '生成请求失败，或候选入口无法保存')
        record('generate', attempt, 'succeeded', '已生成候选游戏入口')
        return {'candidate_key': key, 'attempt': attempt, 'retry': False, 'validated': False}

    def validate(state: State) -> State:
        attempt = state['attempt']
        record('validate', attempt, 'running', '检查游戏包、入口与浏览器操作')
        try:
            entry = storage.get(state['candidate_key']).decode()
            design = GameDesign.model_validate(state['design'])
            bundle = build_bundle(design, entry, cover_art(state['seed'], picture(state)), state['seed'])
            if verify_browser:
                errors = run_browser(bundle.entry, [{'code': 'Space'}])
                if errors:
                    raise PackageError('游戏启动或交互校验失败')
            base = f'staging/{state["job_id"]}/{attempt}/{bundle.manifest["artifact_sha256"]}'
            storage.put(base + '/cover.png', bundle.cover, 'image/png')
            storage.put(
                base + '/manifest.json',
                json.dumps(bundle.manifest, ensure_ascii=False).encode(),
                'application/json',
            )
        except (PackageError, UnicodeError, ValidationError) as exc:
            message = str(exc) if isinstance(exc, PackageError) else '候选入口格式无效'
            if attempt < 2:
                record('validate', attempt, 'failed', message + '，将尝试修复一次')
                return {'retry': True, 'feedback': message}
            return fail('validate', attempt, 'validation_failed', message)
        except StorageError:
            return fail('validate', attempt, 'storage_failed', '无法读取或保存候选游戏包')
        record('validate', attempt, 'succeeded', '游戏包通过结构和配置的运行验证')
        return {'validated': True, 'bundle_prefix': base}

    def store(state: State) -> State:
        attempt = state['attempt']
        record('store', attempt, 'running', '上传不可变游戏版本')
        try:
            base = state['bundle_prefix']
            bundle = load_bundle(
                storage.get(state['candidate_key']),
                storage.get(base + '/cover.png'),
                storage.get(base + '/manifest.json'),
            )
            game_id = stable_id('job-game:' + state['job_id'])
            version_id = stable_id(
                f'job-version:{state["job_id"]}:{attempt}:{bundle.manifest["artifact_sha256"]}'
            )
            fields = upload_bundle(storage, game_id, version_id, bundle)
        except (StorageError, PackageError):
            return fail('store', attempt, 'storage_failed', '游戏产物保存失败')
        record('store', attempt, 'succeeded', '已保存版本对象，等待确认元信息')
        log.info(
            'stored job_id=%s version_id=%s object_key=%s', state['job_id'], version_id, fields['entry_key']
        )
        return {'draft': {'game_id': game_id, 'version_id': version_id, 'fields': fields}}

    builder = StateGraph(State)
    for name, node in [('plan', plan), ('generate', generate), ('validate', validate), ('store', store)]:
        builder.add_node(name, node)
    builder.add_edge(START, 'plan')
    builder.add_conditional_edges(
        'plan',
        lambda s: 'stop' if s.get('failure_code') else 'generate',
        {'stop': END, 'generate': 'generate'},
    )
    builder.add_conditional_edges(
        'generate',
        lambda s: 'stop' if s.get('failure_code') else 'validate',
        {'stop': END, 'validate': 'validate'},
    )

    def validated(state: State) -> str:
        if state.get('validated'):
            return 'store'
        return 'retry' if state.get('retry') and not state.get('failure_code') else 'stop'

    builder.add_conditional_edges('validate', validated, {'store': 'store', 'retry': 'generate', 'stop': END})
    builder.add_edge('store', END)
    return builder.compile(checkpointer=saver)
