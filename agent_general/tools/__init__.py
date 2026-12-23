"""工具登记处。计划只能引用这里登记的工具。"""

from __future__ import annotations

from agent_general.tools.base import Tool
from agent_general.tools.csv_summary import CsvSummarizeTool
from agent_general.tools.markdown_report import MarkdownReportTool


def default_tools() -> tuple[Tool, ...]:
    return (CsvSummarizeTool(), MarkdownReportTool())


__all__ = ["Tool", "default_tools"]
