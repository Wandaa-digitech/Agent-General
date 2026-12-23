"""校验并执行计划。

所有计划都按不可信输入处理，包括从数据库读回的和未来由模型生成的。
"""

from __future__ import annotations

from typing import Iterable, Mapping, Optional

from agent_general.errors import InvalidPlan
from agent_general.models import Plan
from agent_general.source import SourceFile
from agent_general.tools import Tool, default_tools

_INITIAL_ARTIFACTS = frozenset({"source", "task_id", "generated_at"})
_FINAL_ARTIFACT = "report"
_MAX_STEPS = 20


class Executor:
    def __init__(self, tools: Optional[Iterable[Tool]] = None) -> None:
        self._tools: Mapping[str, Tool] = {
            tool.name: tool for tool in (default_tools() if tools is None else tools)
        }

    def validate(self, plan: Plan) -> None:
        if not 1 <= len(plan.steps) <= _MAX_STEPS:
            raise InvalidPlan(f"计划必须包含 1 至 {_MAX_STEPS} 个步骤。")
        available = set(_INITIAL_ARTIFACTS)
        for number, step in enumerate(plan.steps, start=1):
            tool = self._tools.get(step.tool) if isinstance(step.tool, str) else None
            if tool is None:
                raise InvalidPlan(f"计划第 {number} 步使用了未登记的工具，已拒绝执行。")
            tool.validate(step.params)
            if not tool.requires <= available:
                raise InvalidPlan(f"计划第 {number} 步缺少前置步骤，已拒绝执行。")
            if tool.produces in available:
                raise InvalidPlan(f"计划第 {number} 步会覆盖已有结果，已拒绝执行。")
            available.add(tool.produces)
        if _FINAL_ARTIFACT not in available:
            raise InvalidPlan("计划没有生成报告的步骤，已拒绝执行。")

    def describe(self, plan: Plan) -> list[str]:
        self.validate(plan)
        return [
            line for step in plan.steps for line in self._tools[step.tool].describe(step.params)
        ]

    def preflight(self, plan: Plan, source: SourceFile) -> None:
        self.validate(plan)
        for step in plan.steps:
            self._tools[step.tool].preflight({"source": source}, step.params)

    def execute(self, plan: Plan, source: SourceFile, *, task_id: str, generated_at: str) -> str:
        self.validate(plan)
        artifacts = {"source": source, "task_id": task_id, "generated_at": generated_at}
        for step in plan.steps:
            tool = self._tools[step.tool]
            artifacts[tool.produces] = tool.run(artifacts, step.params)
        return artifacts[_FINAL_ARTIFACT]
