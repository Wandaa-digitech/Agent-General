"""以独立进程运行命令行，每条命令都相当于重启一次程序。"""

import json
import os
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

from agent_general import cli
from tests.helpers import EXPECTED_REPORT, INSTRUCTION, PROJECT_ROOT, SAMPLE_CSV, TempDirTestCase


class CliTest(TempDirTestCase):
    def run_cli(self, *args, answer=None, data_option=True, env=None):
        options = ["--data-dir", str(self.data_dir)] if data_option else []
        result = subprocess.run(
            [sys.executable, "-m", "agent_general", *options, *map(str, args)],
            cwd=PROJECT_ROOT,
            env={**os.environ, "PYTHONIOENCODING": "utf-8", **(env or {})},
            input=answer or "",
            capture_output=True,
            encoding="utf-8",
            timeout=60,
        )
        self.assertNotIn("Traceback", result.stderr)
        return result

    def preview(self):
        result = self.run_cli("preview", INSTRUCTION, "--file", self.csv_path)
        self.assertEqual(result.returncode, 0, result.stderr)
        return re.search(r"任务编号：(\S+)", result.stdout).group(1), result.stdout

    def test_preview_confirm_show_matches_expected_report(self):
        result = self.run_cli("preview", INSTRUCTION, "--file", SAMPLE_CSV)
        task_id = re.search(r"任务编号：(\S+)", result.stdout).group(1)
        report_path = self.data_dir / "reports" / f"{task_id}.md"
        for text in (str(SAMPLE_CSV), str(report_path), "计算规则", "待确认"):
            self.assertIn(text, result.stdout)
        self.assertFalse(report_path.exists())

        self.assertEqual(self.run_cli("confirm", task_id).returncode, 0)
        report = report_path.read_text(encoding="utf-8")
        normalized = re.sub(r"(任务编号|生成时间)：.*", r"\1：（每次运行不同）", report)
        self.assertEqual(normalized, EXPECTED_REPORT.read_text(encoding="utf-8"))

        shown = self.run_cli("show", task_id)
        self.assertIn("状态：已完成", shown.stdout)
        self.assertTrue(shown.stdout.endswith(report))
        self.assertRegex(self.run_cli("history").stdout, rf"{task_id}  已完成  .*  sample\.csv")

    def test_run_asks_before_executing(self):
        for answer, status, reports in (("y\n", "已完成", 1), ("n\n", "已取消", 1), ("\n", "待确认", 1),
                                        ("", "待确认", 1), ("maybe\n", "待确认", 1)):
            with self.subTest(answer=answer):
                result = self.run_cli("run", INSTRUCTION, "--file", self.csv_path, answer=answer)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(status, self.run_cli("history", "--limit", 1).stdout)
                self.assertEqual(len(self.report_files()), reports)

    def test_cancel_and_repeated_confirm_messages(self):
        cancelled, _ = self.preview()
        self.assertIn("已取消", self.run_cli("cancel", cancelled).stdout)
        refused = self.run_cli("confirm", cancelled)
        self.assertEqual(refused.returncode, 1)
        self.assertIn("任务已取消", refused.stderr)

        done, _ = self.preview()
        self.run_cli("confirm", done)
        again = self.run_cli("confirm", done)
        self.assertEqual(again.returncode, 0)
        self.assertIn("没有重复执行", again.stdout)

    def test_failed_task_shows_its_reason_later(self):
        task_id, _ = self.preview()
        self.csv_path.write_bytes(b"category,amount\n")
        self.assertEqual(self.run_cli("confirm", task_id).returncode, 1)
        shown = self.run_cli("show", task_id)
        self.assertEqual(shown.returncode, 0)
        self.assertIn("状态：失败", shown.stdout)
        self.assertIn("错误摘要：输入文件在预览后发生了变化", shown.stdout)

    def test_unknown_request_and_usage_errors_are_in_chinese(self):
        unknown = self.run_cli("preview", "帮我写诗", "--file", self.csv_path)
        self.assertEqual(unknown.returncode, 1)
        self.assertIn("目前支持", unknown.stderr)
        for args, text in ((("preview", INSTRUCTION), "缺少参数"), ((), "缺少参数"),
                           (("fly",), "没有这个选项"), (("history", "--limit", "0"), "1 至 1000"),
                           (("history", "--x"), "无法识别的参数")):
            with self.subTest(args=args):
                result = self.run_cli(*args)
                self.assertEqual(result.returncode, 2)
                self.assertIn(text, result.stderr)

    def test_suggested_commands_keep_a_custom_data_dir(self):
        self.data_dir = self.root / "my data"
        _, output = self.preview()
        self.assertIn(f'--data-dir "{self.data_dir}" confirm', output)

    @unittest.skipUnless(shutil.which("powershell"), "需要 Windows PowerShell")
    def test_suggested_command_runs_when_pasted_into_powershell(self):
        self.data_dir = self.root / "it's $HOME `n (1)"
        task_id, output = self.preview()
        command = re.search(r"确认执行：python (.*)", output).group(1)
        python = sys.executable.replace("'", "''")
        script = self.root / "paste.ps1"
        script.write_text(f"& '{python}' {command}\n", encoding="utf-8-sig")
        subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)],
            cwd=PROJECT_ROOT, stdin=subprocess.DEVNULL, capture_output=True, timeout=60,
        )
        self.assertEqual(self.report_files(), [f"{task_id}.md"])

    @unittest.skipUnless(shutil.which("powershell"), "需要 Windows PowerShell")
    def test_suggested_commands_keep_arguments_apart_for_unusual_paths(self):
        # 只检查传参，不访问这些路径。Path 会给共享根目录末尾补上反斜杠。
        folders = [Path(p) for p in ("\\\\server\\my share", "\\\\server\\it's $x y",
                                     "\\\\server\\share", "\\\\server\\my share\\sub dir", "D:\\")]
        echo = self.root / "echo.py"
        echo.write_text("import json, sys; print(json.dumps(sys.argv[1:]))", encoding="utf-8")
        python = sys.executable.replace("'", "''")
        script = self.root / "paste.ps1"
        script.write_text(
            "".join(
                f"& '{python}' '{str(echo).replace(chr(39), chr(39) * 2)}'"
                f"{cli._command(folder, 'confirm', 'T1').removeprefix(cli._PROGRAM)}\n"
                for folder in folders
            ),
            encoding="utf-8-sig",
        )
        result = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)],
            stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8", timeout=60,
        )
        received = [json.loads(line) for line in result.stdout.splitlines()]
        self.assertEqual(
            [(args[0], Path(args[1]), args[2:]) for args in received],
            [("--data-dir", folder, ["confirm", "T1"]) for folder in folders],
        )

    def test_data_dir_from_environment(self):
        home = self.root / "home"
        result = self.run_cli("history", data_option=False, env={"AGENT_GENERAL_HOME": str(home)})
        self.assertIn("还没有任务记录", result.stdout)
        self.assertTrue((home / "tasks.db").exists())

    def test_output_encoding_without_chinese_support_does_not_crash(self):
        result = self.run_cli(
            "run", INSTRUCTION, "--file", self.csv_path, answer="y\n",
            env={"PYTHONIOENCODING": "ascii", "PYTHONUTF8": "0"},
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(self.report_files()), 1)


if __name__ == "__main__":
    unittest.main()
