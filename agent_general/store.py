"""任务记录（SQLite）。

状态转换全部用带条件的 UPDATE 完成，由数据库保证同一任务只会被认领一次。
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Callable, Iterator

from agent_general.errors import StorageError, TaskNotFound
from agent_general.models import Task, TaskStatus

SCHEMA_VERSION = 1

_SCHEMA = """
CREATE TABLE tasks (
    id           TEXT PRIMARY KEY,
    status       TEXT NOT NULL
                 CHECK (status IN ('pending', 'running', 'completed', 'cancelled', 'failed')),
    plan_json    TEXT NOT NULL,
    input_path   TEXT NOT NULL,
    input_sha256 TEXT NOT NULL,
    input_size   INTEGER NOT NULL,
    created_at   TEXT NOT NULL,
    started_at   TEXT,
    finished_at  TEXT,
    report_name  TEXT,
    error        TEXT
)
"""

_COLUMNS = (
    "id, status, plan_json, input_path, input_sha256, input_size, "
    "created_at, started_at, finished_at, report_name, error"
)


class TaskStore:
    def __init__(self, db_path: Path) -> None:
        self._db_path = db_path
        with self._transaction() as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version == 0:
                db.execute(_SCHEMA)
                db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            elif version != SCHEMA_VERSION:
                raise StorageError(
                    f"任务数据库版本为 {version}，本程序只支持版本 {SCHEMA_VERSION}。"
                    "请使用对应版本的程序，或改用新的数据目录。"
                )

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        """每次操作单独开关连接，避免在 Windows 上长期占用数据库文件。"""
        try:
            db = sqlite3.connect(self._db_path, timeout=10, isolation_level=None)
            try:
                yield db
            finally:
                db.close()
        except sqlite3.Error as exc:
            raise StorageError(
                f"任务数据库不可用：{self._db_path}。请检查磁盘空间、读写权限，"
                "以及是否有其他程序占用该文件。"
            ) from exc

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        with self._connection() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                yield db
                db.execute("COMMIT")
            except BaseException:
                if db.in_transaction:
                    db.execute("ROLLBACK")
                raise

    def add(self, task: Task) -> None:
        with self._transaction() as db:
            db.execute(
                f"INSERT INTO tasks ({_COLUMNS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    task.id, task.status.value, task.plan_json, task.input_path,
                    task.input_sha256, task.input_size, task.created_at, task.started_at,
                    task.finished_at, task.report_name, task.error,
                ),
            )

    def get(self, task_id: str) -> Task:
        with self._connection() as db:
            row = db.execute(f"SELECT {_COLUMNS} FROM tasks WHERE id = ?", (task_id,)).fetchone()
        if row is None:
            raise TaskNotFound("没有找到这个任务编号。请用 history 命令查看已有任务。")
        return _to_task(row)

    def recent(self, limit: int) -> list[Task]:
        with self._connection() as db:
            rows = db.execute(
                f"SELECT {_COLUMNS} FROM tasks ORDER BY created_at DESC, rowid DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [_to_task(row) for row in rows]

    def claim(self, task_id: str, now: str) -> bool:
        """待确认 → 运行中。只有一个调用者会得到 True。"""
        with self._transaction() as db:
            cursor = db.execute(
                "UPDATE tasks SET status = 'running', started_at = ? "
                "WHERE id = ? AND status = 'pending'",
                (now, task_id),
            )
            return cursor.rowcount == 1

    def complete(
        self, task_id: str, now: str, report_name: str, publish: Callable[[], None]
    ) -> bool:
        """运行中 → 已完成。

        publish 在事务内把报告移到最终位置：它失败则状态回滚；
        任务已被取消则不会调用它，也就不会留下报告。
        """
        with self._transaction() as db:
            cursor = db.execute(
                "UPDATE tasks SET status = 'completed', finished_at = ?, report_name = ? "
                "WHERE id = ? AND status = 'running'",
                (now, report_name, task_id),
            )
            if cursor.rowcount != 1:
                return False
            publish()
            return True

    def fail(self, task_id: str, now: str, error: str) -> bool:
        with self._transaction() as db:
            cursor = db.execute(
                "UPDATE tasks SET status = 'failed', finished_at = ?, error = ? "
                "WHERE id = ? AND status = 'running'",
                (now, error, task_id),
            )
            return cursor.rowcount == 1

    def cancel(self, task_id: str, now: str) -> bool:
        """待确认或运行中 → 已取消。"""
        with self._transaction() as db:
            cursor = db.execute(
                "UPDATE tasks SET status = 'cancelled', finished_at = ? "
                "WHERE id = ? AND status IN ('pending', 'running')",
                (now, task_id),
            )
            return cursor.rowcount == 1


def _to_task(row: tuple) -> Task:
    return Task(row[0], TaskStatus(row[1]), *row[2:])
