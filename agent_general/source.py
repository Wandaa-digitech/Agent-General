"""读取使用者明确指定的输入文件。

指纹和内容来自同一次读取，执行时计算的就是校验过的那份字节。
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

from agent_general.errors import InputError

MAX_INPUT_BYTES = 50 * 1024 * 1024


@dataclass(frozen=True)
class SourceFile:
    path: Path
    data: bytes
    sha256: str

    @property
    def name(self) -> str:
        return self.path.name

    @property
    def size(self) -> int:
        return len(self.data)


def read_source(path: Path) -> SourceFile:
    try:
        path = path.resolve()
        if path.is_dir():
            raise InputError(f"指定的路径是文件夹：{path}。请指定一个 CSV 文件。")
        if path.suffix.lower() != ".csv":
            raise InputError(f"只支持扩展名为 .csv 的文件：{path}。")
        with path.open("rb") as handle:
            data = handle.read(MAX_INPUT_BYTES + 1)
    except FileNotFoundError as exc:
        raise InputError(f"找不到文件：{path}。请检查路径后重新预览。") from exc
    except (OSError, ValueError) as exc:
        raise InputError(
            f"无法读取文件：{path}。请确认文件未被其他程序占用，且当前用户有读取权限。"
        ) from exc
    if len(data) > MAX_INPUT_BYTES:
        limit = MAX_INPUT_BYTES // (1024 * 1024)
        raise InputError(f"文件超过 {limit} MB 上限：{path}。请拆分后重试。")
    return SourceFile(path=path, data=data, sha256=hashlib.sha256(data).hexdigest())
