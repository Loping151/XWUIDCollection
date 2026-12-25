import json
from bisect import bisect_left
from datetime import date, timedelta
from functools import cached_property
from collections import Counter
from dataclasses import field, dataclass

from .art import ASSETS
from .gacha import Star, GachaYear

LAUNCH = date(2024, 5, 24)
MODES = {"matrix": "矩阵", "abyss": "深塔", "slash": "海墟"}
QUANTILE = json.loads((ASSETS / "quantile.json").read_text(encoding="utf-8"))


def _beat(values: list[float], value: float) -> int:
    return min(max(bisect_left(values, value), 1), 99)


@dataclass(frozen=True)
class Usage:
    days: Counter[date]
    features: Counter[str]

    @property
    def total(self) -> int:
        return self.days.total()

    @property
    def streak(self) -> tuple[int, date]:
        best, length, last = (0, date.min), 0, None
        for day in sorted(self.days):
            length = length + 1 if last and day - last == timedelta(1) else 1
            last = day
            if length > best[0]:
                best = length, day
        return best


@dataclass(frozen=True)
class Season:
    mode: str
    start: date
    score: int
    teams: list[list[int]]


@dataclass(frozen=True)
class Account:
    created: date
    active: int
    roles: int
    achievements: int


@dataclass(frozen=True)
class Cover:
    id: int
    name: str
    played: int


@dataclass
class Report:
    start: date
    until: date
    name: str
    uid: str
    names: dict[int, str]
    catalog: int
    cover: Cover
    account: Account | None = None
    gacha: GachaYear | None = None
    usage: Usage | None = None
    scores: list[tuple[int, float]] = field(default_factory=list)
    seasons: list[Season] = field(default_factory=list)

    @property
    def year(self) -> int:
        return (self.start + (self.until - self.start) / 2).year

    @property
    def since(self) -> int:
        return (self.until - self.account.created).days + 1 if self.account else 0

    @property
    def matrix(self) -> list[Season]:
        return [season for season in self.seasons if season.mode == "matrix" and season.score]

    @property
    def best(self) -> Season | None:
        return max(self.matrix, key=lambda s: s.score, default=None)

    @cached_property
    def played(self) -> list[tuple[int, int]]:
        counts: Counter[int] = Counter()
        faces: dict[str, int] = {}
        teams = [team for season in self.seasons for team in season.teams]
        for role_id, count in Counter(role_id for team in teams for role_id in team).most_common():
            if name := self.names.get(role_id):
                counts[faces.setdefault(name, role_id)] += count
        return counts.most_common()

    @property
    def title(self) -> str:
        gacha, best, account = self.gacha, self.best, self.account
        average = gacha.average if gacha and len(gacha.stars) >= 5 else 0
        season = QUANTILE["seasons"].get(best.start.isoformat()) if best else None
        rules = (
            ("收藏家", account and account.roles >= self.catalog - 2),
            ("从不歪", gacha and gacha.even_all >= 4 and gacha.even_won == gacha.even_all),
            ("全勤", self.usage and len(self.usage.days) >= 300),
            ("唤取大户", gacha and gacha.total >= QUANTILE["total"][99]),
            ("矩阵高手", season and best.score >= season[99]),
            ("声骸大师", self.scores and self.scores[0][1] >= QUANTILE["score"][99]),
            ("天选之人", 0 < average <= QUANTILE["average"][3]),
            ("夜猫子", gacha and gacha.total >= 100 and gacha.night_share >= 0.4),
            ("保底战神", average >= QUANTILE["average"][97]),
            ("常驻收藏家", gacha and gacha.even_all >= 8 and gacha.even_won <= gacha.even_all * 0.35),
            ("新晋漂泊者", account and account.created >= self.start),
            ("开服玩家", account and account.created <= LAUNCH),
        )
        return next((name for name, hit in rules if hit), "")

    @property
    def gacha_notes(self) -> list[str]:
        gacha = self.gacha
        if not gacha:
            return []
        notes = []
        if gacha.first.date() > self.start:
            notes.append(f"记录从 {gacha.first.month} 月 {gacha.first.day} 日开始")
        if gacha.even_all:
            notes.append(f"小保底 {gacha.even_all} 次，没歪 {gacha.even_won} 次")
        if len(gacha.stars) >= 5 and gacha.average:
            notes.append(f"手气好过 {100 - _beat(QUANTILE['average'], gacha.average)}% 的漂泊者")
        return notes

    @property
    def score_note(self) -> str:
        return f"超过 {_beat(QUANTILE['score'], self.scores[0][1])}% 的漂泊者"

    @property
    def season_note(self) -> str:
        best = self.best
        values = QUANTILE["seasons"].get(best.start.isoformat())
        if not values:
            return ""
        return f"{best.start.month} 月 {best.start.day} 日开始的一期，超过 {_beat(values, best.score)}% 的漂泊者"

    @property
    def played_notes(self) -> list[str]:
        teams: Counter[str] = Counter()
        for season in self.seasons:
            teams[season.mode] += len(season.teams)
        notes = ["，".join(f"{name} {teams[mode]} 队" for mode, name in MODES.items() if teams[mode])]
        if high := max((season.score for season in self.seasons if season.mode == "slash"), default=0):
            notes.append(f"海墟最高 {high:,}")
        return notes

    @property
    def usage_note(self) -> str:
        return f"{len(self.usage.days)} 天里发了 {self.usage.total:,} 条指令，最长连续 {self.usage.streak[0]} 天"

    def extremes(self, roles: set[int]) -> list[Star]:
        stars = [s for s in self.gacha.stars if s.known and s.id in roles] if self.gacha else []
        if len(stars) < 2:
            return []
        low = min(stars, key=lambda s: (s.lost, s.pulls))
        return [low, max((s for s in stars if s is not low), key=lambda s: (s.pulls, s.lost))]
