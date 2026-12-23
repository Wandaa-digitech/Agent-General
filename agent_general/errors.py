"""面向使用者的错误。

消息会直接显示在命令行，并可能作为错误摘要写入任务记录，
因此必须是可操作的中文提示，且不得包含输入文件里的业务内容。
"""


class AgentError(Exception):
    """所有可预期错误的基类。"""


class UnsupportedRequest(AgentError):
    """规划器无法识别的任务指令。"""


class PlannerUnavailable(AgentError):
    """规划器已预留但尚未启用，或名称不存在。"""


class InvalidPlan(AgentError):
    """计划引用了未登记的工具，或参数、步骤顺序不合规。"""


class InputError(AgentError):
    """输入文件缺失、格式不符或在预览后发生变化。"""


class TaskNotFound(AgentError):
    """任务编号不存在。"""


class InvalidState(AgentError):
    """任务当前状态不允许执行该操作。"""


class StorageError(AgentError):
    """任务数据库或报告目录不可用。"""
