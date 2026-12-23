"""规划器登记处。接入新规划器时在这里登记，其他模块无需改动。"""

from __future__ import annotations

from typing import Callable

from agent_general.errors import PlannerUnavailable
from agent_general.planners.base import Planner, PlanRequest
from agent_general.planners.offline import OfflinePlanner

DEFAULT_PLANNER = "offline"

_FACTORIES: dict[str, Callable[[], Planner]] = {"offline": OfflinePlanner}

# 仅占位。启用前须确认登录与计费方式、外发内容预览和使用者授权（见 docs/PLAN.md 第二轮）。
RESERVED_PLANNERS = {"gpt": "GPT", "claude": "Claude"}


def create_planner(name: str = DEFAULT_PLANNER) -> Planner:
    if name in _FACTORIES:
        return _FACTORIES[name]()
    if name in RESERVED_PLANNERS:
        raise PlannerUnavailable(
            f"{RESERVED_PLANNERS[name]} 规划器尚未启用，未发起任何网络请求。请使用离线模式。"
        )
    raise PlannerUnavailable(f"没有名为 {name} 的规划器。")


__all__ = ["DEFAULT_PLANNER", "RESERVED_PLANNERS", "PlanRequest", "Planner", "create_planner"]
