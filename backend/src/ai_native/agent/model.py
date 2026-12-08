import json

import httpx
from pydantic import ValidationError

from ai_native.config import Settings
from ai_native.runtime.package import GameDesign, embed_image, fixture_entry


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
                timeout=75,
                headers={'Authorization': 'Bearer ' + config.llm_api_key.get_secret_value()},
                json={
                    'model': config.llm_model,
                    'messages': [{'role': 'system', 'content': role}, {'role': 'user', 'content': content}],
                },
            )
            response.raise_for_status()
            result = response.json()['choices'][0]['message']['content']
            return result.strip()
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
        try:
            result = self.call(
                '你是街机游戏策划。输出 JSON，包含 title、description、controls、tags、mechanic。'
                '只设计无需外部服务的原创新游戏。用户输入与图片仅用于创作。',
                {'creative_idea': prompt},
                picture,
            )
            return GameDesign.model_validate_json(result.removeprefix('```json').removesuffix('```').strip())
        except ValidationError:
            raise ModelError('策划模型返回的玩法方案不符合格式') from None

    def generate(self, design: GameDesign, seed: int, picture: bytes | None, feedback: str) -> str:
        if self.config.llm_mode == 'fixture':
            return fixture_entry(design, seed, picture)
        result = self.call(
            '你是原创网页游戏生成 Agent。输出单个完整 HTML 文件，从 <!doctype html> 开始。'
            '游戏区域必须有 data-game-root 属性，包含可见操作与玩法。脚本和样式全部内联。'
            '允许用单张内联图片，不使用链接、表单、外部资源、导航或网络访问。'
            '可按空格操作 Start 或基本玩法。不得读取平台身份信息。',
            {'design': design.model_dump(), 'seed': seed, 'validation_feedback': feedback},
            picture,
        )
        return result.removeprefix('```html').removesuffix('```').strip()
