# 中文导读｜Python 启动入口：让 python -m freehand 与安装后的 freehand 命令进入同一条启动路径。
# 主流程：Python 执行包入口 → 导入 cli.main → 交给命令行分派。
# 设计原因：入口保持薄，只做委托，避免两种启动方法逐渐出现不同的行为。
# 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
import sys

from freehand.cli import main

# sys.exit：执行退出，传入 调用 main 得到的结果。
sys.exit(main())
