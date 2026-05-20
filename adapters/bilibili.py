"""B站适配器 - 视频投稿 + 专栏文章

视频投稿使用 bilibili-api-python 库
专栏文章使用 B站专栏 API
"""

import json
import logging
import asyncio
from pathlib import Path
from typing import Optional

from .base import BaseAdapter
from models import PlatformConfig, PublishResult, PublishStatus, Platform

logger = logging.getLogger(__name__)

# B站常用分区 tid 映射
PARTITION_MAP = {
    # 生活
    "生活/日常": 21,
    "生活/美食": 76,
    "生活/手工": 161,
    "生活/绘画": 162,
    "生活/家居房产": 239,
    "生活/出行": 250,
    "生活/亲子": 254,
    # 科技
    "科技/数码": 95,
    "科技/软件应用": 230,
    "科技/计算机技术": 231,
    "科技/科工机械": 232,
    # 知识
    "知识/科学科普": 201,
    "知识/社科人文": 124,
    "知识/财经商业": 207,
    "知识/校园学习": 208,
    "知识/职业职场": 209,
    # 娱乐
    "娱乐/综合": 71,
    "娱乐/明星综合": 137,
    # 影视
    "影视/影视杂谈": 182,
    "影视/影视剪辑": 183,
    "影视/预告资讯": 184,
    # 游戏
    "游戏/单机游戏": 17,
    "游戏/网络游戏": 65,
    "游戏/手机游戏": 163,
    # 动画
    "动画/MAD·AMV": 24,
    "动画/MMD·3D": 25,
    "动画/综合": 27,
    # 音乐
    "音乐/原创音乐": 28,
    "音乐/翻唱": 31,
    "音乐/MV": 179,
    # 汽车
    "汽车/赛车": 245,
    "汽车/改装玩车": 246,
    "汽车/购车攻略": 248,
    # 运动
    "运动/篮球": 258,
    "运动/健身": 164,
    # 时尚
    "时尚/美妆护肤": 157,
    "时尚/穿搭": 158,
}

# 专栏分类映射
ARTICLE_CATEGORY_MAP = {
    "日常": 15,
    "游戏": 2,
    "影视": 8,
    "生活": 3,
    "兴趣": 1,
    "轻小说": 16,
    "科技": 17,
}


def _lazy_import():
    """延迟导入 bilibili-api-python"""
    from bilibili_api import video_uploader, article, Credential
    from bilibili_api.video_uploader import VideoUploaderPage, VideoUploader
    return video_uploader, article, Credential, VideoUploaderPage, VideoUploader


