"""工具接口。工具是执行器唯一能调用的能力。"""

from __future__ import annotations

from typing import Any, Mapping, Protocol

Artifacts = dict[str, Any]


class Tool(Protocol):
    name: str
    requires: frozenset[str]
    """运行前必须已经存在的产物。"""
    produces: str
    """运行后写入的产物。"""

    def validate(self, params: Mapping[str, Any]) -> None:
        """参数不合规时抛出 InvalidPlan。"""
        ...

    def describe(self, params: Mapping[str, Any]) -> list[str]:
        """返回预览时展示给使用者的规则说明。"""
        ...

    def preflight(self, artifacts: Artifacts, params: Mapping[str, Any]) -> None:
        """预览阶段的快速检查，不产生结果。"""
        ...

    def run(self, artifacts: Artifacts, params: Mapping[str, Any]) -> Any:
        """返回产物。不得写文件或访问网络。"""
        ...
