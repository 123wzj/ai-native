from importlib.resources import files
import html
import json
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from ai_native.runtime.package import GameDesign

ArcadeKind = Literal['defense', 'salvage', 'puzzle']
TITLE = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=34)]
Row = Annotated[str, StringConstraints(pattern=r'^[#.PECSX~T!|]{11}$')]


class ArcadeBoard(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: TITLE
    rows: list[Row] = Field(min_length=7, max_length=7)
    pressure: int = Field(ge=1, le=5, strict=True)
    target: int = Field(ge=1, le=8, strict=True)
    solution: str = Field(default='', pattern=r'^[UDLRudlr]{0,120}$')


class ArcadeRules(BaseModel):
    model_config = ConfigDict(extra='forbid')
    genre: ArcadeKind
    title: TITLE
    boards: list[ArcadeBoard] = Field(min_length=1, max_length=20)

    @model_validator(mode='after')
    def layout(self):
        permitted = {'puzzle': '#.PECS!|', 'defense': '#.PE~T', 'salvage': '#.PESX~!'}[self.genre]
        for board in self.boards:
            cells = ''.join(board.rows)
            if set(cells) - set(permitted) or cells.count('P') != 1 or cells.count('E') != 1:
                raise ValueError('地图需要一个起点和一个终点，且仅使用该玩法的地形符号')
            if self.genre == 'puzzle' and not 1 <= cells.count('C') == cells.count('S') == board.target <= 4:
                raise ValueError('解谜地图需要等量的箱子和机关板，各 1–4 个')
            if self.genre == 'salvage' and (not board.target <= cells.count('S') <= 8 or cells.count('X') > 8):
                raise ValueError('采集地图需要足够的目标，最多八个采集物和八个敌人')
            if self.genre == 'defense':
                path_cells = {index for index, cell in enumerate(cells) if cell in 'PE~'}
                for cell in path_cells:
                    adjacent = neighbors(cell, path_cells)
                    if len(adjacent) != (1 if cells[cell] in 'PE' else 2):
                        raise ValueError('塔防路线必须是一条无分叉的道路')
                visited, cursor = set(), cells.index('P')
                while cursor not in visited:
                    visited.add(cursor)
                    remains = neighbors(cursor, path_cells) - visited
                    if not remains:
                        break
                    cursor = remains.pop()
                if visited != path_cells or cells.count('T') < 4 or len(visited) < 6:
                    raise ValueError('塔防需要至少四个塔位和一条贯通的路线')
        return self


def neighbors(index: int, cells: set[int]) -> set[int]:
    result = {index - 11, index + 11}
    if index % 11:
        result.add(index - 1)
    if index % 11 != 10:
        result.add(index + 1)
    return result & cells


CONTROLS = {
    'defense': '先选电弧、溅射或冰塔，再点击蓝色塔位建造。重复点击已有塔升级。按空格开波。',
    'salvage': '方向键移动，按住空格再移动可以突进。氧气和护盾有限，集够样本后进入出口。',
    'puzzle': '方向键推动方块，令全部方块压住金色机关板后前往出口。Z 撤销，R 重新开始。',
}


def arcade_entry(design: GameDesign, rules: ArcadeRules, stageless: bool = False) -> str:
    engine = files('ai_native.runtime').joinpath('arcade_engine.js').read_text(encoding='utf8')
    data = json.dumps(rules.model_dump() | {'stageless': stageless}, ensure_ascii=False).replace('<', r'\u003c')
    title = html.escape(design.title)
    return f'''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><title>{title}</title><style>
    *{{box-sizing:border-box}}body{{margin:0;background:#111826;color:#eef6ff;font:15px system-ui}}
    main{{max-width:850px;margin:auto;padding:12px 16px}}header{{display:flex;justify-content:space-between;gap:8px}}
    strong{{font-size:18px}}#hud{{color:#d0e9f5}}canvas{{display:block;width:min(100%,640px);height:auto;margin:10px auto;
    border:1px solid #485d72;border-radius:10px;background:#101824;touch-action:none}}
    #tools{{display:flex;flex-wrap:wrap;justify-content:center;gap:8px}}button{{font:inherit;color:#e6f5ff;background:#263b53;
    border:1px solid #5b7794;border-radius:8px;padding:6px 12px;cursor:pointer;touch-action:manipulation}}
    button[aria-pressed="true"]{{background:#bdefff;color:#122738}}#hint{{margin:8px 0;color:#bccee3;text-align:center}}
    </style></head><body><main data-game-root><header><strong>{title}</strong><span id="hud"></span></header>
    <canvas width="660" height="420" tabindex="0" aria-label="游戏区域"></canvas><div id="tools"></div><p id="hint"></p></main>
    <script id="arcade-rules" type="application/json">{data}</script><script>{engine}</script></body></html>'''
