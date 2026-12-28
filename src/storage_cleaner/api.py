"""本机工具网关。目录由宿主指定，文件遍历和回收在工作线程执行。"""

from pathlib import Path

from auto_mas_core import Config, plugin_route
from auto_mas_core.services import run_in_worker
from auto_mas_core.utils import get_logger
from fastapi import HTTPException, Request

from .cleaner import clean, preview
from .scanner import scan

logger = get_logger("StorageCleaner")


def _roots() -> tuple[Path, Path]:
    data = Path(Config.data_path)
    try:
        from auto_mas_core import History

        history = Path(History.root)
    except (ImportError, AttributeError, RuntimeError):
        history = data.parent / "history"
    return history, data


class StorageCleanerRoutes:
    @plugin_route("/scan", methods=["POST"], local_tool=True)
    async def scan_storage(self, request: Request) -> dict:
        roots = _roots()
        return await run_in_worker(lambda: scan(*roots).report())

    @plugin_route("/preview", methods=["POST"], local_tool=True)
    async def preview_storage(self, request: Request) -> dict:
        body = await request.json()
        groups = body.get("groups") if isinstance(body, dict) else None
        if not isinstance(groups, list) or not all(isinstance(g, str) for g in groups):
            raise HTTPException(400, "请选择需要清理的分组")
        roots = _roots()
        return await run_in_worker(lambda: preview(*roots, groups))

    @plugin_route("/clean", methods=["POST"], local_tool=True)
    async def clean_storage(self, request: Request) -> dict:
        body = await request.json()
        files = body.get("files") if isinstance(body, dict) else None
        if not isinstance(files, dict) or not files:
            raise HTTPException(400, "请先预览需要清理的文件")
        roots = _roots()
        result = await run_in_worker(lambda: clean(*roots, files))
        logger.info(f"已移入回收站 {result['count']} 个文件，跳过 {len(result['skipped'])} 个")
        return result
