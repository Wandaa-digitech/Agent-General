"""按类别汇总 CSV 金额。文件内容只作为数据处理。"""

from __future__ import annotations

import csv
import io
import re
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from decimal import Context, Decimal, Inexact
from typing import Any, Iterator, Mapping

from agent_general.errors import InputError, InvalidPlan
from agent_general.source import MAX_INPUT_BYTES, SourceFile
from agent_general.text import visible
from agent_general.tools.base import Artifacts

# 只接受 ASCII 数字的普通写法。Decimal 本身还接受 1e5、NaN、1_000 和全角数字，这里一律视为无效。
_AMOUNT = re.compile(r"[+-]?[0-9]{1,18}(?:\.[0-9]{1,6})?")
_MIN_SCALE = 2

# 异常清单和分类小计各自的条数上限，避免内存和报告随异常文件无限增长。
MAX_REPORT_ROWS = 100_000
# 类别名会写进报告，必须限制长度；不进报告的列不受此限制。
MAX_CATEGORY_CHARS = 200

_FIELD_LIMIT_LOCK = threading.Lock()


@dataclass(frozen=True)
class Subtotal:
    category: str
    rows: int
    amount: Decimal


@dataclass(frozen=True)
class RowIssue:
    line: int
    reason: str


@dataclass(frozen=True)
class CsvSummary:
    subtotals: tuple[Subtotal, ...]
    issues: tuple[RowIssue, ...]
    total: Decimal
    valid_rows: int
    blank_rows: int
    scale: int
    """小计和总计统一显示的小数位数，足以精确表示每一笔金额。"""


@contextmanager
def _long_fields_allowed() -> Iterator[None]:
    """解析期间放宽单个字段 131072 字符的默认限制，文件大小已另有上限。

    该限制由整个进程共用，因此用完必须恢复；加锁避免并行任务互相覆盖。
    """
    with _FIELD_LIMIT_LOCK:
        previous = csv.field_size_limit(MAX_INPUT_BYTES)
        try:
            yield
        finally:
            csv.field_size_limit(previous)


def _decode(source: SourceFile) -> str:
    try:
        text = source.data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise InputError(
            "文件不是 UTF-8 编码。请在 Excel 中另存为“CSV UTF-8（逗号分隔）”后重新预览。"
        ) from exc
    if "\0" in text:
        raise InputError("文件含有空字符，不是有效的文本 CSV。请重新导出后再预览。")
    if not text.strip():
        raise InputError("文件为空。请提供包含表头和数据的 CSV。")
    return text


def _records(text: str) -> Iterator[tuple[int, list[str]]]:
    """逐条返回（起始行号，字段）。字段内可以换行，因此行号取记录的第一行。"""
    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    while True:
        start = reader.line_num + 1
        try:
            row = next(reader)
        except StopIteration:
            return
        except csv.Error as exc:
            raise InputError(
                f"从第 {start} 行开始的 CSV 格式有误，请检查引号是否成对，修正后重新预览。"
            ) from exc
        yield start, row


def _locate_columns(header: list[str], params: Mapping[str, Any]) -> tuple[int, int]:
    names = [name.strip() for name in header]
    wanted = (params["group_by"], params["value"])
    missing = [name for name in wanted if name not in names]
    if missing:
        raise InputError(f"表头缺少列：{'、'.join(missing)}。请在第 1 行补充后重新预览。")
    repeated = [name for name in wanted if names.count(name) > 1]
    if repeated:
        raise InputError(f"表头中有重复的列：{'、'.join(repeated)}。请只保留一列后重新预览。")
    return names.index(wanted[0]), names.index(wanted[1])


def _row_problems(
    row: list[str], column_count: int, group_index: int, value_index: int
) -> list[str]:
    if len(row) != column_count:
        return [f"列数不符（应为 {column_count} 列，实为 {len(row)} 列）"]
    problems = []
    category = row[group_index].strip()
    if not category:
        problems.append("缺少类别")
    elif len(category) > MAX_CATEGORY_CHARS:
        problems.append("类别过长")
    amount = row[value_index].strip()
    if not amount:
        problems.append("缺少金额")
    elif not _AMOUNT.fullmatch(amount):
        problems.append("金额无效")
    return problems


