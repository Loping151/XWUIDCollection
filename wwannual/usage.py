import re
import asyncio
import sqlite3
from datetime import date, timedelta
from functools import lru_cache
from contextlib import closing
from collections import Counter
from collections.abc import Iterable

from sqlmodel import SQLModel, col, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from gsuid_core.logger import logger
from gsuid_core.data_store import get_res_path
from gsuid_core.utils.database.global_val_models import DataType, CoreDataAnalysis

from .report import Usage

try:
    from gsuid_core.utils.database.base_models import with_read_session
except ImportError:
    from gsuid_core.utils.database.base_models import with_session as with_read_session

ARCHIVE_PATH = get_res_path(["XWUIDCollection", "annual"]) / "usage.db"
KEEP_DAYS = 1100
SCHEMA = """
create table if not exists person (id integer primary key, bot text, user text, unique (bot, user));
create table if not exists command (id integer primary key, name text unique);
create table if not exists usage (
    person integer, day integer, command integer, count integer, primary key (person, day, command)
) without rowid;
create table if not exists done (day integer primary key);
create table if not exists cover (
    bot text, user text, uid text, role integer, primary key (bot, user, uid)
) without rowid;
create table if not exists sign (uid text, month integer, days integer, primary key (uid, month)) without rowid;
"""

FEATURES: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (name, re.compile(rule))
    for name, rule in (
        ("", r"char_name|(?i:token)|登录|登陆|登入|绑定|设置|别名"),
        ("终焉矩阵", r"矩阵|矩陣|^jz$"),
        ("排行", r"排行|排名"),
        ("声骸评分", r"评分|評分|查分|\[oO\]\[sS\]\[tT\]"),
        ("持有率", r"持有率"),
        ("攻略", r"攻略"),
        ("图鉴", r"wiki_type"),
        ("练度统计", r"练度"),
        ("角色面板", r"面板|面包|^upd$"),
        ("体力", r"^(mr|体力|每日|便笺|日常)$"),
        ("签到", r"^(签到|qd|库街区签到)$"),
        ("星声", r"^(星声|xs|星声统计|资源简报|简报)$"),
        ("抽卡记录", r"^(更新|刷新)?抽卡(记录|数据)$"),
        ("深塔", r"深塔|^st$"),
        ("冥歌海墟", r"海墟|冥海|无尽|^(hx|wj)$"),
        ("全息战略", r"^(全息|qx)$"),
        ("活动日历", r"^(日历|rl|活动日历)$"),
        ("探索度", r"^(探索|探索度|ts)$"),
        ("名片", r"^(卡片|kp|名片|角色卡片|基本信息卡片)$"),
        ("伴行积分", r"^(积分|jf|伴行|伴行积分)$"),
        ("声骸仓库", r"声骸列表|声骸仓库"),
        ("养成", r"养成|培养"),
        ("声骸梭哈", r"^(梭哈|今日声骸)$"),
        ("声骸权重", r"(权重|qz)$"),
    )
)


@lru_cache(maxsize=4096)
def feature_of(command: str) -> str:
    return next((name for name, rule in FEATURES if rule.search(command)), "")


class CommandLog:
    @classmethod
    @with_read_session
    async def of_day(cls, session: AsyncSession, day: date) -> list[tuple[str, str, str, int]]:
        table = CoreDataAnalysis
        rows = await session.execute(
            select(table.bot_id, table.target_id, table.command_name, func.sum(table.command_count))
            .where(table.date == day, table.data_type == DataType.USER)
            .group_by(table.bot_id, table.target_id, table.command_name)
        )
        return [tuple(row) for row in rows]

    @classmethod
    @with_read_session
    async def of_user(
        cls, session: AsyncSession, bot_id: str, user_id: str, days: Iterable[date]
    ) -> list[tuple[date, str, int]]:
        table = CoreDataAnalysis
        rows = await session.execute(
            select(table.date, table.command_name, func.sum(table.command_count))
            .where(
                col(table.date).in_(days),
                table.data_type == DataType.USER,
                table.target_id == user_id,
                table.bot_id == bot_id,
            )
            .group_by(table.date, table.command_name)
        )
        return [tuple(row) for row in rows]


class SignLog:
    @classmethod
    @with_read_session
    async def of_day(cls, session: AsyncSession, day: date) -> list[str]:
        table = SQLModel.metadata.tables.get("roversign")
        if table is None:
            return []
        rows = await session.execute(
            select(table.c.uid).where(table.c.date == day.isoformat(), table.c.game_sign == 1).distinct()
        )
        return [uid for (uid,) in rows]


