# -*- coding: utf-8 -*-
"""恒生港股通中国央企红利(HSSCSOYT)人民币全收益 ÷ P50 中轨 比值策略。

数据口径：
- HSSCSOYT 港元全收益（恒生官网指数代码 12200.00，HSSCSOY TRI_Grs）日收盘；
- 按中证 931722 双币相对变化折算人民币：
  factor(t) = (931722CNY100(t) / 931722(t)) / 基准日比值，
  基准比值取 2022-10-01 之前最后一个可得收盘（2022-09-30）；
- close_cny(t) = close_hkd(t) × factor(t)，以 2022-10-01 为第 0 天按自然日计算。

交易规则与 dividendA_strategy 一致：固定轨道 · 三笔资金 · 两组信号 · 无均线，
复用 ratio_strategy_template.py 与 dividendA_strategy 的回测/区间文案。
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import akshare as ak
import pandas as pd
import requests

from dividendA_strategy import describe_dividend_a_zone, simulate_dividend_a
from ratio_strategy_template import (
    RatioStrategyConfig,
    fit_band_coefficients,
    get_daily_status_alerts,
    run,
)

BASE_DIR = Path(__file__).resolve().parent
HANG_SENG_CODE = "12200.00"        # HSSCSOYT (Hang Seng SCHK China Central SOEs High Dividend Yield TRI)
HANG_SENG_API = (
    "https://www.hsi.com.hk/api/wsit-hsi-ddoc-ea-public-website-proxy"
    "/v1/product-data/pub/indexes/metadata/v2"
)
CNY_INDEX = "931722CNY100"
HKD_INDEX = "931722"
BASE_DATE = "2022-10-01"


def fetch_hsscsoyt_hkd() -> pd.DataFrame:
    """从恒生指数官网获取 HSSCSOYT 港元全收益日收盘。"""
    resp = requests.get(
        HANG_SENG_API,
        params={"data": "valueHistoryPub", "language": "eng", "indexCodes": HANG_SENG_CODE},
        timeout=30,
    )
    resp.raise_for_status()
    history = resp.json()["data"][0]["valueHistory"]
    df = pd.DataFrame(history).rename(columns={"close": "hkd_close"})
    df["date"] = pd.to_datetime(df["date"])
    df["hkd_close"] = pd.to_numeric(df["hkd_close"], errors="coerce")
    return df[["date", "hkd_close"]].drop_duplicates("date").sort_values("date").reset_index(drop=True)


def fetch_dividend_h_cny(index_code: str, start_date: str, end_date: str) -> pd.DataFrame:
    """HSSCSOYT 港元全收益按中证 931722 双币相对变化折算为人民币全收益。"""
    hk = fetch_hsscsoyt_hkd()
    # 向前预留一段以覆盖基准日前的汇率锚点
    csi_start = min(start_date, "20220901")
    frames = [hk]
    for code in (HKD_INDEX, CNY_INDEX):
        df = ak.index_hist_csindex(symbol=code, start_date=csi_start, end_date=end_date)
        df["date"] = pd.to_datetime(df["日期"])
        frames.append(df[["date", "收盘"]].rename(columns={"收盘": code}))
    merged = frames[0]
    for df in frames[1:]:
        merged = merged.merge(df, on="date", how="inner")
    merged = merged.sort_values("date").reset_index(drop=True)
    merged = merged[(merged["hkd_close"] > 0) & (merged[HKD_INDEX] > 0) & (merged[CNY_INDEX] > 0)]
    merged["fx"] = merged[CNY_INDEX] / merged[HKD_INDEX]
    anchor = merged[merged["date"] <= pd.Timestamp(BASE_DATE)]
    if anchor.empty:
        raise RuntimeError("未找到 2022-10-01 之前的 931722 双币锚点数据")
    base_fx = float(anchor["fx"].iloc[-1])
    merged["close"] = merged["hkd_close"] * (merged["fx"] / base_fx)
    return merged[["date", "close"]].drop_duplicates("date").sort_values("date").reset_index(drop=True)


DIVIDEND_H_CONFIG = RatioStrategyConfig(
    name="恒生央企红利人民币",
    index_code="HSSCSOYT",
    base_date=BASE_DATE,
    regression_end="2026-12-23",
    slope=0.0006101576419090686,
    k_lower=7.858440325237528,
    k_mid=7.961231412643611,
    k_upper=8.05517426481856,
    ma_periods=(),
    low_ma_limit=1.01,
    high_ma_limit=0.99,
    custom_slot_names=("第一笔", "第二笔", "第三笔"),
    simulate_fn=simulate_dividend_a,
    zone_describer=describe_dividend_a_zone,
    rule_description=(
        "交易规则: 固定轨道 · 三笔资金 · 两组信号 · 无均线；\n"
        "  第一笔：三笔全空且收盘<=中轨买入；若仍持有其他分笔，须收盘<下轨才补；收盘>上轨卖出；\n"
        "  第二、三笔同步：收盘<=下轨×101% 一起买入，收盘>=上轨×99% 一起卖出；\n"
        "  单边费用 0.01%，空仓现金收益为零，无杠杆，每笔卖出资金仅用于该笔下次买入"
    ),
    output_dir=BASE_DIR / "dividendH_strategy_output",
    file_prefix="dividendH_strategy",
    title="恒生港股通中国央企红利(HSSCSOYT, 人民币全收益) ÷ P50 中轨",
    fetcher=fetch_dividend_h_cny,
)

# 需要监控的其他指数按同样格式追加到此处，例如：
# coeffs = fit_band_coefficients("H20xxx", "2022-10-01", "2026-12-23", fetcher=fetch_dividend_h_cny)
STRATEGIES = [DIVIDEND_H_CONFIG]


def get_latest_dividend_h_signals(today: date | None = None) -> list[str]:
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
