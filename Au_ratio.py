# -*- coding: utf-8 -*-
"""黄金股全收益(931238CNY210)与上海金Au99.99比值走势分析。

数据来源：
- 中证指数官网（通过 AKShare index_hist_csindex）：931238CNY210 全收益指数日收盘价（起点 2014-12-31=1000）
- 上海黄金交易所官网：Au99.99（2014-2016 旧合约名 Au9999）日收盘价
  - 2014-12-31 ~ 2016-12-18：上金所每月行情历史表
  - 2016-12-19 起：AKShare spot_hist_sge（上金所日行情接口）
"""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path

import akshare as ak
import matplotlib.pyplot as plt
import pandas as pd
import plotly.graph_objects as go
import requests
from bs4 import BeautifulSoup

BASE_DIR = Path(__file__).resolve().parent
INDEX_CODE = "931238CNY210"
START_DATE = "2014-12-31"
BUY_LINE = 0.86
SELL_LINE = 1.0
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
SGE_MONTH_LIST_URL = "https://www.sge.com.cn/sjzx/myhq?p={page}"
SGE_MONTH_DETAIL_URL = "https://www.sge.com.cn/sjzx/myhq/{article_id}"


def fetch_index_931238() -> pd.DataFrame:
    """从中证指数官网获取931238CNY210全收益指数历史收盘价。"""
    df = ak.index_hist_csindex(symbol=INDEX_CODE, start_date="20141231", end_date=date.today().strftime("%Y%m%d"))
    df = df.rename(columns={"日期": "date", "收盘": "index_close", "成交量": "volume"})
    df["date"] = pd.to_datetime(df["date"])
    # 保留基日，其余剔除无成交的非交易日（如2015-01-01）
    df = df[(df["date"] == pd.Timestamp(START_DATE)) | (df["volume"] > 0)]
    return df[["date", "index_close"]].drop_duplicates("date").sort_values("date").reset_index(drop=True)


def fetch_sge_month_article_map() -> dict[str, str]:
    """抓取上金所每月行情列表，返回 'YYYY年M月' -> 文章ID。"""
    article_map: dict[str, str] = {}
    for page in range(1, 9):
        html = requests.get(SGE_MONTH_LIST_URL.format(page=page), headers=HEADERS, timeout=30).text
        soup = BeautifulSoup(html, "html.parser")
        for a in soup.find_all("a", href=True):
            m = re.search(r"(\d{4}年\d{1,2}月)", a.get_text(" ", strip=True))
            art = re.search(r"/sjzx/myhq/(\d+)", a["href"])
            if m and art:
                article_map[m.group(1)] = art.group(1)
    return article_map


def parse_sge_month(article_id: str) -> pd.DataFrame:
    """解析一个月行情详情表，提取Au9999（即Au99.99）收盘价。"""
    html = requests.get(SGE_MONTH_DETAIL_URL.format(article_id=article_id), headers=HEADERS, timeout=30).text
    soup = BeautifulSoup(html, "html.parser")
    table = soup.find("table")
    if table is None:
        return pd.DataFrame(columns=["date", "gold_close"])

    records = []
    current_date = None
    for tr in table.find_all("tr"):
        cells = [td.get_text(" ", strip=True) for td in tr.find_all("td")]
        if not cells:
            continue
        # 含日期的单元格使用 rowspan，日期只出现在每个交易日的首行
        if re.fullmatch(r"\d{8}", cells[0]):
            current_date = cells[0]
            cells = cells[1:]
        if not cells:
            continue
        contract = cells[0]
        if contract not in ("Au9999", "Au99.99"):
            continue
        if current_date is None or len(cells) < 5:
            continue
        close = pd.to_numeric(cells[4].replace(",", ""), errors="coerce")
        if pd.notna(close):
            records.append({"date": pd.to_datetime(current_date, format="%Y%m%d"), "gold_close": close})
    return pd.DataFrame(records)


