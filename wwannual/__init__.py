import asyncio
from datetime import date

from gsuid_core.sv import SV
from gsuid_core.aps import scheduler
from gsuid_core.bot import Bot
from gsuid_core.models import Event
from gsuid_core.utils.image.convert import convert_img

from .art import covers
from .usage import archive, set_cover
from .config import is_open
from .render import render_report
from .collect import collect, role_of

sv_annual = SV("年度总结", priority=5)
sv_annual_cover = SV("年度总结角色", priority=2)

COVER = (
    r"^\s*(?P<verb>设置|設置|更换|更換|切换|切換|修改|换|換|重置|恢复|恢復|取消)?\s*"
    r"年[度终終](?:总结|總結|报告|報告|回顾|回顧)?的?(?:角色|封面[图圖]?)[设設换換改]?[为為成]?\s*(?P<name>.*?)\s*$"
)
AUTO = ("", "自动", "自動", "默认", "默認")
RESET = ("重置", "恢复", "恢復", "取消")


@sv_annual.on_command(
    (
        "年度总结",
        "年终总结",
        "年度报告",
        "年终报告",
        "年度回顾",
        "年度總結",
        "年終總結",
        "年度報告",
        "年終報告",
        "年度回顧",
    ),
    block=True,
    to_ai="""鸣潮年度总结：把过去 12 个月的唤取、声骸评分、终焉矩阵、角色出战和常用指令做成一张长图。

当用户说「年度总结 / 年终总结」时调用，需绑定特征码，每年 12 月到次年 3 月开放。

Args:
    text: 无需参数。
""",
)
async def cmd_ww_annual(bot: Bot, ev: Event) -> None:
    from plugins.XutheringWavesUID.XutheringWavesUID.utils.error_reply import ERROR_CODE, WAVES_CODE_103
    from plugins.XutheringWavesUID.XutheringWavesUID.utils.database.models import WavesBind

    today = date.today()
    if not is_open(today):
        await bot.send("年度总结每年 12 月到次年 3 月开放，现在不在范围内", at_sender=True)
        return
    uid = await WavesBind.get_uid_by_game(ev.user_id, ev.bot_id)
    if not uid:
        await bot.send(ERROR_CODE[WAVES_CODE_103], at_sender=True)
        return
    report = await collect(ev, uid, today)
    if report is None:
        await bot.send("过去 12 个月还没有可以总结的记录", at_sender=True)
        return
    image = await render_report(report)
    if not image:
        await bot.send("渲染失败", at_sender=True)
        return
    await bot.send(await convert_img(image))


@sv_annual_cover.on_regex(
    COVER,
    block=True,
    to_ai="""设置鸣潮年度总结的封面角色。

当用户说「设置年度总结角色 / 年终总结封面换成某角色」时调用，需绑定特征码。

Args:
    text: 五星角色名或别名，如 "达妮娅"；恢复自动选择填 "重置年度总结角色"。
""",
)
async def cmd_ww_annual_cover(bot: Bot, ev: Event) -> None:
    from plugins.XutheringWavesUID.XutheringWavesUID.utils.error_reply import ERROR_CODE, WAVES_CODE_103
    from plugins.XutheringWavesUID.XutheringWavesUID.utils.name_convert import char_id_to_char_name
    from plugins.XutheringWavesUID.XutheringWavesUID.utils.database.models import WavesBind
    from plugins.XutheringWavesUID.XutheringWavesUID.utils.resource.RESOURCE_PATH import RESOURCE_PATH

    verb, name = ev.regex_dict.get("verb"), ev.regex_dict.get("name", ev.text.strip())
    if not verb and not name:
        await cmd_ww_annual(bot, ev)
        return
    uid = await WavesBind.get_uid_by_game(ev.user_id, ev.bot_id)
    if not uid:
        await bot.send(ERROR_CODE[WAVES_CODE_103], at_sender=True)
        return
    auto = name in AUTO or verb in RESET
    role_id = 0 if auto else role_of(name)
    if not auto and role_id not in covers(RESOURCE_PATH):
        await bot.send(f"没有【{name}】的封面，请换一个五星角色", at_sender=True)
        return
    await asyncio.to_thread(set_cover, ev.bot_id, ev.user_id, uid, role_id)
    name = char_id_to_char_name(str(role_id))
    await bot.send(f"年度总结角色已设为【{name}】" if name else "年度总结角色已恢复自动选择", at_sender=True)


@scheduler.scheduled_job("cron", hour="0,12", minute=40)
async def archive_usage() -> None:
    await archive(date.today())
