"""数据模型"""

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Optional


class ContentType(Enum):
    VIDEO = "video"
    ARTICLE = "article"


class Platform(Enum):
    BILIBILI = "bilibili"
    WECHAT_MP = "wechat_mp"
    DOUYIN = "douyin"
    TIKTOK = "tiktok"


class PublishStatus(Enum):
    PENDING = "pending"
    UPLOADING = "uploading"
    SUCCESS = "success"
    FAILED = "failed"
    SKIPPED = "skipped"


@dataclass
class PlatformConfig:
    """单个平台的发布配置"""
    enabled: bool = True
    title: Optional[str] = None
    video: Optional[str] = None
    cover: Optional[str] = None
    tags: Optional[list] = None
    description: Optional[str] = None
    # B站特有
    partition: Optional[str] = None  # 分区名称
    body: Optional[str] = None       # 专栏正文文件
    category: Optional[str] = None   # 专栏分类
    # 公众号特有
    digest: Optional[str] = None     # 摘要
    images: Optional[list] = None    # 图文配图
    # 抖音特有
    douyin_location: Optional[str] = None  # 发布位置
    douyin_allow_comment: Optional[bool] = True  # 是否允许评论
    douyin_allow_download: Optional[bool] = True  # 是否允许下载
    douyin_visibility: Optional[str] = "public"  # 可见性: public/friends/private
    # TikTok特有
    tiktok_privacy_level: Optional[str] = "PUBLIC_TO_EVERYONE"  # 隐私级别
    tiktok_allow_comment: Optional[bool] = True
    tiktok_allow_duet: Optional[bool] = True
    tiktok_allow_stitch: Optional[bool] = True


@dataclass
class PublishTask:
    """一次发布任务"""
    content_dir: str
    content_type: ContentType
    title: str
    tags: list = field(default_factory=list)
    cover: Optional[str] = None
    description: str = ""
    platforms: dict = field(default_factory=dict)  # Platform -> PlatformConfig


@dataclass
class PublishResult:
    """发布结果"""
    platform: Platform
    status: PublishStatus
    message: str = ""
    resource_id: str = ""  # BV号、publish_id 等


@dataclass
class HistoryRecord:
    """发布历史记录"""
    publish_time: datetime
    content_dir: str
    content_title: str
    platform: str
    status: str
    resource_id: str = ""
    error_message: str = ""

    def to_dict(self) -> dict:
        return {
            "publish_time": self.publish_time.isoformat(),
            "content_dir": self.content_dir,
            "content_title": self.content_title,
            "platform": self.platform,
            "status": self.status,
            "resource_id": self.resource_id,
            "error_message": self.error_message,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "HistoryRecord":
        publish_time = data.get("publish_time")
        if isinstance(publish_time, str):
            publish_time = datetime.fromisoformat(publish_time)
        return cls(
            publish_time=publish_time,
            content_dir=data.get("content_dir", ""),
            content_title=data.get("content_title", ""),
            platform=data.get("platform", ""),
            status=data.get("status", ""),
            resource_id=data.get("resource_id", ""),
            error_message=data.get("error_message", ""),
        )
