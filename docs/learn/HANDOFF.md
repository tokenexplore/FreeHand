# Freehand 学习站交接

这份文档供接续维护学习站的协作者使用。目标是让熟悉软件开发、刚接触 agent harness 的读者，
沿一条中文路线读懂 Freehand 的运行原理、真实调用链和关键方法，动手验证后能独立复现问题、参与项目。

接手时从仓库根目录查看 [AGENTS.md](../../AGENTS.md) 和 `git status --short --branch`，再结合本次需求决定改动范围。
学习站位于 `docs/learn/`，交接采用已推送的 `study` 版本 `5082d0f`。
课程精读的源码基线是 `54f5506`，由 [references.js](references.js) 中的 `studyRevision` 指定。
[查看远程 study 分支](https://github.com/tokenexplore/FreeHand/tree/study)

## 启动与复现

在仓库根目录用 Python 3.10+ 启动服务。

```sh
python3 docs/learn/serve.py --port 18765
```

命令工具可能显示 `/bin/zsh -lc 'python3 docs/learn/serve.py --port 18765'`。
`zsh` 负责执行命令，Python 服务持续监听 `127.0.0.1:18765`，因此运行中是正常状态。
需要结束服务时，在启动它的终端按 Ctrl+C。

```sh
curl -fsS http://127.0.0.1:18765/api/status
```

返回 `{"offlinePython": true}` 表示学习服务可达，已有运行实例时可以直接打开页面。

- [学习路线](http://127.0.0.1:18765/#home)
- [第一课工具闭环](http://127.0.0.1:18765/#flows/tool)
- [精读 Agent.run_turn](http://127.0.0.1:18765/#deep/run-turn/1/tool)
- [动手复刻](http://127.0.0.1:18765/#build)

前端使用 HTML、CSS 和原生 JavaScript，入口是 [index.html](index.html)，启动无需前端构建。
直接打开此文件可使用课程、预生成源码和浏览器模拟器。页面中的 Python 实验通过本机 HTTP 服务运行。
修改静态资源后刷新页面即可查看。修改 `serve.py` 的运行逻辑或静态资源清单后需要重启服务。

## 学习路线与已有功能

主线有六个阶段，共 32 课和 16 个工程模块。原有 18 节入门课的概念已分配到相应主课。
流程索引和功能索引分别从系统职责及 52 项用户功能指向课程。源码精读包括 134 个方法级条目和 329 个代码块。
动手复刻另有八步练习，每步都有参考实现和验收脚本。

每课在同一页安排原理、主路径、关键分支、源码、验证和自测。第一课以 `hello.txt` 为例，
先模拟任务，再精读 `Agent.submit`、`Agent.run_turn` 与 `Agent.tool_bash`，
最后比较两次模型请求、`call_id` 对应的工具结果以及文件内容。
完成后可进入下一课。首页推荐最早尚未完成的课程，最后一课提供合并请求草稿练习。

`app.js` 的 `render()` 处理 hash 路由。维护链接时可用下面的入口复现。

| 路由 | 用途 |
| --- | --- |
| `#home`、`#foundation` | 学习主线，后者是旧入口的别名 |
| `#flows`、`#flows/<flow-id>` | 流程索引与主课 |
| `#deep/<reading-id>/<block>/<flow-id>` | 独立精读，支持只传方法 ID，代码块从 1 开始 |
| `#lesson/<序号>`、`#module/<module-id>` | 可回到主课的概念练习和工程模块参考 |
| `#lab/<demo>/<case>`、`#build/<stage>/<flow-id>` | 独立实验和复刻步骤，场景及回课参数可按需要使用 |

进度、答案、笔记和合并请求草稿使用浏览器本地存储键 `freehand.learn.v1`。
`state.study` 保存主课进度。旧概念练习使用 `state.done`、`state.notes` 和 `state.answers`，
工程自测使用 `state.engineering`。文档导出会合并已有笔记。
浏览器按来源存储。同一份站点最好一直用相同的主机名和端口打开，以延续学习记录。
升级字段时应兼容旧记录，调整顺序时保留已有课程 ID。
换端口前可从旧地址导出笔记。迁移交互进度时，在浏览器开发者工具中备份旧来源的该键并载入新来源。
若新来源已有记录，先备份两份数据再合并。

## 按改动类型查找入口

以下学习站文件位于 `docs/learn/`。源码中的符号与调用关系可用现有 CodeGraph 索引定位。

| 要改什么 | 从哪里读 |
| --- | --- |
| 主线顺序、概念挂接、课内自测 | [learning-plan.js](learning-plan.js) 定义阶段和课程，[course.js](course.js) 保存入门内容 |
| 首页和课程呈现 | [engineering.js](engineering.js)、[flows.js](flows.js)、[learn-unit.js](learn-unit.js) |
| 路由、笔记和导出 | [app.js](app.js) 和 [learn-unit.js](learn-unit.js) |
| 调用链与失败分支 | [flow-content.js](flow-content.js) 定义主路径、分支和测试 |
| 产品功能映射 | [capabilities.js](capabilities.js) |
| 工程模块、源码导航 | [curriculum.js](curriculum.js)、[architecture.js](architecture.js)、[references.js](references.js) |
| 执行、状态与 Provider 精读 | [deep-content.js](deep-content.js)、[core-readings.js](core-readings.js) |
| 界面与集成精读 | [core-surfaces.js](core-surfaces.js)、[core-integrations.js](core-integrations.js) |
| 独立精读与课内展开 | [deep.js](deep.js) 的 `readingInspector()` 同时服务两种入口，样式见 [deep.css](deep.css) |
| 模拟器、页面实验与 HTTP | [lab.js](lab.js)、[workshop.js](workshop.js)、[serve.py](serve.py)、[demos.py](demos.py) |
| 复刻步骤与验收 | [build-content.js](build-content.js) 和 [rebuild/](rebuild/) 中的参考实现与 `checks.py` |

### 修改课程与源码摘录

1. 调整学习顺序、原理或自测时，先定位 `learning-plan.js` 中的流程 ID，再查 `flow-content.js` 对应的主路径和分支。
2. 改方法讲解时，在对应的精读数据文件核对方法定义行和代码块范围。沿用现有的「这段做了什么」「为什么这样写」「怎么验证」结构，
   把新的精读 ID 接入需要的主路径或分支，并核对课程的验证用例。
3. 生成 [deep-data.js](deep-data.js) 并检查结果。它封装源码摘录、可下载的复刻文件和流程测试行号。
   编辑摘录、行号和复刻文件时，应修改其来源后重新生成。

```sh
node docs/learn/sync-readings.cjs
node docs/learn/sync-readings.cjs --check
```

生成器用 `git show` 读取固定提交，当前工作树中的同名文件可能有不同的行号。浅克隆时应确保包含 `54f5506`。
更新源码快照时，一起核对 GitHub 跳转、方法定义、代码块范围和测试断点。
生成器还会检查每项功能能否找到流程和方法、每条流程是否恰好在主线出现一次，以及 18 个旧概念是否各归一课。

### 修改实验与复刻

浏览器的实验表单向 `/api/run` 提交 `demo` 和预设场景等参数。服务按 [serve.py](serve.py) 的 `ASSETS` 清单提供静态文件。
增加脚本或样式时同时更新 HTML 引用和该清单。

`serve.py` 让 `demos.py` 在独立子进程和临时目录中运行，`HOME` 与 `FREEHAND_HOME` 指向实验临时目录。
工具循环实验使用本机假 Responses 服务和固定命令。增加实验时，在 `workshop.js` 描述输入和展示的证据，
在 `demos.py` 实现对应场景，再按需将它连到 `learning-plan.js` 中的主课。
复刻参考工程位于 `rebuild/`，使用 Python 标准库、Bash 和脚本化模型。原项目的验收命令写在相应课程内。

以 `agent/ok` 为例，`experiments.agent.cases.ok` 定义「写入文件」的选项。
表单向 `/api/run` 发送下面的请求，`demos.py` 的 `run()` 将其交给 `run_agent("ok")`。
主线的 `tool` 课通过 `agent/ok` 引用同一场景，也可以 [单独打开实验](http://127.0.0.1:18765/#lab/agent/ok) 验证。

```sh
curl -fsS http://127.0.0.1:18765/api/run \
  -H 'Content-Type: application/json' --data '{"demo":"agent","case":"ok"}'
```

预期 `metrics` 中的 `status` 为 `done`、HTTP 请求数为 2，`evidence` 中可找到 `hello.txt` 的内容。

## 验证后交付

从仓库根目录运行以下命令。真实浏览器测试需要 Chrome 或 Chromium，可以通过 `FREEHAND_CHROME` 指定程序路径。

```sh
uv sync --locked --extra dev
node docs/learn/sync-readings.cjs --check
uv run pyflakes src tests .github/scripts docs/learn/*.py docs/learn/rebuild
uv run pytest -q tests/test_learn.py --require-browser
python3 docs/learn/rebuild/checks.py all
```

学习站的端到端覆盖在 [tests/test_learn.py](../../tests/test_learn.py)，包括直接打开文件、主课中的模拟和源码展开、
离线实验、重开后继续学习、旧笔记导出和窄屏。测试使用自己的本机端口。
调试具体一课时可以先用 `-k guided_route_integrates` 跑主线交互用例。
复刻校验可以将 `all` 换成某一步的 ID，如 `loop` 或 `browser`。

最后从首页走一次实际受影响的课程，核对读者能从概念走到代码和证据。
课程讨论和复现可以从 [原有学习站使用说明](README.md) 与 [VS Code 调试指南](../debugging.zh-CN.md) 继续。
