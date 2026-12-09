import html
import io
import json
from dataclasses import dataclass
from html.parser import HTMLParser

from PIL import Image, ImageDraw
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from ai_native.services.security import sha256

ENTRY_LIMIT = 2 * 1024 * 1024
COVER_LIMIT = 512 * 1024
CSP = (
    "sandbox allow-scripts; default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
    "img-src data:; connect-src 'none'; form-action 'none'; base-uri 'none'; frame-ancestors 'self'"
)


class PackageError(ValueError):
    pass


class GameDesign(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=120)
    description: str = Field(min_length=1, max_length=280)
    controls: str = Field(min_length=1, max_length=240)
    tags: list[str] = Field(min_length=1, max_length=5)
    mechanic: str = Field(min_length=1, max_length=160)

    @field_validator('tags')
    @classmethod
    def clean_tags(cls, tags: list[str]) -> list[str]:
        if any(not tag.strip() or len(tag) > 20 for tag in tags):
            raise ValueError('标签需为 1 至 20 个字符')
        return list(dict.fromkeys(tag.strip() for tag in tags))


class EntryInspector(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.has_root = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {'iframe', 'frame', 'object', 'embed', 'base', 'form', 'link', 'a'}:
            raise PackageError(f'游戏入口不支持 {tag} 元素')
        for key, value in attrs:
            self.has_root |= key == 'data-game-root'
            if key in {'src', 'href', 'poster', 'srcset', 'action', 'formaction', 'http-equiv'}:
                if not (
                    tag == 'img'
                    and key == 'src'
                    and (value or '').startswith(('data:image/png;base64,', 'data:image/jpeg;base64,'))
                ):
                    raise PackageError('游戏入口包含不支持的资源引用')


def validate_entry(entry: str) -> bytes:
    data = entry.encode()
    if not data or len(data) > ENTRY_LIMIT or not entry.lower().lstrip().startswith('<!doctype html>'):
        raise PackageError('入口必须为不超过 2 MiB 的 HTML 文档')
    inspector = EntryInspector()
    inspector.feed(entry)
    inspector.close()
    if not inspector.has_root:
        raise PackageError('入口缺少 data-game-root 游戏区域')
    return data


def normalize_image(data: bytes, declared_type: str, limit: int) -> tuple[bytes, str]:
    if len(data) > limit:
        raise OverflowError('素材大小超过限制')
    if declared_type not in {'image/png', 'image/jpeg'}:
        raise TypeError('请选择 PNG 或 JPEG 素材')
    try:
        with Image.open(io.BytesIO(data), formats=('PNG', 'JPEG')) as image:
            if Image.MIME[image.format] != declared_type or max(image.size) > 4096 or image.width * image.height > 8_000_000:
                raise ValueError('图片实际格式与声明不符或尺寸过大')
            output = io.BytesIO()
            mode = 'RGBA' if declared_type == 'image/png' else 'RGB'
            if getattr(image, 'n_frames', 1) != 1:
                raise ValueError('只支持静态 PNG 和 JPEG')
            clean = image.convert(mode)
            clean.info.clear()
            clean.save(output, format=image.format)
            cleaned = output.getvalue()
    except (OSError, ValueError, Image.DecompressionBombError):
        raise ValueError('图片无法解码，或类型和尺寸不符合要求') from None
    if len(cleaned) > limit:
        raise OverflowError('图片处理后超过大小限制')
    return cleaned, declared_type


PALETTES = (
    ('#180b36', '#9652ff', '#fda772'),
    ('#092a30', '#48ccb8', '#caffb0'),
    ('#241047', '#ed65aa', '#fdc8a3'),
)


def cover_art(palette: int, picture: bytes | None = None) -> bytes:
    background, light, accent = PALETTES[palette % len(PALETTES)]
    image = Image.new('RGB', (180, 102), background)
    draw = ImageDraw.Draw(image)
    for i in range(25):
        x, y = (i * 59 + 17) % 180, (i * 37 + 9) % 60
        draw.rectangle((x, y, x + (i % 3 == 0), y + 1), fill=light)
    draw.ellipse((103, 9, 150, 56), fill=light)
    draw.arc((99, 24, 157, 39), 0, 240, fill=accent, width=2)
    draw.polygon(
        ((0, 86), (31, 58), (61, 79), (92, 51), (125, 78), (160, 56), (180, 72), (180, 102), (0, 102)),
        fill='#2c2151',
    )
    for i in range(5):
        draw.line((0, 85 + i * 4, 180, 85 + i * 4), fill=light, width=1)
    draw.polygon(((66, 53), (85, 64), (67, 68), (57, 64)), fill=accent)
    if picture:
        with Image.open(io.BytesIO(picture)) as sprite:
            sprite = sprite.convert('RGBA')
            sprite.thumbnail((36, 32))
            image.paste(sprite, (18, 42), sprite)
    buffer = io.BytesIO()
    image.resize((540, 306), Image.Resampling.NEAREST).save(buffer, format='PNG')
    return buffer.getvalue()


def embed_image(picture: bytes | None) -> str:
    if not picture:
        return ''
    from base64 import b64encode

    buffer = io.BytesIO()
    with Image.open(io.BytesIO(picture)) as image:
        image.thumbnail((360, 220))
        image.convert('RGB').save(buffer, format='JPEG', quality=82)
    return 'data:image/jpeg;base64,' + b64encode(buffer.getvalue()).decode()


def fixture_entry(design: GameDesign, seed: int, picture: bytes | None = None, fault: bool = False) -> str:
    background, light, accent = PALETTES[seed % len(PALETTES)]
    embedded = embed_image(picture)
    sprite = f'<img id="asset" src="{embedded}" alt="">' if embedded else ''
    title = html.escape(design.title)
    mode = design.mechanic if design.mechanic in {'lane', 'memory'} else 'collect'
    action = {'collect': '收集', 'lane': '跃迁', 'memory': '确认'}[mode]
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><title>{title}</title>
<style>
*{{box-sizing:border-box}}html,body{{margin:0;height:100%;background:{background};color:white}}
main{{min-height:100%;display:grid;place-content:center;font:16px system-ui;text-align:center;padding:16px}}
canvas{{display:block;width:min(100%,640px);height:auto;border:1px solid {light};border-radius:12px;image-rendering:pixelated}}
p{{margin:12px 0 4px;color:{accent}}} #asset{{display:none}}button{{color:white;background:#3b2863;border:0;
 border-radius:8px;padding:9px 14px;margin:4px;cursor:pointer}}
