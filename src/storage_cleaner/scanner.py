"""按磁盘实际大小统计，history.db 仅用于解析历史文件的归属。"""

import os
import re
import sqlite3
from collections.abc import Iterator
from contextlib import closing
from datetime import date
from pathlib import Path

from .models import File, Scan

AGES = (0, 3, 7, 15, 31)
ATTACHMENT_ROLES = {"worker_log", "native_log", "project_log", "failure_screenshot", "main_log"}
UUID = re.compile(r"[\da-f]{8}-(?:[\da-f]{4}-){3}[\da-f]{12}", re.I)
STAMP = re.compile(r"(\d{8}-\d{6})(?:-(\d+))?$")


def _age(day: str, timestamp: float, today: date) -> int:
    try:
        recorded = date.fromisoformat(day or "")
    except ValueError:
        recorded = date.fromtimestamp(timestamp)
    days = max(0, (today - recorded).days)
    return max(lower for lower in AGES if lower <= days)


def _history_index(db_path: Path, today: date) -> dict:
    index = {}
    records = {}
    if not db_path.exists():
        return index
    if db_path.is_symlink():
        raise OSError("history.db 是符号链接")
    uri = db_path.absolute().as_uri() + "?mode=ro"
    # 离线 WAL 库以不可变方式打开，避免扫描本身创建 -shm 和 -wal 文件。
    # 正在使用的 WAL 必须参与读取，否则会漏掉最近的归档。
    if not db_path.with_suffix(".db-wal").exists():
        uri += "&immutable=1"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        for rid, status, day, stamp, log in db.execute(
            "SELECT id, status, date, timestamp, log_path FROM records"
        ):
            if status in ("error", "cancelled"):
                status = "error"
            elif status != "success":
                status = "protected"
            age = _age(day, stamp, today)
            records[rid] = status, age
            if log:
                index[log.replace("\\", "/")] = ("main_log", status, age, None)

        for aid, rid, role, path in db.execute(
            "SELECT id, record_id, role, relative_path FROM attachments WHERE relative_path IS NOT NULL"
        ):
            status, age = records.get(rid, ("protected", None))
            if role not in ATTACHMENT_ROLES:
                role = "protected"
            index[path.replace("\\", "/")] = (role, status, age, aid)
    return index


def _files(root: Path, warnings: list[str]) -> Iterator[tuple[Path, int]]:
    """不跟随指向其他目录的符号链接或 Windows 联接。"""
    if not root.exists():
        return
    if root.is_symlink() or root.is_junction():
        warnings.append(f"已跳过链接目录 {root.name}")
        return
    pending = [root]
    while pending:
        try:
            with os.scandir(pending.pop()) as entries:
                for entry in entries:
                    try:
                        if entry.is_symlink() or entry.is_junction():
                            continue
                        if entry.is_dir():
                            pending.append(Path(entry.path))
                        elif entry.is_file():
                            yield Path(entry.path).relative_to(root), entry.stat().st_size
                    except OSError as exc:
                        warnings.append(str(exc))
        except OSError as exc:
            warnings.append(str(exc))


def _data_role(rel: Path) -> str:
    parts = rel.parts
    if parts == ("plugin-market-cache.json",):
        return "market"
    if len(parts) >= 2 and parts[0] in ("downloads", "cache"):
        return parts[0]
    if parts[0] == "maa_update" and rel.name == "package.zip":
        return "maa_update"
    if (len(parts) > 2 and parts[:2] == ("maa_resource_update", "stage")
            and rel.name not in ("state.json", "manifest.json")):
        return "maa_resource_update"
    return "protected"


def _backup(rel: Path) -> tuple[tuple[str, ...], tuple[str, int]] | None:
    # 槽位包含备份根、脚本、账号等所有时间戳之前的目录。一个快照可以有多层文件。
    parts = rel.parts
    project = parts[0] == "maafw_project_state"
    start = 1 if UUID.fullmatch(parts[0]) else 0
    if len(parts) < start + 3 or (not project and not parts[start].endswith("Backups")):
        return None
    for i in range(start + 1, len(parts) - 1):
        # 项目更新快照的目录名还带有版本变更前缀。
        match = STAMP.search(parts[i]) if project else STAMP.fullmatch(parts[i])
        if match:
            return parts[:i], (match[1], int(match[2] or 0))
    return None


def scan(history_dir: Path, data_dir: Path, *, today: date | None = None) -> Scan:
    result = Scan()
    try:
        if data_dir.is_symlink() or data_dir.is_junction():
            raise OSError("data 是链接目录")
        index = _history_index(data_dir / "history.db", today or date.today())
    except (sqlite3.Error, OSError, ValueError, TypeError, OverflowError) as exc:
        result.warnings.append(f"无法读取历史索引，本次保护全部历史文件。{exc}")
        index = None

    for rel, size in _files(history_dir, result.warnings):
        path = rel.as_posix()
        info = index.get(path) if index is not None else None
        if info:
            role, status, age, aid = info
            if status == "protected":
                role = "protected"
        else:
            status, age, aid = "orphan", None, None
            role = "orphan" if rel.suffix.lower() in {".log", ".png", ".jpg", ".jpeg"} else "protected"
            if index is None:
                role = status = "protected"
        result.files.append(File("history/" + path, size, role, status, age, aid))

    backups = []
    newest = {}
    for rel, size in _files(data_dir, result.warnings):
        item = File("data/" + rel.as_posix(), size, _data_role(rel))
        result.files.append(item)
        if backup := _backup(rel):
            slot, stamp = backup
            newest[slot] = max(stamp, newest.get(slot, stamp))
            backups.append((item, slot, stamp))
    for item, slot, stamp in backups:
        item.role = "latest" if stamp == newest[slot] else "past"
    return result
