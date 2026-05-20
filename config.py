"""全局配置加载"""

import os
import logging
from pathlib import Path
from typing import Optional

import yaml

logger = logging.getLogger(__name__)

# 配置文件搜索路径
CONFIG_PATHS = [
    Path("credentials.yaml"),
    Path.home() / ".multi-publisher" / "credentials.yaml",
]


def find_config() -> Optional[Path]:
    """查找配置文件"""
    for p in CONFIG_PATHS:
        if p.exists():
            return p
    return None


def load_config() -> dict:
    """加载凭据配置"""
    path = find_config()
    if not path:
        logger.warning("未找到 credentials.yaml，尝试路径: %s",
                       ", ".join(str(p) for p in CONFIG_PATHS))
        return {}

    with open(path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}

    logger.info("已加载配置: %s", path)
    return data


def get_bilibili_config(config: dict) -> dict:
    """获取B站配置"""
    return config.get("bilibili", {})


def get_wechat_config(config: dict) -> dict:
    """获取公众号配置"""
    return config.get("wechat_mp", {})


def get_douyin_config(config: dict) -> dict:
    """获取抖音配置"""
    return config.get("douyin", {})


def get_tiktok_config(config: dict) -> dict:
    """获取 TikTok 配置"""
    return config.get("tiktok", {})
