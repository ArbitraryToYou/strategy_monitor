# -*- coding: utf-8 -*-
"""
把敏感配置存入系统凭据管理器(比 .env 明文更安全)。

仅首次部署时运行一次:
    pip install keyring
    python store_secrets.py

之后程序会从 keyring 读取, 磁盘上不再有明文密码。
Windows 下使用 Windows 凭据管理器(DPAPI 加密)。

普通配置仍用环境变量或 .env, 无需存这里。
"""

import keyring
from config import SERVICE_NAME


def store(key: str, prompt: str):
    val = input(f"{prompt} [{key}]: ").strip()
    if val:
        keyring.set_password(SERVICE_NAME, key, val)
        print(f"  已保存 {key}")
    else:
        print(f"  跳过 {key} (留空)")


if __name__ == "__main__":
    print("将敏感信息存入系统凭据管理器, 不落明文文件。")
    store("WECOM_CID", "企业微信 CorpID")
    store("WECOM_AID", "企业微信 AgentID")
    store("WECOM_SECRET", "企业微信 Secret")
    print("完成。现在可直接运行 python monitor.py")
