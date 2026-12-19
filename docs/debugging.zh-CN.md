# 用 VS Code 调试 Freehand 源码：从真实模型到离线练习

这份指南带你在本机设置断点，亲眼观察一条消息怎样经过配置加载、模型请求、工具执行和历史保存。
主线使用你已经配置好的真实模型；最后保留一条无需模型账号的离线路线，便于重复练习。

建议先完成「第一次真实模型调试」，再追踪 bash 工具循环。每次只设置两三个断点，读懂一段后再往下走。
在 VS Code 打开本文后，可用 Markdown 预览阅读：macOS 按 `Cmd+Shift+V`，Linux/Windows 按 `Ctrl+Shift+V`。

阅读入口：

- [搭建环境](#2-搭建本地开发环境) → [沿用现有模型](#3-沿用你已经配置好的模型)。
- [第一次真实模型调试](#6-第一次真实模型调试看见请求与回复) → [bash 工具闭环](#7-第二次真实模型调试跟完一次-bash-闭环)。
- [历史与缓存](#8-第三次真实模型调试历史恢复与缓存)、[网页前后端](#9-调试网页python-后端与浏览器前端)。
- [无需模型账号的离线练习](#10-不配置模型账号的离线练习)、[常见问题](#12-常见问题)。

## 1. 先认识两条学习路线

| 路线 | 怎样运行 | 能观察什么 | 是否调用真实模型 |
| --- | --- | --- | --- |
| 真实模型 | VS Code 启动 `python -m freehand` | 当前配置、实际请求、流式响应、工具和费用统计 | 是，按当前服务的规则消耗额度 |
| 离线练习 | VS Code 启动指定的 pytest 用例 | 单步操作，以及固定响应下的真实循环、文件和 bash | 否，本机替身按脚本回复 |

两条路线都调试 `src/freehand` 中的源码。离线练习中的模型输出是预先写好的，因此特别适合比较前后两次请求。
真实模型的回复和工具选择有变化，不要求它每次都走出完全相同的执行路径。

本仓库已提供：

- [launch.json](../.vscode/launch.json)：8 个可以直接选择的调试入口。
- [settings.json](../.vscode/settings.json)：Python 解释器与 pytest 发现设置。
- [extensions.json](../.vscode/extensions.json)：VS Code 扩展推荐。

## 2. 搭建本地开发环境

### 2.1 用 VS Code 打开仓库根目录

打开包含 `pyproject.toml`、`src`、`tests` 和 `.vscode` 的 **FreeHand 文件夹**。
不要只打开 `src/freehand/runtime`，否则调试配置中的工作目录和模块查找路径会不一致。

已安装 `code` 命令时，可以在项目根目录运行：

```bash
code .
```

也可以在 VS Code 中选择「文件 → 打开文件夹」。

本项目日常开发要求 Python 3.10 及以上，建议使用 3.12 或 3.13。
`runtime` 兼容 Python 3.9 是容器运行时的额外约束，整套开发环境仍按项目要求安装。
Windows 请在 WSL2 内安装 uv 和 Python，并用 VS Code 的 WSL 扩展打开仓库；CLI 依赖 POSIX shell。

### 2.2 安装 VS Code 扩展

在左侧「扩展」中安装：

| 扩展 | 扩展 ID | 用途 |
| --- | --- | --- |
| Python | `ms-python.python` | 选择解释器、发现测试 |
| Python Debugger | `ms-python.debugpy` | 启动 Python 调试器、设置断点 |
| Pylance | `ms-python.vscode-pylance` | 查看类型、跳转定义、查找引用 |

仓库已经推荐这三个扩展，可以在「扩展 → 推荐」中找到。
普通 F5 调试使用扩展附带的调试器，不需要把 `debugpy` 加入 Freehand 的项目依赖。

### 2.3 用 uv 安装项目与开发依赖

打开 VS Code 的集成终端，在仓库根目录执行：

```bash
uv sync --locked --extra dev
uv run python --version
uv run python -m freehand --version
uv run python -c "import sys, freehand; print(sys.executable); print(freehand.__file__)"
```

如果希望明确选用 Python 3.13，安装依赖的命令可以改为：

```bash
uv sync --locked --extra dev --python 3.13
```

`uv sync` 会建立项目的 `.venv`，安装 Freehand 和开发依赖。首次安装可能需要联网下载。
最后一条命令应该显示项目 `.venv` 内的解释器，以及当前仓库的 `src/freehand/__init__.py`。
这能确认你运行的是正在阅读的源码，而不是另一份全局安装。

### 2.4 让 VS Code 使用同一个解释器

1. 打开命令面板：macOS 用 `Cmd+Shift+P`，Linux/Windows 用 `Ctrl+Shift+P`。
2. 执行 **Python: Select Interpreter**。
3. 选择当前项目 `.venv` 中的解释器。
4. 如果列表没有它，选择输入路径，指向 `.venv/bin/python`；WSL 中同样使用这个路径形式。

仓库的 `python.defaultInterpreterPath` 指向 `.venv` 文件夹，便于跨机器使用。
如果你以前已经给这个工作区选过别的解释器，仍应手动检查一次；默认设置不会强行替换既有选择。

**终端里的 `uv run` 和 F5 是两条启动路径。** F5 使用 VS Code 当前选择的解释器。
所以终端里能导入 `freehand`，并不能自动证明 F5 也用了正确的环境。

## 3. 沿用你已经配置好的模型

### 3.1 已经在 Freehand 中配置过

真实模型调试配置不覆盖 `model`、`provider`、`api_base`、`auth` 或 `FREEHAND_HOME`。
默认使用你现有的 Freehand 用户设置、已保存凭据和进程环境。

可以先在集成终端查看配置是否被识别：

```bash
uv run python -m freehand status
```

这个命令显示凭据是否存在及其来源，不打印密钥内容；它不是一次模型对话。
状态正常后，可以直接进入下一节，用 F5 发出第一条真实请求。

Freehand 默认使用 `~/.freehand`，设置了 `FREEHAND_HOME` 时使用对应目录。
如果你的有效配置在自定义目录中，F5 也必须得到相同的 `FREEHAND_HOME`。
不要为了调试随意改成一个空目录，否则看起来就像“原来的模型配置丢了”。

### 3.2 模型参数原本写在启动命令里

如果平时依赖下面这样的参数，需把相同参数加进真实模型配置的 `args`：

```text
--provider、--api-base、--model、--api-key-env
```

例如，你原本使用 OpenAI 兼容接口，可以把某个调试配置的 `args` 改成：

```json
"args": [
  "--provider", "openai-chat",
  "--api-base", "https://你的现有服务地址/v1",
  "--model", "你的现有模型ID",
  "--api-key-env", "你正在使用的密钥环境变量名",
  "-p", "请只回复 freehand-debug-ok，不调用工具。"
]
```

这里传的是环境变量的**名字**，不是密钥本身。服务地址、模型和协议应使用你已经验证可用的组合。
在其他客户端中配好模型，不一定意味着 Freehand 已有相同设置；需要对应到 Freehand 的参数或配置。

### 3.3 终端能用模型，F5 却提示缺少环境变量

在集成终端里执行 `export`，通常只影响该终端及其子进程。F5 的调试进程由 VS Code 扩展启动，
不保证继承你刚刚在终端设置的变量。

可以选择适合自己的一种做法：

1. 使用已经保存在 Freehand 凭据存储中的账号或密钥。
2. 从已经具有这些环境变量的终端启动 VS Code，并确认没有复用环境不同的旧 VS Code 进程。
3. 在本机建立 `.env.debug`，在需要的调试配置中添加：

```json
"envFile": "${workspaceFolder}/.env.debug"
```

`.env.debug` 按 `变量名=值` 填入你原本使用的环境变量。
仓库的 `.gitignore` 已忽略 `.env.*`；不要把真实密钥写进会提交的 `launch.json`，也不要在调试日志中打印凭据。
修改某个真实模型配置即可，不必给离线配置添加这个文件。

## 4. 调试配置该选哪一个

进入左侧「运行和调试」，从顶部下拉框选择配置，按 F5 启动。

| 配置 | 适合学习的内容 |
| --- | --- |
| 真实模型 01：一次文字回复 | CLI → 配置 → 真实请求 → 最终回复 |
| 真实模型 02：bash 与多轮循环 | 工具参数 → 子进程 → 工具结果 → 下一次请求 |
| 真实模型 03：交互式终端 | 输入控件、Renderer、用户多次提交 |
| 真实模型 04：网页后端 | HTTP 接口、Controller、流式界面事件 |
| 真实模型 05：继续指定会话 | 历史恢复、会话配置快照、上下文增长 |
| 离线 06：练习单步与变量 | 一个短函数的参数、分支和返回值 |
| 离线 07：固定脚本驱动 Agent 循环 | 可重复的两次请求和一次 bash 调用 |
| 离线 08：观察 effort 参数报错 | 参数错误为何直接返回，而不删除历史 thinking |

真实模型配置中，`module: "freehand"` 表示以 `python -m freehand` 方式启动。
`console: "integratedTerminal"` 提供真正的终端，交互界面也能正常接收输入。
`justMyCode: true` 让单步优先停在项目代码中；确实要阅读第三方库时可以临时设为 `false`。
`subProcess: true` 开启调试器对子进程的支持，但它不等于所有 shell 间接启动的程序都一定会自动附加。

不要用「调试当前文件」直接运行 `runtime/agent.py` 来开始学习。
裸运行时需要完整会话目录，默认路径与 CLI 准备好的路径不同。通过包入口启动，才能先走配置与会话创建流程。

## 5. 断点与调试面板怎么用

### 5.1 设置第一个断点

1. 打开 `src/freehand/cli.py`。
2. 搜索 `def main(`，找到函数里的 `raw = sys.argv[1:] ...` 赋值行。
3. 点击这一行左侧的行号边栏，出现红点。
4. 选择「真实模型 01：一次文字回复」，按 F5。
5. 程序应该在赋值执行前停下，当前行以箭头标出。

断点应放在实际执行的代码行。注释、空行和某些函数声明行不能作为有效停靠点。
源码中已有较多中文注释，这份指南用“文件 + 函数 + 语句”定位，避免记住很快会变动的行号。

### 5.2 先掌握这几个操作

| 操作 | 常见快捷键 | 作用 |
| --- | --- | --- |
| 继续 Continue | F5 | 运行到下一个断点或结束 |
| 单步跳过 Step Over | F10 | 执行当前行，通常不进入它调用的函数 |
| 单步进入 Step Into | F11 | 进入当前行调用的 Python 函数 |
| 单步跳出 Step Out | Shift+F11 | 执行完当前函数，返回调用它的位置 |
| 停止 Stop | Shift+F5 | 停止本次调试 |
| 切换断点 | F9 | 添加或移除当前位置的断点 |

macOS 上部分键盘需要同时按 Fn，也可以点击调试工具栏按钮。
F10 执行 `self.call_model()` 时，会等待模型请求完成；它不会跳过网络调用。
想直接到某个内部阶段，给该阶段单独下断点，再按 F5，通常比连续按 F11 更清楚。

### 5.3 理解四个面板

| 面板 | 看什么 | 实际用法 |
| --- | --- | --- |
| Variables / 变量 | 当前栈帧中的局部变量和对象字段 | 展开 `self`、`args`、`calls` |
| Watch / 监视 | 自己指定的表达式 | 持续看 `len(self.items)`、`self.meta["turn"]` |
| Call Stack / 调用堆栈 | 程序怎样调用到这里，以及当前线程 | 点击上一层切换观察范围 |
| Debug Console / 调试控制台 | 在当前栈帧求值 Python 表达式 | 输入 `self.h` 查看当前会话目录 |

**当前高亮行通常还没有执行。** 停在 `resp = self.call_model()` 时，第一次经过这里可能还没有 `resp`。
按 F10 执行完这一行后，才能查看这次返回的 `resp`。

变量属于当前栈帧。停在 `Agent` 方法里能看到 `self`；停在 CLI 中可能叫 `agent` 或 `d`。
看到 `NameError` 时，先看调用堆栈是否选中了正确的方法，而不是马上怀疑程序丢失了变量。

调试控制台输入的是 Python，不是 shell。输入 `self.call_model()`、`self.tool_bash(...)` 会真的执行操作，
可能额外请求模型或再次运行命令。观察阶段先使用读取字段、`len(...)` 等表达式。

## 6. 第一次真实模型调试：看见请求与回复

### 6.1 准备断点

先设置下面三个断点：

| 文件 / 函数 | 推荐停靠语句 | 想回答的问题 |
| --- | --- | --- |
| `cli.py` / `run_print` | `agent.load_config()` | 会话目录在哪里？任务怎样交给执行器？ |
| `runtime/agent.py` / `run_turn` | `resp = self.call_model()` | 请求前的历史、模型和轮次是什么？ |
| `runtime/agent.py` / `sending` | `self._req = self.trace.request(...)` | 实际提交的请求体是什么结构？ |

选择「真实模型 01：一次文字回复」，按 F5。
它会发送这条真实用户消息：

```text
请只回复 freehand-debug-ok，不调用工具。
```

这个入口不预设 provider。它使用你的现有配置，可能走 Responses、Chat、Anthropic 或其他已配置适配器。

### 6.2 第一站：会话创建

在 `run_print` 中查看 `d`，它是本次会话目录。
变量 `agent` 的 `h` 字段应指向同一目录。
当前行是 `agent.load_config()` 时，先按 F10 执行这一行，再查看下方配置字段；执行前可能仍是构造器默认值。
后续无界面执行会交给 `ui.run_headless`，该路径会建立执行器，所以不要假设所有阶段的 `agent` 都是同一个实例。

在适合的栈帧中查看：

```python
str(d)
agent.cfg.get("provider")
agent.cfg.get("model")
agent.cfg.get("api_base")
```

记录这个会话目录，后面打开历史文件和继续会话都要用到它。
这里读取几个指定字段即可，无需展开或复制认证文件的完整内容。

### 6.3 第二站：请求前的工作上下文

继续到 `Agent.run_turn` 的 `resp = self.call_model()`。
此时可添加这些 Watch：

```python
str(self.h)
self.h.name
self.provider.name
self.cfg.get("model")
self.cfg.get("api_base")
self.cfg.get("reasoning_effort")
self.cfg.get("workdir")
self.meta["turn"]
len(self.items)
```

`self.items` 是当前模型工作历史；`self.meta` 记录累计轮次、用量和状态。
`self.h.name` 是会话 ID，可以留给「真实模型 05」继续使用。

看清这些值后按 F5，停到 `sending`。

### 6.4 第三站：实际请求体

在 `Agent.sending(self, body, key, ...)` 中，`body` 是适配器提交给框架跟踪的请求结构，
`key` 指出消息列表字段。可以查看：

```python
key
body.get("model")
len(body.get(key, []))
body.get("reasoning")
body.get("reasoning_effort")
body.get("output_config")
```

按协议重点观察：

| 当前适配器 | 历史常见字段 | 常见推理设置位置 |
| --- | --- | --- |
| `Responses` | `input` | `reasoning` |
| `Chat` | `messages` | `reasoning_effort` 或服务商专用字段 |
| `Anthropic` | `messages` | `thinking`、`output_config` |

字段是否存在取决于模型和服务商，不必要求每一项都非空。
如果使用 Copilot，核心循环仍可观察；SDK 的实际执行位于桥接进程中，需要进一步跟踪
`runtime/copilot.py` 和 `copilot_bridge.py`。

组包过程在 `providers.py` 各适配器的 `body` / `params` 等方法中。
网络请求与流解析主要在适配器 `send`、HTTP 辅助函数或 WebSocket 路径中；协议不同，路径会有区别。

### 6.5 第四站：响应怎样被拆开

在 `run_turn` 中搜索：

```python
new_items, calls, reply = self.provider.digest(...)
```

在它之后的下一条可执行语句设置断点，继续运行，然后观察：

```python
resp.get("status")
len(new_items)
calls
reply
```

这三个结果的作用不同：

- `new_items`：加入工作历史的服务商格式条目，可能包含推理、文字和调用。
- `calls`：需要执行的结构化工具调用。
- `reply`：已经提取的回复文字。

这次任务要求只回复文字，通常会看到 `calls` 为空，然后进入正常结束分支。
真实模型也可能给出不同输出，以实际变量为准。

本地调试能看到请求、解析和执行过程。模型内部的远程推理发生在服务端，不能通过本机 F11 进入它的内部计算。

## 7. 第二次真实模型调试：跟完一次 bash 闭环

选择「真实模型 02：bash 与多轮循环」。它会要求模型执行只读命令 `pwd` 和打印标记，然后根据输出回答。

### 7.1 断点放在这些位置

| 位置 | 查看变量 | 重点 |
| --- | --- | --- |
| `run_turn` / 请求前 | `self.items`、`self.meta["turn"]` | 模型这一轮收到了什么 |
| `run_turn` / 分派工具前 | `name`、`args`、`call` | 文本如何变成可执行请求 |
| `tool_bash` / `cmd` 赋值之后 | `cmd`、`cwd`（赋值后）、`timeout` | 真正运行的命令、目录和限制 |
| `run_turn` / 添加工具结果之后 | `result`、`self.items[-1]` | 工具结果如何包装回历史 |
| 下一轮请求前 | `len(self.items)`、`self.meta["turn"]` | 为什么会再次请求模型 |

`cwd` 的赋值比 `cmd` 更靠后。需要看哪个变量，就在它赋值后的语句停下，或用 F10 推进到那里。

工具结果回填的位置是：

```python
self.items.append(self.provider.tool_result(call.get("call_id"), result))
```

在这条语句后暂停，查看结果条目，再继续到下一次 `resp = self.call_model()`。
你应该能够沿着这条链解释程序：

```text
用户任务
  → 模型响应里的结构化工具调用
  → 解析 name / arguments
  → tool_bash 启动 shell
  → 输出与退出码
  → tool_result 用调用标识关联结果
  → 更新历史
  → 下一次模型请求
  → 最终回复
```

### 7.2 为什么可能不是“恰好两次请求”

真实模型可能把两个命令合并到一次 bash，也可能分开执行，甚至直接回复而没有调用工具。
网络重试、空回复或输出截断也会改变实际调用数量。

如果 `tool_bash` 的断点没有命中，先看 `calls`，确认模型是否真的发出了调用。
在回复正文里出现一段命令，不等于存在工具调用。

如果要一个固定的“两次请求、一次 bash”例子，请用后面的「离线 07」。

### 7.3 观察取消与子进程

在 `tool_bash` 中可以看到进程创建；`_wait_command` 负责等待与取消。
这里的 shell 是子进程，单步进入 `subprocess.Popen` 只会进入 Python 的进程管理代码，
不会把 bash 命令变成可以逐行 F11 的 Python。

学习正常结束路径时可以用 F5 继续。调试器的停止按钮可能直接结束解释器，
它与 Freehand 界面的正常取消路径不同。要研究取消逻辑，可在交互式终端或网页点击停止，
给 `Agent.cancel` 设置断点，并观察它怎样同时处理中断信号、套接字和子进程组。

## 8. 第三次真实模型调试：历史、恢复与缓存

### 8.1 打开这次会话的文件

在 `Agent` 栈帧中用 `str(self.h)` 得到目录，在 VS Code 中打开该目录下的文件：

| 文件 | 用来理解什么 |
| --- | --- |
| `config.json` | 这次会话实际使用的配置快照 |
| `transcript.json` | 下一次请求会使用的模型工作历史 |
| `log/journal.jsonl` | 已发生事件的追加式记录 |
| `log/outputs/` | bash 完整输出 |
| `.state/meta.json` | 轮次、用量、费用和状态 |
| `.state/transcript.last_good.json` | 最近已被 API 接受的历史备份 |

文件只在相应保存步骤执行后更新；暂停时磁盘内容可能还落后于 `self.items`。
想理解这种差异，给 `save_transcript` 设置断点，比较调用前后的内存与文件内容。

### 8.2 继续同一会话

选择「真实模型 05：继续指定会话」。F5 后会提示你输入：

1. 前面记录的 `self.h.name` 会话 ID。
2. 下一条消息，默认只回顾上一轮结果。

建议输入完整 ID，避免短前缀匹配多个会话。
也可在终端用下面的命令列出会话，再选择本次学习创建的那一条：

```bash
uv run python -m freehand sessions --all
```

断在 `run_print` 和 `Agent.load_state`，观察它如何找到旧目录、恢复 items 和累计 meta。
旧会话保留自己的连接配置快照；修改用户全局默认设置主要影响新会话，不能据此假定旧会话也切了服务商。

### 8.3 观察历史编辑的接纳过程

阅读并设置断点：

```text
Agent.save_transcript
Agent.load_transcript_if_edited
```

重点看：

```python
self.transcript_sha
self.saved_len
self.edited_pending
```

在 `load_transcript_if_edited` 中，文件没有变化时会提前返回。
如果要观察文件被修改后的接纳路径，可在自己这次学习的会话中，通过 `/context` 打开工作历史，
保留完整消息结构和工具调用配对后再做小范围编辑。不要把旧模型的签名或加密推理当作普通文字随意拼接。

可以先只读跟踪保存与加载，再到离线例子里练习故障恢复；无需为了命中断点而破坏真实会话历史。

### 8.4 观察缓存与用量

在 `Agent.account` 中，或它完成后的 `run_turn` 栈帧里观察：

```python
self.meta.get("input_tokens")
self.meta.get("cached_tokens")
self.meta.get("cache_write_tokens")
self.meta.get("output_tokens")
self.meta.get("last_context_tokens")
```

这里大部分是会话累计计数；想看单次请求的原始归一化用量，在 `account` 的参数 `resp` 中查看 `usage`。
它和各服务商原始响应的字段可能不同，转换逻辑位于 `providers.py`。

短请求可能达不到服务商缓存门槛，较长暂停可能让缓存过期，服务端也可能不报告全部缓存字段。
所以一次看到 0 不能直接说明缓存代码有问题。编辑靠前的历史还会缩短可匹配前缀。
离线测试里的固定 token 和缓存数字只是脚本数据，不能据此测量真实服务的缓存命中率。

## 9. 调试网页：Python 后端与浏览器前端

### 9.1 启动可命中断点的后端

选择「真实模型 04：网页后端」，F5 启动。
终端会打印可访问地址，使用打印出的**完整地址**打开浏览器，其中包含启动认证信息。
只输入 `http://127.0.0.1:8765` 可能无法完成第一次认证。

这个配置使用前台服务，便于调试器跟踪。
如果使用 `--background` 复用了另一个已经运行的后台服务，当前 F5 进程中的请求处理断点可能不会命中。

推荐顺序：

```text
server.Handler.do_POST / post
  → control.Controller.send
  → control.Controller.turn
  → Agent.run_turn
  → Controller 的事件发布
  → 浏览器收到增量事件
```

`ThreadingHTTPServer`、后台任务与事件流涉及多个线程。
请求处理中断点命中后，注意调用堆栈当前选中的线程；调试暂停也可能让浏览器等待超时。

### 9.2 在浏览器跟踪前端

1. 打开开发者工具，进入 Network，观察 Fetch/XHR 和事件流。
2. 在网页发一条简短消息，找到 `/api/sessions/<id>/message` 请求。
3. 在 Sources 打开 `/app.js`，给 `api(path, body)` 或发送消息的处理代码设置断点。
4. 也可添加匹配 `/message` 的 XHR/fetch 断点，观察发送时的 body。
5. 配合 VS Code 后端断点，追踪同一条消息的收发。

`src/freehand/web` 是普通 JavaScript、HTML 和 CSS，没有前端构建步骤。
你在浏览器看到的 `/app.js` 对应 `src/freehand/web/app.js`；修改脚本后刷新页面，必要时禁用缓存。
浏览器断点控制前端 JavaScript，VS Code Python 断点控制服务端，两边的暂停按钮各自独立。

## 10. 不配置模型账号的离线练习

这条路线保留给练习单步、比较输入输出和稳定复现异常时使用。
开发依赖安装完成后，不需要模型账号；测试会在本机回环地址启动脚本化服务。

### 10.1 离线 06：用一个短函数熟悉单步

选择「离线 06：练习单步与变量」。
在 `runtime/agent.py` 搜索 `def truncate_middle(`，给函数内第一个 `if` 设置断点，按 F5。

第一次调用的参数是：

```python
text = "a" * 100 + "b" * 100
limit = 50
full_path = "/x/out.txt"
```

用 F10 依次观察：

```text
head = 25
尾部保留 tail = 25
removed = 150
最终结果 = 头部 + 截断说明 + 尾部
```

这里 `limit` 约束保留的原文数量。结果还会插入截断说明，所以最终字符串长度可以超过 50。
测试还会用短字符串再调用一次，让你观察提前返回分支。

终端等价命令：

```bash
uv run pytest -q tests/test_runtime.py::test_truncate_middle_keeps_head_and_tail
```

### 10.2 离线 07：固定的两次请求和一次 bash

选择「离线 07：固定脚本驱动 Agent 循环」，沿用第 7 节的断点。
本机 `FakeResponses` 第一次返回一个 bash 调用，第二次返回最终文字。

| 步骤 | 应观察到的结果 |
| --- | --- |
| 第一次请求 | 发送初始用户任务 |
| 第一次响应 | 文字与创建 `hello.txt` 的 bash 调用 |
| 工具执行 | 在 pytest 临时工作目录写入并读取 `hello.txt` |
| 第二次请求 | 历史中出现工具调用及对应结果 |
| 第二次响应 | `hello.txt written`，正常结束 |

这条测试的入口在：

```text
tests/test_runtime.py
test_loop_runs_bash_then_finishes_and_carries_reasoning
```

可以在调用堆栈中切回测试函数，查看 `srv.requests`。
`Agent` 方法栈帧里没有 `srv` 是正常的，它是测试函数的局部变量。

该测试使用 `tests/fakes.py::load_runtime` 从仓库原始 `runtime/agent.py` 加载执行器，
因此核心断点仍应放在 `src/freehand/runtime`。
`make_session` 同时准备了一份容器风格的 `session/src` 副本，但这条用例没有通过那份副本启动执行器。

```bash
uv run pytest -q tests/test_runtime.py::test_loop_runs_bash_then_finishes_and_carries_reasoning
```

### 10.3 离线 08：复现 effort 参数校验失败

选择「离线 08：观察 effort 参数报错」。
在 `Agent.run_turn` 的 `except ModelError as exc:` 内，给包含下面条件的语句下断点：

```python
exc.status == 400 and re.search(r"\beffort\b|\breasoning_effort\b", exc.body, re.I)
```

停下后查看 `exc.status`、`exc.body` 和 `self.cfg.get("reasoning_effort")`。
继续单步，看它怎样直接报告错误，并保留原来的 effort 与历史 thinking。

这个测试有两组参数，覆盖两种错误消息，所以可能运行两次。
`re.I` 表示忽略匹配大小写；这段判断的目的，是把参数错误与可通过修复历史恢复的错误分开。

```bash
uv run pytest -q tests/test_providers.py::test_rejected_effort_preserves_the_selection_and_earlier_thinking
```

### 10.4 离线练习与账号为什么互不影响

`tests/conftest.py` 的 `isolated_home` fixture 为每条测试指定临时 `FREEHAND_HOME`，
选定用例再显式使用本机模型替身。fixture 会在测试结束后恢复进程环境。
无需复制真实账号文件，也不要把真实 API 地址替换进这些自动化测试。

安装完依赖后，离线指“不访问真实模型”；这些例子仍会启动本机 HTTP 服务并真实运行 bash。
临时目录路径可以通过 `tmp_path` 或 `self.h` 查看；需要长期保存的学习笔记应另存到自己选择的位置。

## 11. 条件断点、日志点与异常断点

### 11.1 只看第二轮

在 `Agent.run_turn` 的 `resp = self.call_model()` 那一行右键，编辑为条件断点：

```python
self.meta["turn"] == 2
```

`turn` 是会话累计轮次。恢复旧会话时它不一定从 1 开始；这时应根据当前值选择目标。

条件在断点所在栈帧求值，不能直接引用另一个函数中的变量名。

### 11.2 用日志点观察多轮变化

在同一个位置添加 Logpoint / 日志点：

```text
turn={self.meta['turn']} items={len(self.items)} provider={self.provider.name}
```

日志点让程序继续执行，适合先观察轮次增长，再挑一轮设置暂停断点。
调试控制台与日志点都只记录必要的计数和类型，不输出令牌、认证头或账号文件。

### 11.3 碰到异常时该怎样停

在「运行和调试」底部的 Breakpoints 区域，可以启用异常断点。
先使用未捕获异常选项；如果要追踪会被框架捕获的 `ModelError`，
更直接的方式是在对应 `except` 分支内部设置普通断点。

开启所有已抛出异常可能停在正常流程使用的异常上，例如导入回退、网络重试和迭代结束。
看到调试器暂停不代表最终运行失败，还要观察异常由谁处理、最终返回什么状态。

## 12. 常见问题

| 现象 | 先检查什么 |
| --- | --- |
| F5 提示没有 debugpy 调试器 | 安装并启用 Python Debugger 扩展；`type` 使用 `debugpy` |
| `No module named freehand` | 在根目录执行 `uv sync --locked --extra dev`，重新选择 `.venv` |
| 红点空心或断点无效 | 是否启动了配置、代码行能否执行、实际加载的文件路径是否一致 |
| 断点不命中但程序在运行 | 是否走了另一 provider、另一个线程、旧后台服务或复制后的源码 |
| `tool_bash` 不命中 | 模型这次是否真的返回了结构化工具调用，检查 `calls` |
| 变量显示 `NameError` | 当前栈帧是否正确、对应赋值语句是否已经执行 |
| 终端能访问模型，F5 不行 | 解释器、环境变量、`FREEHAND_HOME`、代理及已有 VS Code 进程环境是否一致 |
| F5 好像卡在 F10 | 当前行是否正在等待真实网络请求或重试；终端是否显示退避等待 |
| 暂停一段时间后超时 | 网络、流式停滞和工具超时仍按真实时间计算；改为在请求前或响应结束后观察 |
| 暂停后缓存命中变低 | 缓存有效期可能已过，或历史前缀、模型及请求设置发生变化 |
| 模型返回 effort 相关 400 | 检查实际请求的参数和值是否被该模型与服务支持，不要靠删除 thinking 修复 |
| 浏览器提示认证失败 | 是否使用当前服务打印的完整地址，而非旧标签页或缺少 token 的裸地址 |
| 网页端口占用 | 把调试配置中的 `8765` 改成空闲端口，并打开新打印的地址 |
| 源码改了却还是旧逻辑 | 确认导入路径，结束后重新 F5；当前进程通常不会热加载已导入 Python 模块 |

## 13. 建议的学习顺序与记录方法

按下面顺序推进，每次只给当前主题设置少量断点：

1. **环境与启动**：`__main__.py` → `cli.main` → `run_print`。
2. **真实模型一问一答**：会话配置 → `run_turn` → `sending` → `digest`。
3. **工具闭环**：工具参数 → `tool_bash` → `tool_result` → 下一轮。
4. **状态持久化**：`save_transcript`、`load_state`、`load_transcript_if_edited`。
5. **协议差异**：只研究你正在使用的适配器，再比较其他协议。
6. **交互层**：终端的 `Interactive` / `Renderer`，或网页的 `Handler` / `Controller`。
7. **可重复练习**：用离线 06～08 确认自己能预测下一步和错误路径。

每次调试可以复制这份笔记模板：

```text
这次要弄懂的问题：
使用配置：真实模型 / 离线；对应编号：
断点所在文件、函数与语句：
进入时的关键变量：
我预计 F10 / F11 之后会发生什么：
实际发生了什么：
它调用了谁、返回了什么：
哪些状态只在内存，哪些已保存到文件：
下一次要验证的问题：
```

继续阅读：[学习营](learn/README.md)、[配置说明](config.md)、[命令用法](usage.md)。
学习营「模块导读」帮助理解架构；这份文档帮助把模块与真实执行过程对应起来。
