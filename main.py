#!/usr/bin/env python3
"""
multi-publisher - 自媒体多平台一键发布工具

用法:
    python main.py publish ./my-content/          # 发布到所有启用平台
    python main.py publish ./my-content/ -p bilibili  # 仅发布到B站
    python main.py publish ./my-content/ --dry-run    # 仅校验不发布
    python main.py status                              # 检查各平台登录状态
"""

import argparse
import logging
import random
import sys
import time

from wcwidth import wcswidth

from rich.console import Console
from rich.panel import Panel
from rich.progress import Progress, SpinnerColumn, TextColumn
from rich.table import Table

from config import load_config, get_bilibili_config, get_wechat_config, get_douyin_config, get_tiktok_config
from loader import load_publish_yaml
from models import Platform, PublishStatus, PublishResult, ContentType
from adapters.bilibili import BilibiliAdapter
from adapters.wechat_mp import WechatMPAdapter
from adapters.douyin import DouyinAdapter
from adapters.tiktok import TiktokAdapter
from history import add_record, get_records

console = Console()
logger = logging.getLogger("multi-publisher")


def setup_logging(verbose: bool = False):
    """配置日志"""
    level = logging.DEBUG if verbose else logging.WARNING
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
        stream=sys.stderr,
    )


def build_adapters(config: dict) -> dict:
    """根据配置构建可用的适配器"""
    adapters = {}

    bili_cfg = get_bilibili_config(config)
    if bili_cfg:
        adapters[Platform.BILIBILI] = BilibiliAdapter(bili_cfg)

    wx_cfg = get_wechat_config(config)
    if wx_cfg:
        adapters[Platform.WECHAT_MP] = WechatMPAdapter(wx_cfg)

    douyin_cfg = get_douyin_config(config)
    if douyin_cfg:
        adapters[Platform.DOUYIN] = DouyinAdapter(douyin_cfg)

    tiktok_cfg = get_tiktok_config(config)
    if tiktok_cfg:
        adapters[Platform.TIKTOK] = TiktokAdapter(tiktok_cfg)

    return adapters


def cmd_status(args):
    """检查各平台登录状态"""
    config = load_config()
    adapters = build_adapters(config)

    if not adapters:
        console.print("[red]❌ 未配置任何平台，请创建 credentials.yaml[/red]")
        return

    console.print("\n[bold]📋 平台登录状态[/bold]\n")

    for platform, adapter in adapters.items():
        with Progress(
            SpinnerColumn(),
            TextColumn(f"检查 {platform.value}..."),
            console=console,
            transient=True,
        ) as progress:
            progress.add_task("", total=None)
            ok = adapter.check_login()

        if ok:
            console.print(f"  ✅ [green]{platform.value}[/green] — 已登录")
        else:
            console.print(f"  ❌ [red]{platform.value}[/red] — 未登录或凭据失效")

    console.print()


def _truncate_text(text: str, max_width: int = 30) -> str:
    """截断文本到指定终端显示宽度（考虑中文字符宽度为2）
    
    使用 wcwidth 精确计算显示宽度：
    - 英文字符/数字/半角符号: 宽度 1
    - 中文字符/全角符号: 宽度 2
    """
    width = wcswidth(text)
    if width <= max_width:
        return text
    
    ellipsis_width = wcswidth("…")
    target_width = max_width - ellipsis_width
    
    result = []
    current_width = 0
    for char in text:
        char_width = wcswidth(char)
        if current_width + char_width > target_width:
            break
        result.append(char)
        current_width += char_width
    
    return "".join(result) + "…"


def cmd_history(args):
    """查看发布历史"""
    limit = args.limit
    platform = args.platform
    status = args.status

    records = get_records(limit=limit, platform=platform, status=status)

    if not records:
        console.print("[yellow]📭 暂无发布历史记录[/yellow]")
        return

    table = Table(title="📜 发布历史记录")
    table.add_column("时间", style="cyan", no_wrap=True, min_width=19)
    table.add_column("标题", style="magenta")
    table.add_column("平台", style="blue", no_wrap=True, min_width=8)
    table.add_column("状态", style="green", no_wrap=True, min_width=6)
    table.add_column("Resource ID", style="dim", no_wrap=True, min_width=10)

    status_style = {
        "success": "green",
        "failed": "red",
        "skipped": "dim",
    }

    for r in records:
        time_str = r.publish_time.strftime("%Y-%m-%d %H:%M:%S")
        style = status_style.get(r.status, "white")
        table.add_row(
            time_str,
            _truncate_text(r.content_title, 30),
            r.platform,
            f"[{style}]{r.status}[/{style}]",
            r.resource_id or "-",
        )

    console.print(table)

    if status == "failed" or any(r.status == "failed" for r in records):
        console.print("\n[dim]💡 提示: 失败记录的详细错误信息可在 Web UI 中查看[/dim]")


