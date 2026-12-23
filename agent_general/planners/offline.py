"""离线规划器：只接受下面列明的指令，其余一律拒绝。"""

from __future__ import annotations

import re
import unicodedata

from agent_general.errors import UnsupportedRequest
from agent_general.models import Plan, Step
from agent_general.planners.base import PlanRequest

SUPPORTED_INSTRUCTIONS = (
    "汇总这份 CSV，按类别求金额合计，标出异常行",
    "汇总这份 CSV，按类别求金额合计",
    "按类别汇总金额",
)

_IGNORED = re.compile(r"[\s,.;!?、。]+")


def _normalize(text: str) -> str:
    """忽略空白、常见标点、全半角和大小写差异，不做语义推断。"""
    return _IGNORED.sub("", unicodedata.normalize("NFKC", text)).casefold()


_KNOWN = frozenset(_normalize(text) for text in SUPPORTED_INSTRUCTIONS)


class OfflinePlanner:
    name = "offline"

    def plan(self, request: PlanRequest) -> Plan:
        if _normalize(request.instruction) not in _KNOWN:
            options = "\n".join(f"  - {text}" for text in SUPPORTED_INSTRUCTIONS)
            raise UnsupportedRequest(
                f"暂不支持这条指令，未执行任何操作。离线模式目前支持：\n{options}"
            )
        return Plan(
            planner=self.name,
            steps=(
                Step("csv.summarize", {"group_by": "category", "value": "amount"}),
                Step("report.markdown"),
            ),
        )
