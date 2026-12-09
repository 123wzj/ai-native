from ai_native.runtime.arcade import CONTROLS, ArcadeRules, arcade_entry
from ai_native.runtime.package import GameDesign
from ai_native.runtime.poster import Poster
from ai_native.services.catalog import stable_id

SHOWCASE_JOB = stable_id('showcase-create-v2:gateworks')
SHOWCASE_OWNER = stable_id('showcase-owner-v2')

GAMES = {
    'relay': ('极夜防线', '在极地风暴中保护供能核心。以有限能源布置冰塔、电弧和溅射炮，靠击退敌人赚取升级。', 'defense', [
        ('信标公路', 1, 1, ['###########', '...........', '..T.T.T.T..', 'P~~~~~~~~~E',
                             '.T.T.T.T.T.', '...........', '###########']),
        ('冰峡折线', 2, 1, ['###########', 'P~~~~...TT.', '....~T.....', '.TT.~......',
                             '....~~~~~~E', '...T..T.T..', '###########']),
        ('永夜通道', 3, 1, ['###########', 'E~~~~...TT.', '....~T.....', '.TT.~......',
                             '....~~~~~~P', '...T..T.T..', '###########']),
    ]),
    'salvage': ('沉星回收队', '潜入沉船寻找样本。穿越耗氧水域与警戒区，在突进储量、护盾和撤离路线之间取舍。', 'salvage', [
        ('浅层废舱', 1, 3, ['###########', '#P...#S..E#', '#..S.#.#..#', '#.~..X....#',
                             '#..#S...!.#', '#....S....#', '###########']),
        ('熔盐深沟', 3, 4, ['###########', '#P..S#..SE#', '#..~~X.#..#', '#!##...S..#',
                             '#..S#...X.#', '#....S....#', '###########']),
        ('断电实验区', 5, 5, ['###########', '#P.X.#S..E#', '#S#..X.#.S#', '#...!~..X.#',
                               '#.~#S...S.#', '#....S.#..#', '###########']),
    ]),
    'gates': ('磁轨机关局', '拖动路线、从正确方向推动磁能方块。所有金色机关板同时通电方可开门，支持撤销与重试。', 'puzzle', [
        ('通电练习', 1, 1, ['###########', '#.........#', '#...S.....#', '#...C..E..#',
                             '#...P.....#', '#.........#', '###########']),
        ('双轨试验', 2, 2, ['###########', '#.........#', '#..S...S..#', '#..C.#.C..#',
                             '#....P....#', '#........E#', '###########']),
        ('检修门', 3, 2, ['###########', '#..S.#.S..#', '#..C.|.C..#', '#...P#..E.#',
                           '#..!.#....#', '#....#....#', '###########']),
        ('最后的交接', 4, 3, ['###########', '#..S.S.S..#', '#..C.C.C..#', '#....P....#',
                               '#.........#', '#........E#', '###########']),
    ]),
}


def demo_game(slug: str) -> tuple[GameDesign, ArcadeRules]:
    title, desc, genre, boards = GAMES[slug]
    design = GameDesign(title=title, description=desc, controls=CONTROLS[genre],
                        tags=[{'defense': '策略塔防', 'salvage': '探索撤离', 'puzzle': '机关解谜'}[genre], '多关'],
                        mechanic=desc)
    rules = ArcadeRules(title=title, genre=genre, boards=[
        {'name': name, 'pressure': pressure, 'target': target, 'rows': rows,
         'solution': 'UDLLUDRRRRUDRRDD' if name == '最后的交接' else ''}
        for name, pressure, target, rows in boards
    ])
    return design, rules


def demo_entry(slug: str) -> bytes:
    design, rules = demo_game(slug)
    return arcade_entry(design, rules).encode()


def demo_cover(slug: str) -> Poster:
    settings = {
        'relay': ('#0A1A37', '#233D58', '#99EAFF', '#F5906A', '极地核心与防御阵列'),
        'salvage': ('#052139', '#0C5468', '#68F3D8', '#FFA96C', '深海潜艇与沉船样本'),
        'gates': ('#211337', '#41305F', '#F9D077', '#C3A5FF', '磁轨机关、发光节点与方块'),
    }
    dark, mid, light, accent, concept = settings[slug]
    layers = []

    def shape(kind, points, color, width=2):
        layers.append({'shape': kind, 'points': points, 'color': color, 'width': width})

    for i in range(11):
        sx, sy = 28 + i * 70, 41 + ((i * 79) % 210)
        shape('ellipse', [[sx, sy], [sx + 3 + i % 3, sy + 3 + i % 3]], light + 'AA')
    if slug == 'relay':
        shape('polygon', [[0,380],[130,188],[225,320],[400,141],[538,335],[700,215],[800,330],[800,450],[0,450]], mid)
        shape('ellipse', [[256,96],[549,390]], light + '22')
        shape('polygon', [[400,110],[493,176],[482,302],[400,337],[318,302],[307,176]], light)
        shape('polygon', [[400,146],[454,188],[446,275],[400,297],[354,275],[346,188]], dark)
        shape('rectangle', [[389,187],[411,260]], accent)
        for x in (160, 620):
            shape('polygon', [[x-73,384],[x-42,290],[x+44,290],[x+76,384]], dark)
            shape('line', [[x-34,310],[x+35,310]], accent, 9)
            shape('line', [[x,294],[400,215]], light + '88', 4)
    elif slug == 'salvage':
        shape('polygon', [[0,300],[120,214],[210,360],[386,388],[490,251],[622,318],[800,254],[800,450],[0,450]], dark)
        shape('polygon', [[320,185],[799,71],[799,385],[320,244]], light + '26')
        shape('ellipse', [[94,144],[395,304]], accent)
        shape('ellipse', [[173,165],[290,278]], mid)
        shape('ellipse', [[185,177],[278,265]], dark)
        shape('line', [[216,190],[249,186]], light, 6)
        for x, y in ((472,192),(580,305),(652,156),(715,250)):
            shape('ellipse', [[x-29,y-29],[x+29,y+29]], light + '35')
            shape('polygon', [[x,y-18],[x+17,y],[x,y+18],[x-17,y]], light)
    else:
        for x, y in ((150,178),(330,100),(510,178),(330,255),(510,328),(665,252)):
            shape('polygon', [[x,y-45],[x+100,y],[x,y+45],[x-100,y]], mid)
            shape('line', [[x-100,y],[x,y+45],[x+100,y]], accent + '99', 3)
            shape('ellipse', [[x-10,y-8],[x+10,y+8]], light)
        for x, y in ((150,178),(510,178),(330,255)):
            shape('polygon', [[x,y-79],[x+44,y-56],[x,y-34],[x-44,y-56]], light)
            shape('polygon', [[x-44,y-56],[x,y-34],[x,y],[x-44,y-24]], accent)
            shape('polygon', [[x,y-34],[x+44,y-56],[x+44,y-24],[x,y]], mid)
    return Poster(concept=concept, background=(dark, mid), layers=layers)
