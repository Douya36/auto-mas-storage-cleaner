"""插件由宿主读取 PLUGIN 时加载，独立扫描无需安装宿主依赖。"""

PLUGIN_API_VERSION = "6"
__all__ = ["PLUGIN", "PLUGIN_API_VERSION"]


def __getattr__(name: str):
    if name == "PLUGIN":
        from .plugin import Plugin

        return Plugin
    raise AttributeError(name)
