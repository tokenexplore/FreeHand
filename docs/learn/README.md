# Freehand 学习营

这套中文课程面向希望读源码、调运行并参与 Freehand 的开发者。工程研读以
[study 快照 54f5506](https://github.com/tokenexplore/FreeHand/tree/54f5506) 为参考。
基础课仍保留早期进度和上游源码摘录。

在新的编码会话继续维护时，参见 [学习站交接文档](HANDOFF.md)。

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

1. 从首页的「从第一课开始」进入。第一课先模拟一次工具闭环，再在同一页读 `Agent.run_turn`、查看实际请求与文件，
   最后用自测和笔记收尾。模拟和代码阅读可以离线进行。
2. 六个阶段依次覆盖 32 条核心流程与 16 个工程模块。原有 18 节课的概念按需放在对应流程的「原理与任务」中。
   工程背景放在首次进入对应模块的主课。每课的关键分支都可展开方法和真实代码，行号对应上方的 study 快照。
3. 在「动手验证」比较输入、状态和结果。带页面实验的课程可以在原地操作，也可以使用所列的原项目测试核对。
   完成本课后接着学习下一课，首页会继续推荐最早未完成的一课。已保存的概念笔记、工程笔记和主课记录可一起导出。
4. 「流程索引」「功能索引」和「源码索引」可按主题进入同一课或对应方法。旧概念练习打开后也能返回承载它的主课。
5. 「动手复刻」用八步连起工具循环、可编辑历史、模型协议、本机网页、工作区与编辑器协议。
   每步给出接口、实现顺序、验收条件和原工程对应的方法。先下载 `checks.py` 到空目录，可以逐步实现自己的模块。
6. 「分支记录」说明学习站、中文注释、VS Code 启动入口和提示词的提交关系。可按
   [VS Code 调试学习指南](../debugging.zh-CN.md) 选择离线配置，单步调试真实应用。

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

- `learning-plan.js` 定义主线顺序、概念挂接、课内实验和自测。每条流程和每组概念都在主线中有独立位置。
- `curriculum.js` 保存工程模块、调用链、练习与自测。`capabilities.js` 将产品功能映射到具体流程与方法。
- `references.js` 固定 study 的源码断点、参考文档和 Git 历史。调研新版时一起检查符号、行号与分支参考。
- `deep-content.js` 和 `core-*.js` 保存源码讲解，`flow-content.js` 保存流程、分支与原项目测试，
  `build-content.js` 提供对应的练习与验收契约。
- 修改源码讲解、流程或 `rebuild/` 后，运行 `node docs/learn/sync-readings.cjs` 生成离线数据。
  生成器检查主线完整性、功能和方法的映射、断点的精读链接、课内实验以及原仓库测试的实际定义。
- `architecture.js` 保留源码目录与主题导读。`course.js` 和 `lab.js` 保留原有基础课和循环模拟。
- `serve.py` 提供页面与本机实验 API。`demos.py` 复用运行时和离线夹具。浏览器直接打开时无需构建步骤。

```sh
uv sync --locked --extra dev
node docs/learn/sync-readings.cjs --check
uv run pyflakes src tests .github/scripts docs/learn/*.py docs/learn/rebuild
uv run pytest -q tests/test_learn.py --require-browser
```
