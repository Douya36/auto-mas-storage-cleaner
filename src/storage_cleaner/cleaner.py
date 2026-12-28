"""预览固定候选清单。执行时重新检查可选性、任务状态和文件角色。"""

import sqlite3
from collections.abc import Callable
from contextlib import closing
from pathlib import Path

from .models import RULES
from .scanner import scan


def preview(history_dir: Path, data_dir: Path, groups: list[str]) -> dict:
    selected = set(groups)
    snapshot = scan(history_dir, data_dir)
    items = [f for f in snapshot.files if f.selectable and f.group in selected]
    roles = {f.role for f in items}
    return {
        "files": {f.path: f.category for f in items},
        "impacts": [f"{rule.label} · {rule.impact}" for role, rule in RULES.items() if role in roles],
        "size": sum(f.size for f in items),
        "count": len(items),
        "warnings": snapshot.warnings,
    }


def _sync(db_path: Path, ids: list[str]) -> None:
    # 回收过程不持有写锁。只更新已成功回收的附件，主日志不修改 records。
    if db_path.is_symlink():
        raise OSError("history.db 是符号链接")
    with closing(sqlite3.connect(db_path.absolute().as_uri() + "?mode=rw", uri=True)) as db, db:
        db.executemany(
            "UPDATE attachments SET available=0, unavailable_reason='recycled' WHERE id=?",
            [(aid,) for aid in ids],
        )


def clean(
    history_dir: Path, data_dir: Path, files: dict[str, str], *,
    trash_fn: Callable[[str], None] | None = None,
) -> dict:
    if trash_fn is None:
        from send2trash import send2trash as trash_fn

    roots = {"history": history_dir.resolve(), "data": data_dir.resolve()}
    current = scan(history_dir, data_dir)
    allowed = {f.path: f for f in current.files if f.selectable}
    skipped = []
    ids = []
    parents = set()
    count = size = 0
    for key, category in files.items():
        item = allowed.get(key)
        if item is None or item.category != category:
            skipped.append({"path": key, "reason": "文件已变化、不在扫描范围或受保护"})
            continue

        folder, relative = item.path.split("/", 1)
        root = roots[folder]
        target = root / relative
        try:
            resolved = target.resolve(strict=True)
            if target.is_symlink() or not resolved.is_relative_to(root) or not resolved.is_file():
                raise OSError("目标不是原目录内的普通文件")
            trash_fn(str(target))
        except Exception as exc:
            # Windows 回收站也可能抛出 COM 异常，失败只影响当前文件。
            skipped.append({"path": key, "reason": str(exc)})
            continue

        count += 1
        size += item.size
        if item.attachment_id:
            ids.append(item.attachment_id)
        parents.add((target.parent, root))

    if ids:
        try:
            _sync(roots["data"] / "history.db", ids)
        except (sqlite3.Error, OSError) as exc:
            current.warnings.append(f"文件已移入回收站，但 {len(ids)} 个附件状态同步失败。{exc}")

    # rmdir 只会移除空目录，遇到仍含文件的目录就停止。
    for parent, root in parents:
        while parent != root:
            try:
                parent.rmdir()
            except OSError:
                break
            parent = parent.parent
    return {"count": count, "size": size, "skipped": skipped, "warnings": current.warnings}
