# -*- coding: utf-8 -*-
"""红利低波全收益(H20269) ÷ P50 中轨 比值走势与固定轨道三笔策略。

固定轨道 · 三笔资金 · 两组信号 · 无均线：
- 第一笔看中轨：三笔全空时收盘不高于中轨买回；若仍持有其他分笔，须收盘低于下轨才补；
  收盘严格高于上轨时卖出第一笔。
- 第二、三笔同步：收盘不高于下轨的 101% 时一起买入，达到上轨的 99% 时一起卖出，无需均线确认。

除 simulate_dividend_a 与区间文案外，数据、三轨、出图、汇总与每日推送均复用
ratio_strategy_template.py。
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd

from ratio_strategy_template import (
    RatioStrategyConfig,
    fit_band_coefficients,
    get_daily_status_alerts,
    run,
)

BASE_DIR = Path(__file__).resolve().parent


def simulate_dividend_a(df: pd.DataFrame, cfg: RatioStrategyConfig) -> tuple[pd.DataFrame, pd.DataFrame]:
    """两组信号固定轨道回测：第一笔看中轨，第二、三笔同步看 101%/99%。"""
    first, second, third = cfg.slot_names
    slots = (first, second, third)
    slot_cash = {name: cfg.initial_capital / len(slots) for name in slots}
    slot_shares = {name: 0.0 for name in slots}
    trades: list[dict] = []
    navs: list[float] = []

    for row in df.itertuples(index=False):
        close = float(row.close)
        date_val = row.date
        all_empty = all(slot_shares[name] == 0 for name in slots)
        others_held = slot_shares[second] > 0 or slot_shares[third] > 0

        actions: list[tuple[str, str]] = []
        # 第一笔：看中轨；全空时 <= 中轨买回，其余分笔仍持有则须 < 下轨才补；> 上轨卖出
        if slot_shares[first] == 0 and slot_cash[first] > 0:
            if (all_empty and close <= row.mid) or (others_held and close < row.lower):
                actions.append((first, "买入"))
        elif slot_shares[first] > 0 and close > row.upper:
            actions.append((first, "卖出"))

        # 第二、三笔同步：<= 下轨×101% 一起买入，>= 上轨×99% 一起卖出，无需均线
        if (close <= row.lower * cfg.low_ma_limit and slot_shares[second] == 0
                and slot_shares[third] == 0 and slot_cash[second] > 0 and slot_cash[third] > 0):
            actions.extend([(second, "买入"), (third, "买入")])
        elif (close >= row.upper * cfg.high_ma_limit
              and slot_shares[second] > 0 and slot_shares[third] > 0):
            actions.extend([(second, "卖出"), (third, "卖出")])

        for name, side in actions:
            if side == "买入":
                slot_shares[name] = slot_cash[name] * (1.0 - cfg.fee_rate) / close
                slot_cash[name] = 0.0
            else:
                slot_cash[name] = slot_shares[name] * close * (1.0 - cfg.fee_rate)
                slot_shares[name] = 0.0
            trades.append({
                "date": date_val,
                "slot": name,
                "side": side,
                "close": close,
                "ratio": float(row.ratio),
                "nav": 0.0,  # 下方按当日收盘净值回填
            })

        nav = sum(slot_cash[name] + slot_shares[name] * close for name in slots)
        navs.append(nav)
        for trade in trades:
            if trade["date"] == date_val and trade["nav"] == 0.0:
                trade["nav"] = nav

    result = df.copy()
    result["nav"] = navs
    result["drawdown"] = result["nav"] / result["nav"].cummax() - 1.0
    result["benchmark"] = cfg.initial_capital * (1.0 - cfg.fee_rate) * result["close"] / float(df["close"].iloc[0])
    result["benchmark_drawdown"] = result["benchmark"] / result["benchmark"].cummax() - 1.0
    trades_df = pd.DataFrame(trades, columns=["date", "slot", "side", "close", "ratio", "nav"])
    return result, trades_df


def describe_dividend_a_zone(row, cfg: RatioStrategyConfig) -> str:
    """红利低波 A 的买卖区间文案（两组信号、无均线）。"""
    if row.close > row.upper:
        return "高位只卖（>上轨：卖第一笔；≥上轨×99%：卖第二、三笔）"
    if row.close >= row.upper * cfg.high_ma_limit:
        return f"高位卖区（≥上轨×{cfg.high_ma_limit * 100:g}%，卖第二、三笔）"
    if row.close < row.lower:
        return "低位只买（<下轨：第一笔可补，第二、三笔买入）"
    if row.close <= row.lower * cfg.low_ma_limit:
        return f"低位买区（≤下轨×{cfg.low_ma_limit * 100:g}%，买第二、三笔）"
    if row.close <= row.mid:
        return "中轨下方（≤中轨：三笔全空时买第一笔）"
    return "中间不调仓"


DIVIDEND_A_CONFIG = RatioStrategyConfig(
    name="红利低波全收益",
    index_code="H20269",
    base_date="2019-01-02",
    regression_end="2026-12-23",
    slope=0.0002884040799055094,
    k_lower=9.266410385857169,
    k_mid=9.329947835811634,
    k_upper=9.381176576708375,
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
    output_dir=BASE_DIR / "dividendA_strategy_output",
    file_prefix="dividendA_strategy",
    title="红利低波全收益 ÷ P50 中轨 · H20269 · 含分红再投资",
)

# 需要监控的其他指数按同样格式追加到此处，例如：
# coeffs = fit_band_coefficients("H20xxx", "2019-01-02", "2026-12-23")
# OTHER_CONFIG = RatioStrategyConfig(name="xx指数", index_code="H20xxx",
#                                    file_prefix="other_strategy", **coeffs)
STRATEGIES = [DIVIDEND_A_CONFIG]


def get_latest_dividend_a_signals(today: date | None = None) -> list[str]:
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