def cmd_publish(args):
    """发布内容"""
    content_dir = args.content_dir
    dry_run = args.dry_run
    only_platform = args.platform

    # 加载配置
    config = load_config()
    adapters = build_adapters(config)

    if not adapters:
        console.print("[red]❌ 未配置任何平台，请创建 credentials.yaml[/red]")
        sys.exit(1)

    # 加载发布任务
    try:
        task = load_publish_yaml(content_dir)
    except (FileNotFoundError, ValueError) as e:
        console.print(f"[red]❌ {e}[/red]")
        sys.exit(1)

    # 确定要发布的平台
    target_platforms = list(task.platforms.keys())
    if only_platform:
        try:
            plat = Platform(only_platform)
            if plat not in task.platforms:
                console.print(f"[red]❌ 平台 {only_platform} 未在 publish.yaml 中启用[/red]")
                sys.exit(1)
            target_platforms = [plat]
        except ValueError:
            console.print(f"[red]❌ 未知平台: {only_platform}[/red]")
            console.print(f"   可选: {', '.join(p.value for p in Platform)}")
            sys.exit(1)

    # 展示任务信息
    plat_names = ", ".join(p.value for p in target_platforms)
    type_label = "视频" if task.content_type == ContentType.VIDEO else "图文"

    console.print(Panel(
        f"[bold]{task.title}[/bold]\n"
        f"类型: {type_label} | 平台: {plat_names}"
        + (" | [yellow]DRY RUN[/yellow]" if dry_run else ""),
        title="📦 发布任务",
        border_style="blue",
    ))

    if dry_run:
        console.print("\n[yellow]✅ 校验通过，dry-run 模式不实际发布[/yellow]\n")
        return

    # 依次发布
    results: list[PublishResult] = []

    for i, platform in enumerate(target_platforms):
        if platform not in adapters:
            results.append(PublishResult(
                platform, PublishStatus.SKIPPED,
                f"未配置 {platform.value} 凭据"))
            console.print(f"\n⏭️  [dim]{platform.value} — 未配置凭据，跳过[/dim]")
            continue

        adapter = adapters[platform]
        pc = task.platforms[platform]

        console.print(f"\n🚀 [bold]发布到 {platform.value}...[/bold]")

        # 检查登录
        with Progress(
            SpinnerColumn(),
            TextColumn("校验登录状态..."),
            console=console,
            transient=True,
        ) as progress:
            progress.add_task("", total=None)
            logged_in = adapter.check_login()

        if not logged_in:
            results.append(PublishResult(
                platform, PublishStatus.FAILED, "登录状态失效"))
            console.print(f"   ❌ [red]登录状态失效，请更新凭据[/red]")
            continue

        # 发布
        with Progress(
            SpinnerColumn(),
            TextColumn("发布中..."),
            console=console,
            transient=True,
        ) as progress:
            progress.add_task("", total=None)
            result = adapter.publish(content_dir, pc, task.content_type)

        results.append(result)

        if result.status == PublishStatus.SUCCESS:
            id_info = f" ({result.resource_id})" if result.resource_id else ""
            console.print(f"   ✅ [green]{result.message}{id_info}[/green]")
        else:
            console.print(f"   ❌ [red]{result.message}[/red]")

        # 平台间延迟
        if i < len(target_platforms) - 1:
            delay = random.uniform(2, 5)
            console.print(f"\n   ⏳ 等待 {delay:.1f}s...")
            time.sleep(delay)

    # 记录发布历史
    for r in results:
        error_msg = r.message if r.status != PublishStatus.SUCCESS else ""
        try:
            add_record(
                content_dir=content_dir,
                content_title=task.title,
                platform=r.platform.value,
                status=r.status.value,
                resource_id=r.resource_id,
                error_message=error_msg,
            )
        except Exception as e:
            logger.warning(
                "记录发布历史失败 (不影响发布结果): %s, platform=%s",
                e, r.platform.value, exc_info=True
            )

    # 汇总
    console.print("\n" + "─" * 50)
    console.print("[bold]📊 发布结果[/bold]\n")
    for r in results:
        icon = {"success": "✅", "failed": "❌", "skipped": "⏭️"}.get(r.status.value, "❓")
        id_info = f" → {r.resource_id}" if r.resource_id else ""
        color = {"success": "green", "failed": "red", "skipped": "dim"}.get(r.status.value, "white")
        console.print(f"  {icon} [{color}]{r.platform.value}{id_info}[/{color}]")

    console.print()

    # 有失败则退出码 1
    if any(r.status == PublishStatus.FAILED for r in results):
        sys.exit(1)


def main():
    parser = argparse.ArgumentParser(
        description="自媒体多平台一键发布工具",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="详细日志")
    sub = parser.add_subparsers(dest="command")

    # publish
    pub = sub.add_parser("publish", help="发布内容")
    pub.add_argument("content_dir", help="内容目录（包含 publish.yaml）")
    pub.add_argument("-p", "--platform", help="仅发布到指定平台")
    pub.add_argument("--dry-run", action="store_true", help="仅校验不发布")

    # status
    sub.add_parser("status", help="检查各平台登录状态")

    # history
    hist = sub.add_parser("history", help="查看发布历史记录")
    hist.add_argument("-l", "--limit", type=int, default=20, help="显示最近 N 条记录 (默认: 20)")
    hist.add_argument("-p", "--platform", help="按平台过滤 (如: bilibili)")
    hist.add_argument("-s", "--status", help="按状态过滤 (success/failed/skipped)")

    args = parser.parse_args()
    setup_logging(args.verbose)

    if args.command == "publish":
        cmd_publish(args)
    elif args.command == "status":
        cmd_status(args)
    elif args.command == "history":
        cmd_history(args)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
