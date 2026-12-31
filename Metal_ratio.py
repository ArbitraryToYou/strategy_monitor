# -*- coding: utf-8 -*-
"""有色全收益 / 沪铜主连 比值策略（H00819 / CU0 · 含分红再投资）。

数据来源：
- 中证指数官网（AKShare index_hist_csindex）：H00819 中证申万有色金属全收益指数日收盘
- 新浪期货（AKShare futures_main_sina）：CU0 沪铜主连日收盘
仅共同收盘日生成信号；基日 2010-01-29 归一化比值 = 1。

交易规则：
- 空仓时比值 < 0.85 满仓买入；满仓时比值 > 1.35 全部卖出；
- 等于门槛或处于两线之间均维持原仓；单边费用 0.01%，空仓现金收益为零，无杠杆。
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import akshare as ak
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

BASE_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = BASE_DIR / "metal_ratio_output"
INDEX_CODE = "H00819"
FUTURES_SYMBOL = "CU0"
BASE_DATE = "2010-01-29"
BUY_LINE = 0.85
SELL_LINE = 1.35
FEE_RATE = 0.0001
DAYS_PER_YEAR = 365.2425
INITIAL_CAPITAL = 1.0
TITLE = "有色全收益 / 沪铜主连 · H00819 / CU0 · 含分红再投资"


def fetch_ratio_df(today: date | None = None) -> pd.DataFrame:
    """拉取两路收盘价，仅保留共同收盘日，计算以 2010-01-29 = 1 的比值。"""
    end_date = (today or date.today()).strftime("%Y%m%d")
    idx = ak.index_hist_csindex(symbol=INDEX_CODE, start_date=BASE_DATE.replace("-", ""), end_date=end_date)
    idx = idx.rename(columns={"日期": "date", "收盘": "index_close"})[["date", "index_close"]]
    idx["date"] = pd.to_datetime(idx["date"])
    cu = ak.futures_main_sina(symbol=FUTURES_SYMBOL)
    cu = cu.rename(columns={"日期": "date", "收盘价": "cu_close"})[["date", "cu_close"]]
    cu["date"] = pd.to_datetime(cu["date"])

    df = pd.merge(idx, cu, on="date", how="inner").sort_values("date").reset_index(drop=True)
    df = df[(df["index_close"] > 0) & (df["cu_close"] > 0)].reset_index(drop=True)
    df = df[df["date"] >= pd.Timestamp(BASE_DATE)].reset_index(drop=True)
    base = df[df["date"] == pd.Timestamp(BASE_DATE)]
    if base.empty:
        raise RuntimeError(f"共同收盘日中缺少基日 {BASE_DATE} 的数据")
    base_index = float(base["index_close"].iloc[0])
    base_cu = float(base["cu_close"].iloc[0])
    df["ratio"] = (df["index_close"] / base_index) / (df["cu_close"] / base_cu)
    return df


def simulate(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """空仓 <0.85 满仓买、满仓 >1.35 全卖，等于门槛或区间内维持原仓。"""
    cash = INITIAL_CAPITAL
    shares = 0.0
    trades: list[dict] = []
    navs: list[float] = []

    for row in df.itertuples(index=False):
        close = float(row.index_close)
        ratio = float(row.ratio)
        side = None
        if shares == 0 and ratio < BUY_LINE:
            shares = cash * (1.0 - FEE_RATE) / close
            cash = 0.0
            side = "买入"
        elif shares > 0 and ratio > SELL_LINE:
            cash = shares * close * (1.0 - FEE_RATE)
            shares = 0.0
            side = "卖出"
        if side:
            trades.append({
                "date": row.date,
                "side": side,
                "ratio": ratio,
                "index_close": close,
                "cu_close": float(row.cu_close),
                "nav": 0.0,
            })
        nav = cash + shares * close
        navs.append(nav)
        for trade in trades:
            if trade["date"] == row.date and trade["nav"] == 0.0:
                trade["nav"] = nav

    result = df.copy()
    result["nav"] = navs
    result["drawdown"] = result["nav"] / result["nav"].cummax() - 1.0
    result["benchmark"] = INITIAL_CAPITAL * (1.0 - FEE_RATE) * result["index_close"] / float(df["index_close"].iloc[0])
    result["benchmark_drawdown"] = result["benchmark"] / result["benchmark"].cummax() - 1.0
    return result, pd.DataFrame(trades, columns=["date", "side", "ratio", "index_close", "cu_close", "nav"])


def calc_metrics(result: pd.DataFrame, trades: pd.DataFrame) -> dict:
    """按 365.2425 天折算年化，最大回撤按每日收盘净值计算。"""
    days = int((result["date"].iloc[-1] - result["date"].iloc[0]).days)
    years = days / DAYS_PER_YEAR
    nav_end = float(result["nav"].iloc[-1])
    bench_end = float(result["benchmark"].iloc[-1])
    return {
        "start_date": result["date"].iloc[0].date(),
        "end_date": result["date"].iloc[-1].date(),
        "days": days,
        "total_return": nav_end / INITIAL_CAPITAL - 1.0,
        "annual_return": (nav_end / INITIAL_CAPITAL) ** (1.0 / years) - 1.0 if years > 0 else 0.0,
        "max_drawdown": float(result["drawdown"].min()),
        "benchmark_total_return": bench_end / INITIAL_CAPITAL - 1.0,
        "benchmark_annual_return": (bench_end / INITIAL_CAPITAL) ** (1.0 / years) - 1.0 if years > 0 else 0.0,
        "benchmark_max_drawdown": float(result["benchmark_drawdown"].min()),
        "trade_count": len(trades),
        "trade_counts": trades.groupby("side").size().to_dict(),
    }


def describe_zone(ratio: float) -> str:
    if ratio < BUY_LINE:
        return "低位买入区（<0.85：空仓满仓买入）"
    if ratio > SELL_LINE:
        return "高位卖出区（>1.35：满仓全部卖出）"
    return "持有区（维持原仓）"


def get_daily_metal_alerts(today: date | None = None) -> list[str]:
    """每日推送比值与买卖区间，当日触发买卖则一并附上（去重由 .monitor_runs.json 负责）。"""
    df = fetch_ratio_df(today)
    _, trades = simulate(df)
    row = df.iloc[-1]
    ratio = float(row["ratio"])
    lines = [
        f"【有色全收益比值({INDEX_CODE})】{row['date']:%Y-%m-%d} \n比值 {ratio:.4f}"
        #f"（指数 {row['index_close']:.2f}，沪铜 {row['cu_close']:.2f}）",
        f"范围：[{BUY_LINE:.4f}, {SELL_LINE:.4f}]",
        f"当前区间：{describe_zone(ratio)}",
    ]
    today_trades = trades[trades["date"] == row["date"]]
    if not today_trades.empty:
        detail = "；".join(f"{t.side}信号：{'满仓买入' if t.side == '买入' else '全部卖出'}" for t in today_trades.itertuples(index=False))
        lines.append(f"触发成交：{detail}")
    return ["\n".join(lines)]


def make_charts(result: pd.DataFrame, trades: pd.DataFrame) -> tuple[Path, Path]:
    """绘制比值图（含 0.85 / 1.35 买卖线与成交点）与净值副图。"""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei"]
    plt.rcParams["axes.unicode_minus"] = False

    fig, (ax1, ax2) = plt.subplots(
        2, 1, figsize=(16, 10), dpi=120, sharex=True, layout="constrained",
        gridspec_kw={"height_ratios": [3, 1.4], "hspace": 0.08},
    )
    ymax = max(float(result["ratio"].max()), SELL_LINE) * 1.05
    ax1.axhspan(0, BUY_LINE, color="#2ca02c", alpha=0.07, label="低位买入区（<0.85）")
    ax1.axhspan(BUY_LINE, SELL_LINE, color="#888888", alpha=0.06, label="持有区（0.85~1.35）")
    ax1.axhspan(SELL_LINE, ymax, color="#d62728", alpha=0.07, label="高位卖出区（>1.35）")
    ax1.plot(result["date"], result["ratio"], color="#1f77b4", lw=1.3, label="有色全收益 ÷ 沪铜主连")
    ax1.axhline(BUY_LINE, color="#2ca02c", linestyle="--", linewidth=1.2, label="买入线 0.85")
    ax1.axhline(SELL_LINE, color="#d62728", linestyle="--", linewidth=1.2, label="卖出线 1.35")
    for side, color in (("买入", "#008800"), ("卖出", "#cc0000")):
        sub = trades[trades["side"] == side]
        if sub.empty:
            continue
        ax1.scatter(sub["date"], sub["ratio"], marker="^" if side == "买入" else "v",
                    s=40, color=color, edgecolors="white", linewidths=0.5, zorder=5, label=f"{side}信号")
    ax1.set_title(TITLE, fontsize=14, pad=8)
    ax1.set_ylabel("比值（2010-01-29 = 1）")
    ax1.grid(alpha=0.25)
    ax1.legend(loc="lower center", bbox_to_anchor=(0.5, 1.10), fontsize=8, ncol=4, frameon=False)

    ax2.plot(result["date"], result["nav"], color="#1f77b4", lw=1.4, label="策略净值")
    ax2.plot(result["date"], result["benchmark"], color="#ff7f0e", lw=1.2, alpha=0.8, label="基准：有色全收益买入持有")
    ax2.set_ylabel("净值")
    ax2.grid(alpha=0.25)
    ax2.legend(loc="upper left", fontsize=9)
    fig.autofmt_xdate()
    png_path = OUTPUT_DIR / "metal_ratio.png"
    fig.savefig(png_path, dpi=150, bbox_inches="tight")
    plt.close(fig)

    pfig = make_subplots(
        rows=2, cols=1, shared_xaxes=True, vertical_spacing=0.04,
        row_heights=[0.72, 0.28], subplot_titles=(TITLE, "净值走势"),
    )
    pfig.add_hrect(y0=0, y1=BUY_LINE, fillcolor="#2ca02c", opacity=0.07, line_width=0, row=1, col=1)
    pfig.add_hrect(y0=BUY_LINE, y1=SELL_LINE, fillcolor="#888888", opacity=0.06, line_width=0, row=1, col=1)
    pfig.add_hrect(y0=SELL_LINE, y1=ymax, fillcolor="#d62728", opacity=0.07, line_width=0, row=1, col=1)
    pfig.add_trace(go.Scatter(x=result["date"], y=result["ratio"], mode="lines",
                              name="有色全收益 ÷ 沪铜主连", line=dict(color="#1f77b4", width=1.4)), row=1, col=1)
    for y, color, text in [(BUY_LINE, "#2ca02c", "买入线 0.85"), (SELL_LINE, "#d62728", "卖出线 1.35")]:
        pfig.add_hline(y=y, line_dash="dash", line_color=color, line_width=1.2,
                       annotation_text=text, annotation_position="right", showlegend=False, row=1, col=1)
    for side, color in (("买入", "#008800"), ("卖出", "#cc0000")):
        sub = trades[trades["side"] == side]
        if sub.empty:
            continue
        pfig.add_trace(go.Scatter(
            x=sub["date"], y=sub["ratio"], mode="markers", name=f"{side}信号",
            marker=dict(symbol="triangle-up" if side == "买入" else "triangle-down",
                        size=9, color=color, line=dict(color="white", width=0.7)),
            customdata=np.column_stack([sub["index_close"], sub["cu_close"]]),
            hovertemplate="%{x|%Y-%m-%d}<br>比值 %{y:.4f}<br>指数 %{customdata[0]:.2f}<br>沪铜 %{customdata[1]:.2f}<extra>" + side + "</extra>",
        ), row=1, col=1)
    pfig.add_trace(go.Scatter(x=result["date"], y=result["nav"], mode="lines",
                              name="策略净值", line=dict(color="#1f77b4", width=1.5)), row=2, col=1)
    pfig.add_trace(go.Scatter(x=result["date"], y=result["benchmark"], mode="lines",
                              name="基准：有色全收益买入持有", line=dict(color="#ff7f0e", width=1.3)), row=2, col=1)
    pfig.update_layout(
        title=TITLE, hovermode="x unified", template="plotly_white", height=880,
        margin=dict(r=170, t=90),
        legend=dict(orientation="v", x=1.02, y=1.0, bgcolor="rgba(255,255,255,0)"),
        yaxis_title="比值（2010-01-29 = 1）", yaxis2_title="净值",
    )
    html_path = OUTPUT_DIR / "metal_ratio.html"
    pfig.write_html(str(html_path), include_plotlyjs="cdn")
    return png_path, html_path


def main() -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    df = fetch_ratio_df()
    base = df[df["date"] == pd.Timestamp(BASE_DATE)].iloc[0]
    result, trades = simulate(df)
    metrics = calc_metrics(result, trades)
    png_path, html_path = make_charts(result, trades)

    out_csv = OUTPUT_DIR / "metal_ratio_data.csv"
    result.to_csv(out_csv, index=False, encoding="utf-8-sig")
    trades_csv = OUTPUT_DIR / "metal_ratio_trades.csv"
    trades.to_csv(trades_csv, index=False, encoding="utf-8-sig")

    lines = [
        TITLE,
        f"回测区间: {metrics['start_date']} ~ {metrics['end_date']}（{metrics['days']} 自然日，仅共同收盘日）",
        f"基日: {BASE_DATE} = 1（H00819 {base['index_close']:.2f}，CU0 {base['cu_close']:.2f}）",
        f"策略: 空仓时比值<{BUY_LINE:g} 满仓买入，满仓时比值>{SELL_LINE:g} 全部卖出；等于门槛或两线之间维持原仓",
        f"单边费用 {FEE_RATE:.4%}，空仓现金收益为零，无杠杆",
        f"策略总收益: {metrics['total_return']:.2%}，年化（{DAYS_PER_YEAR:g} 天）: {metrics['annual_return']:.2%}",
        f"策略最大回撤（每日收盘净值）: {metrics['max_drawdown']:.2%}",
        f"基准（有色全收益买入持有）总收益: {metrics['benchmark_total_return']:.2%}，年化: {metrics['benchmark_annual_return']:.2%}，最大回撤: {metrics['benchmark_max_drawdown']:.2%}",
        f"成交笔数: {metrics['trade_count']}（{metrics['trade_counts']}）",
        f"最新比值: {result['ratio'].iloc[-1]:.4f}，当前区间: {describe_zone(float(result['ratio'].iloc[-1]))}",
        f"输出文件: {png_path.name}, {html_path.name}, {out_csv.name}, {trades_csv.name}",
    ]
    (OUTPUT_DIR / "metal_ratio_summary.txt").write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
