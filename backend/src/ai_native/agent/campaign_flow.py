import json
from collections.abc import Callable
from typing import TypedDict

from langgraph.graph import END, StateGraph

from ai_native.agent.model import Model, ModelError
from ai_native.runtime.campaign import (
    LEGACY_LEVEL_COUNT,
    RUNTIME_CONTRACT,
    CampaignPlan,
    LevelLayout,
    campaign_entry,
    compile_level,
    review,
    runtime_source,
    verify_layout,
)
from ai_native.runtime.creation import CreationPlan
from ai_native.runtime.package import PackageError, validate_entry
from ai_native.runtime.verify import verify_campaign
from ai_native.services.security import sha256
from ai_native.storage.s3 import ObjectStore, StorageError


class CampaignState(TypedDict, total=False):
    campaign_plan: dict
    plan_ref: str
    level_refs: list[str]
    checks: list[str]
    repair_level: int
    repairs: list[dict]
    review_retry: bool
    campaign_evidence: str
    engine_hash: str


def json_bytes(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()


class CampaignFlow:
    def __init__(self, model: Model, storage: ObjectStore, record: Callable[[str, int, str, str], None]):
        self.model = model
        self.storage = storage
        self.record = record

    def put_json(self, base: str, name: str, data: object) -> str:
        payload = json_bytes(data)
        key = f'{base}/{name}-{sha256(payload)}.json'
        self.storage.put(key, payload, 'application/json')
        return key

    def picture(self, state: dict) -> bytes | None:
        return self.storage.get(key) if (key := state.get('asset_key')) else None

    def base(self, state: dict) -> str:
        return f'staging/{state["job_id"]}/campaign'

    def fail(self, stage: str, attempt: int, code: str, summary: str) -> dict:
        self.record(stage, attempt, 'failed', summary[:240])
        return {'failure_code': code, 'failure_summary': summary[:240]}

    @staticmethod
    def count(state: dict) -> int:
        return state.get('creation', {}).get('level_count', LEGACY_LEVEL_COUNT)

    def plan(self, state: dict) -> dict:
        attempt = 2 if state.get('review_retry') else 1
        count = self.count(state)
        self.record('level_plan', attempt, 'running', f'主策划正在设计 {count} 关的矩阵与测试目标')
        try:
            creation = CreationPlan.model_validate(state['creation']) if state.get('creation') else None
            plan = self.model.campaign_plan(state['prompt'], self.picture(state), state.get('feedback', ''), creation)
            if creation:
                plan = plan.model_copy(update={'title': creation.design.title[:32],
                                               'description': creation.design.description[:140]})
        except ModelError as exc:
            if attempt == 1:
                self.record('level_plan', attempt, 'failed', str(exc)[:240])
                return {'review_retry': True, 'feedback': str(exc)}
            return self.fail('level_plan', attempt, 'plan_failed', str(exc))
        except StorageError:
            return self.fail('level_plan', attempt, 'storage_failed', '无法读取创意图片')
        self.record('level_plan', attempt, 'succeeded', f'策划完成《{plan.title}》的 {count} 关规则与路线目标')
        return {'campaign_plan': plan.model_dump(), 'feedback': '', 'seed': int(sha256(state['prompt'].encode())[:8], 16)}

    def review(self, state: dict) -> dict:
        attempt = 2 if state.get('review_retry') else 1
        self.record('review', attempt, 'running', '审查难度递进、机关组合与关卡重复')
        plan = CampaignPlan.model_validate(state['campaign_plan'])
        try:
            review(plan, self.count(state))
            key = self.put_json(self.base(state), 'plan', state['campaign_plan'])
        except ValueError as exc:
            if attempt == 1:
                self.record('review', attempt, 'failed', str(exc))
                return {'feedback': str(exc), 'review_retry': True}
            return self.fail('review', attempt, 'plan_review_failed', str(exc))
        except StorageError:
            return self.fail('review', attempt, 'storage_failed', '无法保存关卡策划')
        self.record('review', attempt, 'succeeded', '策划审查通过，开始制作首关可玩片段')
        return {'plan_ref': key}

    def layouts(self, refs: list[str]) -> dict[int, LevelLayout]:
        return {
            n: LevelLayout.model_validate(json.loads(self.storage.get(key))['layout'])
            for n, key in enumerate(refs, 1)
        }

    def author(self, state: dict, numbers: list[int], stage: str) -> dict:
        repair = stage in {'slice_repair', 'repair'}
        label = '首关' if numbers == [1] else f'第 {numbers[0]}–{numbers[-1]} 关'
        if repair:
            label = f'第 {numbers[0]} 关'
        refs = state.get('level_refs', []).copy()
        plan = CampaignPlan.model_validate(state['campaign_plan'])
        feedback = state.get('feedback', '') if repair else ''
        for attempt in range(1, 3):
            self.record(stage, attempt, 'running', f'关卡 Agent 正在{"修复" if repair else "设计"}{label}')
            try:
                existing = self.layouts(refs)
                prior = {n: layout for n, layout in existing.items() if n not in numbers}
                rejected = existing[numbers[0]] if repair else None
                batch = self.model.campaign_levels(plan, numbers, prior, feedback, rejected)
                if len(batch.layouts) != len(numbers):
                    raise ValueError('模型返回的关卡数与任务不一致')
                for n, layout in zip(numbers, batch.layouts, strict=True):
                    verify_layout(layout, plan.levels[n - 1], list(prior.values()))
                    prior[n] = layout
                for n in numbers:
                    payload = {'level': n, 'layout': prior[n].model_dump(), 'contract': RUNTIME_CONTRACT,
                               'plan_ref': state['plan_ref']}
                    key = self.put_json(self.base(state), f'level-{n:02}', payload)
                    if repair:
                        change = {'level': n, 'before': refs[n - 1], 'after': key, 'feedback': feedback}
                        if change['before'] == change['after']:
                            raise ValueError('修复结果未更改失败关卡，请结合校验反馈调整布局')
                        refs[n - 1] = key
                    else:
                        refs.append(key)
            except (ModelError, ValueError) as exc:
                if attempt == 2:
                    return self.fail(stage, attempt, 'level_generation_failed', str(exc))
                feedback = f'{feedback} {exc}'.strip()[:360]
                self.record(stage, attempt, 'failed', str(exc)[:240])
                continue
            except StorageError:
                return self.fail(stage, attempt, 'storage_failed', '无法读取或保存关卡版本')
            self.record(stage, attempt, 'succeeded', f'{label}已{"修复并保存" if repair else "保存"}，等待浏览器验证')
            return {'level_refs': refs} | ({'repairs': [*state.get('repairs', []), change]} if repair else {})
        raise AssertionError('unreachable')

    def batch(self, state: dict) -> dict:
        start = len(state['level_refs']) + 1
        numbers = list(range(start, min(start + 3, self.count(state) + 1)))
        return self.author(state, numbers, f'levels_{start}')

    def validate(self, state: dict) -> dict:
        refs = state['level_refs']
        count = self.count(state)
        full = len(refs) == count
        stage = 'integrate' if full else 'slice_test'
        attempt = 2 if state.get('repair_level') else 1
        self.record(stage, attempt, 'running', f'浏览器正在重放完整 {count} 关' if full else '浏览器验证首关双路线')
        try:
            plan = CampaignPlan.model_validate(state['campaign_plan'])
            levels = [compile_level(plan.levels[n - 1], layout, n) for n, layout in self.layouts(refs).items()]
            engine = runtime_source()
            engine_hash = sha256(engine)
            if full and state.get('engine_hash', engine_hash) != engine_hash:
                return self.fail(stage, attempt, 'runtime_changed', '运行契约在生成期间发生变动，请重新提交任务')
            entry = validate_entry(campaign_entry(plan.title, levels, engine))
            digest = sha256(entry)
            result = verify_campaign(entry)
            if result['errors']:
                return self.fail(stage, attempt, 'browser_failed', result['errors'][0])
            report = result['report']
            check_key = self.put_json(self.base(state), 'run', {'levels': refs, 'report': report})
            checks = [*state.get('checks', []), check_key]
            if not report.get('won'):
                summary = report['error']
                if attempt == 1:
                    self.record(stage, attempt, 'failed', f'{summary}，将局部修复')
                    return {'repair_level': report['failedLevel'], 'feedback': summary, 'checks': checks}
                return self.fail(stage, attempt, 'validation_failed', summary)
            self.record(stage, attempt, 'succeeded', f'已验证全部 {count} 关及各项横版验收目标'
                        if full else '首关两条可玩路线通过，运行契约已锁定')
            if not full:
                return {'repair_level': 0, 'feedback': '', 'checks': checks, 'engine_hash': engine_hash}
            base = f'{self.base(state)}/validated/{digest}'
            entry_key = base + '/index.html'
            self.storage.put(entry_key, entry, 'text/html; charset=utf-8')
            evidence = self.put_json(self.base(state), 'evidence', {
                'job_id': state['job_id'], 'generation_mode': self.model.config.llm_mode,
                'contract': RUNTIME_CONTRACT, 'engine_sha256': engine_hash,
                'artifact_sha256': digest, 'asset_ref': state.get('asset_key'),
                'plan_ref': state['plan_ref'], 'plan': state['campaign_plan'], 'level_refs': refs,
                'creation': state.get('creation'),
                'checks': checks, 'repairs': state.get('repairs', []), 'playthrough': report,
            })
            return {'attempt': attempt, 'bundle_prefix': base, 'candidate_key': entry_key,
                    'campaign_evidence': evidence, 'design': plan.summary().model_dump(), 'repair_level': 0}
        except StorageError:
            return self.fail(stage, attempt, 'storage_failed', '无法读取或保存战役产物与回放')
        except PackageError as exc:
            return self.fail(stage, attempt, 'validation_failed', str(exc))

    def attach(self, graph: StateGraph) -> None:
        graph.add_node('campaign_plan', self.plan)
        graph.add_node('campaign_review', self.review)
        graph.add_node('slice', lambda s: self.author(s, [1], 'slice'))
        graph.add_node('campaign_batch', self.batch)
        graph.add_node('levels_2', lambda s: self.author(s, [2, 3, 4], 'levels_2'))
        graph.add_node('levels_5', lambda s: self.author(s, [5, 6, 7], 'levels_5'))
        graph.add_node('levels_8', lambda s: self.author(s, [8, 9, 10], 'levels_8'))
        graph.add_node('campaign_verify', self.validate)
        graph.add_node('repair', lambda s: self.author(s, [s['repair_level']], 'repair'))
        graph.add_node('slice_repair', lambda s: self.author(s, [1], 'slice_repair'))

        def link(start: str, target: str) -> None:
            graph.add_conditional_edges(start, lambda s: 'stop' if s.get('failure_code') else 'next',
                                        {'stop': END, 'next': target})

        def plan_route(s: dict) -> str:
            if s.get('failure_code'):
                return 'stop'
            return 'retry' if s.get('feedback') else 'review'

        graph.add_conditional_edges('campaign_plan', plan_route,
                                    {'stop': END, 'retry': 'campaign_plan', 'review': 'campaign_review'})
        graph.add_conditional_edges('campaign_review', lambda s: 'stop' if s.get('failure_code') else
                                    'retry' if s.get('feedback') else 'slice',
                                    {'stop': END, 'retry': 'campaign_plan', 'slice': 'slice'})
        link('slice', 'campaign_verify')
        link('levels_2', 'levels_5')
        link('levels_5', 'levels_8')
        link('levels_8', 'campaign_verify')
        graph.add_conditional_edges(
            'campaign_batch', lambda s: 'stop' if s.get('failure_code') else
            'verify' if len(s['level_refs']) == self.count(s) else 'batch',
            {'stop': END, 'verify': 'campaign_verify', 'batch': 'campaign_batch'},
        )
        link('repair', 'campaign_verify')
        link('slice_repair', 'campaign_verify')

        def verify_route(s: dict) -> str:
            if s.get('failure_code'):
                return 'stop'
            if s.get('repair_level'):
                return 'repair' if len(s['level_refs']) == self.count(s) else 'slice_repair'
            return 'cover' if s.get('campaign_evidence') else 'levels'

        graph.add_conditional_edges('campaign_verify', verify_route,
                                    {'stop': END, 'repair': 'repair', 'slice_repair': 'slice_repair', 'levels': 'campaign_batch', 'cover': 'cover'})
