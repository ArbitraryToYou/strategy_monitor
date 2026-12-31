# -*- coding: utf-8 -*-
"""
监控主程序(常驻服务, 每日定时执行)
- 程序一直运行, 每隔 SCHEDULER_TICK 秒检查一次
- 对每个任务: 到达其配置的 schedule(HH:MM) 且当日尚未执行过, 则执行并推送
- 用 .monitor_runs.json 记录当日已执行任务, 进程重启也不会重复执行同一天任务
- 若服务在触发时刻之后才启动, 会立即补跑一次(按当天去重)
- 仅在 A 股交易日执行任务(周末/节假日休市跳过)

新增业务: 在 business.py 的 TASKS 注册, 设定 schedule(HH:MM) 即可。
"""

import os
import json
import time
import logging
from datetime import datetime, date

from config import SCHEDULER_TICK, WECOM_COOLDOWN
from notify import push_text
from business import TASKS

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
)
logger = logging.getLogger("strategy_monitor")

RUN_STATE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".monitor_runs.json")
TRADE_DAYS_CACHE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".trade_days.json")
HOLIDAYS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "market_holidays.json")

# 企业微信 text 消息内容最大字节数(超出需拆分)
WECOM_TEXT_LIMIT = 2048

# 进程内去重: text -> 上次推送时间戳(单次运行内避免重复推送)
_sent = {}

# A 股交易日历缓存: 年份 -> 该年交易日集合
# 成功拉取后 24h 内不再重复拉取; 失败后 1h 才重试
_trade_days_by_year = {}
_last_calendar_fetch_at = 0.0
_last_calendar_error_at = 0.0
_CALENDAR_SUCCESS_TTL = 24 * 3600
_CALENDAR_RETRY_SECONDS = 3600
# 随代码维护的本地休市日表(周一~周五但股市休市), akshare 异常时兜底
_local_holidays = None


