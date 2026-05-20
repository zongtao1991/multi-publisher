"""发布历史记录管理

使用 filelock 确保并发安全：
- 所有读写操作都在文件锁保护下进行
- load→append→save 整个操作是原子的
- 支持多进程和多线程并发
- 锁超时/写入失败不会向上抛出异常，仅打 warning 日志
"""

import json
import logging
import os
import tempfile
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from filelock import FileLock, Timeout

from models import HistoryRecord


logger = logging.getLogger("history")

HISTORY_FILE = Path(__file__).parent / "publish_history.json"
LOCK_FILE = Path(__file__).parent / "publish_history.json.lock"

_lock = FileLock(LOCK_FILE, timeout=10)


def _load_records_unsafe() -> List[dict]:
    """加载所有历史记录（无锁版本，仅在持有锁时调用）"""
    if not HISTORY_FILE.exists():
        return []
    try:
        with open(HISTORY_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            if not isinstance(data, list):
                return []
            return data
    except (json.JSONDecodeError, IOError) as e:
        logger.warning("加载历史记录文件失败: %s", e)
        return []


def _save_records_unsafe(records: List[dict]):
    """保存记录到文件（无锁版本，仅在持有锁时调用）
    
    使用临时文件+原子重命名确保：
    1. 写入过程中崩溃不会损坏原文件
    2. 其他进程看到的要么是完整的旧文件，要么是完整的新文件
    """
    temp_fd, temp_path = tempfile.mkstemp(dir=HISTORY_FILE.parent, suffix=".tmp")
    try:
        with os.fdopen(temp_fd, "w", encoding="utf-8") as f:
            json.dump(records, f, ensure_ascii=False, indent=2)
        if os.name == "nt":
            if HISTORY_FILE.exists():
                HISTORY_FILE.unlink()
            os.rename(temp_path, HISTORY_FILE)
        else:
            os.replace(temp_path, HISTORY_FILE)
    except Exception as e:
        if os.path.exists(temp_path):
            try:
                os.unlink(temp_path)
            except Exception:
                pass
        raise e


def add_record(
    content_dir: str,
    content_title: str,
    platform: str,
    status: str,
    resource_id: str = "",
    error_message: str = "",
):
    """添加一条发布历史记录
    
    并发安全：整个 load→append→save 操作在文件锁保护下原子执行
    
    异常处理：
    - 锁超时或写入失败时，仅打 warning 日志，不向上抛出异常
    - 历史记录写失败不会影响发布流程
    """
    record = HistoryRecord(
        publish_time=datetime.now(),
        content_dir=content_dir,
        content_title=content_title,
        platform=platform,
        status=status,
        resource_id=resource_id,
        error_message=error_message,
    )
    
    try:
        with _lock:
            records = _load_records_unsafe()
            records.append(record.to_dict())
            _save_records_unsafe(records)
    except Timeout:
        logger.warning(
            "写入历史记录超时 (10s)，记录可能丢失: "
            "platform=%s, status=%s, title=%s",
            platform, status, content_title
        )
    except Exception as e:
        logger.warning(
            "写入历史记录失败: %s, platform=%s, status=%s, title=%s",
            e, platform, status, content_title, exc_info=True
        )


def get_records(
    limit: int = 20,
    platform: Optional[str] = None,
    status: Optional[str] = None,
) -> List[HistoryRecord]:
    """获取历史记录，支持过滤和限制条数
    
    并发安全：在文件锁保护下读取，确保读到的数据是一致的
    
    异常处理：
    - 锁超时时返回空列表并打 warning 日志
    
    Args:
        limit: 最多返回的记录数（按时间倒序，最新的在前）
        platform: 按平台过滤，如 "bilibili"
        status: 按状态过滤，如 "success", "failed", "skipped"
    
    Returns:
        符合条件的历史记录列表
    """
    try:
        with _lock:
            records = _load_records_unsafe()
    except Timeout:
        logger.warning("读取历史记录超时，返回空列表")
        return []
    except Exception as e:
        logger.warning("读取历史记录失败: %s", e, exc_info=True)
        return []
    
    result = []
    for r in reversed(records):
        if platform and r.get("platform") != platform:
            continue
        if status and r.get("status") != status:
            continue
        try:
            result.append(HistoryRecord.from_dict(r))
        except Exception as e:
            logger.warning("解析历史记录失败: %s, record=%s", e, r)
            continue
        if len(result) >= limit:
            break
    
    return result


def get_all_records() -> List[HistoryRecord]:
    """获取所有历史记录（按时间倒序）
    
    并发安全：在文件锁保护下读取
    """
    try:
        with _lock:
            records = _load_records_unsafe()
    except Timeout:
        logger.warning("读取历史记录超时，返回空列表")
        return []
    except Exception as e:
        logger.warning("读取历史记录失败: %s", e, exc_info=True)
        return []
    
    result = []
    for r in reversed(records):
        try:
            result.append(HistoryRecord.from_dict(r))
        except Exception as e:
            logger.warning("解析历史记录失败: %s, record=%s", e, r)
            continue
    return result
