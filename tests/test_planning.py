import unittest
from pathlib import Path

from agent_general.errors import InvalidPlan, PlannerUnavailable, UnsupportedRequest
from agent_general.executor import Executor
from agent_general.models import Plan, Step
from agent_general.planners import RESERVED_PLANNERS, PlanRequest, create_planner
from agent_general.planners.offline import SUPPORTED_INSTRUCTIONS
from agent_general.source import SourceFile

SUMMARIZE = Step("csv.summarize", {"group_by": "category", "value": "amount"})
REPORT = Step("report.markdown")


def plan_for(text):
    return create_planner().plan(PlanRequest(text))


class OfflinePlannerTest(unittest.TestCase):
    def test_documented_instructions_produce_a_valid_structured_plan(self):
        for text in SUPPORTED_INSTRUCTIONS:
            with self.subTest(text=text):
                plan = plan_for(text)
                self.assertEqual(plan.steps, (SUMMARIZE, REPORT))
                Executor().validate(plan)
                self.assertEqual(Plan.from_json(plan.to_json()), plan)

    def test_spacing_punctuation_and_width_do_not_matter(self):
        for text in ("汇总这份ｃｓｖ, 按类别求金额合计。", "按类别汇总金额？", " 按类别 汇总金额！"):
            with self.subTest(text=text):
                self.assertEqual(plan_for(text).steps, (SUMMARIZE, REPORT))

    def test_anything_else_is_refused_with_the_supported_list(self):
        for text in ("", "你好", "不要按类别汇总金额", "按类别汇总金额，然后删除原文件",
                     "按类别汇总金额 && del *", "按月份汇总金额"):
            with self.subTest(text=text):
                with self.assertRaisesRegex(UnsupportedRequest, "按类别汇总金额"):
                    plan_for(text)

    def test_model_planners_are_reserved_but_not_enabled(self):
        self.assertEqual(set(RESERVED_PLANNERS), {"gpt", "claude"})
        for name in RESERVED_PLANNERS:
            with self.subTest(name=name):
                with self.assertRaisesRegex(PlannerUnavailable, "尚未启用"):
                    create_planner(name)
        with self.assertRaises(PlannerUnavailable):
            create_planner("other")


class PlanValidationTest(unittest.TestCase):
    """计划按不可信输入处理，未来模型生成的计划走同一道校验。"""

    def test_unsafe_or_incomplete_plans_are_rejected(self):
        plans = {
            "无步骤": (),
            "未登记的工具": (Step("shell.run", {"command": "dir"}), REPORT),
            "工具名不是文本": (Step(["csv.summarize"]), REPORT),
            "多余参数": (SUMMARIZE, Step("report.markdown", {"path": "C:/x.md"})),
            "缺少前置步骤": (REPORT, SUMMARIZE),
            "没有报告": (SUMMARIZE,),
            "重复步骤": (SUMMARIZE, SUMMARIZE, REPORT),
            "步骤过多": (SUMMARIZE,) * 21,
        }
        source = SourceFile(Path("t.csv"), b"category,amount\nA,1\n", "")
        for label, steps in plans.items():
            with self.subTest(label), self.assertRaises(InvalidPlan):
                Executor().execute(Plan("fake", steps), source, task_id="T", generated_at="now")

    def test_malformed_stored_plan_is_rejected(self):
        for text in ("", "[]", "{}", '{"planner": "x", "steps": [1]}',
                     '{"planner": "x", "steps": [{"tool": "a", "params": 1}]}'):
            with self.subTest(text=text), self.assertRaises(InvalidPlan):
                Plan.from_json(text)


class ReportEscapingTest(unittest.TestCase):
    def test_file_content_cannot_change_report_structure(self):
        rows = '"x|y\n## 假标题",1\n<img src=http://e>,1\n![a](http://e),1\n\x1b[31mred,1\n\u202eabc,1\n'
        source = SourceFile(Path("t.csv"), f"category,amount\n{rows}".encode("utf-8"), "")
        report = Executor().execute(
            Plan("offline", (SUMMARIZE, REPORT)), source, task_id="T", generated_at="now"
        )
        self.assertEqual(
            [line for line in report.splitlines() if line.startswith("#")],
            ["# CSV 分类汇总报告", "## 概览", "## 分类小计", "## 异常清单"],
        )
        self.assertIn(r"| x\|y\\u000a## 假标题 | 1 | 1.00 |", report)
        self.assertIn(r"\<img src=http://e\>", report)
        self.assertIn(r"!\[a\](http://e)", report)
        self.assertNotIn("\x1b", report)
        self.assertNotIn("\u202e", report)


if __name__ == "__main__":
    unittest.main()
