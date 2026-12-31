# -*- coding: utf-8 -*-
"""指数 ÷ P50 中轨 比值三档策略通用模板。

只需提供一条指数收盘序列和对应的回归系数（RatioStrategyConfig），即可完成：
  - 三轨点位与比值计算：band(t) = exp(k + slope * t)，t 为相对基日的自然日数
  - 三档独立资金回测（轨道仓 + 各均线档），单边费用、零现金收益、无杠杆
  - 比值图与净值副图（PNG / 交互式 HTML）、数据/成交/汇总输出
  - 最新交易日买卖信号提取（供 business.py 通知任务使用）

新指数接入步骤：
  1. 用 fit_band_coefficients(code, base_date, regression_end) 拟合该指数的 slope 与三个 k；
  2. 构造一个 RatioStrategyConfig 加入对应策略模块的 STRATEGIES；
  3. 如需监控通知，在 business.py 注册调用 get_daily_status_alerts 的任务。

若某策略的买卖规则与默认「轨道仓 + 均线穿越」不同，可在配置中注入
simulate_fn（自定义回测）、custom_slot_names（自定义分笔名）与
zone_describer（自定义区间文案），其余数据/出图/通知流程仍可复用。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Callable

import akshare as ak
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_OUTPUT_DIR = BASE_DIR / "game_strategy_output"

# 默认数据源函数签名: (index_code, start_date_yyyymmdd, end_date_yyyymmdd) -> DataFrame[date, close]
Fetcher = Callable[[str, str, str], pd.DataFrame]


@dataclass(frozen=True)
class RatioStrategyConfig:
    """一条指数比值策略的全部可配置参数。"""

    name: str                      # 指数简称，如 "游戏全收益"
    index_code: str                # 指数代码，如 "H20901"
    base_date: str                 # 第 0 天，如 "2019-01-02"
    slope: float                   # 对数线性回归共同斜率
    k_lower: float                 # 残差 P10 + 截距
    k_mid: float                   # 残差 P50 + 截距
    k_upper: float                 # 残差 P90 + 截距
    regression_end: str = ""       # 回归样本截止日（仅作记录，系数固定后不参与计算）
    ma_periods: tuple[int, ...] = (10, 20)
    fee_rate: float = 0.0001       # 单边 0.01%
    days_per_year: float = 365.2425
    initial_capital: float = 1.0
    low_ma_limit: float = 1.05     # 收盘 <= 下轨 × 105%
    high_ma_limit: float = 0.95    # 收盘 >= 上轨 × 95%
    output_dir: Path = DEFAULT_OUTPUT_DIR
    file_prefix: str = "game_strategy"
    title: str = ""
    fetcher: Fetcher | None = None  # 非中证指数数据源可自定义
    custom_slot_names: tuple[str, ...] = ()  # 非空时覆盖默认分笔名
    simulate_fn: Callable | None = None      # 自定义回测函数 (df, cfg) -> (result, trades)
    zone_describer: Callable | None = None   # 自定义区间文案 (row, cfg) -> str
    rule_description: str = ""               # 自定义汇总里的规则说明，非空时覆盖默认文案

    @property
    def slot_names(self) -> tuple[str, ...]:
        if self.custom_slot_names:
            return self.custom_slot_names
        return ("轨道仓",) + tuple(f"MA{p}" for p in self.ma_periods)

    @property
    def chart_title(self) -> str:
        return self.title or f"{self.name} ÷ P50 中轨 · {self.index_code} · 含分红再投资"

    @property
    def ratio_lower(self) -> float:
        return float(np.exp(self.k_lower - self.k_mid))

    @property
    def ratio_upper(self) -> float:
        return float(np.exp(self.k_upper - self.k_mid))


def fetch_csindex(index_code: str, start_date: str, end_date: str) -> pd.DataFrame:
    """从中证指数官网获取全收益指数日收盘价（含分红再投资）。"""
    df = ak.index_hist_csindex(symbol=index_code, start_date=start_date, end_date=end_date)
    df = df.rename(columns={"日期": "date", "收盘": "close"})
    df["date"] = pd.to_datetime(df["date"])
    df = df[["date", "close"]].drop_duplicates("date").sort_values("date").reset_index(drop=True)
    # 剔除官网偶发的 0/缺失收盘（如 H20184 的 2013-06-28），避免对数与净值计算异常
    df = df[df["close"].notna() & (df["close"] > 0)].reset_index(drop=True)
    return df


def fetch_index(cfg: RatioStrategyConfig, today: date | None = None) -> pd.DataFrame:
    """按配置拉取指数收盘序列，并截取到基日之后、today 之前。"""
    end_date = (today or date.today()).strftime("%Y%m%d")
    fetch = cfg.fetcher or fetch_csindex
    df = fetch(cfg.index_code, cfg.base_date.replace("-", ""), end_date)
    df["date"] = pd.to_datetime(df["date"])
    df = df[["date", "close"]].drop_duplicates("date").sort_values("date").reset_index(drop=True)
    df = df[df["close"].notna() & (df["close"] > 0)]
    df = df[df["date"] >= pd.Timestamp(cfg.base_date)].reset_index(drop=True)
    if df.empty:
        raise RuntimeError(f"未获取到 {cfg.index_code} 的历史收盘数据")
    return df


def fit_band_coefficients(
    index_code: str,
    base_date: str = "2019-01-02",
    regression_end: str = "2026-12-23",
    fetcher: Fetcher | None = None,
) -> dict:
    """按标准口径拟合新指数的对数线性回归系数：基日 + 每周最后可得收盘。"""
    fetch = fetcher or fetch_csindex
    df = fetch(index_code, base_date.replace("-", ""), regression_end.replace("-", ""))
    df["date"] = pd.to_datetime(df["date"])
    df = df[["date", "close"]].drop_duplicates("date").sort_values("date")
    base = pd.Timestamp(base_date)
    df = df[df["date"] <= pd.Timestamp(regression_end)]
    # 基日若无收盘（如休市日），取其之前最后一个可得收盘作锚点
    anchor = df[df["date"] <= base].tail(1)
    weekly = df[df["date"] > base].groupby(df["date"].dt.to_period("W")).tail(1)
    sample = pd.concat([anchor, weekly]).drop_duplicates("date").sort_values("date")
    x = (sample["date"] - base).dt.days.to_numpy(float)
    y = np.log(sample["close"].to_numpy(float))
    slope, intercept = np.polyfit(x, y, 1)
    p10, p50, p90 = np.percentile(y - (intercept + slope * x), [10, 50, 90])
    return {
        "index_code": index_code,
        "base_date": base_date,
        "regression_end": regression_end,
        "sample_count": len(sample),
        "slope": float(slope),
        "k_lower": float(intercept + p10),
        "k_mid": float(intercept + p50),
        "k_upper": float(intercept + p90),
    }


def add_bands_and_signals(df: pd.DataFrame, cfg: RatioStrategyConfig) -> pd.DataFrame:
    """计算三轨点位、比值、均线以及各档买卖信号。"""
    df = df.copy()
    df["t"] = (df["date"] - pd.Timestamp(cfg.base_date)).dt.days
    df["lower"] = np.exp(cfg.k_lower + cfg.slope * df["t"])
    df["mid"] = np.exp(cfg.k_mid + cfg.slope * df["t"])
    df["upper"] = np.exp(cfg.k_upper + cfg.slope * df["t"])
    df["ratio"] = df["close"] / df["mid"]

    for period in cfg.ma_periods:
        ma = df["close"].rolling(period, min_periods=period).mean()  # 含当日收盘
        prev_ma = ma.shift(1)
        prev_close = df["close"].shift(1)
        df[f"ma{period}"] = ma
        df[f"cross_up_{period}"] = (prev_close <= prev_ma) & (df["close"] > ma)
        df[f"cross_down_{period}"] = (prev_close >= prev_ma) & (df["close"] < ma)

    # 区域条件：轨道仓与均线档各自的触发区域
    df["low_band_zone"] = df["close"] < df["lower"]
    df["low_ma_zone"] = df["close"] <= df["lower"] * cfg.low_ma_limit
    df["high_band_zone"] = df["close"] > df["upper"]
    df["high_ma_zone"] = df["close"] >= df["upper"] * cfg.high_ma_limit
    return df


def simulate(df: pd.DataFrame, cfg: RatioStrategyConfig) -> tuple[pd.DataFrame, pd.DataFrame]:
    """按三档独立资金回测，返回每日净值序列与成交明细。"""
    slot_cash = {name: cfg.initial_capital / len(cfg.slot_names) for name in cfg.slot_names}
    slot_shares = {name: 0.0 for name in cfg.slot_names}
    trades: list[dict] = []
    navs: list[float] = []

    for row in df.itertuples(index=False):
        close = float(row.close)
        date_val = row.date

        # 各档信号独立判断，允许同日成交；低位只买、高位只卖
        actions: list[tuple[str, str]] = []
        if row.low_band_zone and slot_shares["轨道仓"] == 0 and slot_cash["轨道仓"] > 0:
            actions.append(("轨道仓", "买入"))
        elif row.high_band_zone and slot_shares["轨道仓"] > 0:
            actions.append(("轨道仓", "卖出"))

        for period in cfg.ma_periods:
            name = f"MA{period}"
            if row.low_ma_zone and getattr(row, f"cross_up_{period}") and slot_shares[name] == 0 and slot_cash[name] > 0:
                actions.append((name, "买入"))
            elif row.high_ma_zone and getattr(row, f"cross_down_{period}") and slot_shares[name] > 0:
                actions.append((name, "卖出"))

        for name, side in actions:
            if side == "买入":
                shares = slot_cash[name] * (1.0 - cfg.fee_rate) / close
                slot_shares[name] = shares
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

        nav = sum(slot_cash[name] + slot_shares[name] * close for name in cfg.slot_names)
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


def calc_metrics(result: pd.DataFrame, trades: pd.DataFrame, cfg: RatioStrategyConfig) -> dict:
    """按 days_per_year 天折算年化，最大回撤按每日收盘净值计算。"""
    days = int((result["date"].iloc[-1] - result["date"].iloc[0]).days)
    years = days / cfg.days_per_year
    nav_end = float(result["nav"].iloc[-1])
    bench_end = float(result["benchmark"].iloc[-1])
    return {
        "start_date": result["date"].iloc[0].date(),
        "end_date": result["date"].iloc[-1].date(),
        "days": days,
        "total_return": nav_end / cfg.initial_capital - 1.0,
        "annual_return": (nav_end / cfg.initial_capital) ** (1.0 / years) - 1.0 if years > 0 else 0.0,
        "max_drawdown": float(result["drawdown"].min()),
        "benchmark_total_return": bench_end / cfg.initial_capital - 1.0,
        "benchmark_annual_return": (bench_end / cfg.initial_capital) ** (1.0 / years) - 1.0 if years > 0 else 0.0,
        "benchmark_max_drawdown": float(result["benchmark_drawdown"].min()),
        "trade_count": len(trades),
        "trade_counts": trades.groupby(["slot", "side"]).size().to_dict(),
    }


def _marker_style(slot: str, slot_names: tuple[str, ...]) -> tuple[str, str]:
    """按档位返回 (matplotlib marker, plotly symbol)。"""
    styles = [("^", "triangle-up"), ("o", "circle"), ("D", "diamond"), ("s", "square"), ("v", "triangle-down")]
    idx = slot_names.index(slot)
    return styles[idx % len(styles)]


def make_charts(result: pd.DataFrame, trades: pd.DataFrame, cfg: RatioStrategyConfig) -> tuple[Path, Path]:
    """绘制比值主图（含三轨、买卖点）与净值副图，输出 PNG 和交互式 HTML。"""
    cfg.output_dir.mkdir(parents=True, exist_ok=True)
    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei"]
    plt.rcParams["axes.unicode_minus"] = False
    title = cfg.chart_title
    r_lower, r_upper = cfg.ratio_lower, cfg.ratio_upper

    # ---------- 静态图 matplotlib ----------
    fig, (ax1, ax2) = plt.subplots(
        2, 1, figsize=(16, 10), dpi=120, sharex=True, layout="constrained",
        gridspec_kw={"height_ratios": [3, 1.4], "hspace": 0.08},
    )
    ax1.axhspan(0, r_lower, color="#2ca02c", alpha=0.07, label="低位只买（< 下轨）")
    ax1.axhspan(r_lower, r_upper, color="#888888", alpha=0.06, label="中间不调仓")
    ax1.axhspan(r_upper, max(float(result["ratio"].max()), r_upper) * 1.05,
                color="#d62728", alpha=0.07, label="高位只卖（> 上轨）")
    ax1.plot(result["date"], result["ratio"], color="#1f77b4", lw=1.3,
             label=f"{cfg.name} ÷ P50 中轨")
    for y, style, text in [
        (r_lower, "--", f"P10 下轨 ({r_lower:.4f})"),
        (1.0, "-", "P50 中轨 (1.0000)"),
        (r_upper, "--", f"P90 上轨 ({r_upper:.4f})"),
        (r_lower * cfg.low_ma_limit, ":", f"下轨×{cfg.low_ma_limit * 100:g}% ({r_lower * cfg.low_ma_limit:.4f})"),
        (r_upper * cfg.high_ma_limit, ":", f"上轨×{cfg.high_ma_limit * 100:g}% ({r_upper * cfg.high_ma_limit:.4f})"),
    ]:
        color = "#2ca02c" if "下轨" in text else "#d62728" if "上轨" in text else "#555555"
        ax1.axhline(y, color=color, linestyle=style, linewidth=1.2, label=text)

    used_labels: set[tuple[str, str]] = set()
    for slot in cfg.slot_names:
        marker, _ = _marker_style(slot, cfg.slot_names)
        for side, color in (("买入", "#008800"), ("卖出", "#cc0000")):
            sub = trades[(trades["slot"] == slot) & (trades["side"] == side)]
            if sub.empty:
                continue
            label = f"{slot}{side}" if (slot, side) not in used_labels else None
            used_labels.add((slot, side))
            ax1.scatter(sub["date"], sub["ratio"], marker=marker, s=34, color=color,
                        edgecolors="white", linewidths=0.5, zorder=5, label=label)
    ax1.set_title(title, fontsize=14, pad=8)
    ax1.set_ylabel("比值（相对 P50 中轨）")
    ax1.grid(alpha=0.25)
    ax1.legend(loc="lower center", bbox_to_anchor=(0.5, 1.10), fontsize=8, ncol=4, frameon=False)

    ax2.plot(result["date"], result["nav"], color="#1f77b4", lw=1.4, label="策略净值（三档）")
    ax2.plot(result["date"], result["benchmark"], color="#ff7f0e", lw=1.2, alpha=0.8, label="基准：指数买入持有")
    ax2.set_ylabel("净值")
    ax2.grid(alpha=0.25)
    ax2.legend(loc="upper left", fontsize=9)
    fig.autofmt_xdate()
    png_path = cfg.output_dir / f"{cfg.file_prefix}_ratio.png"
    fig.savefig(png_path, dpi=150, bbox_inches="tight")
    plt.close(fig)

    # ---------- 交互式图 plotly ----------
    pfig = make_subplots(
        rows=2, cols=1, shared_xaxes=True, vertical_spacing=0.04,
        row_heights=[0.72, 0.28],
        subplot_titles=(title, "净值走势（策略 vs 指数买入持有）"),
    )
    pfig.add_hrect(y0=0, y1=r_lower, fillcolor="#2ca02c", opacity=0.07,
                   line_width=0, row=1, col=1)
    pfig.add_hrect(y0=r_lower, y1=r_upper, fillcolor="#888888", opacity=0.06,
                   line_width=0, row=1, col=1)
    pfig.add_hrect(y0=r_upper, y1=max(float(result["ratio"].max()), r_upper) * 1.05,
                   fillcolor="#d62728", opacity=0.07, line_width=0, row=1, col=1)
    pfig.add_trace(go.Scatter(x=result["date"], y=result["ratio"], mode="lines",
                              name=f"{cfg.name} ÷ P50 中轨", line=dict(color="#1f77b4", width=1.4)),
                   row=1, col=1)
    for y, dash, text in [
        (r_lower, "dash", f"P10 下轨 {r_lower:.4f}"),
        (1.0, "solid", "P50 中轨 1.0000"),
        (r_upper, "dash", f"P90 上轨 {r_upper:.4f}"),
        (r_lower * cfg.low_ma_limit, "dot", f"下轨×{cfg.low_ma_limit * 100:g}% {r_lower * cfg.low_ma_limit:.4f}"),
        (r_upper * cfg.high_ma_limit, "dot", f"上轨×{cfg.high_ma_limit * 100:g}% {r_upper * cfg.high_ma_limit:.4f}"),
    ]:
        color = "#2ca02c" if "下轨" in text else "#d62728" if "上轨" in text else "#555555"
        pfig.add_hline(y=y, line_dash=dash, line_color=color, line_width=1.2,
                       annotation_text=text, annotation_position="right", showlegend=False, row=1, col=1)

    for slot in cfg.slot_names:
        _, symbol = _marker_style(slot, cfg.slot_names)
        for side, color in (("买入", "#008800"), ("卖出", "#cc0000")):
            sub = trades[(trades["slot"] == slot) & (trades["side"] == side)]
            if sub.empty:
                continue
            pfig.add_trace(go.Scatter(
                x=sub["date"], y=sub["ratio"], mode="markers", name=f"{slot}{side}",
                marker=dict(symbol=symbol, size=8, color=color, line=dict(color="white", width=0.7)),
                customdata=np.column_stack([sub["close"], sub["nav"]]),
                hovertemplate="%{x|%Y-%m-%d}<br>比值 %{y:.4f}<br>收盘 %{customdata[0]:.2f}<br>净值 %{customdata[1]:.4f}<extra>" + slot + side + "</extra>",
            ), row=1, col=1)

    pfig.add_trace(go.Scatter(x=result["date"], y=result["nav"], mode="lines",
                              name="策略净值（三档）", line=dict(color="#1f77b4", width=1.5)),
                   row=2, col=1)
    pfig.add_trace(go.Scatter(x=result["date"], y=result["benchmark"], mode="lines",
                              name="基准：指数买入持有", line=dict(color="#ff7f0e", width=1.3)),
                   row=2, col=1)
    pfig.update_layout(
        title=title, hovermode="x unified", template="plotly_white", height=880,
        margin=dict(r=170, t=90),
        legend=dict(orientation="v", x=1.02, y=1.0, bgcolor="rgba(255,255,255,0)"),
        yaxis_title="比值（相对 P50 中轨）", yaxis2_title="净值",
    )
    html_path = cfg.output_dir / f"{cfg.file_prefix}_ratio.html"
    pfig.write_html(str(html_path), include_plotlyjs="cdn")
    return png_path, html_path


def get_latest_trades(cfg: RatioStrategyConfig, today: date | None = None) -> tuple[date, float, pd.DataFrame]:
    """返回最新收盘日期、最新比值，以及最新一日的成交明细（无成交为空表）。"""
    df = add_bands_and_signals(fetch_index(cfg, today), cfg)
    _, trades = (cfg.simulate_fn or simulate)(df, cfg)
    last_date = df["date"].iloc[-1].date()
    last_ratio = float(df["ratio"].iloc[-1])
    if trades.empty:
        return last_date, last_ratio, trades
    return last_date, last_ratio, trades[trades["date"] == df["date"].iloc[-1]].reset_index(drop=True)


def format_trade_alerts(
    cfg: RatioStrategyConfig,
    last_date: date,
    ratio: float,
    trades: pd.DataFrame,
) -> list[str]:
    """最新一日有成交时生成通知文本（去重由 .monitor_runs.json 统一负责）。"""
    if trades.empty:
        return []
    return [
        f"【{cfg.name}({cfg.index_code})】{row.side}信号：{row.slot}"
        f"（{last_date:%Y-%m-%d}，收盘 {row.close:.2f}，比值 {ratio:.4f}）"
        for row in trades.itertuples(index=False)
    ]


def _zone_description(row, cfg: RatioStrategyConfig) -> str:
    """按当日收盘与三轨的关系描述所处买卖区间。"""
    if row.low_band_zone:
        return "低位只买（收盘 < P10 下轨，可买轨道仓）"
    if row.high_band_zone:
        return "高位只卖（收盘 > P90 上轨，可卖轨道仓）"
    if row.low_ma_zone:
        return f"低位均线买区（下轨~下轨×{cfg.low_ma_limit * 100:g}%，上穿均线买入）"
    if row.high_ma_zone:
        return f"高位均线卖区（上轨×{cfg.high_ma_limit * 100:g}%~上轨，下穿均线卖出）"
    return "中间不调仓"


def get_daily_status_alerts(cfg: RatioStrategyConfig, today: date | None = None) -> list[str]:
    """每日推送比值与买卖区间；若触发成交则一并附上（去重由 .monitor_runs.json 统一负责）。"""
    df = add_bands_and_signals(fetch_index(cfg, today), cfg)
    _, trades = (cfg.simulate_fn or simulate)(df, cfg)
    row = df.iloc[-1]
    last_date = row["date"].date()
    ratio = float(row["ratio"])

    lines = [
        f"【{cfg.name}({cfg.index_code})】{last_date:%Y-%m-%d} \n比值 {ratio:.4f}",
        f"范围：[{cfg.ratio_lower:.4f}, {cfg.ratio_upper:.4f}]",
        #f"三轨比值：P10 {cfg.ratio_lower:.4f} / P50 1.0000 / P90 {cfg.ratio_upper:.4f}"
        #f"；均线触发线：买 ≤{cfg.ratio_lower * cfg.low_ma_limit:.4f}，卖 ≥{cfg.ratio_upper * cfg.high_ma_limit:.4f}",
        f"当前区间：{(cfg.zone_describer or _zone_description)(row, cfg)}",
    ]
    today_trades = trades[trades["date"] == row["date"]]
    if not today_trades.empty:
        detail = "；".join(f"{t.side}信号：{t.slot}" for t in today_trades.itertuples(index=False))
        lines.append(f"触发成交：{detail}")
    return ["\n".join(lines)]


def run(cfg: RatioStrategyConfig, today: date | None = None) -> dict:
    """执行一条策略的完整流程：拉数据 -> 回测 -> 出图 -> 写结果文件。"""
    cfg.output_dir.mkdir(parents=True, exist_ok=True)
    df = add_bands_and_signals(fetch_index(cfg, today), cfg)
    result, trades = (cfg.simulate_fn or simulate)(df, cfg)
    metrics = calc_metrics(result, trades, cfg)
    png_path, html_path = make_charts(result, trades, cfg)

    out_csv = cfg.output_dir / f"{cfg.file_prefix}_data.csv"
    result.to_csv(out_csv, index=False, encoding="utf-8-sig")
    trades_csv = cfg.output_dir / f"{cfg.file_prefix}_trades.csv"
    trades.to_csv(trades_csv, index=False, encoding="utf-8-sig")

    lines = [
        cfg.chart_title,
        f"回测区间: {metrics['start_date']} ~ {metrics['end_date']}（{metrics['days']} 自然日）",
        f"回归样本: 基日 {cfg.base_date} 及截至 {cfg.regression_end} 每周最后可得收盘，系数固定并按日期延伸",
        f"轨道: exp(k + {cfg.slope:.18f} × t)，k = {cfg.k_lower:.15f} / {cfg.k_mid:.15f} / {cfg.k_upper:.15f}",
        f"相对中轨比值: P10={cfg.ratio_lower:.6f}, P50=1.000000, P90={cfg.ratio_upper:.6f}",
        *(cfg.rule_description.splitlines() if cfg.rule_description else [
            f"交易规则: 三档等分（{' / '.join(cfg.slot_names)}）；低位只买、中间不调仓、高位只卖；",
            f"  收盘<下轨买轨道仓，收盘<=下轨×{cfg.low_ma_limit:g}且上穿 {'/'.join(f'MA{p}' for p in cfg.ma_periods)} 买对应空仓资金；",
            f"  收盘>上轨卖轨道仓，收盘>=上轨×{cfg.high_ma_limit:g}且下穿 {'/'.join(f'MA{p}' for p in cfg.ma_periods)} 卖对应持仓；",
            f"  单边费用 {cfg.fee_rate:.4%}，空仓现金收益为零，无杠杆，每笔卖出资金仅用于该档下次买入",
        ]),
        f"策略总收益: {metrics['total_return']:.2%}，年化（{cfg.days_per_year:g} 天）: {metrics['annual_return']:.2%}",
        f"策略最大回撤（每日收盘净值）: {metrics['max_drawdown']:.2%}",
        f"基准（指数买入持有）总收益: {metrics['benchmark_total_return']:.2%}，年化: {metrics['benchmark_annual_return']:.2%}，最大回撤: {metrics['benchmark_max_drawdown']:.2%}",
        f"成交笔数: {metrics['trade_count']}（{metrics['trade_counts']}）",
        f"最新收盘: {result['close'].iloc[-1]:.2f}，最新比值: {result['ratio'].iloc[-1]:.4f}，最新净值: {result['nav'].iloc[-1]:.4f}",
        f"输出文件: {png_path.name}, {html_path.name}, {out_csv.name}, {trades_csv.name}",
    ]
    summary = cfg.output_dir / f"{cfg.file_prefix}_summary.txt"
    summary.write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))
    return metrics
