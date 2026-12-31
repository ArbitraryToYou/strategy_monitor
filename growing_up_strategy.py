# -*- coding: utf-8 -*-
"""国证成长100全收益指数(480080) ÷ P50 中轨 比值走势与三档独立交易策略。

通用流程复用 ratio_strategy_template.py；本文件只维护国证指数数据源与策略配置。
系数按同一口径拟合：以 2012-12-31 为第 0 天，取基日及截至 2026-12-23
每周最后可得收盘的对数作线性回归（718 点），三轨取残差 P10/P50/P90。
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import akshare as ak
import pandas as pd

from ratio_strategy_template import (
    RatioStrategyConfig,
    fit_band_coefficients,
    get_daily_status_alerts,
    run,
)

BASE_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = BASE_DIR / "growing_up_strategy_output"


def fetch_cni(index_code: str, start_date: str, end_date: str) -> pd.DataFrame:
    """从国证指数官网获取全收益指数日收盘价（含分红再投资）。"""
    df = ak.index_hist_cni(symbol=index_code, start_date=start_date, end_date=end_date)
    df = df.rename(columns={"日期": "date", "收盘价": "close"})
    df["date"] = pd.to_datetime(df["date"])
    return df[["date", "close"]].drop_duplicates("date").sort_values("date").reset_index(drop=True)


GROWING_UP_CONFIG = RatioStrategyConfig(
    name="国证成长100全收益",
    index_code="480080",
    base_date="2012-12-31",
    regression_end="2026-12-23",
    slope=0.000422708704178,
    k_lower=6.881730431644755,
    k_mid=7.137376438599268,
    k_upper=7.5019218216228065,
    ma_periods=(10, 20),
    fee_rate=0.0001,
    days_per_year=365.2425,
    initial_capital=1.0,
    low_ma_limit=1.05,
    high_ma_limit=0.95,
    output_dir=OUTPUT_DIR,
    file_prefix="growing_up_strategy",
    title="国证成长100全收益 ÷ P50 中轨 · 480080 · 含分红再投资",
    fetcher=fetch_cni,
)

# 需要监控的其他国证指数按同样格式追加到此处，例如：
# coeffs = fit_band_coefficients("48xxxx", "2012-12-31", "2026-12-23", fetcher=fetch_cni)
# OTHER_CONFIG = RatioStrategyConfig(name="xx指数", index_code="48xxxx", fetcher=fetch_cni,
#                                    file_prefix="other_strategy", **coeffs)
STRATEGIES = [GROWING_UP_CONFIG]


def get_latest_growing_up_signals(today: date | None = None) -> list[str]:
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