def fetch_gold_au9999() -> pd.DataFrame:
    """拼接上金所历史月报与日行情接口，得到完整Au99.99收盘价序列。"""
    article_map = fetch_sge_month_article_map()
    frames = []
    for year in range(2014, 2017):
        for month in range(1, 13):
            if year == 2014 and month < 12:
                continue
            key = f"{year}年{month}月"
            if key not in article_map:
                raise RuntimeError(f"未找到上金所历史月报: {key}")
            frames.append(parse_sge_month(article_map[key]))

    daily = ak.spot_hist_sge(symbol="Au99.99")
    daily = daily.rename(columns={"date": "date", "close": "gold_close"})
    daily["date"] = pd.to_datetime(daily["date"])
    frames.append(daily[["date", "gold_close"]])

    gold = pd.concat(frames, ignore_index=True)
    gold["date"] = pd.to_datetime(gold["date"])
    gold = gold[gold["date"] >= pd.Timestamp(START_DATE)]
    gold = gold.groupby("date", as_index=False)["gold_close"].median()
    return gold.sort_values("date").reset_index(drop=True)


def build_ratio_df() -> pd.DataFrame:
    """获取指数与黄金收盘价，计算归一化后的比值序列（基日 START_DATE = 1）。"""
    index_df = fetch_index_931238()
    gold_df = fetch_gold_au9999()
    merged = pd.merge(index_df, gold_df, on="date", how="inner").sort_values("date").reset_index(drop=True)
    base_gold = float(merged.loc[merged["date"] == pd.Timestamp(START_DATE), "gold_close"].iloc[0])
    base_index = float(merged.loc[merged["date"] == pd.Timestamp(START_DATE), "index_close"].iloc[0])
    merged["index_norm"] = merged["index_close"] / base_index
    merged["gold_norm"] = merged["gold_close"] / base_gold
    merged["ratio"] = merged["index_norm"] / merged["gold_norm"]
    return merged


def get_latest_ratio() -> tuple[date, float]:
    """返回最新交易日的日期与黄金股全收益/上海金比值。"""
    df = build_ratio_df()
    last = df.iloc[-1]
    return last["date"].date(), float(last["ratio"])


