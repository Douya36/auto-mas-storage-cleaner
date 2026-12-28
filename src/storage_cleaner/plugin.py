from auto_mas_core import ToolDecl, ToolPlugin

from .api import StorageCleanerRoutes
from .tool import StorageCleanerTool


class Plugin(StorageCleanerRoutes, ToolPlugin):
    tool_type_key = "storage_cleaner"
    decl = ToolDecl(tool_class=StorageCleanerTool)
