import math
import base64
import asyncio
from pathlib import Path
from datetime import date, timedelta
from functools import cache
from itertools import product

from jinja2 import Environment, FileSystemLoader, select_autoescape
from markupsafe import Markup

from . import art
from .report import Report

WIDTH = art.WIDTH
MARGIN = 44
MEASURE = WIDTH - MARGIN * 2
NUM_SCALE = 1.28
NUM_WIDTH = dict(
    zip("0123456789,.:", (0.664, 0.425, 0.552, 0.573, 0.603, 0.54, 0.616, 0.51, 0.611, 0.616, 0.262, 0.265, 0.265))
)
TINTS = {
    "1": "oklch(.66 .12 240)",
    "2": "oklch(.6 .17 30)",
    "3": "oklch(.64 .15 305)",
    "4": "oklch(.62 .11 170)",
    "5": "oklch(.8 .13 90)",
    "6": "oklch(.46 .13 335)",
}
UP_HEIGHT = 190
DOWN_HEIGHT = 170
AXIS = 46
LABEL = 96
MONTH_DAYS = 14
PILE_RATIO = 960 / 696
STRIPS = 4
STRIP_LEAST = 430
_ENV = Environment(loader=FileSystemLoader(Path(__file__).parent / "templates"), autoescape=select_autoescape())
_slots = asyncio.Semaphore(2)


@cache
def _font(name: str) -> Markup:
    data = base64.b64encode((art.ASSETS / "font" / f"{name}.woff2").read_bytes()).decode()
    return Markup(f"data:font/woff2;base64,{data}")


def _is_num(text: str) -> bool:
    return all(c in NUM_WIDTH for c in text)


def _measure(text: str) -> float:
    if _is_num(text):
        return sum(NUM_WIDTH[c] for c in text) * NUM_SCALE
    return sum(1 if ord(c) > 0x2E7F else 0.6 for c in text)


def _line(groups: list[tuple[str, ...]], limit: int = 230) -> dict:
    width = sum(_measure(t) for g in groups for t in g)
    width += sum(0.12 * (len(g) - 1) for g in groups) + 0.55 * (len(groups) - 1)
    return {"size": min(round(MEASURE / width, 1), limit), "groups": [[(t, _is_num(t)) for t in g] for g in groups]}


def _place(events: list[dict]) -> int:
    for e in events:
        e["right"] = e["x"] > WIDTH * 0.6
        span = max(_measure(e["head"][0]) * 40 + 40, _measure(e["foot"]) * 24) + 26
        e["span"] = (e["x"] - span, e["x"] + 4) if e["right"] else (e["x"] - 4, e["x"] + span)
    best = None
    for levels in product(range(len(events)), repeat=len(events)):
        clash = False
        for a, la in zip(events, levels):
            for b, lb in zip(events, levels):
                if a is b:
                    continue
                overlap = la == lb and a["span"][0] < b["span"][1] and b["span"][0] < a["span"][1]
                crossed = la > lb and b["span"][0] < a["x"] < b["span"][1]
                clash = clash or overlap or crossed
        if not clash and (best is None or (max(levels), sum(levels)) < (max(best), sum(best))):
            best = levels
    for e, level in zip(events, best or range(len(events))):
        e["level"] = level
    return max((e["level"] for e in events), default=-1) + 1


def _months(start: date, until: date, step: float) -> list[dict]:
    months, first = [], start
    while first <= until:
        following = (first.replace(day=1) + timedelta(32)).replace(day=1)
        last = min(following - timedelta(1), until)
        if (last - first).days + 1 >= MONTH_DAYS:
            middle = (first - start).days + ((last - first).days + 1) / 2
            months.append({"month": first.month, "x": round(middle * step)})
        first = following
    return months


