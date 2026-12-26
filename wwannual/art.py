import os
import json
import base64
import threading
from pathlib import Path
from functools import cache, partial
from collections.abc import Callable

from PIL import Image, ImageChops, ImageFilter

from gsuid_core.data_store import get_res_path

ASSETS = Path(__file__).parent / "assets"
CACHE_DIR = get_res_path(["XWUIDCollection", "annual", "art"])
WIDTH = 1080
COVER_HEIGHT = 1500
FACE_WIDTH = 250
FACE_TOP = 600
FADE = 130
MASK_CURVE = [max(0, min(255, round((i / 255 - 0.5) / 0.38 * 255))) for i in range(256)]
PILE_FOCUS = (0.5, 0.34)
STRIP = (WIDTH, 200)
STRIP_FACE = (0.648, 0.5)
STRIP_PILE = 860


@cache
def table() -> dict:
    return json.loads((ASSETS / "roles.json").read_text(encoding="utf-8"))


@cache
def _fingerprint() -> Callable[[Path], str]:
    from plugins.XutheringWavesUID.XutheringWavesUID.utils.image_meta import CacheFingerprint

    parts = [(path.name, path.stat().st_size) for path in sorted(ASSETS.glob("*/*.webp"))]
    sizes = (WIDTH, COVER_HEIGHT, FACE_WIDTH, FACE_TOP, FADE, MASK_CURVE, STRIP, STRIP_FACE, STRIP_PILE)
    draws = (_scene, _draw_cover, _draw_panel, _draw_strip, _draw_item)
    return CacheFingerprint(*draws, _cached, sizes, table(), parts)


def _cached(name: str, source: Path, draw: Callable[[], tuple[Image.Image, ...]], parts: int = 1) -> list[str]:
    key = _fingerprint()(source)
    files = [CACHE_DIR / f"{name}_{i}_{key}.webp" for i in range(parts)]
    if not all(file.exists() for file in files):
        for file, image in zip(files, draw()):
            tmp = file.with_suffix(f".{threading.get_ident()}")
            image.save(tmp, "WEBP", quality=82, method=4)
            os.replace(tmp, file)
        for old in set(CACHE_DIR.glob(f"{name}_*_*.webp")).difference(files):
            old.unlink(missing_ok=True)
    return [f"data:image/webp;base64,{base64.b64encode(file.read_bytes()).decode()}" for file in files]


def pile_path(role_id: int, resource: Path) -> Path:
    return resource / "role_pile" / f"role_pile_{role_id}.png"


def share_path(role_id: int, resource: Path) -> Path:
    return resource / "share" / f"share_{table()['cover'][str(role_id)]['file']}.webp"


def covers(resource: Path) -> list[int]:
    newest = sorted(table()["cover"].items(), key=lambda item: item[1]["file"], reverse=True)
    return [int(role_id) for role_id, _ in newest if share_path(int(role_id), resource).exists()]


def _scene(source: Path, spot: dict) -> tuple[Image.Image, Image.Image]:
    image = Image.open(source).convert("RGB")
    mask = Image.open(ASSETS / "mask" / f"{spot['file']}.webp").convert("L").point(MASK_CURVE)
    return image, mask


