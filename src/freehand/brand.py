# 中文导读｜终端品牌图形：以终端颜色和字符绘制标识、名称与标语。
# 主流程：根据主题调色 → 拼出标识和文字 → 交给终端布局层显示。
# 设计原因：图形保持为终端片段，能随着宽度和主题变化，不需要终端加载图片协议。
"""The logo in a terminal: the script f drawn as one thin stroke, the name beside it and the slogan under the name.

The mark is the centre line of the logo's ribbon (logo/script-f-sunset) plotted into braille cells, so it stays a
light, hand-drawn line at any font size. The spectrum runs along the stroke as it does in the logo: from the left tip
up over the loop, down the stem, round the lower loop and out to the right tip.
"""
# 延后求值类型注解：注解先作为字符串保存，避免导入时解析尚未定义的类型；也支持运行时的 Python 3.9 边界。
# 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
from __future__ import annotations

from rich.style import Style
from rich.text import Text

from freehand import meter

# MARK：标记常量，集中定义以保持各处使用一致；此处设为 包含 6 项的列表。
MARK = ["   ⢰⠋⢳",
        "   ⢸ ⡼",
        "   ⣼⠞⠁",
        "⣠⠴⠚⣇⣠⠤⠖⠒⠂",
        " ⡴⢋⡇",
        " ⢧⡼"]
# how far along the stroke each cell is: 0 the left tip, z the right one
# ALONG：along常量，集中定义以保持各处使用一致；此处设为 包含 6 项的列表。
ALONG = ["   eca",
         "   g 7",
         "   i55",
         "123wwxyzz",
         " tvv",
         " ro"]
# WIDTH：宽度常量，集中定义以保持各处使用一致；此处设为 调用 max（遍历并筛选后生成 len(row)） 得到的结果。
# 推导式变量 row：从 MARK 逐项取得；仅在本推导式中使用。
WIDTH = max(len(row) for row in MARK)
# NAME：名称常量，集中定义以保持各处使用一致；此处设为 文本 'Freehand'。
NAME = "Freehand"
# SLOGAN：slogan常量，集中定义以保持各处使用一致；此处设为 文本 'Give the model a freehand!'。
SLOGAN = "Give the model a freehand!"
# _SCALE：scale常量，集中定义以保持各处使用一致；此处设为 文本 '0123456789abcdefghijklmnopqrstuvwxyz'。
_SCALE = "0123456789abcdefghijklmnopqrstuvwxyz"


# mark：标记；封装终端品牌图形中的这一处理环节。
# 参数 p：当前路径或处理对象。
def mark(p: dict[str, str]) -> list[Text]:
    """The f, a row of the terminal per entry, each padded to WIDTH."""
    # stops：渐变控制点；此处设为 调用 meter.spectrum（p） 得到的结果。
    stops = meter.spectrum(p)
    # rows：行记录或屏幕行数；此处设为 空列表。
    rows = []
    # 遍历 对齐多个序列（MARK, ALONG）；逐项处理以保留条目之间的对应关系。
    # 循环变量 cells：终端显示单元。
    # 循环变量 along：along。
    for cells, along in zip(MARK, ALONG):
        # row：当前行；此处设为 调用 Text 得到的结果。
        row = Text()
        # 遍历 对齐多个序列（cells, along）；逐项处理以保留条目之间的对应关系。
        # 循环变量 ch：当前字符。
        # 循环变量 at：当前处理位置或索引。
        for ch, at in zip(cells, along):
            # row.append：追加到集合，留给后续步骤处理。
            row.append(ch, Style(color=meter.ramp(stops, _SCALE.index(at) / (len(_SCALE) - 1))) if ch != " " else None)
        # row.append：追加到集合，留给后续步骤处理。
        row.append(" " * (WIDTH - len(cells)))
        # rows.append：追加到集合，留给后续步骤处理。
        rows.append(row)
    # 将 rows 返回给调用方；本函数到此结束。
    return rows


# slogan：slogan；封装终端品牌图形中的这一处理环节。
# 参数 p：当前路径或处理对象。
def slogan(p: dict[str, str]) -> Text:
    """The slogan, slanted as the logo sets it and in grey: the mark beside it is the one place the spectrum is."""
    # 将 调用 Text（SLOGAN） 得到的结果 返回给调用方；本函数到此结束。
    return Text(SLOGAN, style=Style(color=p["dim"], italic=True))


# banner：banner；封装终端品牌图形中的这一处理环节。
# 参数 p：当前路径或处理对象。
# 参数 version：版本。
# 参数 lines：文本行集合。
# 参数 drawn：drawn。
def banner(p: dict[str, str], version: str, lines: list[Text], drawn: bool = True) -> list[Text]:
    """The welcome, a Text per row: the mark with the name, the slogan and *lines* (what this session is) beside it.
    Without *drawn* (a terminal that cannot show braille) the same text stands alone."""
    # head：保留的头部；此处设为 调用 Text 得到的结果。
    head = Text()
    # head.append：追加到集合，留给后续步骤处理。
    head.append(NAME, style="bold")
    # head.append：追加到集合，留给后续步骤处理。
    head.append(f"  v{version}", style="dim")
    # beside：beside；此处设为 包含 5 项的列表。
    beside = [Text(), head, slogan(p), Text(), *lines]
    # 分支条件：drawn 不成立。
    if not drawn:
        # 将 遍历并筛选后生成 Text(' ') + row 返回给调用方；本函数到此结束。
        # 推导式变量 row：从 beside[1:] 逐项取得；仅在本推导式中使用。
        return [Text("  ") + row for row in beside[1:]]
    # drawing：drawing；此处设为 由 mark(p) + [Text(' ' * WIDTH)] * max(0, len(beside) - len(MARK… 计算得到的值。
    drawing = mark(p) + [Text(" " * WIDTH)] * max(0, len(beside) - len(MARK))
    # rows：行记录或屏幕行数；此处设为 空列表。
    rows = []
    # 遍历 同时取得序号和元素（drawing）；逐项处理以保留条目之间的对应关系。
    # 循环变量 i：当前遍历位置。
    # 循环变量 row：当前行。
    for i, row in enumerate(drawing):
        # text：当前文本；此处设为 按 i 小于 计算长度（beside） 选择两个候选值之一。
        text = beside[i] if i < len(beside) else Text()
        # rows.append：追加到集合，留给后续步骤处理。
        rows.append((Text("  ") + row + Text("   ") + text) if text.plain else Text("  ") + row)
    # 将 rows 返回给调用方；本函数到此结束。
    return rows