</style></head><body><main data-game-root data-game-phase="playing" data-game-level-count="0" data-game-level="0" data-game-progress="0">
<canvas width="480" height="270" tabindex="0" aria-label="游戏画布"></canvas>{sprite}
<p>得分 <output>0</output> / 5</p><div>
<button data-key="ArrowLeft">←</button><button data-key="Space">{action}</button><button data-key="ArrowRight">→</button>
</div></main><script>
const canvas = document.querySelector('canvas');
const ctx = canvas.getContext('2d');
const output = document.querySelector('output');
const asset = document.querySelector('#asset');
const mode = {json.dumps(mode)};
const lanes = [80,160,240,320,400];
let x=240, score=0, frame=0, target=240, random={seed or 1}, reveal=true;
const colors = {json.dumps([background, light, accent])};
function next() {{ random = (Math.imul(1664525, random) + 1013904223) >>> 0; return random; }}
function paint() {{
  ctx.fillStyle=colors[0]; ctx.fillRect(0,0,480,270);
  ctx.fillStyle=colors[1];
  for(let i=0;i<36;i++)ctx.fillRect((i*71+frame)%480,(i*29)%222,2,2);
  for(let i=0;i<5;i++)ctx.fillRect(0,219+i*10,480,1);
  ctx.fillStyle=colors[2];
  if(mode==='collect' || reveal) ctx.fillRect(target-7,178,14,14);
  if(mode!=='collect') for(const lane of lanes) ctx.strokeRect(lane-25,166,50,56);
  ctx.beginPath(); ctx.moveTo(x,207); ctx.lineTo(x-20,232);ctx.lineTo(x+20,232);ctx.fill();
  if(asset?.complete && asset.naturalWidth)ctx.drawImage(asset,x-15,201,30,26);
}}
function step(code) {{
  if(!['ArrowLeft','ArrowRight','Space'].includes(code))return;
  if({json.dumps(fault)} && code==='Space') throw Error('replay-fixture: known collection fault');
  frame++;
  const stride=mode==='collect'?20:80;
  if(code==='ArrowLeft')x=Math.max(mode==='collect'?20:80,x-stride);
  if(code==='ArrowRight')x=Math.min(mode==='collect'?460:400,x+stride);
  if(mode==='memory' && code!=='Space') reveal=false;
  if(code==='Space' && score<5){{
    if(Math.abs(x-target)<=24){{score++;target=mode==='collect'?20+next()%440:lanes[next()%5]; reveal=true;}}
    else if(mode==='memory'){{score=0;reveal=true;}}
  }}
  output.textContent=score===5?'5 · 已完成':score;
  const root = output.closest('[data-game-root]');
  root.dataset.gameProgress = score;
  root.dataset.gamePhase = score === 5 ? 'won' : 'playing';
  paint();
}}
window.addEventListener('keydown',event=>{{
  if(['ArrowLeft','ArrowRight','Space'].includes(event.code)){{event.preventDefault();step(event.code);}}
}});
for(const button of document.querySelectorAll('button[data-key]')){{
  button.addEventListener('click',()=>step(button.dataset.key));
}}
canvas.addEventListener('click',()=>canvas.focus());
if(asset)asset.addEventListener('load',paint);
paint();
</script></body></html>"""


@dataclass(frozen=True)
class Bundle:
    entry: bytes
    cover: bytes
    manifest: dict


def build_bundle(design: GameDesign, entry: str, cover: bytes, seed: int = 0) -> Bundle:
    data = validate_entry(entry)
    if not cover or len(cover) > COVER_LIMIT:
        raise PackageError('游戏封面超过大小限制')
    manifest = design.model_dump(exclude={'mechanic'}) | {
        'schema_version': 1,
        'runtime_version': 1,
        'entry': 'index.html',
        'cover': 'cover.png',
        'artifact_sha256': sha256(data),
        'seed': seed,
    }
    return Bundle(data, cover, manifest)


def load_bundle(entry: bytes, cover: bytes, manifest_data: bytes) -> Bundle:
    try:
        manifest = json.loads(manifest_data)
        design = GameDesign.model_validate(
            {
                'title': manifest['title'],
                'description': manifest['description'],
                'controls': manifest['controls'],
                'tags': manifest['tags'],
                'mechanic': 'packaged',
            }
        )
        checked = build_bundle(design, entry.decode(), cover, int(manifest['seed']))
    except (KeyError, TypeError, UnicodeError, ValidationError, ValueError):
        raise PackageError('游戏清单或入口无效') from None
    if checked.manifest != manifest:
        raise PackageError('游戏包元信息与实际入口不一致')
    return checked


def instrument(entry: bytes, session_id: str) -> bytes:
    bridge = """<script>(() => {
const sessionId = SESSION;
const inputs = [];
let frame = 0;
const post = (type, summary) => parent.postMessage({
  source:'ai-native-runtime', sessionId, type, summary, inputs:inputs.slice(), viewport:[innerWidth,innerHeight]
}, '*');
function record(code) {
  if (['Space','ArrowLeft','ArrowRight','ArrowUp','ArrowDown','KeyW','KeyA','KeyS','KeyD','Enter'].includes(code)) {
    frame++;
    if (inputs.length < 120) inputs.push({frame,code});
  }
}
window.addEventListener('keydown', e => record(e.code), {capture:true});
window.addEventListener('click', e => {
  const button = e.target instanceof Element ? e.target.closest('button[data-key]') : null;
  if (button) record(button.dataset.key);
}, {capture:true});
window.addEventListener('error', e => post('error', String(e.message || '游戏运行异常').slice(0,160)));
window.addEventListener('unhandledrejection', () => post('error','游戏异步执行异常'));
window.addEventListener('DOMContentLoaded', () => post('ready',''));
})();</script>""".replace('SESSION', json.dumps(session_id))
    raw = entry.decode()
    head = raw.lower().find('<head>')
    insert = head + len('<head>') if head >= 0 else raw.lower().find('>') + 1
    return (raw[:insert] + bridge + raw[insert:]).encode()