def _open() -> sqlite3.Connection:
    db = sqlite3.connect(ARCHIVE_PATH, timeout=30)
    db.executescript(SCHEMA)
    return db


def _archived() -> set[date]:
    with closing(_open()) as db:
        return {date.fromordinal(day) for (day,) in db.execute("select day from done")}


def _save(day: date, rows: list[tuple[str, str, str, int]]) -> None:
    with closing(_open()) as db, db:
        db.executemany("insert or ignore into person (bot, user) values (?, ?)", {row[:2] for row in rows})
        db.executemany("insert or ignore into command (name) values (?)", {row[2:3] for row in rows})
        db.executemany(
            "insert or replace into usage select p.id, ?, c.id, ? from person p, command c "
            "where p.bot = ? and p.user = ? and c.name = ?",
            [(day.toordinal(), count, bot, user, name) for bot, user, name, count in rows],
        )
        db.execute("insert or ignore into done values (?)", (day.toordinal(),))


def _month(day: date) -> int:
    return day.year * 100 + day.month


def _save_signs(day: date, uids: list[str]) -> None:
    with closing(_open()) as db, db:
        db.executemany(
            "insert into sign values (?, ?, ?) on conflict (uid, month) do update set days = days | excluded.days",
            [(uid, _month(day), 1 << day.day) for uid in uids],
        )


def _prune(before: date) -> None:
    with closing(_open()) as db, db:
        db.execute("delete from usage where day < ?", (before.toordinal(),))
        db.execute("delete from done where day < ?", (before.toordinal(),))
        db.execute("delete from sign where month < ?", (_month(before),))


def _load(bot_id: str, user_id: str, start: date) -> tuple[list[tuple[date, str, int]], set[date]]:
    with closing(_open()) as db:
        db.execute("begin")
        rows = db.execute(
            "select u.day, c.name, u.count from usage u join command c on c.id = u.command "
            "where u.person = (select id from person where bot = ? and user = ?) and u.day >= ?",
            (bot_id, user_id, start.toordinal()),
        ).fetchall()
        done = db.execute("select day from done").fetchall()
    return [(date.fromordinal(day), name, count) for day, name, count in rows], {date.fromordinal(d) for (d,) in done}


def set_cover(bot_id: str, user_id: str, uid: str, role_id: int) -> None:
    with closing(_open()) as db, db:
        db.execute("insert or replace into cover values (?, ?, ?, ?)", (bot_id, user_id, uid, role_id))


def cover_of(bot_id: str, user_id: str, uid: str) -> int:
    with closing(_open()) as db:
        found = db.execute("select role from cover where bot = ? and user = ? and uid = ?", (bot_id, user_id, uid))
        return next((role_id for (role_id,) in found), 0)


def signs_of(uid: str, start: date, end: date) -> list[date]:
    with closing(_open()) as db:
        rows = dict(db.execute("select month, days from sign where uid = ?", (uid,)))
    return [day for day in _span(start, end) if rows.get(_month(day), 0) >> day.day & 1]


def _span(start: date, end: date) -> list[date]:
    return [start + timedelta(i) for i in range((end - start).days + 1)]


async def archive(today: date) -> None:
    start = today - timedelta(KEEP_DAYS)
    await asyncio.to_thread(_prune, start)
    yesterday = today - timedelta(1)
    await asyncio.to_thread(_save_signs, yesterday, await SignLog.of_day(yesterday))
    done = await asyncio.to_thread(_archived)
    days = [day for day in _span(start, today - timedelta(2)) if day not in done]
    for day in days:
        await asyncio.to_thread(_save, day, await CommandLog.of_day(day))
    if days:
        logger.info(f"[ww年度总结] 指令统计已归档 {len(days)} 天")


async def usage_of(bot_id: str, user_id: str, start: date, end: date) -> Usage | None:
    rows, done = await asyncio.to_thread(_load, bot_id, user_id, start)
    rows += await CommandLog.of_user(bot_id, user_id, [day for day in _span(start, end) if day not in done])
    days: Counter[date] = Counter()
    features: Counter[str] = Counter()
    for day, command, count in rows:
        if feature := feature_of(command):
            days[day] += count
            features[feature] += count
    return Usage(days, features) if days else None
