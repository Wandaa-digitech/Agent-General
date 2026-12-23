"""各模块共用的数据结构。"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Mapping, Optional

from agent_general.errors import InvalidPlan


class TaskStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    FAILED = "failed"

    @property
    def label(self) -> str:
        return _STATUS_LABELS[self]


_STATUS_LABELS = {
    TaskStatus.PENDING: "待确认",
    TaskStatus.RUNNING: "运行中",
    TaskStatus.COMPLETED: "已完成",
    TaskStatus.CANCELLED: "已取消",
    TaskStatus.FAILED: "失败",
}


@dataclass(frozen=True)
class Step:
    """一个步骤只能指名一个已登记的工具，并携带结构化参数。"""

    tool: str
    params: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Plan:
    planner: str
    steps: tuple[Step, ...]

    def to_json(self) -> str:
        return json.dumps(
            {
                "planner": self.planner,
                "steps": [{"tool": s.tool, "params": dict(s.params)} for s in self.steps],
            },
            ensure_ascii=False,
            sort_keys=True,
        )

    @classmethod
    def from_json(cls, text: str) -> "Plan":
        try:
            raw = json.loads(text)
            steps = tuple(Step(tool=s["tool"], params=dict(s["params"])) for s in raw["steps"])
            return cls(planner=raw["planner"], steps=steps)
        except (ValueError, KeyError, TypeError) as exc:
            raise InvalidPlan("任务计划无法读取，请重新预览。") from exc


@dataclass(frozen=True)
class Task:
    """任务记录。不含任务指令原文，也不含输入文件中的业务数据。"""

    id: str
    status: TaskStatus
    plan_json: str
    input_path: str
    input_sha256: str
    input_size: int
    created_at: str
    started_at: Optional[str] = None
    finished_at: Optional[str] = None
    report_name: Optional[str] = None
    error: Optional[str] = None