def _draw_cover(source: Path, spot: dict) -> tuple[Image.Image, Image.Image]:
    image, mask = _scene(source, spot)
    scale = min(max(FACE_WIDTH / (spot["w"] * image.width), 0.84), 1.35)
    size = round(image.width * scale), round(image.height * scale)
    left = min(max(round(spot["x"] * size[0] - WIDTH / 2), 0), size[0] - WIDTH)
    top = min(round(spot["y"] * size[1] - FACE_TOP), size[1] - COVER_HEIGHT + 120)
    offset, start = max(-top, 0), max(top, 0)
    box = left, start, left + WIDTH, min(start + COVER_HEIGHT - offset, size[1])
    image = image.resize(size, Image.Resampling.LANCZOS).crop(box)
    mask = mask.resize(size, Image.Resampling.LANCZOS).crop(box)
    ground = Image.new("RGB", (WIDTH, COVER_HEIGHT))
    figure = Image.new("RGBA", ground.size)
    fade = Image.new("L", image.size, 255)
    ramp = Image.linear_gradient("L").resize((WIDTH, FADE))
    if offset + image.height < COVER_HEIGHT:
        fade.paste(ramp.transpose(Image.Transpose.FLIP_TOP_BOTTOM), (0, image.height - FADE))
    alpha = ImageChops.multiply(mask, fade)
    if offset:
        edge = image.crop((0, 0, WIDTH, 24)).resize((60, 4), Image.Resampling.BOX).filter(ImageFilter.GaussianBlur(3))
        ground.paste(edge.resize((WIDTH, offset + FADE), Image.Resampling.BICUBIC), (0, 0))
        fade.paste(ramp, (0, 0))
    ground.paste(image, (0, offset), fade)
    image.putalpha(alpha)
    figure.paste(image, (0, offset))
    extra = ASSETS / "top" / f"{spot['file']}.webp"
    if extra.exists():
        tip = Image.open(extra)
        height = round(tip.height * scale)
        tip = tip.resize((size[0], height), Image.Resampling.LANCZOS).crop((left, 0, left + WIDTH, height))
        figure.paste(tip, (0, offset - height))
    return ground, figure


def _draw_panel(
    source: Path, spot: dict, width: int, height: int, face: int, at: tuple[float, float]
) -> tuple[Image.Image]:
    image, _ = _scene(source, spot)
    scale = max(min(face / (spot["w"] * image.width), 1.3), height / image.height, width / image.width)
    size = round(image.width * scale), round(image.height * scale)
    left = min(max(round(spot["x"] * size[0] - width * at[0]), 0), size[0] - width)
    top = min(max(round(spot["y"] * size[1] - height * at[1]), 0), size[1] - height)
    return (image.resize(size, Image.Resampling.LANCZOS).crop((left, top, left + width, top + height)),)


def _draw_strip(source: Path, focus: tuple[float, float]) -> tuple[Image.Image]:
    image = Image.open(source).convert("RGBA")
    size = STRIP_PILE, round(image.height * STRIP_PILE / image.width)
    left = round(focus[0] * size[0] - STRIP[0] * STRIP_FACE[0])
    top = round(focus[1] * size[1] - STRIP[1] * STRIP_FACE[1])
    return (image.resize(size, Image.Resampling.LANCZOS).crop((left, top, left + STRIP[0], top + STRIP[1])),)


def _draw_item(source: Path, width: int) -> tuple[Image.Image]:
    image = Image.open(source).convert("RGBA")
    height = round(image.height * width / image.width)
    return (image.resize((width, height), Image.Resampling.LANCZOS),)


def cover(role_id: int, resource: Path) -> list[str]:
    source, spot = share_path(role_id, resource), table()["cover"][str(role_id)]
    return _cached(f"cover_{role_id}", source, partial(_draw_cover, source, spot), 2)


def panel(
    role_id: int, resource: Path, width: int, height: int, face: int = 210, at: tuple[float, float] = (0.5, 0.34)
) -> str:
    source, spot = share_path(role_id, resource), table()["cover"][str(role_id)]
    draw = partial(_draw_panel, source, spot, width, height, face, at)
    return _cached(f"panel_{role_id}_{width}x{height}", source, draw)[0]


def focus(item_id: int) -> tuple[float, float]:
    return table()["pile"].get(str(item_id), PILE_FOCUS)


def strip(role_id: int, resource: Path) -> str:
    if role_id in covers(resource):
        return panel(role_id, resource, *STRIP, at=STRIP_FACE)
    source = pile_path(role_id, resource)
    if not source.exists():
        return ""
    return _cached(f"strip_{role_id}", source, partial(_draw_strip, source, focus(role_id)))[0]


def item(item_id: int, resource: Path, width: int = 360) -> str:
    if item_id >= 10000:
        source, width = resource / "waves_weapon" / f"weapon_{item_id}.png", 256
    else:
        source = pile_path(item_id, resource)
    if not source.exists():
        return ""
    return _cached(f"item_{item_id}_{width}", source, partial(_draw_item, source, width))[0]
