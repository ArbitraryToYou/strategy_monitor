# -*- coding: utf-8 -*-
"""创业板指 / 中证红利 比值监控

- 比值 = 创业板指(399006) ÷ 中证红利(000922)，仅共同收盘日计算；
- 历史数据源优先腾讯财经（qt.gtimg.cn / web.ifzq.gtimg.cn），新浪历史兜底；
- 阈值为 THRESHOLD_HIGH / THRESHOLD_LOW（环境变量，默认上限 0.7、下限 0.3）；
- 每日照例推送比值、两指数点位与当前阈值区间，不做状态翻转去重。
"""

from __future__ import annotations

import os
from datetime import date
from pathlib import Path
from typing import Optional

import matplotlib.pyplot as plt
import pandas as pd
import plotly.graph_objects as go
import requests

BASE_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = BASE_DIR / "chuang_dividend_ratio_output"

GY_NAME, GY_CODE, GY_SECID, GY_TC = "创业板指", "399006", "0.399006", "sz399006"
HL_NAME, HL_CODE, HL_SECID, HL_TC = "中证红利", "000922", "1.000922", "sh000922"
RATIO_DECIMALS = 4

def _env_float(key: str, default: Optional[float] = None) -> Optional[float]:
    val = os.environ.get(key)
    return float(val) if val not in (None, "") else default


# 与 work/.env.example 同名；未设置时默认上限 0.7、下限 0.3（显式留空可关闭）
THRESHOLD_HIGH: Optional[float] = _env_float("THRESHOLD_HIGH", 0.7)
THRESHOLD_LOW: Optional[float] = _env_float("THRESHOLD_LOW", 0.3)

_TENCENT_REALTIME = "https://qt.gtimg.cn/q="
_TENCENT_KLINE = "https://web.ifzq.gtimg.cn/appstock/app/kline/kline"
_SINA_KLINE = ("https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/"
               "CN_MarketData.getKLineData")
_HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
            "Referer": "https://finance.sina.com.cn/"}


def _tencent_code(secid: str) -> str:
    market, code = secid.split(".")
    return ("sh" if market == "1" else "sz") + code


def _fetch_tencent_history(tc: str) -> list[tuple[str, float]]:
    resp = requests.get(_TENCENT_KLINE, params={"param": f"{tc},day,,,2000"}, timeout=15)
    resp.raise_for_status()
    node = (resp.json().get("data") or {}).get(tc) or {}
    rows = node.get("day") or node.get("qfqday") or []
    return [(str(r[0]), float(r[2])) for r in rows
            if len(r) > 2 and r[0] and r[2] not in (None, "")]


def _fetch_sina_history(secid: str) -> list[tuple[str, float]]:
    sc = _tencent_code(secid)
    resp = requests.get(_SINA_KLINE,
                        params={"symbol": sc, "scale": "240", "ma": "no", "datalen": "4000"},
                        headers=_HEADERS, timeout=15)
    resp.raise_for_status()
    return [(str(r["day"]), float(r["close"])) for r in (resp.json() or [])
            if r.get("day") and r.get("close") not in (None, "")]


def fetch_history_dated(secid: str, code: str, name: str) -> list[tuple[str, float]]:
    """按 work 的数据源顺序拉取带日期的历史收盘：腾讯主、新浪兜底。"""
    last_err = None
    for fetch in (lambda: _fetch_tencent_history(_tencent_code(secid)),
                  lambda: _fetch_sina_history(secid)):
        try:
            rows = fetch()
            if rows:
                return rows
        except Exception as e:
            last_err = e
    raise RuntimeError(f"获取 {name}({code}) 历史收盘失败: {last_err}")


def fetch_ratio_df(today: date | None = None) -> pd.DataFrame:
    """仅保留两者共同收盘日，计算 创业板指 / 中证红利 比值。"""
    gy = pd.DataFrame(fetch_history_dated(GY_SECID, GY_CODE, GY_NAME), columns=["date", "gy_close"])
    hl = pd.DataFrame(fetch_history_dated(HL_SECID, HL_CODE, HL_NAME), columns=["date", "hl_close"])
    for df in (gy, hl):
        df["date"] = pd.to_datetime(df["date"])
    df = pd.merge(gy, hl, on="date", how="inner").sort_values("date").reset_index(drop=True)
    df = df[(df["gy_close"] > 0) & (df["hl_close"] > 0)]
    if today is not None:
        df = df[df["date"] <= pd.Timestamp(today)]
    if df.empty:
        raise RuntimeError("创业板指与中证红利无共同收盘日数据")
    df["ratio"] = df["gy_close"] / df["hl_close"]
    return df.reset_index(drop=True)


