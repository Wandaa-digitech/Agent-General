"""中文命令行。只负责参数解析和显示，任务逻辑在 service 中。"""

from __future__ import annotations

import argparse
import os
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import NoReturn, Optional, Sequence

from agent_general import __version__
from agent_general.errors import AgentError
from agent_general.models import Task
from agent_general.planners.offline import SUPPORTED_INSTRUCTIONS
from agent_general.service import ConfirmResult, Preview, TaskService
from agent_general.text import visible

EXIT_OK, EXIT_FAILED, EXIT_USAGE, EXIT_INTERRUPTED = 0, 1, 2, 130

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_PROGRAM = "python -m agent_general"


class _ChineseParser(argparse.ArgumentParser):
    def __init__(self, **kwargs) -> None:
        super().__init__(add_help=False, allow_abbrev=False, **kwargs)
        self._positionals.title = "参数"
        self._optionals.title = "选项"
        self.add_argument("-h", "--help", action="help", help="显示帮助")

    def format_usage(self) -> str:
        return super().format_usage().replace("usage:", "用法：", 1)

    def format_help(self) -> str:
        return super().format_help().replace("usage:", "用法：", 1)

    def error(self, message: str) -> NoReturn:
        for english, chinese in (
            ("the following arguments are required:", "缺少参数："),
            ("unrecognized arguments:", "无法识别的参数："),
            ("expected one argument", "缺少取值"),
            ("invalid choice:", "没有这个选项："),
            ("choose from", "可选"),
            ("argument ", "参数 "),
        ):
            message = message.replace(english, chinese)
        self.exit(EXIT_USAGE, f"{self.format_usage()}参数错误：{message}\n")


def _positive_int(text: str) -> int:
    if not (text.isascii() and text.isdigit() and len(text) <= 4 and 1 <= int(text) <= 1000):
        raise argparse.ArgumentTypeError("请输入 1 至 1000 的整数")
    return int(text)


def _build_parser() -> argparse.ArgumentParser:
    instructions = "\n".join(f"  {text}" for text in SUPPORTED_INSTRUCTIONS)
    parser = _ChineseParser(
        prog=_PROGRAM,
        description="本地任务助手：先预览，确认后才执行。全程离线。",
        epilog=f"支持的任务指令：\n{instructions}",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=__version__, help="显示版本")
    parser.add_argument(
        "--data-dir",
        type=Path,
        metavar="目录",
        help="任务记录和报告的保存位置，默认为项目内的 local_data，"
        "也可用环境变量 AGENT_GENERAL_HOME 指定",
    )
    commands = parser.add_subparsers(
        dest="command", required=True, metavar="命令", title="命令", parser_class=_ChineseParser
    )

    for name, text in (
        ("run", "预览后当场询问是否执行"),
        ("preview", "只预览，生成待确认任务"),
    ):
        command = commands.add_parser(name, help=text, description=text)
        command.add_argument("instruction", metavar="任务指令", help="例如：按类别汇总金额")
        command.add_argument(
            "--file", required=True, type=Path, metavar="文件", help="要读取的 CSV 文件"
        )
    for name, text in (
        ("confirm", "确认并执行待确认任务"),
        ("cancel", "取消待确认或运行中的任务"),
        ("show", "查看任务详情和报告"),
    ):
        command = commands.add_parser(name, help=text, description=text)
        command.add_argument("task_id", metavar="任务编号")
    history = commands.add_parser("history", help="查看历史任务", description="查看历史任务")
    history.add_argument(
        "--limit", type=_positive_int, default=20, metavar="数量", help="最多显示多少条，默认 20"
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        # 重定向到文件或旧代码页终端时，无法编码的字符显示为转义，不让程序中断。
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="backslashreplace")
    args = _build_parser().parse_args(argv)
    try:
        data_dir = args.data_dir or Path(
            os.environ.get("AGENT_GENERAL_HOME") or _PROJECT_ROOT / "local_data"
        )
        return _dispatch(args, TaskService(data_dir))
    except AgentError as exc:
        print(f"错误：{visible_lines(str(exc))}", file=sys.stderr)
        return EXIT_FAILED
    except KeyboardInterrupt:
        print("\n已中断。可用 history 命令查看任务状态。", file=sys.stderr)
        return EXIT_INTERRUPTED


