# Freehand 学习营

用浏览器打开本目录的 [index.html](index.html)，点击「开始学习」。
课程、插图、源码摘录和模拟实验均可离线使用。完整源码链接和延伸阅读需要联网。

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
- `art.js` 和 `cat.svg` 绘制图标。`trail.png` 是使用内置 ImageGen 生成的课程封面。
- 浏览器回归测试使用仓库现有的 Chrome 驱动，无新增依赖。

```sh
uv sync --locked --extra dev
uv run pyflakes src tests .github/scripts
uv run pytest -q tests/test_learn.py --require-browser
```