class CsvSummarizeTool:
    name = "csv.summarize"
    requires = frozenset({"source"})
    produces = "summary"

    def validate(self, params: Mapping[str, Any]) -> None:
        if set(params) != {"group_by", "value"}:
            raise InvalidPlan("汇总步骤的参数必须且只能包含 group_by 和 value。")
        for value in params.values():
            if not isinstance(value, str) or not value or value != value.strip() or len(value) > 100:
                raise InvalidPlan("汇总步骤的列名必须是 1 至 100 个字符的文本，首尾不含空白。")
        if params["group_by"] == params["value"]:
            raise InvalidPlan("分类列和金额列不能相同。")

    def describe(self, params: Mapping[str, Any]) -> list[str]:
        group_by, value = visible(params["group_by"]), visible(params["value"])
        return [
            f"按 {group_by} 列分组，对 {value} 列求和，使用十进制精确计算。",
            "金额只接受普通数字，如 10.10、-3、+0.5；整数最多 18 位，小数最多 6 位。",
            f"类别名最长 {MAX_CATEGORY_CHARS} 个字符。",
            "缺少类别、类别过长、缺少金额、金额无效或列数不符的行列为异常，不计入合计。",
            "忽略类别和金额首尾的空白；没有任何字符的空行跳过并单独计数。",
            f"异常行或类别超过 {MAX_REPORT_ROWS} 时停止，不生成报告。",
        ]

    @_long_fields_allowed()
    def preflight(self, artifacts: Artifacts, params: Mapping[str, Any]) -> None:
        _, header = next(_records(_decode(artifacts["source"])))
        _locate_columns(header, params)

    @_long_fields_allowed()
    def run(self, artifacts: Artifacts, params: Mapping[str, Any]) -> CsvSummary:
        records = _records(_decode(artifacts["source"]))
        _, header = next(records)
        group_index, value_index = _locate_columns(header, params)

        # 位数上限加行数上限远小于 60 位；万一超出则报错，绝不静默舍入。
        context = Context(prec=60, traps=[Inexact])
        amounts: dict[str, Decimal] = {}
        counts: dict[str, int] = {}
        issues: list[RowIssue] = []
        blank_rows = 0
        scale = _MIN_SCALE

        for line, row in records:
            if not row:
                blank_rows += 1
                continue
            reasons = _row_problems(row, len(header), group_index, value_index)
            if reasons:
                issues.append(RowIssue(line, "；".join(reasons)))
                if len(issues) > MAX_REPORT_ROWS:
                    raise InputError(
                        f"异常行超过 {MAX_REPORT_ROWS} 条，已停止处理。请检查分隔符是否为英文逗号、"
                        "各行列数是否与表头一致；若数据无误，请拆分文件后重新预览。"
                    )
                continue
            category, amount = row[group_index].strip(), Decimal(row[value_index].strip())
            scale = max(scale, -amount.as_tuple().exponent)
            amounts[category] = context.add(amounts.get(category, Decimal(0)), amount)
            counts[category] = counts.get(category, 0) + 1
            if len(amounts) > MAX_REPORT_ROWS:
                raise InputError(
                    f"类别超过 {MAX_REPORT_ROWS} 个，已停止处理。请检查类别列是否正确；"
                    "若数据无误，请拆分文件后重新预览。"
                )

        total = Decimal(0)
        for amount in amounts.values():
            total = context.add(total, amount)
        return CsvSummary(
            subtotals=tuple(Subtotal(c, counts[c], amounts[c]) for c in sorted(amounts)),
            issues=tuple(issues),
            total=total,
            valid_rows=sum(counts.values()),
            blank_rows=blank_rows,
            scale=scale,
        )
