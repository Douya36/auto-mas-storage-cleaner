"""磁盘文件与界面分组共用的清理规则。"""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Rule:
    label: str
    risk: str
    impact: str


RULES = {
    "native_log": Rule("原生调试日志 · 2.log", "safe", "保留历史列表、公招和掉落统计及主摘要，仅无法查看底层帧级调试日志。"),
    "project_log": Rule("脚本日志 · 3.log", "safe", "保留历史列表、公招和掉落统计及主摘要，仅无法查看脚本 Agent 详细输出。"),
    "worker_log": Rule("启动诊断日志 · 1.log", "optional", "无法回看加载原生库与环境时的启动诊断。"),
    "failure_screenshot": Rule("报错截图", "optional", "统计保留，无法再查看历史报错现场截图。"),
    "main_log": Rule("主摘要日志 · 0.log", "optional", "保留历史条目、公招和掉落统计，点开历史将看不到主摘要日志文本。"),
    "orphan": Rule("未索引的日志与截图", "optional", "没有对应的历史索引，移走后无法再从原目录查看这些文件。"),
    "downloads": Rule("下载器包缓存", "safe", "需要时会重新下载对应安装包。"),
    "maa_update": Rule("MAA 软件更新包", "safe", "仅移走 package.zip，下次更新可能需重新下载，保留更新状态和清单。"),
    "maa_resource_update": Rule("MAA 资源更新暂存", "safe", "下次更新需重新准备暂存资源，保留更新状态和清单。"),
    "cache": Rule("接口解析缓存", "safe", "下次读取接口需要重新解析，首次打开可能稍慢。"),
    "market": Rule("插件市场缓存", "safe", "下次打开插件市场需联网重新获取列表。"),
    "past": Rule("过往备份", "optional", "无法回滚到更早的历史版本，每个配置槽位的最新一份仍会保留。"),
    "latest": Rule("同类最新备份", "protected", "每个配置槽位最新的一份完整备份，仅作提醒，禁止清理。"),
    "protected": Rule("核心与未识别数据", "protected", "数据库、当前配置、运行资源及未匹配规则的文件仅统计占用。"),
}


@dataclass
class File:
    path: str  # 带 history/ 或 data/ 前缀，相对宿主目录
    size: int
    role: str
    status: str = ""
    age: int | None = None  # 档位起始天数
    attachment_id: str | None = None

    @property
    def selectable(self) -> bool:
        return RULES[self.role].risk != "protected"

    @property
    def category(self) -> str:
        """预览后只复核状态和角色，避免跨午夜后日期档位变化。"""
        return f"{self.status}/{self.role}" if self.status else self.role

    @property
    def group(self) -> str:
        return "/".join(str(part) for part in (self.status, self.age, self.role) if part not in ("", None))


@dataclass
class Scan:
    files: list[File] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def report(self) -> dict:
        groups = {}
        for item in self.files:
            if item.group not in groups:
                rule = RULES[item.role]
                groups[item.group] = {
                    "id": item.group, "root": item.path.split("/", 1)[0],
                    "status": item.status, "age": item.age, "role": item.role,
                    "label": rule.label, "risk": rule.risk, "impact": rule.impact,
                    "selectable": item.selectable, "size": 0, "count": 0,
                }
            groups[item.group]["size"] += item.size
            groups[item.group]["count"] += 1
        return {
            "size": sum(g["size"] for g in groups.values()),
            "count": len(self.files),
            "groups": list(groups.values()),
            "warnings": self.warnings,
        }
