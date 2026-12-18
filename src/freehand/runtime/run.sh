#!/usr/bin/env bash
# 容器入口：在会话目录中启动运行时；源文件编辑不会自动重启当前进程。
# H 保存会话根目录；未指定 FREEHAND_SESSION 时使用容器约定的 /freehand。
H="${FREEHAND_SESSION:-/freehand}"
# 后续路径都相对于会话目录；切换失败必须退出，避免在错误位置创建日志或读配置。
cd "$H" || exit 2
# log 保存运行输出，.state 保存恢复所需的内部状态；重复创建已有目录是安全的。
mkdir -p log .state
# 用 Python 替换 shell 进程，使信号直接送达运行时；标准错误追加到日志以保留诊断。
exec python3 src/agent.py 2>> log/stderr.log
