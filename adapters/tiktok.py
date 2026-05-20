"""TikTok 适配器 - 视频发布（TikTok 开放平台 API）

TikTok 开发者平台文档: https://developers.tiktok.com/
主要能力:
- OAuth 2.0 授权登录
- 视频上传与发布（Video Kit API）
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

BASE_URL = "https://open.tiktokapis.com"
TOKEN_CACHE_FILE = Path(__file__).parent.parent / "credentials" / "tiktok_token_cache.json"


class TiktokAdapter(BaseAdapter):
    """TikTok 发布适配器"""

    name = "tiktok"

    def __init__(self, config: dict):
        """
        config: credentials.yaml 中 tiktok 部分
        必需字段:
        - client_key: 应用 Client Key
        - client_secret: 应用 Client Secret
        可选字段:
        - access_token: 已有 access_token
        - refresh_token: 刷新令牌
        """
        self._config = config
        self.client_key = config.get("client_key", "")
        self.client_secret = config.get("client_secret", "")
        self._access_token: Optional[str] = config.get("access_token")
        self._refresh_token: Optional[str] = config.get("refresh_token")
        self._open_id: Optional[str] = config.get("open_id")
        self._token_expires: float = 0
        self._session = requests.Session()
        self._session.timeout = 120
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
                    logger.debug("从缓存加载 TikTok token")
            except Exception as e:
                logger.warning("加载 TikTok token 缓存失败: %s", e)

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
            logger.debug("TikTok token 已缓存")
        except Exception as e:
            logger.warning("保存 TikTok token 缓存失败: %s", e)

    def _refresh_access_token(self) -> bool:
        """使用 refresh_token 刷新 access_token"""
        if not self._refresh_token:
            return False

        try:
            resp = self._session.post(
                f"{BASE_URL}/v2/oauth/token/",
                data={
                    "client_key": self.client_key,
                    "client_secret": self.client_secret,
                    "grant_type": "refresh_token",
                    "refresh_token": self._refresh_token,
                }
            )
            data = resp.json()

            if "access_token" in data:
                self._access_token = data.get("access_token")
                self._refresh_token = data.get("refresh_token", self._refresh_token)
                self._open_id = data.get("open_id", self._open_id)
                self._token_expires = time.time() + data.get("expires_in", 86400)
                self._save_token_cache()
                logger.info("TikTok access_token 刷新成功")
                return True
        except Exception as e:
            logger.error("刷新 TikTok token 失败: %s", e)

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

        logger.warning("TikTok access_token 无效且无法刷新，请重新授权")
        return None

    def check_login(self) -> bool:
        """检查凭据是否有效"""
        if not self.client_key:
            logger.error("TikTok 未配置 client_key")
            return False

        token = self._get_valid_access_token()
        if not token:
            return False

        try:
            resp = self._session.post(
                f"{BASE_URL}/v2/user/info/",
                headers={
                    "Authorization": f"Bearer {token}",
                },
                json={
                    "fields": ["open_id", "display_name", "avatar_url"]
                }
            )
            data = resp.json()
            if data.get("error", {}).get("code") == "ok":
                return True
            logger.error("TikTok 用户信息查询失败: %s", data)
        except Exception as e:
            logger.error("TikTok 登录校验失败: %s", e)

        return False

    def _init_video_upload(self, video_path: Path, config: PlatformConfig) -> Optional[tuple]:
        """
        初始化视频上传，获取 (upload_url, publish_id)

        TikTok 视频要求:
        - 文件大小: 最大 256MB
        - 时长: 3 秒 - 10 分钟
        - 格式: MP4, MOV, WebM

        Returns:
            (upload_url, publish_id) 元组，失败返回 None
        """
        token = self._get_valid_access_token()
        if not token:
            return None

        file_size = video_path.stat().st_size
        mime = mimetypes.guess_type(str(video_path))[0] or "video/mp4"

        privacy_level = config.tiktok_privacy_level or "PUBLIC_TO_EVERYONE"
        valid_privacy = [
            "PUBLIC_TO_EVERYONE",
            "MUTUAL_FOLLOW_FRIENDS",
            "FOLLOWER_OF_CREATOR",
            "PRIVATE"
        ]
        if privacy_level not in valid_privacy:
            privacy_level = "PUBLIC_TO_EVERYONE"

        try:
            resp = self._session.post(
                f"{BASE_URL}/v2/post/publish/video/init/",
                headers={
                    "Authorization": f"Bearer {token}",
                },
                json={
                    "post_info": {
                        "title": config.title or "TikTok Video",
                        "privacy_level": privacy_level,
                        "disable_duet": not (config.tiktok_allow_duet if config.tiktok_allow_duet is not None else True),
                        "disable_stitch": not (config.tiktok_allow_stitch if config.tiktok_allow_stitch is not None else True),
                        "disable_comment": not (config.tiktok_allow_comment if config.tiktok_allow_comment is not None else True),
                    },
                    "source_info": {
                        "source": "FILE_UPLOAD",
                        "video_size": file_size,
                        "chunk_size": file_size,
                        "total_chunk_count": 1,
                    }
                }
            )

            data = resp.json()
            if data.get("error", {}).get("code") == "ok":
                upload_url = data.get("data", {}).get("upload_url")
                publish_id = data.get("data", {}).get("publish_id")
                if not upload_url or not publish_id:
                    logger.error("TikTok 视频上传初始化返回数据不完整: %s", data)
                    return None
                logger.info("TikTok 视频上传初始化成功，publish_id: %s", publish_id)
                return (upload_url, publish_id)
            else:
                logger.error("TikTok 视频上传初始化失败: %s", data)
                return None

        except Exception as e:
            logger.error("TikTok 视频上传初始化异常: %s", e, exc_info=True)
            return None

    def _upload_video_file(self, upload_url: str, video_path: Path) -> bool:
        """上传视频文件到 TikTok"""
        try:
            file_size = video_path.stat().st_size
            logger.info("开始上传 TikTok 视频: %s (%.2f MB)", video_path.name, file_size / 1024 / 1024)

            with open(video_path, "rb") as f:
                resp = self._session.put(
                    upload_url,
                    data=f,
                    headers={
                        "Content-Length": str(file_size),
                        "Content-Type": "video/mp4",
                    }
                )

            if resp.status_code in [200, 201, 204]:
                logger.info("TikTok 视频文件上传成功")
                return True
            else:
                logger.error("TikTok 视频文件上传失败，状态码: %d, 响应: %s",
                            resp.status_code, resp.text)
                return False

        except Exception as e:
            logger.error("TikTok 视频文件上传异常: %s", e, exc_info=True)
            return False

    def _check_upload_status(self, publish_id: str) -> dict:
        """
        检查视频上传状态

        TikTok 发布状态流程:
        - INITIALIZED: 初始化完成
        - PROCESSING_UPLOAD: 上传处理中
        - PROCESSING_TRANSCODE: 转码处理中
        - PUBLISH_COMPLETE: 发布完成 (成功)
        - FAILED: 发布失败

        Returns:
            状态字典，包含 'status' 和可选的 'error_message'
        """
        token = self._get_valid_access_token()
        if not token:
            return {"status": "UNKNOWN", "error_message": "No valid access token"}

        try:
            resp = self._session.post(
                f"{BASE_URL}/v2/post/publish/status/fetch/",
                headers={
                    "Authorization": f"Bearer {token}",
                },
                json={
                    "publish_id": publish_id
                }
            )
            data = resp.json()

            if data.get("error", {}).get("code") == "ok":
                status_data = data.get("data", {})
                status = status_data.get("status", "UNKNOWN")
                error_message = status_data.get("error_message", "")
                return {
                    "status": status,
                    "error_message": error_message,
                    "raw": data
                }
            else:
                logger.error("TikTok 状态查询 API 失败: %s", data)
                return {
                    "status": "UNKNOWN",
                    "error_message": f"API error: {data.get('error', {})}",
                    "raw": data
                }

        except Exception as e:
            logger.error("检查 TikTok 上传状态失败: %s", e)
            return {
                "status": "UNKNOWN",
                "error_message": str(e)
            }

    def _wait_for_publish_complete(self, publish_id: str, max_wait: int = 300, poll_interval: int = 5) -> dict:
        """
        轮询等待发布完成

        Args:
            publish_id: 发布 ID
            max_wait: 最大等待秒数 (默认 5 分钟)
            poll_interval: 轮询间隔秒数 (默认 5 秒)

        Returns:
            最终状态字典
        """
        start_time = time.time()
        last_status = None
        status_count = 0

        while True:
            elapsed = time.time() - start_time
            if elapsed >= max_wait:
                logger.warning("TikTok 发布超时，已等待 %d 秒", max_wait)
                return {
                    "status": "TIMEOUT",
                    "error_message": f"Timed out after {max_wait}s, last status: {last_status}"
                }

            status_result = self._check_upload_status(publish_id)
            current_status = status_result.get("status", "UNKNOWN")

            if current_status != last_status:
                logger.info("TikTok 发布状态变化: %s -> %s", last_status, current_status)
                last_status = current_status
                status_count = 0
            else:
                status_count += 1

            if current_status == "PUBLISH_COMPLETE":
                logger.info("TikTok 发布完成!")
                return status_result

            if current_status == "FAILED":
                error_msg = status_result.get("error_message", "Unknown failure")
                logger.error("TikTok 发布失败: %s", error_msg)
                return status_result

            time.sleep(poll_interval)

    def publish_video(self, content_dir: str, config: PlatformConfig) -> PublishResult:
        """发布视频到 TikTok"""
        base = Path(content_dir)
        platform = Platform.TIKTOK

        if not self.client_key:
            return PublishResult(
                platform, PublishStatus.FAILED,
                "TikTok 未配置 client_key，请检查 credentials.yaml"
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
                "TikTok access_token 无效，请先通过 OAuth 授权获取 token"
            )

        init_result = self._init_video_upload(video_path, config)
        if not init_result:
            return PublishResult(platform, PublishStatus.FAILED, "视频上传初始化失败")

        upload_url, publish_id = init_result

        if not self._upload_video_file(upload_url, video_path):
            return PublishResult(platform, PublishStatus.FAILED, "视频文件上传失败")

        logger.info("TikTok 视频上传完成，开始等待异步处理完成 (publish_id: %s)", publish_id)
        status_result = self._wait_for_publish_complete(publish_id)

        final_status = status_result.get("status")
        if final_status == "PUBLISH_COMPLETE":
            return PublishResult(
                platform, PublishStatus.SUCCESS,
                "TikTok 视频发布成功",
                f"publish_id:{publish_id}"
            )
        elif final_status == "FAILED":
            error_msg = status_result.get("error_message", "发布失败")
            return PublishResult(
                platform, PublishStatus.FAILED,
                f"TikTok 视频发布失败: {error_msg}",
                f"publish_id:{publish_id}"
            )
        elif final_status == "TIMEOUT":
            return PublishResult(
                platform, PublishStatus.FAILED,
                "TikTok 发布超时，请稍后在 TikTok 后台查看状态",
                f"publish_id:{publish_id}"
            )
        else:
            return PublishResult(
                platform, PublishStatus.FAILED,
                f"TikTok 发布状态异常: {final_status}",
                f"publish_id:{publish_id}"
            )

    def publish_article(self, content_dir: str, config: PlatformConfig) -> PublishResult:
        """TikTok 暂不支持图文文章发布"""
        return PublishResult(
            Platform.TIKTOK, PublishStatus.FAILED,
            "TikTok 平台暂不支持图文文章发布"
        )

    def get_authorization_url(self, redirect_uri: str) -> str:
        """
        生成 OAuth 授权链接

        Args:
            redirect_uri: 回调地址

        Returns:
            授权页面 URL
        """
        scope = "video.upload,video.publish,user.info.basic"
        return (
            f"https://www.tiktok.com/v2/auth/authorize/"
            f"?client_key={self.client_key}"
            f"&scope={scope}"
            f"&response_type=code"
            f"&redirect_uri={redirect_uri}"
            f"&state=tiktok_auth"
        )

    def fetch_token_by_code(self, code: str, redirect_uri: str) -> dict:
        """
        使用授权码获取 access_token

        Args:
            code: 授权回调返回的 code
            redirect_uri: 回调地址

        Returns:
            token 信息字典
        """
        try:
            resp = self._session.post(
                f"{BASE_URL}/v2/oauth/token/",
                data={
                    "client_key": self.client_key,
                    "client_secret": self.client_secret,
                    "code": code,
                    "grant_type": "authorization_code",
                    "redirect_uri": redirect_uri,
                }
            )
            data = resp.json()

            if "access_token" in data:
                self._access_token = data.get("access_token")
                self._refresh_token = data.get("refresh_token")
                self._open_id = data.get("open_id")
                self._token_expires = time.time() + data.get("expires_in", 86400)
                self._save_token_cache()
                return data
            else:
                raise RuntimeError(f"获取 TikTok token 失败: {data}")

        except Exception as e:
            logger.error("TikTok 授权码换 token 失败: %s", e, exc_info=True)
            raise
