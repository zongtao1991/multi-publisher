"""抖音适配器 - 视频发布（抖音开放平台 API）

抖音开放平台文档: https://open.douyin.com/
主要能力:
- OAuth 2.0 授权登录
- 视频上传与发布
"""

import json
import time
import logging
import mimetypes
from pathlib import Path
from typing import Optional

import requests

from .base import BaseAdapter
from models import PlatformConfig, PublishResult, PublishStatus, Platform

logger = logging.getLogger(__name__)

BASE_URL = "https://open.douyin.com"
TOKEN_CACHE_FILE = Path(__file__).parent.parent / "credentials" / "douyin_token_cache.json"


class DouyinAdapter(BaseAdapter):
    """抖音发布适配器"""

    name = "douyin"

    def __init__(self, config: dict):
        """
        config: credentials.yaml 中 douyin 部分
        必需字段:
        - client_key: 应用 Key
        - client_secret: 应用 Secret
        可选字段:
        - access_token: 已有 access_token（可自动刷新）
        - open_id: 用户 open_id
        """
        self._config = config
        self.client_key = config.get("client_key", "")
        self.client_secret = config.get("client_secret", "")
        self._access_token: Optional[str] = config.get("access_token")
        self._refresh_token: Optional[str] = config.get("refresh_token")
        self._open_id: Optional[str] = config.get("open_id")
        self._token_expires: float = 0
        self._session = requests.Session()
        self._session.timeout = 60
        self._session.headers.update({
            "Content-Type": "application/json",
        })

    def _load_token_cache(self):
        """从文件缓存加载 token"""
        if TOKEN_CACHE_FILE.exists():
            try:
                with open(TOKEN_CACHE_FILE, "r", encoding="utf-8") as f:
                    cache = json.load(f)
                if cache.get("client_key") == self.client_key:
                    self._access_token = cache.get("access_token")
                    self._refresh_token = cache.get("refresh_token")
                    self._open_id = cache.get("open_id")
                    self._token_expires = cache.get("expires_at", 0)
                    logger.debug("从缓存加载抖音 token")
            except Exception as e:
                logger.warning("加载抖音 token 缓存失败: %s", e)

    def _save_token_cache(self):
        """保存 token 到文件缓存"""
        try:
            TOKEN_CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
            cache = {
                "client_key": self.client_key,
                "access_token": self._access_token,
                "refresh_token": self._refresh_token,
                "open_id": self._open_id,
                "expires_at": self._token_expires,
            }
            with open(TOKEN_CACHE_FILE, "w", encoding="utf-8") as f:
                json.dump(cache, f, ensure_ascii=False, indent=2)
            logger.debug("抖音 token 已缓存")
        except Exception as e:
            logger.warning("保存抖音 token 缓存失败: %s", e)

    def _refresh_access_token(self) -> bool:
        """使用 refresh_token 刷新 access_token"""
        if not self._refresh_token:
            return False

        try:
            resp = self._session.post(
                f"{BASE_URL}/oauth/refresh_token/",
                params={
                    "client_key": self.client_key,
                    "grant_type": "refresh_token",
                    "refresh_token": self._refresh_token,
                }
            )
            data = resp.json()

            if data.get("data", {}).get("error_code") == 0:
                token_data = data["data"]
                self._access_token = token_data.get("access_token")
                self._refresh_token = token_data.get("refresh_token", self._refresh_token)
                self._open_id = token_data.get("open_id", self._open_id)
                self._token_expires = time.time() + token_data.get("expires_in", 7200)
                self._save_token_cache()
                logger.info("抖音 access_token 刷新成功")
                return True
        except Exception as e:
            logger.error("刷新抖音 token 失败: %s", e)

        return False

    def _get_valid_access_token(self) -> Optional[str]:
        """获取有效的 access_token"""
        self._load_token_cache()

        now = time.time()
        if self._access_token and now < self._token_expires - 60:
            return self._access_token

        if self._refresh_token:
            if self._refresh_access_token():
                return self._access_token

        logger.warning("抖音 access_token 无效且无法刷新，请重新授权")
        return None

    def check_login(self) -> bool:
        """检查凭据是否有效"""
        if not self.client_key:
            logger.error("抖音未配置 client_key")
            return False

        token = self._get_valid_access_token()
        if not token:
            return False

        try:
            resp = self._session.get(
                f"{BASE_URL}/oauth/userinfo/",
                params={
                    "access_token": token,
                    "open_id": self._open_id or "",
                }
            )
            data = resp.json()
            if data.get("data", {}).get("error_code") == 0:
                return True
            logger.error("抖音用户信息查询失败: %s", data)
        except Exception as e:
            logger.error("抖音登录校验失败: %s", e)

        return False

    def _upload_video(self, video_path: Path) -> Optional[str]:
        """上传视频到抖音，返回 video_id"""
        token = self._get_valid_access_token()
        if not token:
            return None

        file_size = video_path.stat().st_size
        mime = mimetypes.guess_type(str(video_path))[0] or "video/mp4"

        try:
            logger.info("开始上传抖音视频: %s (%.2f MB)", video_path.name, file_size / 1024 / 1024)

            with open(video_path, "rb") as f:
                resp = self._session.post(
                    f"{BASE_URL}/video/upload/",
                    params={
                        "access_token": token,
                        "open_id": self._open_id or "",
                    },
                    files={
                        "video": (video_path.name, f, mime)
                    }
                )

            data = resp.json()
            if data.get("data", {}).get("error_code") == 0:
                video_id = data["data"].get("video", {}).get("video_id")
                logger.info("抖音视频上传成功，video_id: %s", video_id)
                return video_id
            else:
                logger.error("抖音视频上传失败: %s", data)
                return None

        except Exception as e:
            logger.error("抖音视频上传异常: %s", e, exc_info=True)
            return None

    def _publish_video(self, video_id: str, config: PlatformConfig) -> Optional[str]:
        """发布已上传的视频"""
        token = self._get_valid_access_token()
        if not token:
            return None

        try:
            visibility = "PUBLIC"
            if config.douyin_visibility:
                vis_map = {
                    "public": "PUBLIC",
                    "friends": "FRIEND_VISIBLE",
                    "private": "PRIVATE",
                }
                visibility = vis_map.get(config.douyin_visibility.lower(), "PUBLIC")

            publish_data = {
                "video_id": video_id,
                "text": config.title or "",
                "visibility_type": visibility,
                "allow_comment": config.douyin_allow_comment if config.douyin_allow_comment is not None else True,
                "allow_download": config.douyin_allow_download if config.douyin_allow_download is not None else True,
            }

            if config.tags:
                publish_data["text"] += " " + " ".join([f"#{t}" for t in config.tags])

            resp = self._session.post(
                f"{BASE_URL}/video/create/",
                params={
                    "access_token": token,
                    "open_id": self._open_id or "",
                },
                json=publish_data
            )

            data = resp.json()
            if data.get("data", {}).get("error_code") == 0:
                item_id = data["data"].get("item_id")
                logger.info("抖音视频发布成功，item_id: %s", item_id)
                return item_id
            else:
                logger.error("抖音视频发布失败: %s", data)
                return None

        except Exception as e:
            logger.error("抖音视频发布异常: %s", e, exc_info=True)
            return None

    def publish_video(self, content_dir: str, config: PlatformConfig) -> PublishResult:
        """发布视频到抖音"""
        base = Path(content_dir)
        platform = Platform.DOUYIN

        if not self.client_key:
            return PublishResult(
                platform, PublishStatus.FAILED,
                "抖音未配置 client_key，请检查 credentials.yaml"
            )

        if not config.video:
            return PublishResult(platform, PublishStatus.FAILED, "未指定视频文件")

        video_path = base / config.video
        if not video_path.exists():
            return PublishResult(platform, PublishStatus.FAILED,
                                f"视频文件不存在: {video_path}")

        if not self._get_valid_access_token():
            return PublishResult(
                platform, PublishStatus.FAILED,
                "抖音 access_token 无效，请先通过 OAuth 授权获取 token"
            )

        video_id = self._upload_video(video_path)
        if not video_id:
            return PublishResult(platform, PublishStatus.FAILED, "视频上传失败")

        item_id = self._publish_video(video_id, config)
        if not item_id:
            return PublishResult(platform, PublishStatus.FAILED, "视频发布失败")

        return PublishResult(
            platform, PublishStatus.SUCCESS,
            "抖音视频发布成功", f"item_id:{item_id}"
        )

    def publish_article(self, content_dir: str, config: PlatformConfig) -> PublishResult:
        """抖音暂不支持图文文章发布"""
        return PublishResult(
            Platform.DOUYIN, PublishStatus.FAILED,
            "抖音平台暂不支持图文文章发布"
        )

    def get_authorization_url(self, redirect_uri: str) -> str:
        """
        生成 OAuth 授权链接
        用户访问此链接授权后，会回调 redirect_uri 并携带 code

        Args:
            redirect_uri: 回调地址，需与应用配置一致

        Returns:
            授权页面 URL
        """
        scope = "video.create,video.upload,user_info"
        return (
            f"{BASE_URL}/platform/oauth/connect/"
            f"?client_key={self.client_key}"
            f"&response_type=code"
            f"&scope={scope}"
            f"&redirect_uri={redirect_uri}"
        )

    def fetch_token_by_code(self, code: str) -> dict:
        """
        使用授权码获取 access_token

        Args:
            code: 授权回调返回的 code

        Returns:
            token 信息字典
        """
        try:
            resp = self._session.post(
                f"{BASE_URL}/oauth/access_token/",
                params={
                    "client_key": self.client_key,
                    "client_secret": self.client_secret,
                    "code": code,
                    "grant_type": "authorization_code",
                }
            )
            data = resp.json()

            if data.get("data", {}).get("error_code") == 0:
                token_data = data["data"]
                self._access_token = token_data.get("access_token")
                self._refresh_token = token_data.get("refresh_token")
                self._open_id = token_data.get("open_id")
                self._token_expires = time.time() + token_data.get("expires_in", 7200)
                self._save_token_cache()
                return token_data
            else:
                raise RuntimeError(f"获取抖音 token 失败: {data}")

        except Exception as e:
            logger.error("抖音授权码换 token 失败: %s", e, exc_info=True)
            raise