def make_charts(df: pd.DataFrame):
    q20, q50, q80 = df["ratio"].quantile([0.2, 0.5, 0.8]).tolist()
    quantiles = {"20%": q20, "50%": q50, "80%": q80}
    last_date = df["date"].iloc[-1]
    last_ratio = float(df["ratio"].iloc[-1])
    signal = "买入" if last_ratio < BUY_LINE else "卖出" if last_ratio > SELL_LINE else "持有"
    latest_text = f"最近一日：{last_date:%Y-%m-%d}\n比值：{last_ratio:.4f}\n信号：{signal}"

    # 静态图（matplotlib）
    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei"]
    plt.rcParams["axes.unicode_minus"] = False
    fig, ax = plt.subplots(figsize=(15, 8), dpi=120)
    ax.axhspan(BUY_LINE, SELL_LINE, color="#2ca02c", alpha=0.08, label="持有区（0.86~1.00）")
    ax.plot(df["date"], df["ratio"], color="#1f77b4", lw=1.4, label="黄金股全收益÷黄金 比值")
    ax.axhline(BUY_LINE, color="#2ca02c", linestyle="--", linewidth=1.5,
               label="买入线 0.86（比值<0.86 买入黄金股）")
    ax.axhline(SELL_LINE, color="#d62728", linestyle="--", linewidth=1.5,
               label="卖出线 1.00（比值>1 卖出黄金股）")
    ax.text(df["date"].iloc[int(len(df) * 0.02)], BUY_LINE + 0.012,
            "买入线 0.86：比值<0.86 买入黄金股", color="#2ca02c", fontsize=9, va="bottom")
    ax.text(df["date"].iloc[int(len(df) * 0.02)], SELL_LINE + 0.012,
            "卖出线 1.00：比值>1 卖出黄金股", color="#d62728", fontsize=9, va="bottom")
    ax.text(0.98, 0.96, latest_text, transform=ax.transAxes, ha="right", va="top", fontsize=10,
            bbox=dict(boxstyle="round,pad=0.4", facecolor="white", edgecolor="gray", alpha=0.9))
    ax.set_title("黄金股全收益(931238CNY210) ÷ 上海金(Au99.99) 比值走势（2014-12-31 = 1）")
    ax.set_ylabel("比值（归一化）")
    ax.grid(alpha=0.25)
    ax.legend(loc="upper left")
    fig.autofmt_xdate()
    fig.tight_layout()
    png_path = BASE_DIR / "黄金股与黄金比值走势.png"
    fig.savefig(png_path, dpi=150, bbox_inches="tight")
    plt.close(fig)

    # 交互式图（plotly）
    pfig = go.Figure()
    pfig.add_hrect(y0=BUY_LINE, y1=SELL_LINE, fillcolor="#2ca02c", opacity=0.07,
                   line_width=0, annotation_text="持有区（0.86~1.00）", annotation_position="bottom left")
    pfig.add_trace(go.Scatter(x=df["date"], y=df["ratio"], mode="lines",
                              name="黄金股全收益÷黄金 比值", line=dict(color="#1f77b4", width=1.5)))
    pfig.add_hline(y=BUY_LINE, line_dash="dash", line_color="#2ca02c",
                   annotation_text="买入线 0.86：比值<0.86 买入黄金股", annotation_position="bottom right")
    pfig.add_hline(y=SELL_LINE, line_dash="dash", line_color="#d62728",
                   annotation_text="卖出线 1.00：比值>1 卖出黄金股", annotation_position="top right")
    pfig.add_annotation(xref="paper", yref="paper", x=0.98, y=0.95, showarrow=False,
                        text=latest_text.replace("\n", "<br>"), align="right", valign="top",
                        bgcolor="rgba(255,255,255,0.9)", bordercolor="gray", borderwidth=1)
    pfig.update_layout(title="黄金股全收益(931238CNY210) ÷ 上海金(Au99.99) 比值走势（2014-12-31 = 1）",
                      xaxis_title="日期", yaxis_title="比值（归一化）", hovermode="x unified",
                      template="plotly_white", height=650)
    html_path = BASE_DIR / "黄金股与黄金比值走势.html"
    pfig.write_html(str(html_path), include_plotlyjs="cdn")
    return quantiles, png_path, html_path


def main() -> None:
    merged = build_ratio_df()
    base_gold = float(merged.loc[merged["date"] == pd.Timestamp(START_DATE), "gold_close"].iloc[0])
    base_index = float(merged.loc[merged["date"] == pd.Timestamp(START_DATE), "index_close"].iloc[0])

    quantiles, png_path, html_path = make_charts(merged)

    out_csv = BASE_DIR / "ratio_data.csv"
    merged.to_csv(out_csv, index=False, encoding="utf-8-sig")

    summary = BASE_DIR / "ratio_summary.txt"
    lines = [
        f"分析区间: {merged['date'].min().date()} ~ {merged['date'].max().date()}",
        f"基日: {START_DATE}，指数基点: {base_index:.2f}，Au99.99基准价: {base_gold:.2f} 元/克",
        f"交易日数: {len(merged)}",
        f"策略阈值: 买入线 {BUY_LINE:.2f}（比值<{BUY_LINE:.2f} 买入黄金股），卖出线 {SELL_LINE:.2f}（比值>{SELL_LINE:.2f} 卖出黄金股），{BUY_LINE:.2f}~{SELL_LINE:.2f} 为持有区",
        f"最新比值: {merged['ratio'].iloc[-1]:.4f}（{'买入' if merged['ratio'].iloc[-1] < BUY_LINE else '卖出' if merged['ratio'].iloc[-1] > SELL_LINE else '持有'}信号）",
        "分位值（仅统计参考，图中不显示）:",
        f"  20%: {quantiles['20%']:.4f}",
        f"  50%: {quantiles['50%']:.4f}",
        f"  80%: {quantiles['80%']:.4f}",
        "数据来源: 中证指数官网(931238CNY210全收益指数)、上海黄金交易所官网(Au99.99/Au9999)",
        f"输出文件: {png_path.name}, {html_path.name}, {out_csv.name}",
    ]
    summary.write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
