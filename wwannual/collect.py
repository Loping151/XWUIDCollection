import asyncio
from datetime import date, datetime, timedelta
from collections import Counter

import httpx

from gsuid_core.logger import logger
from gsuid_core.models import Event

from . import art
from .gacha import analyze
from .usage import usage_of
from .report import Cover, Report, Season, Account

SPAN = timedelta(364)
ROVER = "漂泊者"
HEALERS = (1209, 1503, 1505)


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


async def _seasons(uid: str) -> list[Season]:
    from plugins.XutheringWavesUID.XutheringWavesUID.utils.api.wwapi import MAIN_URL
    from plugins.XutheringWavesUID.XutheringWavesUID.wutheringwaves_config import WutheringWavesConfig

    token = WutheringWavesConfig.get_config("WavesToken").data
    if not token:
        return []
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(10)) as client:
            res = await client.post(
                f"{MAIN_URL}/top/waves/season/records",
                json={"waves_id": uid},
                headers={"Authorization": f"Bearer {token}"},
            )
        res.raise_for_status()
        rows = res.json()["data"]["seasons"]
        return [Season(row["mode"], date.fromisoformat(row["start_date"]), row["score"], row["teams"]) for row in rows]
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
        logger.warning(f"[ww年度总结] 战绩获取失败: {e}")
        return []


async def collect(ev: Event, uid: str, today: date) -> Report | None:
    from plugins.XutheringWavesUID.XutheringWavesUID.utils.util import hide_uid
    from plugins.XutheringWavesUID.XutheringWavesUID.utils.constants import WAVES_GAME_ID
    from plugins.XutheringWavesUID.XutheringWavesUID.utils.name_convert import get_all_char_id, char_id_to_char_name
    from plugins.XutheringWavesUID.XutheringWavesUID.utils.player_store import read_player_json
    from plugins.XutheringWavesUID.XutheringWavesUID.utils.database.models import WavesUser
    from plugins.XutheringWavesUID.XutheringWavesUID.utils.resource.RESOURCE_PATH import PLAYER_PATH, RESOURCE_PATH

    start = today - SPAN
    waves, logs, ranks, account, seasons, usage = await asyncio.gather(
        WavesUser.select_waves_user(uid, ev.user_id, ev.bot_id, game_id=WAVES_GAME_ID),
        read_player_json(PLAYER_PATH / uid / "gacha_logs.json"),
        read_player_json(PLAYER_PATH / uid / "charListData.json"),
        _account(ev, uid),
        _seasons(uid),
        usage_of(ev.real_bot_id, ev.user_id, start, today),
    )
    gacha = await asyncio.to_thread(analyze, logs["data"], start, today) if logs else None
    if not gacha and not usage:
        return None
    names = {int(role_id): char_id_to_char_name(role_id) or "" for role_id in get_all_char_id()}
    names = {role_id: ROVER if name.startswith(ROVER) else name for role_id, name in names.items()}
    scores = {int(role_id): score for role_id, score in (ranks or {}).items() if int(role_id) in names}
    seasons = [season for season in seasons if season.start >= start]
    played = Counter(role_id for season in seasons for team in season.teams for role_id in team)
    pulled = Counter(star.id for star in gacha.stars) if gacha else Counter()

    def favor(role_id: int) -> tuple[int, float, int]:
        return 0 if role_id in HEALERS else played[role_id], scores.get(role_id, 0), pulled[role_id]

    role_id = max(sorted(art.covers(RESOURCE_PATH)), key=favor)
    return Report(
        start=start,
        until=today,
        name=((ev.sender or {}).get("nickname") or "").strip()[:16] or ROVER,
        uid=hide_uid(uid, waves.hide_uid_self_value if waves else ""),
        names=names,
        catalog=len(set(names.values())),
        cover=Cover(role_id, names.get(role_id, "") if any(favor(role_id)) else "", played[role_id]),
        account=account,
        gacha=gacha,
        usage=usage,
        scores=sorted(scores.items(), key=lambda item: -item[1]),
        seasons=seasons,
    )
