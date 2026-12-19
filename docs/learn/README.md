# Freehand 学习营

用浏览器打开本目录的 [index.html](index.html)，点击「开始学习」。
课程、插图、源码摘录和模拟实验均可离线使用。完整源码链接和延伸阅读需要联网。

想在本机跟着真实模型单步阅读源码，请看 [VS Code 调试学习指南](../debugging.zh-CN.md)。
包含环境搭建、沿用现有模型配置、8 个 F5 启动入口、断点操作和无需模型账号的离线练习。

导航栏的「模块导读」补充当前工作区的架构、主流程与设计原因，也可从首页进入：

- 7 篇主题导读覆盖入口、工具循环、历史与缓存、模型协议、界面协作、边界和阅读方法。
- 模块目录覆盖 `src/freehand` 的 70 个 Python、JavaScript、CSS、HTML 和 shell 代码文件。
- 点击模块查看职责、主要流程和设计原因；站内搜索支持文件名与关键词，例如 `缓存`、`seq`、`Controller`。
- `src` 中的中文注释解释参数、变量、分支和局部写法。JSON、SVG 及许可文件的用途在导读和消费者中说明。
- 原有 18 课的行号与摘录仍指向固定课程快照；新导读不绑定行号，以工作区模块路径定位。

若浏览器限制本地文件存储，可以在仓库根目录启动静态服务。

```sh
python3 -m http.server 18765 --bind 127.0.0.1 --directory docs/learn
```

打开 [本机学习营](http://127.0.0.1:18765/)，结束时在终端按 Ctrl+C。
这里的演示使用预设数据，不执行 shell 命令，也不连接 Freehand 服务。真实测试的运行方法见第 3 课。

进度、笔记和 PR 草稿存放在当前浏览器的 localStorage。
文件地址与本机服务地址各有自己的存储。固定使用同一个地址，清理数据或更换浏览器前先导出 Markdown。

## 维护

- `course.js` 整理了 Freehand 0.1.5（`3a712af`）的课程、术语、源码链接与摘录。
  更新快照时一起检查行号、测试名称和页面版本。
- `lab.js` 提供循环模拟和两项练习。`app.js` 处理导航、答题、搜索和本地记录。
- `architecture.js` 保存模块目录与主题导读；修改模块职责或执行流程时同步更新。
- `art.js` 和 `cat.svg` 绘制图标。`trail.png` 是使用内置 ImageGen 生成的课程封面。
- 浏览器回归测试使用仓库现有的 Chrome 驱动，无新增依赖。

```sh
uv sync --locked --extra dev
uv run pyflakes src tests .github/scripts
uv run pytest -q tests/test_learn.py --require-browser
```
