# -*- coding: utf-8 -*-
"""
业务监控任务
每个任务是一个函数: func(today: date) -> list[str]
返回需要推送的告警文本列表(空表示本轮无触发)。
在 TASKS 中注册任务名称与触发方式(二选一):
  - "schedule": "HH:MM" -> 每天该时刻触发一次
  - "interval": 分钟数   -> 每隔 N 分钟触发一次
"""

from datetime import date


# ============================================================
# 业务: 每日 09:10 黄金股全收益÷沪金99.99比值买卖提示
# ============================================================
def task_au_ratio_change(today: date) -> list:
    # 延迟导入: Au_ratio 依赖 akshare/matplotlib/plotly 等较重模块
    from Au_ratio import get_latest_ratio, BUY_LINE, SELL_LINE

    ratio_date, ratio = get_latest_ratio()
    signal = "继续持有"
    if ratio < BUY_LINE:
        signal = "买入"
    elif ratio > SELL_LINE:
        signal = "卖出"
    return [
        f"【黄金股全收益(931238)】{ratio_date} \n比值：{ratio:.4f} ",
        f"范围：[{BUY_LINE:g}, {SELL_LINE:g}]",
        f"当前区间：{signal}",
        ]


# ============================================================
# 业务: 每日收盘后推送比值与买卖区间，触发买卖时一并提醒
#   信号基于日收盘、MA10/MA20 穿越与三轨区域，必须逐日检查（周频会漏信号）
# ============================================================
def task_game_strategy_change(today: date) -> list:
    # 延迟导入: 依赖 akshare/matplotlib/plotly 等较重模块
    from game_strategy import get_latest_game_signals

    return get_latest_game_signals(today)


def task_growing_up_strategy_change(today: date) -> list:
    # 延迟导入: 国证成长100全收益÷P50中轨，信号基于日收盘
    from growing_up_strategy import get_latest_growing_up_signals

    return get_latest_growing_up_signals(today)


def task_semiconductor_strategy_change(today: date) -> list:
    # 延迟导入: 中证全指半导体产品与设备全收益÷P50中轨，信号基于日收盘
    from semiconductor_strategy import get_latest_semiconductor_signals

    return get_latest_semiconductor_signals(today)


def task_db_chuang50_strategy_change(today: date) -> list:
    # 延迟导入: 双创50全收益÷P50中轨，信号基于日收盘
    from db_chuang50_strategy import get_latest_db_chuang50_signals

    return get_latest_db_chuang50_signals(today)


def task_dividendA_strategy_change(today: date) -> list:
    # 延迟导入: 红利低波全收益÷P50中轨，固定轨道三笔两组信号、无均线
    from dividendA_strategy import get_latest_dividend_a_signals

    return get_latest_dividend_a_signals(today)


def task_dividendH_strategy_change(today: date) -> list:
    # 延迟导入: 恒生港股通中国央企红利(人民币全收益)÷P50中轨，固定轨道三笔两组信号
    from dividendH_strategy import get_latest_dividend_h_signals

    return get_latest_dividend_h_signals(today)


def task_metal_ratio_change(today: date) -> list:
    # 延迟导入: 有色全收益/沪铜主连比值，仅共同收盘日生成信号
    from Metal_ratio import get_daily_metal_alerts

    return get_daily_metal_alerts(today)


def task_chuang_dividend_ratio_change(today: date) -> list:
    # 延迟导入: 创业板指/中证红利比值（提取自 work 目录），阈值状态翻转提醒
    from chuang_dividend_ratio import get_daily_chuang_dividend_alerts

    return get_daily_chuang_dividend_alerts(today)


# ============================================================
# 任务注册表
# ============================================================
TASKS = [
    # 以下为策略
    {
        # 每日 08:50 检查黄金股全收益÷沪金99.99比值
        "name": "Au_ratio_change",
        "schedule": "08:50",
        "func": task_au_ratio_change,
    },
    {
        # 每日 08:50 收盘后推送游戏全收益÷P50中轨比值与买卖区间，触发买卖一并提醒
        "name": "game_strategy_change",
        "schedule": "08:50",
        "func": task_game_strategy_change,
    },
    {
        # 每日 08:50 推送半导体全收益÷P50中轨比值与买卖区间，触发买卖一并提醒
        "name": "semiconductor_strategy_change",
        "schedule": "08:50",
        "func": task_semiconductor_strategy_change,
    },
    {
        # 每日 08:50 推送双创50全收益÷P50中轨比值与买卖区间，触发买卖一并提醒
        "name": "db_chuang50_strategy_change",
        "schedule": "08:50",
        "func": task_db_chuang50_strategy_change,
    },
    {
        # 每日 08:50 推送红利低波全收益÷P50中轨比值与买卖区间，触发买卖一并提醒
        "name": "dividendA_strategy_change",
        "schedule": "08:50",
        "func": task_dividendA_strategy_change,
    },
    {
        # 每日 08:50 推送恒生央企红利(人民币全收益)÷P50中轨比值与买卖区间，触发买卖一并提醒
        "name": "dividendH_strategy_change",
        "schedule": "08:50",
        "func": task_dividendH_strategy_change,
    },
    {
        # 每日 08:50 推送有色全收益/沪铜主连比值与买卖区间，触发买卖一并提醒
        "name": "metal_ratio_change",
        "schedule": "08:50",
        "func": task_metal_ratio_change,
    },
    {
        # 每日 08:50 收盘后推送国证成长100全收益÷P50中轨比值与买卖区间，触发买卖一并提醒
        "name": "growing_up_strategy_change",
        "schedule": "08:50",
        "func": task_growing_up_strategy_change,
    },
    {
        # 每日 08:50 推送创业板指/中证红利比值与阈值区间
        "name": "chuang_dividend_ratio_change",
        "schedule": "08:50",
        "func": task_chuang_dividend_ratio_change,
    },
    # 后续业务在此追加, 例如:
    # {"name": "biz3", "schedule": "15:00", "func": task_biz3},
]
