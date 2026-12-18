# 中文导读｜基准适配器包：收纳外部评测框架的接入实现。
# 主流程：评测工具按需要导入适配器，再由适配器准备运行环境。
# 设计原因：评测依赖不放进主循环，日常安装与容器运行时可以保持精简。
"""Adapters that run Freehand under benchmark harnesses."""
