import re
import asyncio
from pathlib import Path
from datetime import date, datetime, timedelta
from collections import Counter

import httpx

from gsuid_core.logger import logger
from gsuid_core.models import Event

from . import art
from .gacha import analyze
from .usage import cover_of, signs_of, usage_of
from .report import Cover, Report, Season, Account

SPAN = timedelta(364)
ROVER = "漂泊者"
CHAINS = 6


async def _account(ev: Event, uid: str) -> Account | None:
    from plugins.XutheringWavesUID.XutheringWavesUID.utils.refresh_char_detail import load_base_info_cache
    from plugins.XutheringWavesUID.XutheringWavesUID.wutheringwaves_charinfo.base_info_cache import (
        load_account_context,
    )

    info, _, _ = await load_account_context(uid, ev.user_id, ev.bot_id, require_fresh=True)
    if isinstance(info, str) or not info.is_full:
        info = await load_base_info_cache(uid)
    if info is None or not info.is_full:
        return None
    created = datetime.fromtimestamp(info.creatTime / 1000).date()
    return Account(created, info.activeDays or 0, info.roleNum or 0, info.achievementCount or 0)


async def _battles(uid: str) -> tuple[list[Season], set[int]]:
    from plugins.XutheringWavesUID.XutheringWavesUID.utils.api.wwapi import MAIN_URL
    from plugins.XutheringWavesUID.XutheringWavesUID.wutheringwaves_config import WutheringWavesConfig

    token = WutheringWavesConfig.get_config("WavesToken").data
    if not token:
        return [], set()
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(10)) as client:
            res = await client.post(
                f"{MAIN_URL}/top/waves/season/records",
                json={"waves_id": uid},
                headers={"Authorization": f"Bearer {token}"},
            )
        res.raise_for_status()
        data = res.json()["data"]
        seasons = [
            Season(row["mode"], date.fromisoformat(row["start_date"]), row["score"], row["teams"], row["percent"])
            for row in data["seasons"]
        ]
        return seasons, set(data["supports"])
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
        logger.warning(f"[ww年度总结] 战绩获取失败: {e}")
        return [], set()


async def _chains(folder: Path) -> dict[int, int]:
    from plugins.XutheringWavesUID.XutheringWavesUID.utils.player_store import read_player_json

    panels = await read_player_json(folder / "rawData.json")
    return {row["role"]["roleId"]: sum(c["unlocked"] for c in row["chainList"]) for row in panels or []}


def role_of(text: str) -> int:
    from plugins.XutheringWavesUID.XutheringWavesUID.utils.name_convert import char_name_to_char_id
    from plugins.XutheringWavesUID.XutheringWavesUID.wutheringwaves_charinfo.card_hash_index import find

    role_id = next((char_id for _, char_id, _ in find(text)), char_name_to_char_id(text)) or ""
    return int(role_id) if role_id.isdigit() else 0


def favorites(
    roles: list[int],
    seasons: list[Season],
    chains: dict[int, int],
    scores: dict[int, float],
    pulled: Counter[int],
    background: int,
) -> list[int]:
    from plugins.XutheringWavesUID.XutheringWavesUID.utils.resource.constant import NORMAL_LIST_IDS

    chains = {i: count for i, count in chains.items() if i not in NORMAL_LIST_IDS or i == background}
    seen = Counter(role_id for season in seasons for role_id in set().union(*season.teams))
    most, best = (max(values.values(), default=0) or 1 for values in (seen, scores))

    def favor(role_id: int) -> tuple[float, int]:
        invested = chains.get(role_id, 0) / CHAINS + scores.get(role_id, 0) / best
        return seen[role_id] / most + invested + (role_id == background), pulled[role_id]

    return sorted((role_id for role_id in roles if any(favor(role_id))), key=favor, reverse=True)


async def collect(ev: Event, uid: str, today: date) -> Report | None:
    from plugins.XutheringWavesUID.XutheringWavesUID.utils.util import hide_uid
    from plugins.XutheringWavesUID.XutheringWavesUID.utils.constants import WAVES_GAME_ID
    from plugins.XutheringWavesUID.XutheringWavesUID.utils.name_convert import get_all_char_id, char_id_to_char_name
    from plugins.XutheringWavesUID.XutheringWavesUID.utils.player_store import read_player_json
    from plugins.XutheringWavesUID.XutheringWavesUID.utils.database.models import WavesUser
    from plugins.XutheringWavesUID.XutheringWavesUID.utils.resource.RESOURCE_PATH import PLAYER_PATH, RESOURCE_PATH

    start = today - SPAN
    waves, logs, ranks, chains, account, (seasons, supports), usage, chosen, signs = await asyncio.gather(
        WavesUser.select_waves_user(uid, ev.user_id, ev.bot_id, game_id=WAVES_GAME_ID),
        read_player_json(PLAYER_PATH / uid / "gacha_logs.json"),
        read_player_json(PLAYER_PATH / uid / "charListData.json"),
        _chains(PLAYER_PATH / uid),
        _account(ev, uid),
        _battles(uid),
        usage_of(ev.real_bot_id, ev.user_id, start, today),
        asyncio.to_thread(cover_of, ev.bot_id, ev.user_id, uid),
        asyncio.to_thread(signs_of, uid, start, today),
    )
    created = account.created if account else date.min
    gacha = await asyncio.to_thread(analyze, logs["data"], start, today, created) if logs else None
    if not gacha and not usage:
        return None
    names = {int(role_id): char_id_to_char_name(role_id) or "" for role_id in get_all_char_id()}
    names = {role_id: ROVER if name.startswith(ROVER) else name for role_id, name in names.items()}
    scores = {int(role_id): score for role_id, score in (ranks or {}).items() if int(role_id) in names}
    seasons = [season for season in seasons if season.start >= start]
    played = Counter(role_id for season in seasons for team in season.teams for role_id in team)
    pulled = Counter(star.id for star in gacha.stars) if gacha else Counter()

    covers = art.covers(RESOURCE_PATH)
    background = re.sub(r"背景|立绘|官方|图|\s", "", waves.stamina_bg_value or "") if waves else ""
    wanted = [chosen, *favorites(covers, seasons, chains, scores, pulled, role_of(background))]
    role_id = next((role_id for role_id in wanted if role_id in covers), 0)
    return Report(
        start=start,
        until=today,
        name=((ev.sender or {}).get("nickname") or "").strip()[:32] or ROVER,
        uid=hide_uid(uid, waves.hide_uid_self_value if waves else ""),
        names=names,
        catalog=len(set(names.values())),
        cover=Cover(role_id or covers[0], names.get(role_id, ""), played[role_id]),
        account=account,
        gacha=gacha,
        usage=usage,
        signs=signs,
        scores=sorted(scores.items(), key=lambda item: -item[1]),
        seasons=seasons,
        supports=supports,
    )
