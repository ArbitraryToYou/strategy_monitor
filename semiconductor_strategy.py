# -*- coding: utf-8 -*-
"""中证全指半导体产品与设备全收益指数(H20184) ÷ P50 中轨 比值走势与三档独立交易策略。

通用流程复用 ratio_strategy_template.py；本文件只维护策略配置。
系数按同一口径拟合：以 2004-12-31 为第 0 天，取基日及截至 2026-12-23
每周最后可得收盘的对数作线性回归（剔除官网 2013-06-28 收盘为 0 的异常记录，1121 点），
三轨取残差 P10/P50/P90。
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

from ratio_strategy_template import (
    RatioStrategyConfig,
    fit_band_coefficients,
    get_daily_status_alerts,
    run,
)

BASE_DIR = Path(__file__).resolve().parent

SEMICONDUCTOR_CONFIG = RatioStrategyConfig(
    name="半导体全收益",
    index_code="H20184",
    base_date="2004-12-31",
    regression_end="2026-12-23",
    slope=0.0002664986553061492,
    k_lower=6.566650382323427,
    k_mid=6.951945480993863,
    k_upper=7.458794934611722,
    ma_periods=(10, 20),
    fee_rate=0.0001,
    days_per_year=365.2425,
    initial_capital=1.0,
    low_ma_limit=1.05,
    high_ma_limit=0.95,
    output_dir=BASE_DIR / "semiconductor_strategy_output",
    file_prefix="semiconductor_strategy",
    title="中证全指半导体产品与设备全收益(H20184) ÷ P50 中轨 · 含分红再投资",
)

# 需要监控的其他指数按同样格式追加到此处，例如：
# coeffs = fit_band_coefficients("H20xxx", "2004-12-31", "2026-12-23")
# OTHER_CONFIG = RatioStrategyConfig(name="xx指数", index_code="H20xxx",
#                                    file_prefix="other_strategy", **coeffs)
STRATEGIES = [SEMICONDUCTOR_CONFIG]


def get_latest_semiconductor_signals(today: date | None = None) -> list[str]:
    """返回每日比值与买卖区间通知；触发成交时一并附上。"""
    alerts: list[str] = []
    for cfg in STRATEGIES:
        alerts.extend(get_daily_status_alerts(cfg, today))
    return alerts


def main() -> None:
    for cfg in STRATEGIES:
        run(cfg)


if __name__ == "__main__":
    main()
