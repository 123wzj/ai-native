"""A bounded drawing contract for model-designed game covers."""

import io
from typing import Annotated, Literal

from PIL import Image, ImageColor, ImageDraw, ImageOps
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from ai_native.runtime.package import COVER_LIMIT, PackageError

WIDTH, HEIGHT = 800, 450
Color = Annotated[str, StringConstraints(pattern=r'^#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?$')]
OpaqueColor = Annotated[str, StringConstraints(pattern=r'^#[0-9a-fA-F]{6}$')]
X = Annotated[int, Field(strict=True, ge=-160, le=960)]
Y = Annotated[int, Field(strict=True, ge=-100, le=550)]
Point = tuple[X, Y]


class Layer(BaseModel):
    model_config = ConfigDict(extra='forbid')
    shape: Literal['rectangle', 'ellipse', 'polygon', 'line', 'curve']
    points: list[Point] = Field(min_length=2, max_length=40)
    color: Color
    width: Annotated[int, Field(strict=True, ge=1, le=60)] = 2

    @model_validator(mode='after')
    def check_geometry(self):
        if self.shape in {'rectangle', 'ellipse'}:
            if len(self.points) != 2:
                raise ValueError('矩形和椭圆需提供两个对角点')
            (left, top), (right, bottom) = self.points
            if left >= right or top >= bottom:
                raise ValueError('矩形和椭圆对角点顺序错误')
        if self.shape == 'polygon' and len(self.points) < 3:
            raise ValueError('多边形至少三个顶点')
        if self.shape == 'curve' and (len(self.points) < 4 or (len(self.points) - 1) % 3):
            raise ValueError('曲线需要起点和每段三个控制点')
        return self


class Poster(BaseModel):
    model_config = ConfigDict(extra='forbid')
    concept: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    background: tuple[OpaqueColor, OpaqueColor]
    layers: list[Layer] = Field(min_length=8, max_length=96)


def curve_points(points: list[Point]) -> list[tuple[float, float]]:
    samples = [points[0]]
    for start in range(0, len(points) - 1, 3):
        segment = points[start:start + 4]
        for index in range(1, 21):
            t = index / 20
            u = 1 - t
            weights = (u ** 3, 3 * u ** 2 * t, 3 * u * t ** 2, t ** 3)
            x, y = (sum(weight * point[axis] for weight, point in zip(weights, segment, strict=True))
                    for axis in range(2))
            samples.append((x, y))
    return samples


def encode_cover(image: Image.Image) -> bytes:
    image = image.convert('RGB')
    buffer = io.BytesIO()
    image.save(buffer, format='PNG', optimize=True)
    if buffer.tell() > COVER_LIMIT:
        buffer = io.BytesIO()
        image.quantize(colors=256).save(buffer, format='PNG', optimize=True)
    if buffer.tell() > COVER_LIMIT:
        raise PackageError('游戏封面超过大小限制')
    return buffer.getvalue()


def poster_png(poster: Poster) -> bytes:
    scale = 2
    size = (WIDTH * scale, HEIGHT * scale)
    gradient = Image.linear_gradient('L').resize(size)
    image = ImageOps.colorize(gradient, *poster.background).convert('RGBA')
    for layer in poster.layers:
        color = ImageColor.getcolor(layer.color, 'RGBA')
        surface = image if color[-1] == 255 else Image.new('RGBA', size)
        draw = ImageDraw.Draw(surface)
        points = curve_points(layer.points) if layer.shape == 'curve' else layer.points
        coordinates = [(round(x * scale), round(y * scale)) for x, y in points]
        if layer.shape == 'rectangle':
            draw.rectangle(coordinates, fill=color)
        elif layer.shape == 'ellipse':
            draw.ellipse(coordinates, fill=color)
        elif layer.shape == 'polygon':
            draw.polygon(coordinates, fill=color)
        else:
            draw.line(coordinates, fill=color, width=layer.width * scale, joint='curve')
        if surface is not image:
            image.alpha_composite(surface)
    return encode_cover(image.resize((WIDTH, HEIGHT), Image.Resampling.LANCZOS))


def screenshot_png(data: bytes) -> bytes:
    try:
        with Image.open(io.BytesIO(data), formats=('PNG',)) as image:
            if max(image.size) > 1920:
                raise ValueError('截图尺寸超限')
            result = ImageOps.fit(image, (WIDTH, HEIGHT), Image.Resampling.LANCZOS)
    except (ValueError, OSError, Image.DecompressionBombError):
        raise PackageError('游戏画面无法用作封面') from None
    return encode_cover(result)


def demo_poster(seed: int) -> Poster:
    palettes = [('#091637', '#322460', '#6FFEDC'), ('#341B42', '#7D4162', '#FFB37E'),
                ('#083936', '#124D61', '#CEF293')]
    sky, dusk, light = palettes[seed % len(palettes)]
    focal = 270 + seed % 270
    layers = [
        Layer(shape='ellipse', points=[(focal - 118, 20), (focal + 118, 256)], color=light + '24'),
        Layer(shape='ellipse', points=[(focal - 78, 60), (focal + 78, 216)], color=light),
        Layer(shape='polygon', points=[(0, 335), (120, 180), (265, 310), (407, 204), (800, 350),
                                       (800, 450), (0, 450)], color=dusk),
        Layer(shape='polygon', points=[(0, 404), (198, 270), (345, 381), (610, 262), (800, 350),
                                       (800, 450), (0, 450)], color=sky),
        Layer(shape='line', points=[(140, 436), (376, 275), (576, 436)], color=light + '88', width=3),
        Layer(shape='polygon', points=[(275, 321), (406, 192), (566, 321), (404, 287)], color=light),
        Layer(shape='polygon', points=[(406, 192), (404, 287), (489, 296)], color='#FFFFFF'),
        Layer(shape='ellipse', points=[(383, 249), (422, 273)], color=sky),
    ]
    return Poster(concept='演示飞船与轨道', background=(sky, dusk), layers=layers)
