from datetime import date

from gsuid_core.sv import SV
from gsuid_core.aps import scheduler
from gsuid_core.bot import Bot
from gsuid_core.models import Event
from gsuid_core.utils.image.convert import convert_img

from .usage import archive
from .config import is_open
from .render import render_report
from .collect import collect

sv_annual = SV("年度总结", priority=5)


@sv_annual.on_command(
    ("年度总结", "年终总结", "年度總結", "年終總結"),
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


@scheduler.scheduled_job("cron", hour=0, minute=40)
async def archive_usage() -> None:
    await archive(date.today())