class BilibiliAdapter(BaseAdapter):
    """B站发布适配器"""

    name = "bilibili"

    def __init__(self, config: dict):
        """
        config: credentials.yaml 中 bilibili 部分
        支持两种方式:
        1. cookie_file: JSON 文件路径
        2. 直接提供 sessdata/bili_jct/buvid3
        """
        self._config = config
        self._credential = None

    @property
    def credential(self):
        if self._credential is None:
            self._credential = self._build_credential(self._config)
        return self._credential

    def _build_credential(self, config: dict):
        """构建 Credential"""
        _, _, Credential, _, _ = _lazy_import()
        cookie_file = config.get("cookie_file")
        if cookie_file:
            path = Path(cookie_file)
            if not path.is_absolute():
                path = Path(__file__).parent.parent / path
            if path.exists():
                with open(path, "r", encoding="utf-8") as f:
                    cookies = json.load(f)
                return Credential(
                    sessdata=cookies.get("SESSDATA", ""),
                    bili_jct=cookies.get("bili_jct", ""),
                    buvid3=cookies.get("buvid3", ""),
                    dedeuserid=cookies.get("DedeUserID", ""),
                    ac_time_value=cookies.get("ac_time_value", ""),
                )
            else:
                logger.warning("Cookie 文件不存在: %s", path)

        return Credential(
            sessdata=config.get("sessdata", ""),
            bili_jct=config.get("bili_jct", ""),
            buvid3=config.get("buvid3", ""),
            dedeuserid=config.get("dedeuserid", ""),
            ac_time_value=config.get("ac_time_value", ""),
        )

    def check_login(self) -> bool:
        """检查登录状态"""
        try:
            result = asyncio.get_event_loop().run_until_complete(
                self.credential.check_valid()
            )
            return True
        except Exception:
            try:
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                loop.run_until_complete(self.credential.check_valid())
                return True
            except Exception as e:
                logger.error("B站登录校验失败: %s", e)
                return False

    def _run_async(self, coro):
        """统一的异步执行方法"""
        try:
            loop = asyncio.get_event_loop()
            if loop.is_running():
                import concurrent.futures
                with concurrent.futures.ThreadPoolExecutor() as pool:
                    return pool.submit(asyncio.run, coro).result()
            return loop.run_until_complete(coro)
        except RuntimeError:
            return asyncio.run(coro)

    def publish_video(self, content_dir: str, config: PlatformConfig) -> PublishResult:
        """上传视频到B站"""
        base = Path(content_dir)
        platform = Platform.BILIBILI

        if not config.video:
            return PublishResult(platform, PublishStatus.FAILED, "未指定视频文件")

        video_path = base / config.video
        if not video_path.exists():
            return PublishResult(platform, PublishStatus.FAILED,
                                f"视频文件不存在: {video_path}")

        # 解析分区 tid
        tid = 21  # 默认: 生活/日常
        if config.partition:
            tid = PARTITION_MAP.get(config.partition, None)
            if tid is None:
                # 尝试直接当数字用
                try:
                    tid = int(config.partition)
                except ValueError:
                    logger.warning("未知分区: %s，使用默认(生活/日常=21)", config.partition)
                    tid = 21

        # 封面
        cover_path = None
        if config.cover:
            cp = base / config.cover
            if cp.exists():
                cover_path = str(cp)

        # 构建上传页
        _, _, _, VideoUploaderPage, VideoUploader_ = _lazy_import()
        page = VideoUploaderPage(
            path=str(video_path),
            title=config.title or "未命名视频",
            description=config.description or "",
        )

        # 标签处理 (B站限制10个，每个不超过20字)
        tags = (config.tags or [])[:10]
        tags = [t[:20] for t in tags]

        try:
            uploader = VideoUploader_(
                pages=[page],
                meta={
                    "title": config.title or "未命名视频",
                    "desc": config.description or "",
                    "tid": tid,
                    "tag": ",".join(tags) if tags else "日常",
                    "copyright": 1,  # 1=自制 2=转载
                },
                credential=self.credential,
                cover=cover_path,
            )

            result = self._run_async(uploader.start())

            # 提取 BV 号
            bvid = ""
            if isinstance(result, dict):
                bvid = result.get("bvid", "")

            return PublishResult(platform, PublishStatus.SUCCESS,
                                f"视频投稿成功", bvid)

        except Exception as e:
            logger.error("B站视频上传失败: %s", e, exc_info=True)
            return PublishResult(platform, PublishStatus.FAILED, f"上传失败: {e}")

    def publish_article(self, content_dir: str, config: PlatformConfig) -> PublishResult:
        """发布B站专栏文章"""
        base = Path(content_dir)
        platform = Platform.BILIBILI

        if not config.body:
            return PublishResult(platform, PublishStatus.FAILED, "未指定正文文件(body)")

        body_path = base / config.body
        if not body_path.exists():
            return PublishResult(platform, PublishStatus.FAILED,
                                f"正文文件不存在: {body_path}")

        with open(body_path, "r", encoding="utf-8") as f:
            body_md = f.read()

        # Markdown → HTML (B站专栏接受 HTML)
        import markdown as md_lib
        body_html = md_lib.markdown(body_md, extensions=["tables", "fenced_code"])

        # 分类
        category_id = 0
        if config.category:
            category_id = ARTICLE_CATEGORY_MAP.get(config.category, 0)

        try:
            _, article_mod, _, _, _ = _lazy_import()
            art = article_mod.Article(credential=self.credential)

            # 设置内容
            art.set_self_info({
                "title": config.title or "未命名文章",
                "content": body_html,
                "category": {"id": category_id} if category_id else {},
                "summary": config.description or "",
            })

            # 封面
            if config.cover:
                cp = base / config.cover
                if cp.exists():
                    cover_url = self._run_async(
                        article_mod.upload_image(cp, self.credential)
                    )
                    if cover_url:
                        art.set_self_info({"banner_url": cover_url})

            # 提交
            result = self._run_async(art.submit())

            cv_id = ""
            if isinstance(result, dict):
                cv_id = str(result.get("id", ""))

            return PublishResult(platform, PublishStatus.SUCCESS,
                                "专栏发布成功", f"cv{cv_id}" if cv_id else "")

        except Exception as e:
            logger.error("B站专栏发布失败: %s", e, exc_info=True)
            return PublishResult(platform, PublishStatus.FAILED, f"发布失败: {e}")
