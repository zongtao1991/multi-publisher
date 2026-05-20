"""平台适配器基类"""

from abc import ABC, abstractmethod
from models import PlatformConfig, PublishResult, ContentType


class BaseAdapter(ABC):
    """所有平台适配器的基类"""

    name: str = "base"

    @abstractmethod
    def check_login(self) -> bool:
        """检查登录状态"""
        ...

    @abstractmethod
    def publish_video(self, content_dir: str, config: PlatformConfig) -> PublishResult:
        """发布视频"""
        ...

    @abstractmethod
    def publish_article(self, content_dir: str, config: PlatformConfig) -> PublishResult:
        """发布图文"""
        ...

    def publish(self, content_dir: str, config: PlatformConfig, content_type: ContentType) -> PublishResult:
        """根据内容类型分发"""
        if content_type == ContentType.VIDEO:
            return self.publish_video(content_dir, config)
        else:
            return self.publish_article(content_dir, config)