def _dispatch(args: argparse.Namespace, service: TaskService) -> int:
    if args.command in ("run", "preview"):
        preview = service.preview(args.instruction, args.file)
        _print_preview(preview)
        if args.command == "run":
            return _ask(service, preview, args.data_dir)
        print(f"\n确认执行：{_command(args.data_dir, 'confirm', preview.task.id)}")
        print(f"取消任务：{_command(args.data_dir, 'cancel', preview.task.id)}")
    elif args.command == "confirm":
        _print_result(service.confirm(args.task_id), args.data_dir)
    elif args.command == "cancel":
        service.cancel(args.task_id)
        print("任务已取消，未生成报告。")
    elif args.command == "history":
        _print_history(service.history(args.limit))
    else:
        _print_task(service, service.get(args.task_id))
    return EXIT_OK


def _ask(service: TaskService, preview: Preview, data_dir: Optional[Path]) -> int:
    try:
        answer = input("\n确认执行吗？输入 y 执行，n 取消，直接回车则稍后再定：").strip().lower()
    except EOFError:
        answer = ""
        print()
    if answer in ("y", "yes", "是"):
        _print_result(service.confirm(preview.task.id), data_dir)
    elif answer in ("n", "no", "否"):
        service.cancel(preview.task.id)
        print("任务已取消，未生成报告。")
    else:
        print(f"任务保持待确认。稍后执行：{_command(data_dir, 'confirm', preview.task.id)}")
    return EXIT_OK


def _print_preview(preview: Preview) -> None:
    task = preview.task
    print(f"任务编号：{task.id}")
    print(f"状态：{task.status.label}")
    print(f"将读取：{visible(task.input_path)}（{task.input_size} 字节，只读）")
    print("计算规则：")
    for number, rule in enumerate(preview.rules, start=1):
        print(f"  {number}. {rule}")
    print(f"报告将保存到：{visible(str(preview.report_path))}")


def _print_result(result: ConfirmResult, data_dir: Optional[Path]) -> None:
    if result.already_done:
        print("任务此前已完成，没有重复执行。")
    else:
        print("任务已完成。")
    print(f"报告位置：{visible(str(result.report_path))}")
    print(f"查看报告：{_command(data_dir, 'show', result.task.id)}")


def _print_history(tasks: list[Task]) -> None:
    if not tasks:
        print("还没有任务记录。")
        return
    for task in tasks:
        name = visible(Path(task.input_path).name)
        print(f"{task.id}  {task.status.label}  {_local_time(task.created_at)}  {name}")


def _print_task(service: TaskService, task: Task) -> None:
    print(f"任务编号：{task.id}")
    print(f"状态：{task.status.label}")
    print(f"输入文件：{visible(task.input_path)}")
    print(f"创建时间：{_local_time(task.created_at)}")
    if task.started_at:
        print(f"开始时间：{_local_time(task.started_at)}")
    if task.finished_at:
        print(f"结束时间：{_local_time(task.finished_at)}")
    if task.error:
        print(f"错误摘要：{visible_lines(task.error)}")
    path = service.report_path(task)
    if path is not None:
        print(f"报告位置：{visible(str(path))}")
        print(f"\n{visible_lines(service.read_report(task))}", end="")


def visible_lines(text: str) -> str:
    return "\n".join(visible(line) for line in text.split("\n"))


def _local_time(value: str) -> str:
    return f"{datetime.fromisoformat(value).astimezone():%Y-%m-%d %H:%M:%S}"


def _command(data_dir: Optional[Path], *words: str) -> str:
    """给出可直接复制到 PowerShell 的命令；使用了自定义数据目录时一并带上。"""
    options = ["--data-dir", str(data_dir)] if data_dir else []
    return " ".join([_PROGRAM, *map(_powershell_quote, [*options, *words])])


def _powershell_quote(text: str) -> str:
    if re.fullmatch(r"[\w:\\/.-]+", text):
        return text
    # Windows PowerShell 传参时不处理末尾的反斜杠，它会吞掉结束引号，须写成两个。
    text += "\\" * (len(text) - len(text.rstrip("\\")))
    if not re.search(r"[$`\"“”„]", text):
        return f'"{text}"'  # cmd 也能识别双引号
    # 单引号内不展开变量。PowerShell 把弯引号也当作单引号，需一并写成两个。
    return "'" + re.sub(r"(['‘’‚‛])", r"\1\1", text) + "'"
