from datetime import date, datetime
from collections import Counter
from dataclasses import dataclass

NIGHT_END = 5
PITY = 80


@dataclass(frozen=True)
class Star:
    time: datetime
    id: int
    name: str
    pulls: int
    known: bool
    lost: bool
    worth: int


@dataclass(frozen=True)
class GachaYear:
    total: int
    days: Counter[date]
    stars: list[Star]
    first: datetime
    even_won: int
    even_all: int
    night: datetime | None
    night_share: float
    double: tuple[datetime, list[Star]] | None

    @property
    def average(self) -> float:
        known = [s.pulls for s in self.stars if s.known]
        return sum(known) / len(known) if known else 0

    @property
    def luck(self) -> float:
        stars = [s for s in self.stars if s.known and s.worth]
        return sum(s.pulls for s in stars) / sum(s.worth for s in stars) * 100 if len(stars) >= 5 else 0


def analyze(pools: dict[str, list[dict]], start: date, end: date) -> GachaYear | None:
    from plugins.XutheringWavesUID.XutheringWavesUID.utils.resource.constant import NORMAL_LIST
    from plugins.XutheringWavesUID.XutheringWavesUID.wutheringwaves_gachalog.merge_utils import has_history_gap_before

    days: Counter[date] = Counter()
    stars: list[Star] = []
    tens: dict[tuple[str, datetime], list[Star]] = {}
    first = datetime.max
    night, nights = None, 0
    even_won = even_all = 0
    for pool, rows in pools.items():
        limited = "常驻" not in pool and not pool.startswith("新手")
        even = limited and pool.startswith("角色")
        pulls, known, fair = 0, False, "精准" not in pool
        for row in reversed(rows):
            time = datetime.strptime(row["time"], "%Y-%m-%d %H:%M:%S")
            inside = start <= time.date() <= end
            first = min(first, time)
            if has_history_gap_before(row):
                pulls, known, fair = 0, False, False
            pulls += 1
            if inside:
                days[time.date()] += 1
                if time.hour < NIGHT_END:
                    nights += 1
                    night = time if night is None or time.time() > night.time() else night
            if row["qualityLevel"] != 5:
                continue
            lost = even and row["name"] in NORMAL_LIST
            if inside:
                worth = (27 if lost else 81 if even and fair else 54) if limited else 0
                star = Star(time, int(row["resourceId"]), row["name"], pulls, known and pulls <= PITY, lost, worth)
                stars.append(star)
                tens.setdefault((pool, time), []).append(star)
                if even and (fair or lost):
                    even_all += 1
                    even_won += not lost
            pulls, known, fair = 0, True, not lost
    if not days:
        return None
    stars.sort(key=lambda s: s.time)
    double = max(tens.items(), key=lambda t: len(t[1]), default=None)
    return GachaYear(
        total=days.total(),
        days=days,
        stars=stars,
        first=first,
        even_won=even_won,
        even_all=even_all,
        night=night,
        night_share=nights / days.total(),
        double=(double[0][1], double[1]) if double and len(double[1]) > 1 else None,
    )