def _wave(report: Report) -> dict:
    start, gacha, usage = report.start, report.gacha, report.usage
    count = (report.until - start).days + 1
    step = WIDTH / count

    def at(day: date) -> float:
        return round(((day - start).days + 0.5) * step, 2)

    pulls = gacha.days if gacha else {}
    uses = usage.days if usage else {}
    ups, downs = [], []
    if gacha:
        day, n = gacha.days.most_common(1)[0]
        ups.append({"x": at(day), "head": (str(n), "抽"), "foot": f"{day.month}.{day.day} 单日最多"})
        if gacha.double and gacha.double[0].date() != day:
            time, stars = gacha.double
            foot = f"{time.month}.{time.day} 一次十连"
            ups.append({"x": at(time.date()), "head": (str(len(stars)), "金"), "foot": foot})
        time = gacha.night
        if time and time.date() != day:
            head, foot = (f"{time.hour}:{time.minute:02d}", ""), f"{time.month}.{time.day} 熬夜唤取"
            ups.append({"x": at(time.date()), "head": head, "foot": foot})
    if usage:
        day, n = usage.days.most_common(1)[0]
        downs.append({"x": at(day), "head": (str(n), "次"), "foot": f"{day.month}.{day.day} 指令最多"})
        length, end = usage.streak
        first = end - timedelta(length - 1)
        if length >= 5 and not first <= day <= end:
            foot = f"{first.month}.{first.day} 起连续使用"
            downs.append({"x": at(first), "head": (str(length), "天"), "foot": foot})
    top = _place(ups) * LABEL
    bottom = _place(downs) * LABEL
    mirror = not pulls
    base = top + (UP_HEIGHT if pulls else DOWN_HEIGHT)
    high_up, high_down = max(pulls.values(), default=1), max(uses.values(), default=1)
    up_path, down_path = [], []
    for i in range(count):
        x, day = round((i + 0.5) * step, 2), start + timedelta(i)
        down = max(math.sqrt(uses.get(day, 0) / high_down) * DOWN_HEIGHT, 2)
        up = down if mirror else max(math.sqrt(pulls.get(day, 0) / high_up) * UP_HEIGHT, 2)
        up_path.append(f"M{x} {base}v{-up:.1f}")
        down_path.append(f"M{x} {base + AXIS}v{down:.1f}")
    height = base + AXIS + DOWN_HEIGHT + bottom
    for e in ups:
        e["y"] = top - (e["level"] + 1) * LABEL
        reach = UP_HEIGHT * math.sqrt(pulls.get(start + timedelta(int(e["x"] / step)), 1) / high_up)
        e["line"] = e["y"] + 8, base - reach - 6
    for e in downs:
        e["y"] = height - bottom + e["level"] * LABEL + 14
        reach = DOWN_HEIGHT * math.sqrt(uses.get(start + timedelta(int(e["x"] / step)), 1) / high_down)
        e["line"] = base + AXIS + reach + 6, e["y"] + LABEL - 24
    for e in ups + downs:
        e["offset"] = round(WIDTH - e["x"] + 12 if e["right"] else e["x"] + 12)
    return {
        "height": height,
        "axis": base,
        "months": _months(start, report.until, step),
        "up": "".join(up_path),
        "down": "".join(down_path),
        "pins": ups + downs,
        "mirror": mirror,
    }


def _box(width: float, height: float, left: float, top: float) -> str:
    return f"width:{width:.0f}px;height:{height:.0f}px;left:{left:.0f}px;top:{top:.0f}px"


def _crop(item_id: int, width: float, height: float) -> str:
    if item_id >= 10000:
        size = width * 1.7
        return _box(size, size, (width - size) / 2, (height - size) / 2)
    x, y = art.focus(item_id)
    w = max(width * 2.4, height * 0.8)
    h = w * PILE_RATIO
    left = min(max(x * w - width / 2, 0), w - width)
    top = min(max(y * h - min(height * 0.42, width * 0.75), 0), max(h - height, 0))
    return _box(w, h, -left, -top)


def _tint(item_id: int) -> str:
    return "var(--ground)" if item_id >= 10000 else TINTS[str(item_id)[1]]


def _scale(report: Report) -> dict | None:
    if not report.gacha or not report.gacha.stars:
        return None
    stars = report.gacha.stars
    total = len(stars)
    per = total if total <= 7 else 8 if total <= 24 else 10 if total <= 40 else 14 if total <= 70 else 18
    lines = math.ceil(total / per)
    cuts = [round(i * total / lines) for i in range(lines + 1)]
    unit = WIDTH / per
    low, high = (unit * 1.05 + 10, unit * 1.05 + 250) if per <= 10 else (unit * 1.35, unit * 1.35 + 190)
    low, high = min(low, 190), min(high, 470)
    rows, month = [], 0
    for a, b in zip(cuts, cuts[1:]):
        width, row = WIDTH / (b - a), []
        for star in stars[a:b]:
            height = round(low + (high - low) * star.pulls / 80)
            row.append(
                {
                    "id": star.id,
                    "pulls": star.pulls if star.known else "",
                    "lost": star.lost,
                    "height": height,
                    "crop": _crop(star.id, width, height),
                    "tint": _tint(star.id),
                    "month": star.time.month if star.time.month != month else "",
                }
            )
            month = star.time.month
        rows.append(row)
    return {"rows": rows, "num": round(min(48, unit * 0.5))}


def _crew(report: Report) -> dict | None:
    if len(report.scores) < 3:
        return None
    size = max(3, sum(score >= report.scores[0][1] * 0.4 for _, score in report.scores[:5]))
    front, back = report.scores[:size], report.scores[size : size + 6]
    slots = [k for k in (3, 1, 0, 2, 4) if k < len(front)]
    middle, step = slots.index(0), WIDTH / len(slots)
    behind, ahead = [], []
    for k, (role_id, _) in enumerate(back):
        height, center = 660, WIDTH * (k + 0.5) / len(back)
        width = height / PILE_RATIO
        top = 250 + 12 * abs(k - (len(back) - 1) / 2)
        behind.append({"id": role_id, "style": _box(width, height, center - art.focus(role_id)[0] * width, top)})
    for slot in sorted(range(len(slots)), key=lambda s: -abs(s - middle)):
        role_id, _ = front[slots[slot]]
        height = 770 - 55 * abs(slot - middle) + 40 * (5 - len(slots))
        width = height / PILE_RATIO
        left = step * (slot + 0.5) - art.focus(role_id)[0] * width
        ahead.append({"id": role_id, "style": _box(width, height, left, 1084 - height)})
    return {
        "back": behind,
        "front": ahead,
        "line": _line([("声骸评分",), ("最高", f"{front[0][1]:.1f}")]),
        "names": [{"name": report.names.get(front[k][0], ""), "score": f"{front[k][1]:.1f}"} for k in slots],
    }


