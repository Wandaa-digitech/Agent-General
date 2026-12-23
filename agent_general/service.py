"""任务生命周期：预览 → 确认执行或取消 → 查询。

命令行和未来的本地界面都通过这里操作任务。
"""

from __future__ import annotations

import os
import secrets
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from agent_general.errors import AgentError, InputError, InvalidState, StorageError
from agent_general.executor import Executor
from agent_general.models import Plan, Task, TaskStatus
from agent_general.planners import Planner, PlanRequest, create_planner
from agent_general.source import read_source
from agent_general.store import TaskStore


@dataclass(frozen=True)
class Preview:
    task: Task
    rules: list[str]
    report_path: Path


@dataclass(frozen=True)
class ConfirmResult:
    task: Task
    report_path: Path
    already_done: bool
    """任务此前已完成，本次没有重复执行。"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _new_task_id() -> str:
    return f"T{datetime.now():%Y%m%d-%H%M%S}-{secrets.token_hex(4)}"


class TaskService:
    def __init__(
        self,
        data_dir: Path,
        planner: Optional[Planner] = None,
        executor: Optional[Executor] = None,
    ) -> None:
        data_dir = data_dir.resolve()
        self._reports = data_dir / "reports"
        try:
            self._reports.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise StorageError(f"无法创建数据目录：{data_dir}。请检查路径和写入权限。") from exc
        self._store = TaskStore(data_dir / "tasks.db")
        self._planner = planner or create_planner()
        self._executor = executor or Executor()

    def preview(self, instruction: str, input_path: Path) -> Preview:
        """生成待确认任务。只读取输入文件，不生成报告。"""
        plan = self._planner.plan(PlanRequest(instruction=instruction))
        rules = self._executor.describe(plan)
        source = read_source(input_path)
        self._executor.preflight(plan, source)
        task = Task(
            id=_new_task_id(),
            status=TaskStatus.PENDING,
            plan_json=plan.to_json(),
            input_path=str(source.path),
            input_sha256=source.sha256,
            input_size=source.size,
            created_at=_now(),
        )
        self._store.add(task)
        return Preview(task=task, rules=rules, report_path=self._final_path(task.id))

    def confirm(self, task_id: str) -> ConfirmResult:
        if not self._store.claim(task_id, _now()):
            task = self._store.get(task_id)
            if task.status is TaskStatus.COMPLETED:
                return ConfirmResult(task, self._final_path(task.id), already_done=True)
            raise InvalidState(_REFUSALS[task.status])

        try:
            self._run(task_id)
        except AgentError as exc:
            self._abandon(task_id, str(exc))
            raise
        except KeyboardInterrupt:
            # 若报告在中断前一刻已提交，任务保持“已完成”。
            with suppress(AgentError):
                self.cancel(task_id)
            raise
        except Exception as exc:
            # 只记录异常类型：异常消息可能带有业务数据。
            message = f"执行时发生内部错误（{type(exc).__name__}），未生成报告。请重新预览后再试。"
            self._abandon(task_id, message)
            raise AgentError(message) from exc
        return ConfirmResult(
            self._store.get(task_id), self._final_path(task_id), already_done=False
        )

    def cancel(self, task_id: str) -> Task:
        """取消待确认或运行中的任务，也用于清理因程序被强行关闭而停在“运行中”的任务。"""
        if not self._store.cancel(task_id, _now()):
            task = self._store.get(task_id)
            raise InvalidState(f"任务状态为“{task.status.label}”，无法取消。")
        self._discard_files(task_id)
        return self._store.get(task_id)

    def get(self, task_id: str) -> Task:
        return self._store.get(task_id)

    def history(self, limit: int = 20) -> list[Task]:
        return self._store.recent(limit)

    def report_path(self, task: Task) -> Optional[Path]:
        return self._final_path(task.id) if task.report_name else None

    def read_report(self, task: Task) -> str:
        path = self.report_path(task)
        if path is None:
            raise InvalidState(f"任务状态为“{task.status.label}”，没有报告。")
        try:
            return path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise StorageError(f"报告无法读取，可能已被移动、删除或修改：{path}。") from exc

    def _run(self, task_id: str) -> None:
        task = self._store.get(task_id)
        source = read_source(Path(task.input_path))
        if source.sha256 != task.input_sha256:
            raise InputError("输入文件在预览后发生了变化，本次预览已失效。请重新预览并确认。")
        report = self._executor.execute(
            Plan.from_json(task.plan_json),
            source,
            task_id=task_id,
            generated_at=datetime.now().astimezone().isoformat(sep=" ", timespec="seconds"),
        )
        temp, final = self._temp_path(task_id), self._final_path(task_id)
        try:
            temp.write_text(report, encoding="utf-8", newline="\n")
            published = self._store.complete(
                task_id, _now(), final.name, publish=lambda: os.replace(temp, final)
            )
        except OSError as exc:
            raise StorageError(
                f"无法写入报告：{final}。请检查磁盘空间和写入权限后重新预览。"
            ) from exc
        finally:
            # 写入方负责清理自己的临时文件：取消方在 Windows 上可能因文件占用而删不掉。
            with suppress(OSError):
                temp.unlink(missing_ok=True)
        if not published:
            raise InvalidState("任务在执行过程中被取消，未生成报告。")

    def _abandon(self, task_id: str, error: str) -> None:
        """标记失败并清理。记录失败本身出错时，保留原始错误供上层显示。"""
        with suppress(StorageError):
            if self._store.fail(task_id, _now(), error):
                self._discard_files(task_id)

    def _discard_files(self, task_id: str) -> None:
        for path in (self._temp_path(task_id), self._final_path(task_id)):
            with suppress(OSError):
                path.unlink(missing_ok=True)

    def _final_path(self, task_id: str) -> Path:
        return self._reports / f"{task_id}.md"

    def _temp_path(self, task_id: str) -> Path:
        return self._reports / f"{task_id}.md.tmp"


_REFUSALS = {
    TaskStatus.RUNNING: (
        "任务正在运行，没有重复执行。如果程序曾被强行关闭，请先取消该任务，再重新预览。"
    ),
    TaskStatus.CANCELLED: "任务已取消，不能再执行。如需执行，请重新预览。",
    TaskStatus.FAILED: "任务此前已失败，不能再次执行。请按错误提示处理后重新预览。",
}
