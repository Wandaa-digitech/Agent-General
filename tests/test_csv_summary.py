import csv
import unittest
from decimal import Decimal, localcontext
from pathlib import Path
from unittest import mock

from agent_general.errors import InputError, InvalidPlan
from agent_general.source import SourceFile
from agent_general.tools import csv_summary
from agent_general.tools.csv_summary import CsvSummarizeTool
from tests.helpers import SAMPLE_CSV

PARAMS = {"group_by": "category", "value": "amount"}


def summarize(content):
    data = content if isinstance(content, bytes) else content.encode("utf-8")
    source = SourceFile(path=Path("t.csv"), data=data, sha256="")
    tool = CsvSummarizeTool()
    tool.preflight({"source": source}, PARAMS)
    return tool.run({"source": source}, PARAMS)


def subtotals(summary):
    return {s.category: str(s.amount) for s in summary.subtotals}


def issues(summary):
    return [(i.line, i.reason) for i in summary.issues]


class CsvSummaryTest(unittest.TestCase):
    def test_plan_acceptance_sample(self):
        result = summarize(SAMPLE_CSV.read_bytes())
        self.assertEqual(subtotals(result), {"A": "10.30", "B": "5.00"})
        self.assertEqual(result.total, Decimal("15.30"))
        self.assertEqual(result.valid_rows, 3)
        self.assertEqual(issues(result), [(5, "金额无效"), (6, "缺少类别")])

    def test_decimal_arithmetic_is_exact(self):
        result = summarize("category,amount\n" + "A,0.10\n" * 1000)
        self.assertEqual(result.total, Decimal("100.00"))

    def test_large_amounts_do_not_round_under_small_ambient_precision(self):
        with localcontext() as context:
            context.prec = 5
            result = summarize("category,amount\n" + "A,999999999999999999.999999\n" * 2)
        self.assertEqual(str(result.total), "1999999999999999999.999998")

    def test_scale_expands_to_show_every_digit(self):
        self.assertEqual(summarize("category,amount\nA,1\n").scale, 2)
        self.assertEqual(summarize("category,amount\nA,1.005\nB,2\n").scale, 3)

    def test_unusual_number_formats_are_flagged_not_guessed(self):
        for raw in ("NaN", "Infinity", "1e5", "1_000", "１２", "¥5", "(5)", ".5", "5.", "--1",
                    '"1,000.00"', "1.0000001", "1" * 19):
            with self.subTest(raw=raw):
                result = summarize(f"category,amount\nA,{raw}\n")
                self.assertEqual(issues(result), [(2, "金额无效")])
                self.assertEqual(result.valid_rows, 0)

    def test_signed_amounts_and_surrounding_spaces(self):
        result = summarize("category,amount\n A , -3 \nA,+0.5\n")
        self.assertEqual(subtotals(result), {"A": "-2.5"})

    def test_unquoted_thousands_separator_is_not_read_as_smaller_amount(self):
        result = summarize("category,amount\nA,1,000.00\nB\n")
        self.assertEqual(
            issues(result),
            [(2, "列数不符（应为 2 列，实为 3 列）"), (3, "列数不符（应为 2 列，实为 1 列）")],
        )
        self.assertEqual(result.total, 0)

    def test_every_reason_is_listed_for_a_row(self):
        result = summarize("category,amount\n,\n,abc\nA,\n")
        self.assertEqual(
            issues(result),
            [(2, "缺少类别；缺少金额"), (3, "缺少类别；金额无效"), (4, "缺少金额")],
        )

    def test_line_numbers_follow_the_file_across_blank_and_multiline_rows(self):
        result = summarize('category,amount\n\n"A\nx",1\nB,bad\n')
        self.assertEqual(result.blank_rows, 1)
        self.assertEqual(issues(result), [(5, "金额无效")])

    def test_only_truly_empty_lines_are_skipped(self):
        result = summarize('category,amount\n\n""\n"  "\n  \nA,1\n')
        self.assertEqual(result.blank_rows, 1)
        self.assertEqual([line for line, _ in issues(result)], [3, 4, 5])

    def test_long_fields_do_not_abort_the_summary(self):
        long = "9" * 200_000
        result = summarize(f"category,amount,note\nA,1,{long}\nA,{long},x\n")
        self.assertEqual(result.total, 1)
        self.assertEqual(issues(result), [(3, "金额无效")])

    def test_overlong_category_is_flagged_and_kept_out_of_the_report(self):
        longest = "类" * 200
        result = summarize(f"category,amount\n {longest} ,1\n{longest}别,2\n{longest}别,abc\n")
        self.assertEqual(subtotals(result), {longest: "1"})
        self.assertEqual(issues(result), [(3, "类别过长"), (4, "类别过长；金额无效")])

    def test_shared_csv_field_limit_is_restored(self):
        self.addCleanup(csv.field_size_limit, csv.field_size_limit(1000))
        long = "x" * 5000
        summarize(f"category,amount,note\nA,1,{long}\n")
        self.assertEqual(csv.field_size_limit(), 1000)
        for content in ("category\nA\n", 'category,amount\n"A,1\n'):
            with self.subTest(content=content), self.assertRaises(InputError):
                summarize(content)
            self.assertEqual(csv.field_size_limit(), 1000)

    def test_report_size_is_bounded(self):
        with mock.patch.object(csv_summary, "MAX_REPORT_ROWS", 2):
            summarize("category,amount\nA,1\nB,1\nA,1\n,1\n,1\n")
            with self.assertRaisesRegex(InputError, "异常行超过 2 条"):
                summarize("category,amount\n,1\n,1\n,1\n")
            with self.assertRaisesRegex(InputError, "类别超过 2 个"):
                summarize("category,amount\nA,1\nB,1\nC,1\n")

    def test_categories_are_sorted_regardless_of_input_order(self):
        first = summarize("category,amount\nB,1\nA,1\n乙,1\n甲,1\n")
        second = summarize("category,amount\n甲,1\nA,1\n乙,1\nB,1\n")
        self.assertEqual(first.subtotals, second.subtotals)

    def test_bom_crlf_extra_columns_and_column_order(self):
        result = summarize(b"\xef\xbb\xbfamount,note,category\r\n1.50,x,A\r\n")
        self.assertEqual(subtotals(result), {"A": "1.50"})

    def test_header_only_file_has_no_rows(self):
        result = summarize("category,amount\n")
        self.assertEqual((result.valid_rows, result.subtotals, result.issues), (0, (), ()))

    def test_unusable_files_are_rejected_with_a_specific_reason(self):
        cases = {
            "文件为空": (b"", b"\xef\xbb\xbf", b" \n\n"),
            "表头缺少列：amount": (b"category,value\nA,1\n",),
            "表头缺少列：category、amount": (b"A,1\nB,2\n", b"\ncategory,amount\nA,1\n"),
            "重复的列：amount": (b"category,amount,amount\nA,1,2\n",),
            "不是 UTF-8": ("category,amount\n类,1\n".encode("gbk"),),
            "空字符": (b"category,amount\nA,1\0\n",),
            "从第 3 行开始的 CSV 格式有误": (b'category,amount\nA,1\n"B,2\nC,3\n',),
        }
        for message, contents in cases.items():
            for content in contents:
                with self.subTest(content=content):
                    with self.assertRaisesRegex(InputError, message):
                        summarize(content)

    def test_parameters_are_validated(self):
        tool = CsvSummarizeTool()
        for params in ({}, {"group_by": "a"}, {**PARAMS, "path": "x"}, {"group_by": 1, "value": "b"},
                       {"group_by": "a", "value": "a"}, {"group_by": "", "value": "b"}):
            with self.subTest(params=params), self.assertRaises(InvalidPlan):
                tool.validate(params)


if __name__ == "__main__":
    unittest.main()