def _seasons(report: Report) -> dict | None:
    seasons = report.matrix
    if not seasons:
        return None
    span, high = WIDTH / len(seasons), report.best.score
    bars = []
    for season in seasons:
        team = season.teams[0]
        height, width = round(120 + 330 * season.score / high), span / max(len(team), 1)
        bars.append(
            {
                "score": f"{season.score:,}" if len(seasons) > 1 else "",
                "day": f"{season.start.month}.{season.start.day}",
                "height": height,
                "team": [{"id": i, "crop": _crop(i, width, height), "tint": _tint(i)} for i in team],
            }
        )
    return {
        "bars": bars,
        "num": round(min(54, span / 4.6)),
        "line": _line([("终焉矩阵",), ("最高", f"{high:,}")]),
    }


def _squad(report: Report, resource: Path) -> dict | None:
    mains, supports = report.played(support=False)[:STRIPS], report.played(support=True)[:1]
    if not mains or mains[0][1] < 3:
        return None
    high = mains[0][1]
    return {
        "bars": [
            {
                "image": Markup(art.strip(role_id, resource)),
                "tint": _tint(role_id),
                "width": min(max(round(WIDTH * count / high), STRIP_LEAST), WIDTH),
                "count": count,
                "name": report.names[role_id],
                "support": role_id in report.supports,
            }
            for role_id, count in mains + supports
        ],
        "face": f"{art.STRIP_FACE[0]:.1%}",
        "line": _line([("主力",), (report.names[mains[0][0]],), (str(high), "次")]),
    }


def _pack(groups: list[tuple[str, ...]], caps: tuple[int, ...]) -> list[dict]:
    lines, start = [], 0
    for least, cap in enumerate(caps, 1):
        end = start + least
        while end < len(groups) and _line(groups[start:end], WIDTH)["size"] > cap:
            end += 1
        if groups[start:end]:
            lines.append(_line(groups[start:end], cap))
        start = end
    return lines


def _talk(report: Report) -> list[dict]:
    if not report.usage:
        return []
    return _pack([(name, f"{n:,}") for name, n in report.usage.features.most_common(8)], (175, 112, 76))


def _say(report: Report) -> list[dict]:
    gacha, usage = report.gacha, report.usage
    if gacha:
        lines = [_line([(f"{gacha.total:,}", "次唤取")])]
        if gacha.stars:
            groups = [(str(len(gacha.stars)), "个五星")]
            if gacha.average:
                groups.append(("平均", f"{gacha.average:.1f}", "抽"))
            lines.append(_line(groups))
        return lines
    return [
        _line([(f"{usage.total:,}", "条指令")]),
        _line([(str(len(usage.days)), "天"), ("最长连续", str(usage.streak[0]), "天")]),
    ]


def build_context(report: Report, resource: Path) -> dict:
    scale, crew, seasons = _scale(report), _crew(report), _seasons(report)
    used = {bar["id"] for row in (scale["rows"] if scale else []) for bar in row}
    used |= {member["id"] for bar in (seasons["bars"] if seasons else []) for member in bar["team"]}
    big = {member["id"] for member in crew["back"] + crew["front"]} if crew else set()
    ground, figure = art.cover(report.cover.id, resource)
    duo = [
        {
            "image": Markup(art.panel(star.id, resource, 540, 860)),
            "pulls": star.pulls,
            "name": star.name,
            "day": f"{star.time.month} 月 {star.time.day} 日",
            "lost": star.lost,
        }
        for star in report.extremes(art.covers(resource))
    ]
    return {
        "report": report,
        "tone": art.table()["cover"][str(report.cover.id)],
        "name_size": round(min(MEASURE / max(_measure(report.name), 1), 150)),
        "ground": Markup(ground),
        "figure": Markup(figure),
        "cover_height": art.COVER_HEIGHT,
        "say": _say(report),
        "wave": _wave(report),
        "scale": scale,
        "duo": duo,
        "crew": crew,
        "seasons": seasons,
        "squad": _squad(report, resource),
        "talk": _talk(report),
        "art": {i: Markup(art.item(i, resource, 560 if i in big else 360)) for i in sorted(used | big)},
        "font": {"num": _font("num"), "song": _font("song")},
    }


async def render_report(report: Report) -> bytes | None:
    from plugins.XutheringWavesUID.XutheringWavesUID.utils.render_utils import render_html, get_footer_b64
    from plugins.XutheringWavesUID.XutheringWavesUID.utils.resource.RESOURCE_PATH import RESOURCE_PATH

    async with _slots:
        context = await asyncio.to_thread(build_context, report, RESOURCE_PATH)
        context["footer"] = get_footer_b64(footer_type="white")
        return await render_html(_ENV, "annual.html", context)
