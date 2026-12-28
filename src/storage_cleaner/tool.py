"""工具列表只展示静态标签，扫描由用户手动发起。"""

from auto_mas_core import TagItem, ToolEntry, virtual_field


class StorageCleanerTool(ToolEntry):
    @virtual_field("ui.tag")
    def compute_tag(self) -> TagItem:
        return TagItem(text="按需扫描", color="blue")
