"""多平台发布 Web 应用"""

import os
import logging
from pathlib import Path
from typing import Optional

from flask import Flask, render_template, jsonify, request, redirect, url_for, flash
from flask_cors import CORS

import sys
sys.path.insert(0, str(Path(__file__).parent.parent))

from config import load_config, get_bilibili_config, get_wechat_config, get_douyin_config, get_tiktok_config
from loader import load_publish_yaml
from models import Platform, PublishStatus, PublishResult, ContentType
from adapters.bilibili import BilibiliAdapter
from adapters.wechat_mp import WechatMPAdapter
from adapters.douyin import DouyinAdapter
from adapters.tiktok import TiktokAdapter
from history import add_record, get_records

app = Flask(__name__)
app.secret_key = "multi-publisher-secret-key-2024"
CORS(app)

CONTENT_ROOT = Path(__file__).parent.parent / "content"
CONTENT_ROOT.mkdir(exist_ok=True)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("web")


def get_configured_platforms() -> dict:
    """获取已配置的平台"""
    config = load_config()
    platforms = {}

    bili_cfg = get_bilibili_config(config)
    if bili_cfg:
        platforms[Platform.BILIBILI.value] = {"name": "B站", "config": bili_cfg}

    wx_cfg = get_wechat_config(config)
    if wx_cfg:
        platforms[Platform.WECHAT_MP.value] = {"name": "公众号", "config": wx_cfg}

    douyin_cfg = get_douyin_config(config)
    if douyin_cfg:
        platforms[Platform.DOUYIN.value] = {"name": "抖音", "config": douyin_cfg}

    tiktok_cfg = get_tiktok_config(config)
    if tiktok_cfg:
        platforms[Platform.TIKTOK.value] = {"name": "TikTok", "config": tiktok_cfg}

    return platforms


def get_content_dirs() -> list:
    """获取所有内容目录"""
    dirs = []
    if not CONTENT_ROOT.exists():
        return dirs

    for item in CONTENT_ROOT.iterdir():
        if item.is_dir():
            publish_yaml = item / "publish.yaml"
            if publish_yaml.exists():
                try:
                    task = load_publish_yaml(str(item))
                    dirs.append({
                        "name": item.name,
                        "path": str(item),
                        "title": task.title,
                        "content_type": task.content_type.value,
                        "platforms": [p.value for p in task.platforms.keys()],
                    })
                except Exception as e:
                    logger.warning("加载 %s 失败: %s", item.name, e)
                    dirs.append({
                        "name": item.name,
                        "path": str(item),
                        "title": item.name,
                        "content_type": "unknown",
                        "platforms": [],
                        "error": str(e),
                    })

    return dirs


def build_adapter(platform_key: str) -> Optional[object]:
    """构建单个平台适配器"""
    config = load_config()
    try:
        platform = Platform(platform_key)
    except ValueError:
        return None

    if platform == Platform.BILIBILI:
        cfg = get_bilibili_config(config)
        return BilibiliAdapter(cfg) if cfg else None
    elif platform == Platform.WECHAT_MP:
        cfg = get_wechat_config(config)
        return WechatMPAdapter(cfg) if cfg else None
    elif platform == Platform.DOUYIN:
        cfg = get_douyin_config(config)
        return DouyinAdapter(cfg) if cfg else None
    elif platform == Platform.TIKTOK:
        cfg = get_tiktok_config(config)
        return TiktokAdapter(cfg) if cfg else None

    return None


@app.route("/")
def index():
    """首页"""
    return render_template("index.html")


@app.route("/api/platforms")
def api_platforms():
    """获取已配置的平台列表"""
    platforms = get_configured_platforms()
    result = []
    for key, info in platforms.items():
        adapter = build_adapter(key)
        is_logged_in = False
        if adapter:
            try:
                is_logged_in = adapter.check_login()
            except Exception:
                pass
        result.append({
            "key": key,
            "name": info["name"],
            "configured": True,
            "logged_in": is_logged_in,
        })
    return jsonify({"platforms": result})


@app.route("/api/contents")
def api_contents():
    """获取内容列表"""
    contents = get_content_dirs()
    return jsonify({"contents": contents})


