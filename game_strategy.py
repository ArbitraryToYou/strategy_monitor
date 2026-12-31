# -*- coding: utf-8 -*-
"""中证动漫游戏全收益指数(H20901) ÷ P50 中轨 比值走势与三档独立交易策略。

通用流程已抽离到 ratio_strategy_template.py；本文件只维护策略配置。
新增监控指数：用 fit_band_coefficients(code, base_date, regression_end) 拟合系数，
再往 STRATEGIES 里追加一条 RatioStrategyConfig 即可（出图与通知自动生效）。
"""

from __future__ import annotations

from datetime import date

from ratio_strategy_template import (
    RatioStrategyConfig,
    fit_band_coefficients,
    get_daily_status_alerts,
    run,
)

# 中证动漫游戏全收益指数(H20901)，含分红再投资
# 系数来自基日 2019-01-02 及截至 2026-12-23 每周最后可得收盘的对数线性回归（残差 P10/P50/P90）
GAME_CONFIG = RatioStrategyConfig(
    name="游戏全收益",
    index_code="H20901",
    base_date="2019-01-02",
    regression_end="2026-12-23",
    slope=0.000018996341671029565,
    k_lower=7.141069400007139,
    k_mid=7.42919777398428,
    k_upper=7.713694695237986,
    ma_periods=(10, 20),
    fee_rate=0.0001,
    days_per_year=365.2425,
    initial_capital=1.0,
    low_ma_limit=1.05,
    high_ma_limit=0.95,
    file_prefix="game_strategy",
    title="游戏全收益 ÷ P50 中轨 · H20901 · 含分红再投资",
)

# 需要监控的其他指数按同样格式追加到此处，例如：
# coeffs = fit_band_coefficients("H30xxx", base_date="2019-01-02", regression_end="2026-12-23")
# OTHER_CONFIG = RatioStrategyConfig(name="xx指数", index_code="H30xxx", **coeffs, file_prefix="other_strategy")
STRATEGIES = [GAME_CONFIG]


def get_latest_game_signals(today: date | None = None) -> list[str]:
    """返回每日比值、三轨与买卖区间通知；触发成交时一并附上。"""
    alerts: list[str] = []
    for cfg in STRATEGIES:
        alerts.extend(get_daily_status_alerts(cfg, today))
    return alerts


def main() -> None:
    for cfg in STRATEGIES:
        run(cfg)


if __name__ == "__main__":
    main()
