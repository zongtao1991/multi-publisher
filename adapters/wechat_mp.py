"""公众号适配器 - 图文推送 + 视频素材上传

使用微信公众平台官方 API:
- access_token 获取与缓存
- 素材上传（图片/视频/缩略图）
- 草稿箱 → 发布
- Markdown → HTML 转换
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

BASE_URL = "https://api.weixin.qq.com/cgi-bin"
TOKEN_CACHE_FILE = Path(__file__).parent.parent / "credentials" / "wechat_token_cache.json"


class WechatMPAdapter(BaseAdapter):
    """微信公众号发布适配器"""

    name = "wechat_mp"

    def __init__(self, config: dict):
        self.app_id = config.get("app_id", "")
        self.app_secret = config.get("app_secret", "")
        self._token: Optional[str] = None
        self._token_expires: float = 0
        self._session = requests.Session()
        self._session.timeout = 30

    def _get_access_token(self) -> str:
        """获取 access_token，带本地缓存"""
        now = time.time()

        # 内存缓存
        if self._token and now < self._token_expires - 60:
            return self._token

        # 文件缓存
        if TOKEN_CACHE_FILE.exists():
            try:
                with open(TOKEN_CACHE_FILE, "r") as f:
                    cache = json.load(f)
                if (cache.get("app_id") == self.app_id
                        and cache.get("expires_at", 0) > now + 60):
                    self._token = cache["token"]
                    self._token_expires = cache["expires_at"]
                    return self._token
            except Exception:
                pass

        # 请求新 token
        resp = self._session.get(f"{BASE_URL}/token", params={
            "grant_type": "client_credential",
            "appid": self.app_id,
            "secret": self.app_secret,
        })
        data = resp.json()

        if "access_token" not in data:
            raise RuntimeError(f"获取 access_token 失败: {data}")

        self._token = data["access_token"]
        self._token_expires = now + data.get("expires_in", 7200)

        # 写入缓存
        TOKEN_CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(TOKEN_CACHE_FILE, "w") as f:
            json.dump({
                "app_id": self.app_id,
                "token": self._token,
                "expires_at": self._token_expires,
            }, f)

        logger.info("已获取新 access_token (有效期 %ds)", data.get("expires_in", 7200))
        return self._token

    def _api_get(self, path: str, params: dict = None) -> dict:
        """GET 请求"""
        token = self._get_access_token()
        p = {"access_token": token}
        if params:
            p.update(params)
        resp = self._session.get(f"{BASE_URL}{path}", params=p)
        return resp.json()

    def _api_post(self, path: str, json_data: dict = None, **kwargs) -> dict:
        """POST 请求"""
        token = self._get_access_token()
        url = f"{BASE_URL}{path}?access_token={token}"
        if json_data is not None:
            resp = self._session.post(url, json=json_data)
        else:
            resp = self._session.post(url, **kwargs)
        return resp.json()

    def check_login(self) -> bool:
        """检查凭据是否有效"""
        if not self.app_id or not self.app_secret:
            logger.error("公众号未配置 app_id / app_secret")
            return False
        try:
            self._get_access_token()
            return True
        except Exception as e:
            logger.error("公众号认证失败: %s", e)
            return False

    def _upload_image(self, image_path: Path) -> str:
        """上传图片素材，返回 media_id"""
        token = self._get_access_token()
        url = f"{BASE_URL}/media/upload?access_token={token}&type=image"
        mime = mimetypes.guess_type(str(image_path))[0] or "image/jpeg"

        with open(image_path, "rb") as f:
            resp = self._session.post(url, files={
                "media": (image_path.name, f, mime)
            })

        data = resp.json()
        if "media_id" not in data:
            raise RuntimeError(f"图片上传失败: {data}")

        logger.info("图片上传成功: %s → %s", image_path.name, data["media_id"])
        return data["media_id"]

    def _upload_thumb(self, image_path: Path) -> str:
        """上传缩略图（永久素材），返回 media_id"""
        token = self._get_access_token()
        url = f"{BASE_URL}/material/add_material?access_token={token}&type=thumb"
        mime = mimetypes.guess_type(str(image_path))[0] or "image/jpeg"

        with open(image_path, "rb") as f:
            resp = self._session.post(url, files={
                "media": (image_path.name, f, mime)
            })

        data = resp.json()
        if "media_id" not in data:
            raise RuntimeError(f"缩略图上传失败: {data}")

        logger.info("缩略图上传成功: %s → %s", image_path.name, data["media_id"])
        return data["media_id"]

    def _upload_article_image(self, image_path: Path) -> str:
        """上传图文消息内的图片，返回 URL（用于正文内嵌图片）"""
        token = self._get_access_token()
        url = f"{BASE_URL}/media/uploadimg?access_token={token}"
        mime = mimetypes.guess_type(str(image_path))[0] or "image/jpeg"

        with open(image_path, "rb") as f:
            resp = self._session.post(url, files={
                "media": (image_path.name, f, mime)
            })

        data = resp.json()
        if "url" not in data:
            raise RuntimeError(f"图文图片上传失败: {data}")

        return data["url"]

    def _upload_video(self, video_path: Path, title: str, description: str) -> str:
        """上传视频素材（永久），返回 media_id"""
        token = self._get_access_token()
        url = f"{BASE_URL}/material/add_material?access_token={token}&type=video"

        desc_json = json.dumps({
            "title": title,
            "introduction": description,
        }, ensure_ascii=False)

        with open(video_path, "rb") as f:
            resp = self._session.post(url, files={
                "media": (video_path.name, f, "video/mp4"),
            }, data={
                "description": desc_json,
            })

        data = resp.json()
        if "media_id" not in data:
            raise RuntimeError(f"视频上传失败: {data}")

        logger.info("视频上传成功: %s → %s", video_path.name, data["media_id"])
        return data["media_id"]

    def _md_to_html(self, md_text: str, content_dir: str, images: list = None) -> str:
        """Markdown 转 HTML，并上传内嵌图片替换路径"""
        import markdown as md_lib
        base = Path(content_dir)

        # 如果有指定的图片列表，先上传获取 URL
        image_urls = {}
        if images:
            for img in images:
                img_path = base / img
                if img_path.exists():
                    url = self._upload_article_image(img_path)
                    image_urls[img] = url
                    logger.info("正文图片: %s → %s", img, url)

        # 转换 Markdown
        html = md_lib.markdown(md_text, extensions=[
            "tables", "fenced_code", "nl2br",
        ])

        # 替换图片路径为上传后的 URL
        for local_path, remote_url in image_urls.items():
            html = html.replace(local_path, remote_url)

        # 包装基本样式
        styled = f"""<div style="font-size:16px;line-height:1.8;color:#333;">
{html}
</div>"""

        return styled

    def publish_article(self, content_dir: str, config: PlatformConfig) -> PublishResult:
        """发布图文到公众号（草稿 → 发布）"""
        base = Path(content_dir)
        platform = Platform.WECHAT_MP

        if not config.body:
            return PublishResult(platform, PublishStatus.FAILED, "未指定正文文件(body)")

        body_path = base / config.body
        if not body_path.exists():
            return PublishResult(platform, PublishStatus.FAILED,
                                f"正文文件不存在: {body_path}")

        try:
            # 1. 上传缩略图
            thumb_media_id = ""
            if config.cover:
                cp = base / config.cover
                if cp.exists():
                    thumb_media_id = self._upload_thumb(cp)

            if not thumb_media_id:
                return PublishResult(platform, PublishStatus.FAILED,
                                    "公众号图文必须有封面图(cover)")

            # 2. 读取正文并转换
            with open(body_path, "r", encoding="utf-8") as f:
                md_text = f.read()

            html_content = self._md_to_html(md_text, content_dir, config.images)

            # 3. 添加草稿
            article_data = {
                "articles": [{
                    "title": config.title or "未命名文章",
                    "thumb_media_id": thumb_media_id,
                    "author": "",
                    "digest": config.digest or config.description or "",
                    "show_cover_pic": 1,
                    "content": html_content,
                    "content_source_url": "",
                    "need_open_comment": 0,
                }]
            }

            draft_resp = self._api_post("/draft/add", article_data)
            if "media_id" not in draft_resp:
                return PublishResult(platform, PublishStatus.FAILED,
                                    f"创建草稿失败: {draft_resp}")

            media_id = draft_resp["media_id"]
            logger.info("草稿创建成功: %s", media_id)

            # 4. 发布
            pub_resp = self._api_post("/freepublish/submit", {"media_id": media_id})

            if "publish_id" in pub_resp:
                pid = pub_resp["publish_id"]
                return PublishResult(platform, PublishStatus.SUCCESS,
                                    "图文发布成功（审核中）",
                                    f"publish_id:{pid}")
            elif pub_resp.get("errcode") == 0:
                return PublishResult(platform, PublishStatus.SUCCESS,
                                    "图文已提交发布")
            else:
                return PublishResult(platform, PublishStatus.FAILED,
                                    f"发布失败: {pub_resp}")

        except Exception as e:
            logger.error("公众号图文发布失败: %s", e, exc_info=True)
            return PublishResult(platform, PublishStatus.FAILED, f"发布失败: {e}")

    def publish_video(self, content_dir: str, config: PlatformConfig) -> PublishResult:
        """上传视频素材到公众号"""
        base = Path(content_dir)
        platform = Platform.WECHAT_MP

        if not config.video:
            return PublishResult(platform, PublishStatus.FAILED, "未指定视频文件")

        video_path = base / config.video
        if not video_path.exists():
            return PublishResult(platform, PublishStatus.FAILED,
                                f"视频文件不存在: {video_path}")

        try:
            media_id = self._upload_video(
                video_path,
                config.title or "未命名视频",
                config.description or "",
            )

            return PublishResult(platform, PublishStatus.SUCCESS,
                                "视频素材上传成功",
                                f"media_id:{media_id}")

        except Exception as e:
            logger.error("公众号视频上传失败: %s", e, exc_info=True)
            return PublishResult(platform, PublishStatus.FAILED, f"上传失败: {e}")