def _load_trade_days_cache():
    global _trade_days_by_year
    if _trade_days_by_year or not os.path.exists(TRADE_DAYS_CACHE_FILE):
        return
    try:
        with open(TRADE_DAYS_CACHE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        for year, dates in data.items():
            _trade_days_by_year[int(year)] = {date.fromisoformat(s) for s in dates}
    except Exception:
        logger.debug("交易日历缓存读取失败", exc_info=True)


def _save_trade_days_cache():
    try:
        data = {str(y): sorted(d.isoformat() for d in days)
                for y, days in _trade_days_by_year.items()}
        with open(TRADE_DAYS_CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
    except Exception:
        logger.debug("交易日历缓存写入失败", exc_info=True)


def _fetch_trade_days():
    """从 AKShare(新浪 A 股交易日历)拉取全部交易日并按年份缓存。"""
    global _last_calendar_fetch_at
    import akshare as ak  # 延迟导入: 无 akshare 时不影响其他逻辑
    # akshare 1.20+ 改名为 calendar_trade_date_hist_sina, 兼容旧名
    fetch = getattr(ak, "calendar_trade_date_hist_sina", None) or getattr(ak, "tool_trade_date_hist_sina")
    df = fetch()
    by_year = {}
    for raw in df["trade_date"]:
        d = date.fromisoformat(str(raw)[:10])
        by_year.setdefault(d.year, set()).add(d)
    _trade_days_by_year.update(by_year)
    _last_calendar_fetch_at = time.time()
    _save_trade_days_cache()


def _load_local_holidays() -> set:
    """加载本地休市日表 market_holidays.json(仅含周一~周五的休市日)。"""
    global _local_holidays
    if _local_holidays is None:
        try:
            with open(HOLIDAYS_FILE, "r", encoding="utf-8") as f:
                _local_holidays = {date.fromisoformat(s) for s in json.load(f)}
        except Exception:
            logger.exception("本地休市日历读取失败")
            _local_holidays = set()
    return _local_holidays


def is_trading_day(d: date) -> bool:
    """判断是否为 A 股交易日: 周末直接否, 节假日以交易日历为准。

    优先使用 AKShare 交易日历(带 .trade_days.json 缓存); 拉取失败或缓存中
    缺少该年时, 改用随代码维护的 market_holidays.json 本地休市日表。
    若本地表也未覆盖该年, 则按工作日判断, 避免监控完全停摆(周末仍跳过)。
    """
    global _last_calendar_error_at
    if d.weekday() >= 5:  # 5=周六, 6=周日
        return False
    _load_trade_days_cache()
    if d.year not in _trade_days_by_year:
        now = time.time()
        ttl_ok = now - _last_calendar_fetch_at >= _CALENDAR_SUCCESS_TTL
        retry_ok = now - _last_calendar_error_at >= _CALENDAR_RETRY_SECONDS
        if ttl_ok and retry_ok:
            try:
                _fetch_trade_days()
            except Exception:
                _last_calendar_error_at = now
                logger.warning("获取 A 股交易日历失败, 改用本地休市日历", exc_info=True)
    days = _trade_days_by_year.get(d.year)
    if days is not None:
        return d in days
    return d not in _load_local_holidays()


def _load_runs():
    if os.path.exists(RUN_STATE_FILE):
        try:
            with open(RUN_STATE_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {}


def _save_runs(state):
    try:
        with open(RUN_STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def push(text: str) -> None:
    now = time.time()
    if text in _sent and now - _sent[text] < WECOM_COOLDOWN:
        logger.debug("跳过(冷却中): %s", text[:50])
        return
    resp = push_text(text)
    if resp is False:
        logger.error("企业微信推送失败: %s", text)
    else:
        _sent[text] = now
        logger.info("已推送告警: %s", text[:60])


def _chunk_text(text: str, limit: int = WECOM_TEXT_LIMIT) -> list:
    """按行切分, 尽量合并到单条消息; 超出字节上限则拆成多条。

    正常情况返回单元素列表(一条消息搞定); 仅当内容超长才拆分。
    """
    if len(text.encode("utf-8")) <= limit:
        return [text]
    chunks, cur = [], ""
    for line in text.split("\n"):
        # 单行本身就超长(极端情况), 直接单独成条
        if len(line.encode("utf-8")) > limit:
            if cur:
                chunks.append(cur)
                cur = ""
            chunks.append(line)
            continue
        add = (cur + "\n" + line) if cur else line
        if len(add.encode("utf-8")) > limit:
            chunks.append(cur)
            cur = line
        else:
            cur = add
    if cur:
        chunks.append(cur)
    return chunks


def run_task(task: dict, today: date) -> bool:
    """执行单个任务, 成功返回 True, 异常返回 False(供调度器决定是否当日重试)。"""
    try:
        alerts = task["func"](today)
        if not alerts:
            return True
        # 同一任务本轮结果合并为一条(超长再拆分)消息推送
        text = "\n".join(alerts)
        for chunk in _chunk_text(text):
            push(chunk)
        return True
    except Exception:
        logger.exception("任务 %s 执行异常", task["name"])
        try:
            push(f"{task['name']}任务异常，请检查问题")
        except Exception:
            logger.exception("发送任务异常告警失败")
        return False


def scheduler_loop():
    runs = _load_runs()
    skipped_day = None
    while True:
        try:
            today = date.today()
            now = datetime.now()
            if not is_trading_day(today):
                if skipped_day != today:
                    logger.info("今日 %s 非 A 股交易日, 跳过所有任务", today)
                    skipped_day = today
                continue
            skipped_day = None
            for task in TASKS:
                hh, mm = map(int, task["schedule"].split(":"))
                due = (now.hour, now.minute) >= (hh, mm)
                if due and runs.get(task["name"]) != today.isoformat():
                    logger.info("触发任务 %s", task["name"])
                    if run_task(task, today):
                        runs[task["name"]] = today.isoformat()
                        _save_runs(runs)
                    else:
                        logger.warning("任务 %s 执行失败, 将在下个检查周期重试", task["name"])
        except Exception:
            logger.exception("调度循环异常")
            try:
                push("监控调度脚本异常，请上线检查问题")
            except Exception:
                logger.exception("发送调度异常告警失败")
        # 统一放在循环末尾: 正常/休市/异常路径都会休眠, 避免异常时变成忙等
        time.sleep(SCHEDULER_TICK)


def main():
    logger.info("监控服务启动, 调度检查间隔 %ss, 共 %d 个任务", SCHEDULER_TICK, len(TASKS))
    scheduler_loop()


if __name__ == "__main__":
    main()
