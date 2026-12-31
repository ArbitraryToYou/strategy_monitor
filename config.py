# -*- coding: utf-8 -*-
"""
配置加载(优先级从高到低):
  1. 进程环境变量        -> 最安全, 适合容器 / systemd / CI
  2. 系统凭据管理器 keyring -> Windows 凭据管理器(DPAPI 加密), 推荐个人长期运行
  3. .env 文件           -> python-dotenv, 仅作本地开发兜底

比 .env 更安全的做法:
  - 把 WECOM_SECRET 等敏感项用 store_secrets.py 存入 keyring, 磁盘上不出现明文。
  - .env 必须加入 .gitignore, 仓库只保留 .env.example 模板。
"""

import os

try:
    import keyring  # 可选依赖: 更安全的凭据存储
except ImportError:
    keyring = None

from dotenv import load_dotenv

load_dotenv()  # 把 .env 载入环境变量(不会覆盖已存在的环境变量)

SERVICE_NAME = os.getenv("SECRET_SERVICE_NAME", "strategy_monitor")


def _secret(key: str, default: str = "") -> str:
    """读取敏感配置: 先环境变量, 再 keyring, 最后回退 default。"""
    val = os.getenv(key)
    if val:
        return val
    if keyring is not None:
        try:
            val = keyring.get_password(SERVICE_NAME, key)
            if val:
                return val
        except Exception:
            pass
    return default


class WeComConfig:
    CID = _secret("WECOM_CID")
    AID = _secret("WECOM_AID")
    SECRET = _secret("WECOM_SECRET")
    TOUID = os.getenv("WECOM_TOUID", "@all")


# 监控参数
SCHEDULER_TICK = int(os.getenv("SCHEDULER_TICK", "60"))      # 调度检查间隔(秒)
WECOM_COOLDOWN = int(os.getenv("WECOM_COOLDOWN", "600"))      # 同内容进程内去重窗口(秒)
