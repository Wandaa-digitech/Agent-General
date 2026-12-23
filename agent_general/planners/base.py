"""规划器接口。

规划器只负责把任务指令变成结构化计划，不接触文件内容，也不执行任何步骤。
计划无论来自哪个规划器，都要经过 Executor.validate 校验后才能执行。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from agent_general.models import Plan


@dataclass(frozen=True)
class PlanRequest:
    """交给规划器的全部信息。新增字段前须评估是否会被发送到外部服务。"""

    instruction: str


class Planner(Protocol):
    name: str

    def plan(self, request: PlanRequest) -> Plan:
        """返回计划；无法识别时抛出 UnsupportedRequest。"""
        ...
