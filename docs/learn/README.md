# Freehand 学习营

这套中文课程面向希望读源码、调运行并参与 Freehand 的开发者。工程研读以
[study 快照 54f5506](https://github.com/tokenexplore/FreeHand/tree/54f5506) 为参考。
基础课仍保留早期进度和上游源码摘录。

## 启动

从仓库根目录用 Python 3.10+ 启动学习站。

```sh
python3 docs/learn/serve.py --port 18765
```

打开 [本机学习营](http://127.0.0.1:18765/)。退出时在启动服务的终端按 Ctrl+C。
学习站和实验使用仓库源码、测试夹具和 Python 标准库，首次上手无需配置模型账号。

直接打开本目录的 [index.html](index.html) 也能阅读课程、源码摘录和使用浏览器模拟器。
须启动本机服务才能运行 Python 实验。GitHub 源码和外部资料链接需要联网。
同一个浏览器地址会持续保存自测进度、笔记和合并请求草稿。可以从页脚导出 Markdown。

## 学习方法

1. 从首页的「从第一课开始」进入。第一阶段可以直接在浏览器学完。后面的阶段再引入终端、源码和真实运行。
2. 「学习路线」将 18 节基础课和 16 个工程模块编排成六个阶段。每个阶段有完成标准，每节课底部链接到下一步。
   首页依据已有进度继续推荐最早未完成的单元。
3. 「核心流程」按实际使用场景串起模型、工具、会话与各个界面。每条流程的主路径和关键分支都能跳到具体方法，
   并带有对应的复刻步骤和原项目测试。功能索引中的每一项都直接链接关联流程和实现。
4. 「源码精读」可以从 `Agent.run_turn` 开始，按方法列出输入、输出、副作用和实现约束，再解释每个代码块做了什么、
   为什么放在这里、用什么现象验证。代码块有独立链接，行号对应固定的 study 快照，各工程模块也有对应的方法入口。
   从流程进入精读时，可以继续访问下一环的方法，也能按方法索引独立查阅。
5. 「动手复刻」用八步连起工具循环、可编辑历史、模型协议、本机网页、工作区与编辑器协议。
   每步给出接口、实现顺序、验收条件和原工程对应的方法。先下载 `checks.py` 到空目录，可以逐步实现自己的模块。
   练习通过后，按步骤底部的原项目测试向生产实现扩展。
6. 「工程模块目录」「功能索引」和「源码索引」可按主题直接查阅。中文术语表提供英文原名，便于在代码中搜索。
7. 「实验室」可运行智能体循环、历史编辑、窗口阈值、协议转换、SQLite 草稿和输出截断。
   比较参数变化前后的请求、工具反馈和文件状态。
8. 「分支记录」说明学习站、中文注释、VS Code 启动入口和提示词的提交关系。想单步调试真实应用，可以按
   [VS Code 调试学习指南](../debugging.zh-CN.md) 选离线配置。

实验服务只监听回环地址。每次运行在独立进程与临时目录中，通过预设输入调用当前仓库里的代码。
Agent 实验访问由测试夹具启动的本机 Responses 服务，运行固定的教学命令。
改参数只影响当次实验。程序的工作目录和配置目录都指向该次临时目录。

## 运行复刻工程

在 macOS、Linux 或 WSL 中准备 Python 3.10+ 和 Bash。从仓库根目录运行下面的命令。
也可把 `docs/learn/rebuild/` 中的 Python 文件复制或从课程下载到同一目录，再运行 `python3 checks.py all`。

```sh
python3 docs/learn/rebuild/checks.py loop
python3 docs/learn/rebuild/checks.py all
python3 docs/learn/rebuild/surfaces.py --port 18766
```

前两条命令依次验收最小循环与完整练习。最后一个命令启动 [参考工程页面](http://127.0.0.1:18766/)。
点「运行写文件用例」可观察真实的 SSE 时间线。参考工程采用本机脚本化模型、固定命令和教学协议适配。
真实供应商登录、多会话界面、桌面分发和评测容器的拓展保留在各步源码和工程模块中。

## 维护

- `curriculum.js` 保存工程模块、调用链、练习与自测。`capabilities.js` 将产品功能映射到具体流程与方法。
- `references.js` 固定 study 的源码断点、参考文档和 Git 历史。调研新版时一起检查符号、行号与分支参考。
- `deep-content.js` 和 `core-*.js` 保存源码讲解，`flow-content.js` 保存流程、分支与原项目测试，
  `build-content.js` 提供对应的练习与验收契约。
- 修改源码讲解、流程或 `rebuild/` 后，运行 `node docs/learn/sync-readings.cjs` 生成离线数据。
  生成器检查每项功能的流程与方法、方法所在的流程、断点的精读链接，以及原仓库测试的实际定义。
- `architecture.js` 保留源码目录与主题导读。`course.js` 和 `lab.js` 保留原有基础课和循环模拟。
- `serve.py` 提供页面与本机实验 API。`demos.py` 复用运行时和离线夹具。浏览器直接打开时无需构建步骤。

```sh
uv sync --locked --extra dev
node docs/learn/sync-readings.cjs --check
uv run pyflakes src tests .github/scripts docs/learn/*.py docs/learn/rebuild
uv run pytest -q tests/test_learn.py --require-browser
```
