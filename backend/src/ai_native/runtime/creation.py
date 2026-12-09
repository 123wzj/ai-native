from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from ai_native.runtime.arcade import ArcadeKind
from ai_native.runtime.package import GameDesign

MAX_LEVELS = 20
Rule = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=180)]
Key = Literal['Space', 'Enter', 'ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown', 'KeyW', 'KeyA', 'KeyS',
              'KeyD', 'KeyE', 'KeyF', 'KeyR', 'KeyX', 'KeyZ']


class PlayKey(BaseModel):
    model_config = ConfigDict(extra='forbid')
    action: Literal['key']
    key: Key
    repeat: Annotated[int, Field(strict=True, ge=1, le=20)] = 1
    hold_ms: Annotated[int, Field(strict=True, ge=0, le=1500)] = 0


class PlayClick(BaseModel):
    model_config = ConfigDict(extra='forbid')
    action: Literal['click']
    target: Annotated[str, StringConstraints(pattern=r'^[a-z][a-z0-9-]{0,39}$')]
    repeat: Annotated[int, Field(strict=True, ge=1, le=20)] = 1


class PlayWait(BaseModel):
    model_config = ConfigDict(extra='forbid')
    action: Literal['wait']
    ms: Annotated[int, Field(strict=True, ge=1, le=3000)]


PlayInput = Annotated[PlayKey | PlayClick | PlayWait, Field(discriminator='action')]


class Playtest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    expected: Literal['progress', 'won', 'lost']
    actions: list[PlayInput] = Field(min_length=1, max_length=24)

    @model_validator(mode='after')
    def bounded(self):
        count = sum(1 if isinstance(action, PlayWait) else action.repeat for action in self.actions)
        duration = sum(action.ms if isinstance(action, PlayWait) else
                       action.repeat * action.hold_ms if isinstance(action, PlayKey) else 0
                       for action in self.actions)
        if count > 60 or duration > 12000:
            raise ValueError('试玩最多 60 个输入和 12 秒显式等待')
        return self


class CreationPlan(BaseModel):
    model_config = ConfigDict(extra='forbid')
    design: GameDesign
    mode: Literal['stageless', 'single', 'multi']
    level_count: Annotated[int, Field(strict=True, ge=0, le=MAX_LEVELS)]
    runtime: Literal['html', 'platformer', 'arcade']
    arcade_genre: ArcadeKind | None = None
    core_loop: Rule
    objective: Rule
    failure_rule: Rule
    playtest: Playtest | None = None

    @model_validator(mode='after')
    def coherent(self):
        expected_mode = 'stageless' if self.level_count == 0 else 'single' if self.level_count == 1 else 'multi'
        if self.mode != expected_mode:
            raise ValueError('关卡模式和数量不一致')
        if self.runtime == 'platformer':
            if self.level_count == 0 or self.playtest is not None:
                raise ValueError('横版引擎需要指定关卡数量，由内置搜索器验收')
        elif self.runtime == 'arcade':
            if self.arcade_genre is None or self.playtest is not None:
                raise ValueError('街机引擎需要玩法类型，由内置求解器验收')
        elif self.playtest is None:
            raise ValueError('HTML 玩法必须提供浏览器验收输入及预期结果')
        return self

    def structure_summary(self) -> str:
        return {0: '无关卡', 1: '单关'}.get(self.level_count, f'{self.level_count} 关')
