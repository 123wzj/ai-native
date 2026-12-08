"""Validated authoring contract and compiler for a ten-stage platform game."""

import html
import json
from importlib.resources import files
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from ai_native.runtime.creation import MAX_LEVELS
from ai_native.runtime.package import GameDesign

RUNTIME_CONTRACT = 'campaign.v1'
Hazard = Literal['patrol', 'gap', 'relay', 'bridge', 'stairs', 'rush']
Theme = Literal['copper', 'azure', 'orchid']
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=32)]
LEGACY_LEVEL_COUNT = 10


class Brief(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: Label
    focus: Label
    theme: Theme
    route_choice: Label
    test_goal: Label
    difficulty: Annotated[int, Field(ge=1, le=5, strict=True)]
    required: list[Hazard] = Field(min_length=2, max_length=4)


class CampaignPlan(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    title: Label
    description: Annotated[str, StringConstraints(min_length=1, max_length=140)]
    levels: list[Brief] = Field(min_length=1, max_length=MAX_LEVELS)

    def summary(self) -> GameDesign:
        return GameDesign(
            title=self.title, description=self.description,
            controls='方向键或 A/D 移动，空格或 ↑ 跳跃。遛过巡逻机、踩击反弹，激活继电器后进入出口。R 回检查点。',
            tags=['横版跳跃', '单关挑战' if len(self.levels) == 1 else f'{len(self.levels)}关战役', '路线选择'], mechanic='继电器开门，踩击、分路与强化状态跨关',
        )


class Section(BaseModel):
    model_config = ConfigDict(extra='forbid')
    kind: Hazard
    intensity: Annotated[int, Field(ge=1, le=3, strict=True)]


class LevelLayout(BaseModel):
    model_config = ConfigDict(extra='forbid')
    sections: list[Section] = Field(min_length=3, max_length=4)


class LevelBatch(BaseModel):
    model_config = ConfigDict(extra='forbid')
    layouts: list[LevelLayout] = Field(min_length=1, max_length=3)


LAYOUT_WIDTH = 12


def review(plan: CampaignPlan, expected_count: int) -> None:
    if len(plan.levels) != expected_count:
        raise ValueError(f'关卡策划必须提供指定的 {expected_count} 关')
    if len({level.name for level in plan.levels}) != expected_count:
        raise ValueError('关卡名称需各不相同')
    difficulties = [level.difficulty for level in plan.levels]
    if difficulties != sorted(difficulties):
        raise ValueError('战役关卡的难度不能倒退')
    if any(len(set(level.required)) != len(level.required) or 'relay' not in level.required for level in plan.levels):
        raise ValueError('每关的必选机关必须不重复且包含 relay')
    distinct_required = (expected_count * 7 + 9) // 10
    if len({level.focus for level in plan.levels}) < distinct_required:
        raise ValueError(f'至少 {distinct_required} 关需要不同的挑战目标')


def verify_layout(layout: LevelLayout, brief: Brief, prior: list[LevelLayout]) -> None:
    kinds = {section.kind for section in layout.sections}
    if not set(brief.required) <= kinds:
        raise ValueError('关卡布局缺少策划约定的机关')
    if brief.difficulty >= 4 and (len(layout.sections) != 4 or len(kinds) < 3):
        raise ValueError('高难度关需要四段及至少三种不同机关')
    if brief.difficulty == 5 and not any(section.intensity >= 2 for section in layout.sections):
        raise ValueError('最终关需要至少一个进阶机关段')
    if 'relay' not in kinds:
        raise ValueError('关卡需包含一个 relay 段以解锁出口')
    if sum(section.kind == 'relay' for section in layout.sections) > 1:
        raise ValueError('关卡只允许一个 relay 段')
    if not kinds.intersection({'gap', 'bridge', 'stairs'}):
        raise ValueError('关卡缺少地形跳跃段')
    if layout in prior:
        raise ValueError('机关组合和参数与已生成关卡相同')


def compile_level(brief: Brief, layout: LevelLayout, number: int) -> dict:
    """Compile only project-defined geometry. Model output never executes as source code."""
    width = 8 + LAYOUT_WIDTH * len(layout.sections)
    ground = [True] * width
    platforms, enemies, items, hazards = [], [], [], []
    checkpoints = [width // 2 - 2, width - 4]
    relays = 0
    for index, section in enumerate(layout.sections):
        x = 5 + index * LAYOUT_WIDTH
        strength = section.intensity
        if section.kind in {'gap', 'bridge'}:
            gap = 1 + strength if section.kind == 'gap' else strength
            for tile in range(x + 5, x + 5 + gap):
                ground[tile] = False
            platforms.append([x + 2, 6, 2])
            if section.kind == 'bridge':
                platforms.append([x + 5, 7, gap, 12, index * 2])
            items.append([x + 3, 5, 'gem'])
        if section.kind in {'patrol', 'rush', 'stairs'}:
            enemies.append([x + 5, x + 8, 7, max(1, 4 - strength - int(section.kind == 'rush'))])
            platforms.extend([[x + 3, 6, 2], [x + 6, 5, 3]])
            items.append([x + 7, 4, 'gem'])
            if section.kind == 'rush':
                hazards.append([x + 9, 7])
        if section.kind == 'relay':
            platforms.extend([[x + 2, 6, 3], [x + 5, 5, 3], [x + 9, 3, 2]])
            enemies.append([x + 4, x + 7, 7, 4])
            items.extend([[x + 7, 4, 'relay'], [x + 10, 2, 'shield'], [x + 8, 7, 'gem']])
            relays += 1
        # Beacons are placed in stable section corridors, outside patrols and gaps.
        if index == 0:
            checkpoints[0] = x + 11
    return {
        'id': number, 'name': brief.name, 'focus': brief.focus, 'theme': brief.theme,
        'width': width, 'ground': ground, 'platforms': platforms, 'enemies': enemies,
        'items': items, 'hazards': hazards, 'checkpoints': checkpoints, 'relays': relays,
    }


def runtime_source() -> bytes:
    return files('ai_native.runtime').joinpath('campaign_engine.js').read_bytes()


def campaign_entry(title: str, levels: list[dict], engine: bytes | None = None) -> str:
    source = runtime_source() if engine is None else engine
    data = json.dumps(levels, ensure_ascii=False, separators=(',', ':')).replace('<', r'\u003c')
    return f'''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><title>{html.escape(title)}</title>
<style>
:root{{color-scheme:dark}}*{{box-sizing:border-box}}body{{margin:0;background:#10101e;color:#f5efff;font:14px system-ui}}
main{{width:min(960px,100%);margin:auto;padding:12px}}header{{display:flex;justify-content:space-between;align-items:center;gap:12px;margin-bottom:9px}}
h1{{font-size:clamp(16px,3vw,22px);margin:0}}canvas{{width:100%;display:block;border:1px solid #756099;border-radius:9px;aspect-ratio:2/1;background:#171b31;outline-color:#ffd574}}
p{{margin:8px 0;color:#e2d7ff}}.actions{{display:flex;gap:8px;justify-content:space-between}}button{{font:inherit;touch-action:none;color:#f5efff;background:#2f2454;border:1px solid #8371aa;border-radius:7px;padding:8px 13px;cursor:pointer}}
</style></head><body><main data-game-root><header><h1>{html.escape(title)}</h1><strong id="progress" aria-live="polite"></strong></header>
<canvas width="800" height="400" tabindex="0" aria-label="横版跳跃游戏"></canvas><p id="status"></p>
<div class="actions"><div><button data-control="left">←</button> <button data-control="right">→</button> <button data-control="jump">跳跃</button></div><button data-control="reset">检查点重开</button></div>
</main><script type="application/json" id="campaign-data">{data}</script><script>{source.decode()}</script></body></html>'''
