# -*- coding: utf-8 -*-
"""双创50全收益(中证科创创业50全收益指数, 931643CNY01) ÷ P50 中轨 比值走势与三档独立交易策略。

通用流程复用 ratio_strategy_template.py；本文件只维护策略配置。
系数按同一口径拟合：以 2019-12-31 为第 0 天，取基日及截至 2026-12-23
每周最后可得收盘的对数作线性回归（359 点），三轨取残差 P10/P50/P90。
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

DB_CHUANG50_CONFIG = RatioStrategyConfig(
    name="双创50全收益",
    index_code="931643CNY01",
    base_date="2019-12-31",
    regression_end="2026-12-23",
    slope=5.826538380684857e-05,
    k_lower=6.902821844581719,
    k_mid=7.2077701616037375,
    k_upper=7.605775547902291,
    ma_periods=(10, 20),
    fee_rate=0.0001,
    days_per_year=365.2425,
    initial_capital=1.0,
    low_ma_limit=1.05,
    high_ma_limit=0.95,
    output_dir=BASE_DIR / "db_chuang50_strategy_output",
    file_prefix="db_chuang50_strategy",
    title="双创50全收益 ÷ P50 中轨 · 931643CNY01 · 含分红再投资",
)

# 需要监控的其他指数按同样格式追加到此处，例如：
# coeffs = fit_band_coefficients("931xxxCNY01", "2019-12-31", "2026-12-23")
# OTHER_CONFIG = RatioStrategyConfig(name="xx指数", index_code="931xxxCNY01",
#                                    file_prefix="other_strategy", **coeffs)
STRATEGIES = [DB_CHUANG50_CONFIG]


def get_latest_db_chuang50_signals(today: date | None = None) -> list[str]:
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