@app.route("/api/content/<name>")
def api_content_detail(name):
    """获取内容详情"""
    content_path = CONTENT_ROOT / name
    if not content_path.exists():
        return jsonify({"error": "Content not found"}), 404

    try:
        task = load_publish_yaml(str(content_path))
        files = []
        for item in content_path.iterdir():
            if item.is_file():
                files.append({
                    "name": item.name,
                    "size": item.stat().st_size,
                    "type": "video" if item.suffix in [".mp4", ".mov", ".avi", ".webm"] else
                            "image" if item.suffix in [".jpg", ".jpeg", ".png", ".gif", ".webp"] else
                            "document",
                })

        return jsonify({
            "name": name,
            "title": task.title,
            "content_type": task.content_type.value,
            "tags": task.tags,
            "cover": task.cover,
            "description": task.description,
            "platforms": [
                {
                    "key": p.value,
                    "enabled": pc.enabled,
                    "title": pc.title,
                    "video": pc.video,
                }
                for p, pc in task.platforms.items()
            ],
            "files": files,
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/publish", methods=["POST"])
def api_publish():
    """发布内容到指定平台"""
    data = request.json
    content_name = data.get("content")
    selected_platforms = data.get("platforms", [])
    dry_run = data.get("dry_run", False)

    if not content_name or not selected_platforms:
        return jsonify({"error": "Missing content or platforms"}), 400

    content_path = CONTENT_ROOT / content_name
    if not content_path.exists():
        return jsonify({"error": "Content not found"}), 404

    try:
        task = load_publish_yaml(str(content_path))
    except Exception as e:
        return jsonify({"error": f"Failed to load content: {e}"}), 400

    results = []

    for plat_key in selected_platforms:
        try:
            platform = Platform(plat_key)
        except ValueError:
            results.append({
                "platform": plat_key,
                "status": "failed",
                "message": f"Unknown platform: {plat_key}",
            })
            continue

        if platform not in task.platforms:
            results.append({
                "platform": plat_key,
                "status": "skipped",
                "message": "Platform not enabled in publish.yaml",
            })
            continue

        adapter = build_adapter(plat_key)
        if not adapter:
            results.append({
                "platform": plat_key,
                "status": "failed",
                "message": "Platform not configured",
            })
            continue

        if dry_run:
            results.append({
                "platform": plat_key,
                "status": "success",
                "message": "Dry run - would publish",
                "dry_run": True,
            })
            continue

        try:
            logged_in = adapter.check_login()
            if not logged_in:
                results.append({
                    "platform": plat_key,
                    "status": "failed",
                    "message": "Login status invalid",
                })
                continue

            pc = task.platforms[platform]
            result = adapter.publish(str(content_path), pc, task.content_type)

            results.append({
                "platform": plat_key,
                "status": result.status.value,
                "message": result.message,
                "resource_id": result.resource_id,
            })

        except Exception as e:
            logger.error("Publish to %s failed: %s", plat_key, e, exc_info=True)
            results.append({
                "platform": plat_key,
                "status": "failed",
                "message": str(e),
            })

    if not dry_run:
        for r in results:
            error_msg = r["message"] if r["status"] != "success" else ""
            try:
                add_record(
                    content_dir=str(content_path),
                    content_title=task.title,
                    platform=r["platform"],
                    status=r["status"],
                    resource_id=r.get("resource_id", ""),
                    error_message=error_msg,
                )
            except Exception as e:
                logger.warning(
                    "记录发布历史失败 (不影响发布结果): %s, platform=%s",
                    e, r["platform"], exc_info=True
                )

    return jsonify({
        "content": content_name,
        "results": results,
        "total": len(results),
        "success": sum(1 for r in results if r["status"] == "success"),
        "failed": sum(1 for r in results if r["status"] == "failed"),
    })


@app.route("/api/status/<platform>")
def api_check_status(platform):
    """检查平台登录状态"""
    adapter = build_adapter(platform)
    if not adapter:
        return jsonify({
            "platform": platform,
            "configured": False,
            "logged_in": False,
            "message": "Platform not configured",
        })

    try:
        logged_in = adapter.check_login()
        return jsonify({
            "platform": platform,
            "configured": True,
            "logged_in": logged_in,
            "message": "Logged in" if logged_in else "Login invalid",
        })
    except Exception as e:
        return jsonify({
            "platform": platform,
            "configured": True,
            "logged_in": False,
            "message": str(e),
        })


@app.route("/api/auth/douyin/url")
def api_douyin_auth_url():
    """获取抖音 OAuth 授权链接"""
    adapter = build_adapter("douyin")
    if not adapter:
        return jsonify({"error": "Douyin not configured"}), 400

    redirect_uri = url_for("api_douyin_auth_callback", _external=True)
    auth_url = adapter.get_authorization_url(redirect_uri)
    return jsonify({"auth_url": auth_url})


@app.route("/api/auth/douyin/callback")
def api_douyin_auth_callback():
    """抖音 OAuth 回调"""
    code = request.args.get("code")
    if not code:
        return jsonify({"error": "Missing code"}), 400

    adapter = build_adapter("douyin")
    if not adapter:
        return jsonify({"error": "Douyin not configured"}), 400

    try:
        token_data = adapter.fetch_token_by_code(code)
        flash("抖音授权成功！", "success")
        return redirect(url_for("index"))
    except Exception as e:
        flash(f"抖音授权失败: {e}", "error")
        return redirect(url_for("index"))


@app.route("/api/auth/tiktok/url")
def api_tiktok_auth_url():
    """获取 TikTok OAuth 授权链接"""
    adapter = build_adapter("tiktok")
    if not adapter:
        return jsonify({"error": "TikTok not configured"}), 400

    redirect_uri = url_for("api_tiktok_auth_callback", _external=True)
    auth_url = adapter.get_authorization_url(redirect_uri)
    return jsonify({"auth_url": auth_url})


@app.route("/api/auth/tiktok/callback")
def api_tiktok_auth_callback():
    """TikTok OAuth 回调"""
    code = request.args.get("code")
    if not code:
        return jsonify({"error": "Missing code"}), 400

    adapter = build_adapter("tiktok")
    if not adapter:
        return jsonify({"error": "TikTok not configured"}), 400

    try:
        redirect_uri = url_for("api_tiktok_auth_callback", _external=True)
        token_data = adapter.fetch_token_by_code(code, redirect_uri)
        flash("TikTok 授权成功！", "success")
        return redirect(url_for("index"))
    except Exception as e:
        flash(f"TikTok 授权失败: {e}", "error")
        return redirect(url_for("index"))


@app.route("/api/history")
def api_history():
    """获取发布历史记录"""
    try:
        limit = request.args.get("limit", 20, type=int)
        platform = request.args.get("platform")
        status = request.args.get("status")

        records = get_records(limit=limit, platform=platform, status=status)

        result = []
        for r in records:
            result.append({
                "publish_time": r.publish_time.isoformat(),
                "content_dir": r.content_dir,
                "content_title": r.content_title,
                "platform": r.platform,
                "status": r.status,
                "resource_id": r.resource_id,
                "error_message": r.error_message,
            })

        return jsonify({
            "records": result,
            "total": len(result),
            "limit": limit,
            "platform": platform,
            "status": status,
        })
    except Exception as e:
        logger.error("Failed to get history: %s", e, exc_info=True)
        return jsonify({"error": str(e)}), 500


@app.route("/api/contents/create", methods=["POST"])
def api_create_content():
    """创建新内容目录"""
    data = request.json
    name = data.get("name")
    title = data.get("title", name)
    content_type = data.get("content_type", "video")

    if not name:
        return jsonify({"error": "Name is required"}), 400

    content_path = CONTENT_ROOT / name
    if content_path.exists():
        return jsonify({"error": "Content already exists"}), 400

    try:
        content_path.mkdir(parents=True)

        publish_yaml = f"""# 自动生成的发布配置
type: {content_type}
title: "{title}"
tags: []
cover: null
description: ""

# ── B站 ──────────────────────────────────────────────────
bilibili:
  enabled: true
  video: video.mp4

# ── 公众号 ────────────────────────────────────────────────
wechat_mp:
  enabled: true
  video: video.mp4

# ── 抖音 ──────────────────────────────────────────────────
douyin:
  enabled: true
  video: video.mp4

# ── TikTok ────────────────────────────────────────────────
tiktok:
  enabled: true
  video: video.mp4
"""

        (content_path / "publish.yaml").write_text(publish_yaml, encoding="utf-8")

        return jsonify({
            "success": True,
            "name": name,
            "message": "Content created successfully",
        })

    except Exception as e:
        return jsonify({"error": str(e)}), 500


if __name__ == "__main__":
    print(f"Content root: {CONTENT_ROOT}")
    print(f"Configured platforms: {list(get_configured_platforms().keys())}")
    app.run(host="0.0.0.0", port=5000, debug=True, threaded=True)
