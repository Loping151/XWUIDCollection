from datetime import date

from gsuid_core.data_store import get_res_path
from gsuid_core.utils.plugins_config.models import GSC, GsBoolConfig
from gsuid_core.utils.plugins_config.gs_config import StringConfig

CONFIG_PATH = get_res_path("XWUIDCollection") / "annual.json"
OPEN_MONTHS = (12, 1, 2, 3)

CONFIG_DEFAULT: dict[str, GSC] = {
    "AnnualAllYear": GsBoolConfig(
        "年度总结全年可用",
        "关闭时只在 12 月到次年 3 月可用，统计范围始终是过去 12 个月",
        False,
    ),
}

AnnualConfig = StringConfig("XWUIDCollectionAnnual", CONFIG_PATH, CONFIG_DEFAULT)


def is_open(today: date) -> bool:
    return today.month in OPEN_MONTHS or bool(AnnualConfig.get_config("AnnualAllYear").data)
