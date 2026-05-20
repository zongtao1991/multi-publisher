"""读取并校验 publish.yaml，构建发布任务"""

import logging
from pathlib import Path
from typing import Optional

import yaml

from models import ContentType, Platform, PlatformConfig, PublishTask

logger = logging.getLogger(__name__)

REQUIRED_FIELDS = ["type", "title"]
VALID_TYPES = {"video", "article"}


def load_publish_yaml(content_dir: str) -> PublishTask:
    """从内容目录加载 publish.yaml 并构建 PublishTask"""
    base = Path(content_dir).resolve()
    yaml_path = base / "publish.yaml"

    if not yaml_path.exists():
        raise FileNotFoundError(f"未找到 {yaml_path}")

    with open(yaml_path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f)

    if not data:
        raise ValueError("publish.yaml 为空")

    # 校验必填字段
    for field in REQUIRED_FIELDS:
        if field not in data:
            raise ValueError(f"publish.yaml 缺少必填字段: {field}")

    if data["type"] not in VALID_TYPES:
        raise ValueError(f"type 必须是 {VALID_TYPES} 之一，当前: {data['type']}")

    content_type = ContentType(data["type"])

    # 构建默认值
    defaults = {
        "title": data.get("title", ""),
        "tags": data.get("tags", []),
        "cover": data.get("cover"),
        "description": data.get("description", ""),
    }

    # 解析各平台配置
    platforms = {}
    for plat in Platform:
        plat_data = data.get(plat.value, {})
        if isinstance(plat_data, dict) and plat_data.get("enabled", True):
            pc = _build_platform_config(plat, plat_data, defaults, content_type)
            # 校验文件存在
            _validate_files(base, pc, content_type, plat)
            platforms[plat] = pc
        elif isinstance(plat_data, dict) and not plat_data.get("enabled", True):
            logger.info("平台 %s 已禁用，跳过", plat.value)

    if not platforms:
        raise ValueError("没有启用的平台，请检查 publish.yaml")

    return PublishTask(
        content_dir=str(base),
        content_type=content_type,
        title=defaults["title"],
        tags=defaults["tags"],
        cover=defaults["cover"],
        description=defaults["description"],
        platforms=platforms,
    )


def _build_platform_config(
    platform: Platform,
    plat_data: dict,
    defaults: dict,
    content_type: ContentType,
) -> PlatformConfig:
    """构建单平台配置，平台值覆盖默认值"""
    return PlatformConfig(
        enabled=True,
        title=plat_data.get("title", defaults["title"]),
        video=plat_data.get("video", None),
        cover=plat_data.get("cover", defaults["cover"]),
        tags=plat_data.get("tags", defaults["tags"]),
        description=plat_data.get("description", defaults["description"]),
        partition=plat_data.get("partition"),
        body=plat_data.get("body"),
        category=plat_data.get("category"),
        digest=plat_data.get("digest"),
        images=plat_data.get("images"),
        douyin_location=plat_data.get("location"),
        douyin_allow_comment=plat_data.get("allow_comment"),
        douyin_allow_download=plat_data.get("allow_download"),
        douyin_visibility=plat_data.get("visibility"),
        tiktok_privacy_level=plat_data.get("privacy_level"),
        tiktok_allow_comment=plat_data.get("allow_comment"),
        tiktok_allow_duet=plat_data.get("allow_duet"),
        tiktok_allow_stitch=plat_data.get("allow_stitch"),
    )


def _validate_files(
    base: Path,
    pc: PlatformConfig,
    content_type: ContentType,
    platform: Platform,
):
    """校验引用的文件是否存在"""
    if content_type == ContentType.VIDEO and pc.video:
        vp = base / pc.video
        if not vp.exists():
            raise FileNotFoundError(f"[{platform.value}] 视频文件不存在: {vp}")

    if pc.cover:
        cp = base / pc.cover
        if not cp.exists():
            raise FileNotFoundError(f"[{platform.value}] 封面文件不存在: {cp}")

    if pc.body:
        bp = base / pc.body
        if not bp.exists():
            raise FileNotFoundError(f"[{platform.value}] 正文文件不存在: {bp}")

    if pc.images:
        for img in pc.images:
            ip = base / img
            if not ip.exists():
                raise FileNotFoundError(f"[{platform.value}] 图片不存在: {ip}")
