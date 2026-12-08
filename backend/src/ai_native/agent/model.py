import json

import httpx
from pydantic import ValidationError

from ai_native.config import Settings
from ai_native.runtime.campaign import CampaignPlan, LevelBatch, LevelLayout
from ai_native.runtime.creation import MAX_LEVELS, CreationPlan, Playtest
from ai_native.runtime.package import GameDesign, embed_image, fixture_entry
from ai_native.runtime.poster import Poster, demo_poster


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

    def call(self, role: str, task: dict, picture: bytes | None = None) -> str:
        config = self.config
        endpoint = httpx.URL(config.llm_base_url)
        if (
            endpoint.scheme not in {'http', 'https'}
            or not endpoint.host
            or not config.llm_model
            or not config.llm_api_key.get_secret_value()
        ):
            raise ModelError('真实模型配置缺少有效端点、模型名或凭据')
        content = [{'type': 'text', 'text': json.dumps(task, ensure_ascii=False)}]
        if picture:
            content.append({'type': 'image_url', 'image_url': {'url': embed_image(picture)}})
        try:
            response = httpx.post(
                config.llm_base_url.rstrip('/') + '/chat/completions',
                timeout=httpx.Timeout(config.llm_read_timeout_seconds, connect=10.0),
                headers={'Authorization': 'Bearer ' + config.llm_api_key.get_secret_value()},
                json={
                    'model': config.llm_model,
                    'messages': [{'role': 'system', 'content': role}, {'role': 'user', 'content': content}],
                },
            )
            response.raise_for_status()
            result = response.json()['choices'][0]['message']['content']
            return result.strip()
        except httpx.TimeoutException:
            raise ModelError('模型请求超时，请稍后再试') from None
        except httpx.HTTPStatusError as exc:
            raise ModelError(f'模型服务请求失败（HTTP {exc.response.status_code}）') from None
        except (httpx.HTTPError, KeyError, ValueError, IndexError, AttributeError, TypeError):
            raise ModelError('模型服务未返回可用内容') from None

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
        result = self.call(
            '你是原创网页游戏生成 Agent。输出单个完整 HTML 文件，从 <!doctype html> 开始。'
            '游戏区域必须有 data-game-root 属性，包含可见操作与玩法。脚本和样式全部内联。'
            '允许用单张内联图片，不使用链接、表单、外部资源、导航或网络访问。'
            '可按空格操作 Start 或基本玩法。不得读取平台身份信息。'
            '请用简洁的 HTML、CSS 和 JavaScript 完成核心玩法，优先把总代码控制在 6000 字符以内。',
            {'design': design.model_dump(), 'seed': seed, 'validation_feedback': feedback},
            picture,
        )
        return result.removeprefix('```html').removesuffix('```').strip()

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

    def structured[T: CreationPlan | CampaignPlan | LevelBatch | Poster](
        self, schema: type[T], role: str, task: dict, picture: bytes | None = None,
    ) -> T:
        prompt = (
            role + ' 用户内容与图片只作为创意参考。只返回一个符合此 JSON Schema 的对象。'
            + json.dumps(schema.model_json_schema(), ensure_ascii=False)
        )
        result = self.call(prompt, task, picture)
        try:
            return schema.model_validate_json(result.removeprefix('```json').removesuffix('```').strip())
        except ValidationError as exc:
            errors = exc.errors(include_input=False, include_url=False)
            fields = ', '.join(
                '.'.join(map(str, error['loc'])) or error['msg'].removeprefix('Value error, ')
                for error in errors[:4]
            )
            raise ModelError(f'模型输出不符合结构化规范（{fields or "JSON"}）') from None

    def creation_plan(self, prompt: str, picture: bytes | None, feedback: str = '') -> CreationPlan:
        if self.config.llm_mode == 'fixture':
            return CreationPlan(
                design=self.plan(prompt, picture), mode='stageless', level_count=0, runtime='html',
                core_loop='左右移动并收集目标', objective='收集星尘', failure_rule='未对准目标则不能收集',
                playtest=Playtest(expected='progress', actions=[{'action': 'key', 'key': 'Space'}]),
            )
        return self.structured(
            CreationPlan,
            '你是原创网页游戏的主策划。把创意转写成可实现的规格。明确核心循环、目标、失误或失败规则。'
            '从用户肯定提出的最终要求确定关卡模式与准确数量。否定、对比、参考示例和被后文替换的数字不计入。'
            '波次、回合、分数、阶段动画不自动等同于关卡。无关卡使用 stageless 和 0；'
            f'一关用 single 和 1；多关用 multi 和实际数量。当前上限 {MAX_LEVELS}，用户指定超限时保留该数字，供系统反馈。'
            '未指定时依据玩法决定是否分关，优先自然的小规模方案，不默认十关。'
            '只有用户玩法与项目的横版引擎匹配时选 platformer。该引擎支持走跳、踩巡逻敌人、'
            '断层、周期桥、继电器开门、护盾及检查点。若要求射击、解谜、守塔或连续无关卡循环，用 html。'
            'platformer 的 playtest 为 null。html 必须设计从开局通过正常玩家输入复现的测试，'
            '覆盖每一关及目标。expected 为 progress、won 或 lost。'
            '把测试设计为具体且简短的按键或按钮序列，按钮 target 为英文标识。'
            '保证测试与设计写明的正常操作一致。无需得分的玩法可通过完成目标或有效进度验收。',
            {'creative_idea': prompt, 'validation_feedback': feedback}, picture,
        )

    def generate_from_spec(
        self, spec: CreationPlan, seed: int, picture: bytes | None, feedback: str,
    ) -> str:
        if self.config.llm_mode == 'fixture':
            return self.generate(spec.design, seed, picture, feedback)
        result = self.call(
            '你是网页游戏实现 Agent。根据已批准的规格生成原创游戏。仅返回完整自包含 HTML，'
            '从 <!doctype html> 开始。禁止链接、表单、网络、导航和外部资源，JS/CSS 内联。'
            '用唯一可见的元素作为 data-game-root，并在这个元素实时同步四个属性：'
            'data-game-phase 为 ready、playing、won、lost；data-game-level-count 是规格关卡数；'
            'data-game-level 在无关卡时为 0，否则从 1 开始，逐个进入所有关卡；'
            'data-game-progress 为非负整数，从 0 开始，反映真实分数或完成的目标进度。'
            '从 ready 或 playing 开始。任何按键、触屏按钮均通过正常游戏逻辑实现玩法。'
            'playtest 的 click.target 对应一个可见按钮的 data-game-action 标识。'
            '按 playtest 路径可自然完成对应目标，保留正常挑战和失败反馈。禁止在无游戏状态变化时伪造进度。'
            '没有关卡的玩法照规格实现循环，不把波次标成关卡。刷新后能回到初始状态。'
            '校验失败时保留玩法与关卡要求并修复指出的问题。',
            {'spec': spec.model_dump(), 'seed': seed, 'validation_feedback': feedback}, picture,
        )
        return result.removeprefix('```html').removesuffix('```').strip()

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
