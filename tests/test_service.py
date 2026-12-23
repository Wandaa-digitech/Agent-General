import sqlite3
import threading
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

from agent_general import source as source_module
from agent_general.errors import (
    AgentError, InputError, InvalidPlan, InvalidState, StorageError, TaskNotFound,
    UnsupportedRequest,
)
from agent_general.executor import Executor
from agent_general.models import Plan, Step, TaskStatus
from agent_general.service import TaskService
from tests.helpers import INSTRUCTION, TempDirTestCase


class HookedExecutor(Executor):
    """在真正执行前调用钩子，并统计执行次数。"""

    def __init__(self, hook=lambda task_id: None):
        super().__init__()
        self.hook = hook
        self.calls = 0

    def execute(self, plan, source, *, task_id, generated_at):
        self.calls += 1
        self.hook(task_id)
        return super().execute(plan, source, task_id=task_id, generated_at=generated_at)


class TaskServiceTest(TempDirTestCase):
    def service(self, **kwargs):
        return TaskService(self.data_dir, **kwargs)

    def preview(self, service):
        return service.preview(INSTRUCTION, self.csv_path).task.id

    def test_preview_creates_a_pending_task_and_no_report(self):
        service = self.service()
        preview = service.preview(INSTRUCTION, self.csv_path)
        self.assertEqual(service.get(preview.task.id).status, TaskStatus.PENDING)
        self.assertEqual(preview.task.input_path, str(self.csv_path))
        self.assertTrue(preview.rules)
        self.assertEqual(self.report_files(), [])

    def test_confirm_publishes_report_at_previewed_path_and_keeps_input(self):
        before = (self.csv_path.read_bytes(), self.csv_path.stat().st_mtime_ns)
        service = self.service()
        preview = service.preview(INSTRUCTION, self.csv_path)
        result = service.confirm(preview.task.id)
        self.assertEqual(result.task.status, TaskStatus.COMPLETED)
        self.assertEqual(result.report_path, preview.report_path)
        self.assertEqual(self.report_files(), [f"{preview.task.id}.md"])
        self.assertIn("| 金额总计 | 15.30 |", service.read_report(result.task))
        self.assertEqual((self.csv_path.read_bytes(), self.csv_path.stat().st_mtime_ns), before)

    def test_results_survive_restart(self):
        first = self.service()
        done, pending = self.preview(first), self.preview(first)
        first.confirm(done)
        report = first.read_report(first.get(done))

        second = self.service()
        self.assertEqual([t.id for t in second.history()], [pending, done])
        self.assertEqual(second.read_report(second.get(done)), report)
        self.assertFalse(second.confirm(pending).already_done)

    def test_repeated_confirmation_runs_once(self):
        executor = HookedExecutor()
        service = self.service(executor=executor)
        task_id = self.preview(service)
        first = service.confirm(task_id)
        report = service.read_report(first.task)
        second = service.confirm(task_id)
        self.assertTrue(second.already_done)
        self.assertEqual(second.task, first.task)
        self.assertEqual(service.read_report(second.task), report)
        self.assertEqual(executor.calls, 1)

    def test_simultaneous_confirmations_run_once(self):
        entered, release = threading.Event(), threading.Event()

        def hold(_):
            entered.set()
            release.wait(10)

        executor = HookedExecutor(hold)
        service = self.service(executor=executor)
        task_id = self.preview(service)
        worker = threading.Thread(target=service.confirm, args=(task_id,))
        worker.start()
        try:
            self.assertTrue(entered.wait(10))
            self.assertEqual(service.get(task_id).status, TaskStatus.RUNNING)
            with self.assertRaisesRegex(InvalidState, "正在运行"):
                self.service(executor=executor).confirm(task_id)
        finally:
            release.set()
            worker.join(10)
        self.assertEqual(service.get(task_id).status, TaskStatus.COMPLETED)
        self.assertEqual(executor.calls, 1)

    def test_cancelled_task_has_no_report_and_cannot_run(self):
        service = self.service()
        task_id = self.preview(service)
        self.assertEqual(service.cancel(task_id).status, TaskStatus.CANCELLED)
        with self.assertRaisesRegex(InvalidState, "已取消"):
            service.confirm(task_id)
        with self.assertRaisesRegex(InvalidState, "无法取消"):
            service.cancel(task_id)
        self.assertEqual(self.report_files(), [])

    def test_completed_task_cannot_be_cancelled_and_keeps_its_report(self):
        service = self.service()
        task_id = self.preview(service)
        service.confirm(task_id)
        with self.assertRaisesRegex(InvalidState, "无法取消"):
            service.cancel(task_id)
        self.assertEqual(self.report_files(), [f"{task_id}.md"])

    def test_cancelling_while_running_leaves_no_report(self):
        executor = HookedExecutor(lambda task_id: self.service().cancel(task_id))
        service = self.service(executor=executor)
        task_id = self.preview(service)
        with self.assertRaisesRegex(InvalidState, "被取消"):
            service.confirm(task_id)
        self.assertEqual(service.get(task_id).status, TaskStatus.CANCELLED)
        self.assertEqual(self.report_files(), [])

    def test_interrupt_while_running_cancels_the_task(self):
        service = self.service(executor=HookedExecutor(mock.Mock(side_effect=KeyboardInterrupt)))
        task_id = self.preview(service)
        with self.assertRaises(KeyboardInterrupt):
            service.confirm(task_id)
        self.assertEqual(service.get(task_id).status, TaskStatus.CANCELLED)
        self.assertEqual(self.report_files(), [])

    def test_input_changed_after_preview_requires_a_new_preview(self):
        service = self.service()
        task_id = self.preview(service)
        self.csv_path.write_bytes(self.csv_path.read_bytes() + b"C,1.00\n")
        with self.assertRaisesRegex(InputError, "重新预览"):
            service.confirm(task_id)
        task = service.get(task_id)
        self.assertEqual(task.status, TaskStatus.FAILED)
        self.assertIn("重新预览", task.error)
        self.assertEqual(self.report_files(), [])
        with self.assertRaisesRegex(InvalidState, "已失败"):
            service.confirm(task_id)

        new_id = self.preview(service)
        self.assertIn("| C | 1 | 1.00 |", service.read_report(service.confirm(new_id).task))

    def test_input_deleted_after_preview_fails_clearly(self):
        service = self.service()
        task_id = self.preview(service)
        self.csv_path.unlink()
        with self.assertRaisesRegex(InputError, "找不到文件"):
            service.confirm(task_id)
        self.assertEqual(service.get(task_id).status, TaskStatus.FAILED)

    def test_rejected_previews_leave_no_task(self):
        service = self.service()
        (self.root / "notes.txt").write_text("x", encoding="utf-8")
        for name, content in (("empty.csv", b""), ("columns.csv", b"category\nA\n")):
            (self.root / name).write_bytes(content)
        cases = (
            ("删除文件", self.csv_path, UnsupportedRequest),
            (INSTRUCTION, self.root / "empty.csv", InputError),
            (INSTRUCTION, self.root / "columns.csv", InputError),
            (INSTRUCTION, self.root / "missing.csv", InputError),
            (INSTRUCTION, self.root / "notes.txt", InputError),
            (INSTRUCTION, self.root, InputError),
        )
        for instruction, path, error in cases:
            with self.subTest(path=path.name), self.assertRaises(error):
                service.preview(instruction, path)
        with mock.patch.object(source_module, "MAX_INPUT_BYTES", 10):
            with self.assertRaisesRegex(InputError, "上限"):
                service.preview(INSTRUCTION, self.csv_path)
        self.assertEqual(service.history(), [])

    def test_malformed_data_found_during_execution_marks_task_failed(self):
        self.csv_path.write_bytes(b'category,amount\nA,1\n"secret,2\n')
        service = self.service()
        task_id = self.preview(service)
        with self.assertRaisesRegex(InputError, "第 3 行"):
            service.confirm(task_id)
        task = service.get(task_id)
        self.assertEqual(task.status, TaskStatus.FAILED)
        self.assertNotIn("secret", task.error)

    def test_report_write_failure_marks_task_failed_without_leftovers(self):
        service = self.service()
        task_id = self.preview(service)
        with mock.patch("agent_general.service.os.replace", side_effect=PermissionError):
            with self.assertRaisesRegex(StorageError, "无法写入报告"):
                service.confirm(task_id)
        task = service.get(task_id)
        self.assertEqual((task.status, task.report_name), (TaskStatus.FAILED, None))
        self.assertEqual(self.report_files(), [])

    def test_cancel_overlapping_a_failed_write_leaves_no_partial_report(self):
        service = self.service()
        task_id = self.preview(service)

        def cancelled_then_disk_full(path, *args, **kwargs):
            # 写入句柄未关闭时，取消方在 Windows 上删不掉临时文件。
            with path.open("w", encoding="utf-8") as handle:
                handle.write("残缺报告")
                self.service().cancel(task_id)
            raise OSError("disk full")

        with mock.patch.object(Path, "write_text", cancelled_then_disk_full):
            with self.assertRaisesRegex(StorageError, "无法写入报告"):
                service.confirm(task_id)
        self.assertEqual(service.get(task_id).status, TaskStatus.CANCELLED)
        self.assertEqual(self.report_files(), [])

    def test_unexpected_error_is_recorded_without_its_message(self):
        hook = mock.Mock(side_effect=RuntimeError("secret row"))
        service = self.service(executor=HookedExecutor(hook))
        task_id = self.preview(service)
        with self.assertRaises(AgentError):
            service.confirm(task_id)
        task = service.get(task_id)
        self.assertEqual(task.status, TaskStatus.FAILED)
        self.assertIn("RuntimeError", task.error)
        self.assertNotIn("secret", task.error)

    def test_database_holds_no_instruction_or_row_data(self):
        self.csv_path.write_bytes("category,amount\n机密类别,98765.43\n机密类别,坏值\n".encode("utf-8"))
        service = self.service()
        service.confirm(self.preview(service))
        with closing(sqlite3.connect(self.data_dir / "tasks.db")) as db:
            dump = "\n".join(db.iterdump())
        for text in ("机密类别", "98765.43", "坏值", INSTRUCTION):
            self.assertNotIn(text, dump)

    def test_missing_task_and_missing_report(self):
        service = self.service()
        for action in (service.get, service.confirm, service.cancel):
            with self.subTest(action=action.__name__), self.assertRaises(TaskNotFound):
                action("T-none")
        task_id = self.preview(service)
        with self.assertRaisesRegex(InvalidState, "没有报告"):
            service.read_report(service.get(task_id))
        result = service.confirm(task_id)
        result.report_path.unlink()
        with self.assertRaisesRegex(StorageError, "报告无法读取"):
            service.read_report(result.task)

    def test_unusable_databases_are_reported(self):
        self.service()
        with closing(sqlite3.connect(self.data_dir / "tasks.db")) as db:
            db.execute("PRAGMA user_version = 99")
        with self.assertRaisesRegex(StorageError, "版本为 99"):
            self.service()
        (self.data_dir / "tasks.db").write_bytes(b"not a database" * 100)
        with self.assertRaisesRegex(StorageError, "不可用"):
            self.service()

    def test_replacement_planner_needs_no_other_change_but_is_still_validated(self):
        class FakePlanner:
            name = "fake"

            def __init__(self, *steps):
                self.steps = steps
                self.requests = []

            def plan(self, request):
                self.requests.append(request)
                return Plan(self.name, self.steps)

        self.csv_path.write_bytes("部门,费用\n甲,1.5\n".encode("utf-8"))
        good = FakePlanner(
            Step("csv.summarize", {"group_by": "部门", "value": "费用"}), Step("report.markdown")
        )
        service = self.service(planner=good)
        result = service.confirm(service.preview("随便怎么说", self.csv_path).task.id)
        self.assertIn("| 甲 | 1 | 1.50 |", service.read_report(result.task))
        self.assertEqual([vars(r) for r in good.requests], [{"instruction": "随便怎么说"}])

        bad = self.service(planner=FakePlanner(Step("shell.run", {"command": "dir"})))
        with self.assertRaises(InvalidPlan):
            bad.preview("随便怎么说", self.csv_path)
        self.assertEqual(len(bad.history()), 1)


if __name__ == "__main__":
    unittest.main()
