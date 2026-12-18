# 中文导读｜包与版本：导出 Freehand 的包版本，供命令行、打包系统和界面查询。
# 主流程：安装工具读取 __version__；运行时通过导入包获得同一版本信息。
# 设计原因：版本还出现在独立运行时和桌面包中；注释不能顺手修改版本，否则会让诊断与发布信息不一致。
"""Freehand: an agent harness that leaves the decisions to the model."""

# __version__：版本；此处设为 文本 '0.1.5'。
__version__ = "0.1.5"
