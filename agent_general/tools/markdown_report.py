"""把汇总结果排版为中文 Markdown 报告。"""

from __future__ import annotations

from typing import Any, Mapping

from agent_general.errors import InvalidPlan
from agent_general.text import markdown_cell
from agent_general.tools.base import Artifacts
from agent_general.tools.csv_summary import CsvSummary


class MarkdownReportTool:
    name = "report.markdown"
    requires = frozenset({"source", "summary", "task_id", "generated_at"})
    produces = "report"

    def validate(self, params: Mapping[str, Any]) -> None:
        if params:
            raise InvalidPlan("报告步骤不接受参数。")

    def describe(self, params: Mapping[str, Any]) -> list[str]:
        return ["生成中文 Markdown 报告，列出行数、分类小计、总计，以及异常行的行号和原因。"]

    def preflight(self, artifacts: Artifacts, params: Mapping[str, Any]) -> None:
        return None

    def run(self, artifacts: Artifacts, params: Mapping[str, Any]) -> str:
        summary: CsvSummary = artifacts["summary"]
        lines = [
            "# CSV 分类汇总报告",
            "",
            f"- 任务编号：{artifacts['task_id']}",
            f"- 生成时间：{artifacts['generated_at']}",
            f"- 输入文件：{markdown_cell(artifacts['source'].name)}",
            "",
            "## 概览",
            "",
            "| 项目 | 数值 |",
            "| --- | ---: |",
            f"| 有效行数 | {summary.valid_rows} |",
            f"| 异常行数 | {len(summary.issues)} |",
            f"| 空白行数（已跳过） | {summary.blank_rows} |",
            f"| 金额总计 | {summary.total:.{summary.scale}f} |",
            "",
            "## 分类小计",
            "",
        ]
        if summary.subtotals:
            lines += ["| 类别 | 有效行数 | 金额小计 |", "| --- | ---: | ---: |"]
            lines += [
                f"| {markdown_cell(s.category)} | {s.rows} | {s.amount:.{summary.scale}f} |"
                for s in summary.subtotals
            ]
        else:
            lines.append("没有可汇总的有效行。")
        lines += ["", "## 异常清单", ""]
        if summary.issues:
            lines += [
                "以下各行未计入小计和总计。行号对应原文件，表头为第 1 行。",
                "",
                "| 行号 | 原因 |",
                "| ---: | --- |",
            ]
            lines += [f"| {issue.line} | {issue.reason} |" for issue in summary.issues]
        else:
            lines.append("未发现异常行。")
        return "\n".join(lines) + "\n"
