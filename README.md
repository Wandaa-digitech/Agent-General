# Agent-General

在 Windows 本机运行的任务助手。先预览将要做什么，确认后才执行。

当前版本支持一项任务：读取一个 CSV 文件，按类别汇总金额，标出异常行，生成中文报告。程序全程离线，不需要账号、API 密钥或第三方依赖。

## 从零开始看到示例报告

1. 从 [python.org](https://www.python.org/downloads/windows/) 安装 Python 3.11 或更高版本，安装时勾选 **Add python.exe to PATH**。
2. 打开一个新的 PowerShell 窗口，确认版本号：

   ```powershell
   python --version
   ```

3. 下载本仓库（也可在 GitHub 页面选择 Code → Download ZIP 并解压），进入项目目录：

   ```powershell
   git clone https://github.com/Wandaa-digitech/Agent-General.git
   cd Agent-General
   ```

4. 用示例文件运行。程序会先显示预览，输入 `y` 后执行：

   ```powershell
   python -m agent_general run "汇总这份 CSV，按类别求金额合计，标出异常行" --file examples\sample.csv
   ```

5. 复制屏幕上“查看报告”后面的命令并运行，结果应与 [examples/expected_report.md](examples/expected_report.md) 一致，只有任务编号和生成时间不同。

以下命令都在项目目录中运行，屏幕上给出的后续命令按 PowerShell 的写法生成。

## 命令

| 命令 | 作用 |
| --- | --- |
| `python -m agent_general run "指令" --file 文件` | 预览后当场询问：`y` 执行，`n` 取消，回车稍后再定 |
| `python -m agent_general preview "指令" --file 文件` | 只预览，得到任务编号 |
| `python -m agent_general confirm 任务编号` | 执行待确认任务 |
| `python -m agent_general cancel 任务编号` | 取消待确认或运行中的任务 |
| `python -m agent_general show 任务编号` | 查看任务状态和报告 |
| `python -m agent_general history` | 列出最近的任务 |

成功时退出码为 0，任务无法完成为 1，命令写错为 2，按 Ctrl+C 中断为 130。

## 支持的指令

只识别以下三条，三者结果相同。空格、全半角、大小写以及逗号、句号、顿号、分号、感叹号和问号的差异不影响识别，其他内容会被拒绝。

- 汇总这份 CSV，按类别求金额合计，标出异常行
- 汇总这份 CSV，按类别求金额合计
- 按类别汇总金额

## CSV 要求

- 扩展名为 `.csv`，UTF-8 编码，不超过 50 MB。Excel 请另存为“CSV UTF-8（逗号分隔）”。
- 第 1 行是表头，必须包含 `category` 和 `amount`。可以有其他列，列的顺序不限。
- 类别名最长 200 个字符，其他列不限长度。
- 金额写成普通数字，例如 `10.10`、`-3`。整数最多 18 位，小数最多 6 位。千位分隔符、货币符号和科学计数法都视为无效。

缺少类别、类别过长、缺少金额、金额无效或列数不符的行会连同行号和原因列入异常清单，不计入合计。没有任何字符的空行会跳过并单独计数。

异常行超过 100000 条，或类别超过 100000 个时，程序会停止并提示检查或拆分文件，不生成报告。

## 数据保存在哪里

任务记录和报告默认保存在项目内的 `local_data` 文件夹，该文件夹不会提交到 Git。可以换位置：

```powershell
python -m agent_general --data-dir D:\AgentData history
```

也可以设置环境变量 `AGENT_GENERAL_HOME`。

- 输入文件只读，不会被修改。
- 任务记录包含输入文件的路径、大小和校验值，不包含指令原文或 CSV 内容。
- 报告包含类别名称和金额小计，分享前请留意。

## 常见情况

- **提示文件在预览后发生变化**：重新运行 `run` 或 `preview`。
- **任务停在“运行中”**：程序曾被强行关闭。用 `cancel` 取消该任务，再重新预览。

## 开发

```powershell
python -m unittest
```

测试只使用标准库和临时目录。模块划分和扩展方法见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)，开发计划见 [docs/PLAN.md](docs/PLAN.md)。
