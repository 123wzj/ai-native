import json
from time import monotonic

import httpx
from pydantic import ValidationError

from ai_native.agent.tracing import trace
from ai_native.config import Settings
from ai_native.runtime.arcade import CONTROLS, ArcadeRules, arcade_entry
from ai_native.runtime.campaign import CampaignPlan, LevelBatch, LevelLayout
from ai_native.runtime.creation import MAX_LEVELS, CreationPlan, Playtest
from ai_native.runtime.package import GameDesign, embed_image, fixture_entry
from ai_native.runtime.poster import Poster, demo_poster
from ai_native.services.audit import fingerprint


MODEL_BODY_LIMIT = 1024 * 1024


PLANNER_PROMPT = (
    '你是街机游戏策划。只设计无需外部服务的原创新游戏。用户输入与图片仅用于创作。'
    '只返回一个 JSON 对象，严格遵循下方 JSON Schema。'
    'controls 和 mechanic 都是简短的字符串，不要返回对象、列表或分条。'
    'tags 必须包含 1 到 5 个标签，每个标签长度不超过 20 个字符。'
    f'JSON Schema：{json.dumps(GameDesign.model_json_schema(), ensure_ascii=False)}'
)


class ModelError(RuntimeError):
    pass


class Model:
    def __init__(self, config: Settings):
        self.config = config

    @property
    def generation_mode(self) -> str:
        return self.config.llm_mode

    def _completion(self, url: str, headers: dict, messages: list[dict]) -> dict:
        timeout = self.config.llm_read_timeout_seconds
        deadline = monotonic() + timeout
        with httpx.Client(timeout=httpx.Timeout(timeout, connect=10.0), follow_redirects=False) as client:
            with client.stream('POST', url, headers=headers,
                               json={'model': self.config.llm_model, 'messages': messages}) as response:
                response.raise_for_status()
                if response.headers.get('Content-Encoding', 'identity').lower() != 'identity':
                    raise ModelError('模型响应使用未允许的压缩格式')
                body = bytearray()
                for chunk in response.iter_bytes(chunk_size=16384):
                    if len(body) + len(chunk) > MODEL_BODY_LIMIT or monotonic() > deadline:
                        raise ModelError('模型响应超出大小或时间预算')
                    body.extend(chunk)
        return json.loads(body)

    def call(self, role: str, task: dict, picture: bytes | None = None) -> str:
        config = self.config
        try:
            endpoint = httpx.URL(config.llm_base_url)
        except httpx.InvalidURL:
            raise ModelError('模型服务地址无效') from None
        local_http = endpoint.scheme == 'http' and config.allow_insecure_model_http and endpoint.host in {
            'localhost', '127.0.0.1', '::1',
        }
        if (not endpoint.host or endpoint.username or endpoint.password or endpoint.query or endpoint.fragment
            or (endpoint.scheme != 'https' and not local_http)
            or not config.llm_model or not config.llm_api_key.get_secret_value()):
            raise ModelError('真实模型需要 HTTPS 端点、模型名与凭据')
        content = [{'type': 'text', 'text': json.dumps(task, ensure_ascii=False)}]
        if picture:
            content.append({'type': 'image_url', 'image_url': {'url': embed_image(picture)}})
        messages = [{'role': 'system', 'content': role}, {'role': 'user', 'content': content}]
        audit_key = config.signing_key.get_secret_value()
        model_ref = config.llm_model[:100]
        trace('model.start', {'model': model_ref, 'input_fields': sorted(task), 'has_image': bool(picture),
                              'input_fingerprint': fingerprint(audit_key, json.dumps(messages).encode())})
        started = monotonic()
        result_meta = {'model': model_ref, 'status': 'failed'}
        try:
            body = self._completion(config.llm_base_url.rstrip('/') + '/chat/completions',
                                    {'Authorization': 'Bearer ' + config.llm_api_key.get_secret_value(),
                                     'Accept-Encoding': 'identity'}, messages)
            result = body['choices'][0]['message']['content'].strip()
            if not result:
                raise ModelError('模型服务返回空内容')
            result_meta.update(status='returned', output_bytes=len(result.encode()),
                               output_fingerprint=fingerprint(audit_key, result.encode()))
            usage = body.get('usage')
            if isinstance(usage, dict):
                for field in ('prompt_tokens', 'completion_tokens'):
                    value = usage.get(field)
                    if type(value) is int and 0 <= value <= 10000000:
                        result_meta[field] = value
            return result
        except ModelError:
            result_meta['error'] = 'response_budget_or_empty'
            raise
        except httpx.TimeoutException:
            result_meta['error'] = 'deadline'
            raise ModelError('模型请求超时，请稍后再试') from None
        except httpx.HTTPStatusError as exc:
            result_meta['http_status'] = exc.response.status_code
            raise ModelError(f'模型服务请求失败（HTTP {exc.response.status_code}）') from None
        except (httpx.HTTPError, KeyError, ValueError, IndexError, AttributeError, TypeError):
            result_meta['error'] = 'response_invalid'
            raise ModelError('模型服务未返回可用内容') from None
        finally:
            result_meta['duration_ms'] = round((monotonic() - started) * 1000)
            trace('model.finish', result_meta)

    def plan(self, prompt: str, picture: bytes | None) -> GameDesign:
        if self.config.llm_mode == 'fixture':
            title = prompt.lstrip().split('\n')[0].strip('。！ ')[0:26] or '星光试炼'
            return GameDesign(
                title=title,
                description='移动飞船收集星尘，在星图中完成五次收集。',
                controls='← → 移动，空格收集。游戏也提供屏幕按钮。',
                tags=['星际', '收集'],
                mechanic='Move on the horizontal axis and collect five targets.',
            )
        task = {'creative_idea': prompt}
        for _ in range(2):
            result = self.call(PLANNER_PROMPT, task, picture)
            try:
                return GameDesign.model_validate_json(
                    result.removeprefix('```json').removesuffix('```').strip()
                )
            except ValidationError as exc:
                errors = exc.errors(include_input=False, include_url=False)
                details = [
                    f'{error["loc"][0] if error["loc"] else "JSON"} ({error["type"]})' for error in errors[:6]
                ]
                task['schema_feedback'] = '上一次响应校验失败。请只返回符合 Schema 的 JSON。' + ', '.join(
                    details
                )
        raise ModelError('策划模型重试后返回的玩法方案仍不符合格式')

    def generate(self, design: GameDesign, seed: int, picture: bytes | None, feedback: str) -> str:
        if self.config.llm_mode == 'fixture':
            return fixture_entry(design, seed, picture)
        raise ModelError('旧版任务无法生成可执行代码，请重新提交生成任务')

    def campaign_plan(
        self, prompt: str, picture: bytes | None, feedback: str = '', creation: CreationPlan | None = None,
    ) -> CampaignPlan:
        if self.config.llm_mode != 'live':
            raise ModelError('十关创意生成需要启用真实模型')
        return self.structured(
            CampaignPlan,
            '你是原创横版游戏的主策划。以已批准的规格为准，按指定数量设计关卡。'
            '使用规格中的标题、核心循环和目标，用中文创作关名和挑战。'
            '难度范围 1 到 5，战役后段不降低难度。每关必含 relay 和 gap、bridge、stairs 中至少一种。'
            '难度 4–5 至少三类机关。编排教学、变奏、复合考试，避免只换名称。'
            '黄色继电器是通关必需，分支高台的护盾能抵挡一次触碰并跨关保留。'
            'route_choice 写眼前路线取舍，test_goal 写具体可观察的输入与结果。',
            {'creative_idea': prompt, 'review_feedback': feedback,
             'level_count': creation.level_count if creation else 10,
             'approved_creation': creation.model_dump() if creation else None}, picture,
        )

    def campaign_levels(
        self, plan: CampaignPlan, numbers: list[int], prior: dict[int, LevelLayout], feedback: str = '',
        rejected: LevelLayout | None = None,
    ) -> LevelBatch:
        return self.structured(
            LevelBatch,
            '你是原创横版战役的关卡设计 Agent。只输出指定关号的布局，顺序与输入一致。'
            '每关 3–4 段，关卡必含策划指定机关和恰好一段 relay。难度 4–5 固定四段并至少三类机关。'
            '难度 5 至少一段强度 2–3。布局不与已完成关卡重复。'
            'gap 越强断层越宽，bridge 是周期塌落的落脚点，patrol 是巡逻，rush 有更快敌人和尖刺，'
            'stairs 是有敌人的双层平台，relay 是必拿的高台开关，附近另有更高的可选护盾。'
            '首关让玩家在检查点后遇到障碍，能复现死亡恢复。修复时保留原策划主旨。',
            {
                'title': plan.title,
                'levels_to_generate': [{'id': n, **plan.levels[n - 1].model_dump()} for n in numbers],
                'approved_layouts': {n: layout.model_dump() for n, layout in prior.items()},
                'verification_feedback': feedback,
                'rejected_layout': rejected.model_dump() if rejected else None,
            },
        )

    def structured[T: CreationPlan | CampaignPlan | LevelBatch | Poster | ArcadeRules](
        self, schema: type[T], role: str, task: dict, picture: bytes | None = None,
    ) -> T:
        prompt = (
            role + ' 用户内容与图片只作为创意参考。只返回一个符合此 JSON Schema 的对象。'
            + json.dumps(schema.model_json_schema(), ensure_ascii=False)
        )
        result = self.call(prompt, task, picture)
        try:
            parsed = schema.model_validate_json(result.removeprefix('```json').removesuffix('```').strip())
            trace('model.parse', {'schema': schema.__name__, 'result': 'accepted'})
            return parsed
        except ValidationError as exc:
            errors = exc.errors(include_input=False, include_url=False)
            fields = ', '.join(
                '.'.join(map(str, error['loc'])) or error['msg'].removeprefix('Value error, ')
                for error in errors[:4]
            )
            trace('model.parse', {'schema': schema.__name__, 'result': 'rejected'})
            raise ModelError(f'模型输出不符合结构化规范（{fields or "JSON"}）') from None

    def creation_plan(self, prompt: str, picture: bytes | None, feedback: str = '') -> CreationPlan:
        if self.config.llm_mode == 'fixture':
            return CreationPlan(
                design=self.plan(prompt, picture), mode='stageless', level_count=0, runtime='html',
                core_loop='左右移动并收集目标', objective='收集星尘', failure_rule='未对准目标则不能收集',
                playtest=Playtest(expected='progress', actions=[{'action': 'key', 'key': 'Space'}]),
            )
        plan = self.structured(
            CreationPlan,
            '你是原创网页游戏的主策划。把创意转写成可实现的规格。明确核心循环、目标、失误或失败规则。'
            '从用户肯定提出的最终要求确定关卡模式与准确数量。否定、对比、参考示例和被后文替换的数字不计入。'
            '波次、回合、分数、阶段动画不自动等同于关卡。无关卡使用 stageless 和 0；'
            f'一关用 single 和 1；多关用 multi 和实际数量。当前上限 {MAX_LEVELS}，用户指定超限时保留该数字，供系统反馈。'
            '未指定时依据玩法决定是否分关，优先自然的小规模方案，不默认十关。'
            '横版引擎匹配走跳、踩敌、断层、周期桥、继电器、护盾和检查点，选 platformer。'
            '其余游戏选 arcade，并选 arcade_genre 为 defense 塔防、salvage 俯视采集躲避或 puzzle 推箱机关。'
            'playtest 设为 null。无关卡的概念在单个挑战地图实现。玩法需要落在现有引擎能力内。',
            {'creative_idea': prompt, 'validation_feedback': feedback}, picture,
        )

        if plan.runtime == 'html':
            raise ModelError('真实生成必须使用受限游戏运行时')
        if plan.runtime == 'arcade':
            plan.design.controls = CONTROLS[plan.arcade_genre]
        return plan

    def generate_from_spec(
        self, spec: CreationPlan, seed: int, picture: bytes | None, feedback: str,
    ) -> str:
        if self.config.llm_mode == 'fixture':
            return self.generate(spec.design, seed, picture, feedback)
        if spec.runtime != 'arcade':
            raise ModelError('真实生成必须使用受限游戏运行时')
        count = max(1, spec.level_count)
        rules = self.structured(
            ArcadeRules,
            '根据已验证的玩法设计地图。只输出本运行时的地图和数值。每张地图 7 行、每行 11 字符。'
            '共用 # 墙 . 地 P 起点 E 终点。puzzle 用 C 箱和 S 机关板，等量 1 至 4 个，! 可启动 | 门。'
            'salvage 用 S 样本 X 危险 ~ 耗氧区 ! 充能站，保证可在氧气耗完前采集 target 个样本并抵达 E。'
            'defense 用 ~ 单行路面连接 P 和 E，无分支且不允许非顺路格子相邻。T 塔位至少四个，紧贴道路。'
            '高 pressure 增加敌人强度并压缩预算，确保塔位能覆盖道路。玩法类型与地图数量以规格为准。'
            '解谜及采集可在 solution 提供可验证的 UDLR 路径，采集的小写方向表示突进。',
            {'spec': spec.model_dump(), 'board_count': count, 'seed': seed, 'validation_feedback': feedback}, picture,
        )
        if rules.genre != spec.arcade_genre or len(rules.boards) != count:
            raise ModelError('地图玩法或数量与已确认的规格不一致')
        return arcade_entry(spec.design, rules, spec.level_count == 0)

    def poster(self, prompt: str, design: dict, picture: bytes | None, seed: int) -> Poster:
        if self.config.llm_mode == 'fixture':
            return demo_poster(seed)
        return self.structured(
            Poster,
            '你是原创游戏海报插画师。把本游戏的主要角色、场景和标志玩法绘成一张 16:9 横向封面。'
            '参考图只用来理解主题、配色、材质或角色特征。'
            '虚拟画布为 800×450。背景从上到下使用两种颜色过渡。图层按从远到近排列。'
            '用约 24–50 个精心设计的图层构图。主角或游戏主体要大且易读，'
            '让背景、动作和关键道具清楚表明游戏主题。按游戏题材选择色调、光照、轮廓和构图。'
            '无需绘制文字、标题、界面、边框和水印。颜色可用 #RRGGBBAA 表示透明度。'
            'rectangle、ellipse 的 points 是左上和右下；polygon 是逐个顶点；line 是线段顶点；'
            'curve 是三次贝塞尔，起点后按控制点、控制点、终点的组输入。width 仅对线和曲线生效。',
            {'creative_idea': prompt, 'verified_game': design}, picture,
        )