def side_of(ratio: float, high: Optional[float] = THRESHOLD_HIGH,
            low: Optional[float] = THRESHOLD_LOW) -> str:
    """按 work 的阈值口径返回 high / low / none（>= 上限、<= 下限）。"""
    if high is not None and ratio >= high:
        return "high"
    if low is not None and ratio <= low:
        return "low"
    return "none"


def describe_zone(side: str) -> str:
    return {"high": "高于上限（突破区）", "low": "低于下限（突破区）",
            "none": "正常区间"}[side]


def get_daily_chuang_dividend_alerts(today: date | None = None) -> list[str]:
    """每日照例推送比值、两指数点位与当前阈值区间。"""
    df = fetch_ratio_df(today)
    row = df.iloc[-1]
    ratio = float(row["ratio"])
    side = side_of(ratio)
    th_text = (f"上限 {THRESHOLD_HIGH} / 下限 {THRESHOLD_LOW}"
               if THRESHOLD_HIGH is not None or THRESHOLD_LOW is not None else "未设置")
    lines = [
        f"【创业板指/中证红利】{row['date']:%Y-%m-%d} \n比值 {ratio:.{RATIO_DECIMALS}f}"
        f"（创业板指 {row['gy_close']:.2f}，中证红利 {row['hl_close']:.2f}）",
        f"阈值：{th_text}",
        f"当前区间：{describe_zone(side)}",
    ]
    return ["\n".join(lines)]


def make_charts(df: pd.DataFrame) -> tuple[Path, Path]:
    """绘制比值走势与阈值线（PNG + 交互式 HTML）。"""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei"]
    plt.rcParams["axes.unicode_minus"] = False
    title = "创业板指 / 中证红利 比值走势"

    fig, ax = plt.subplots(figsize=(15, 7), dpi=120, layout="constrained")
    ax.plot(df["date"], df["ratio"], color="#1f77b4", lw=1.3, label="创业板指 ÷ 中证红利")
    if THRESHOLD_HIGH is not None:
        ax.axhline(THRESHOLD_HIGH, color="#d62728", linestyle="--", linewidth=1.2, label=f"上限 {THRESHOLD_HIGH}")
    if THRESHOLD_LOW is not None:
        ax.axhline(THRESHOLD_LOW, color="#2ca02c", linestyle="--", linewidth=1.2, label=f"下限 {THRESHOLD_LOW}")
    ax.set_title(title, fontsize=14)
    ax.set_ylabel("比值")
    ax.grid(alpha=0.25)
    ax.legend(loc="upper left")
    fig.autofmt_xdate()
    png_path = OUTPUT_DIR / "chuang_dividend_ratio.png"
    fig.savefig(png_path, dpi=150, bbox_inches="tight")
    plt.close(fig)

    pfig = go.Figure()
    pfig.add_trace(go.Scatter(x=df["date"], y=df["ratio"], mode="lines",
                              name="创业板指 ÷ 中证红利", line=dict(color="#1f77b4", width=1.4)))
    if THRESHOLD_HIGH is not None:
        pfig.add_hline(y=THRESHOLD_HIGH, line_dash="dash", line_color="#d62728",
                       annotation_text=f"上限 {THRESHOLD_HIGH}", annotation_position="right")
    if THRESHOLD_LOW is not None:
        pfig.add_hline(y=THRESHOLD_LOW, line_dash="dash", line_color="#2ca02c",
                       annotation_text=f"下限 {THRESHOLD_LOW}", annotation_position="right")
    pfig.update_layout(title=title, hovermode="x unified", template="plotly_white",
                       height=600, yaxis_title="比值")
    html_path = OUTPUT_DIR / "chuang_dividend_ratio.html"
    pfig.write_html(str(html_path), include_plotlyjs="cdn")
    return png_path, html_path


def main() -> None:
    df = fetch_ratio_df()
    png_path, html_path = make_charts(df)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    out_csv = OUTPUT_DIR / "chuang_dividend_ratio_data.csv"
    df.to_csv(out_csv, index=False, encoding="utf-8-sig")
    last = df.iloc[-1]
    lines = [
        "创业板指 / 中证红利 比值监控",
        f"共同收盘日区间: {df['date'].min():%Y-%m-%d} ~ {df['date'].max():%Y-%m-%d}（{len(df)} 日）",
        f"阈值: 上限 {THRESHOLD_HIGH} / 下限 {THRESHOLD_LOW}（环境变量 THRESHOLD_HIGH / THRESHOLD_LOW）",
        f"最新比值: {last['ratio']:.{RATIO_DECIMALS}f}（创业板指 {last['gy_close']:.2f}，中证红利 {last['hl_close']:.2f}）",
        f"当前区间: {describe_zone(side_of(float(last['ratio'])))}",
        f"输出文件: {png_path.name}, {html_path.name}, {out_csv.name}",
    ]
    (OUTPUT_DIR / "chuang_dividend_ratio_summary.txt").write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
