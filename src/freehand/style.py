# 中文导读｜终端主题：为 rich 滚动输出与 prompt_toolkit 输入区域提供统一的颜色角色。
# 主流程：探测终端背景 → 选择主题 → 映射语义角色 → 分别生成 rich 和 prompt_toolkit 样式。
# 设计原因：用角色名表达标题、警告和正文，避免两套渲染库各自维护一组互不相符的颜色。
"""Colours for the terminal, shared by the scrollback (rich) and the input area (prompt_toolkit).

Two palettes: dark (the default) and light. `"theme": "light"` in ~/.freehand/config.json (or /theme) picks one;
without a setting the terminal is asked for its background colour (OSC 11), and COLORFGBG is the fallback.

The roles follow the logo (logo/script-f-sunset), sparingly: its sunset spectrum is drawn once, on the f in the
welcome; what a person acts on, the context bar and the working dot are violet; the shell's `$` and `!` are pink;
green, red and amber mean ok, error and warning and nothing else. The rest is ink on paper, in greys.
"""
# 延后求值类型注解：注解先作为字符串保存，避免导入时解析尚未定义的类型；也支持运行时的 Python 3.9 边界。
# 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
from __future__ import annotations

import os
import re
import sys
import time

import rich._wrap
from rich.style import Style
from rich.theme import Theme

# rich wraps at spaces, so a run of Chinese or Japanese text, which has none, is one "word": a sentence that does
# not fit the rest of a line moves to the next one whole and leaves the line half empty. Here every CJK character is
# a word of its own, with closing punctuation kept on its character and opening punctuation on the next one, so a
# line never starts with "，" or ends with "（".
# _CJK：cjk常量，集中定义以保持各处使用一致；此处设为 文本 '⺀-⿿\u3040-ヿ\u3100-ㇿ㐀-䶿一-鿿가-\ud7af豈-\uf…。
_CJK = "\u2e80-\u2fff\u3040-\u30ff\u3100-\u31ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uf900-\ufaff"
# _OPEN：打开常量，集中定义以保持各处使用一致；此处设为 文本 '（「『【《〈〔［｛“‘'。
_OPEN = "（「『【《〈〔［｛“‘"
# _CLOSE：关闭常量，集中定义以保持各处使用一致；此处设为 文本 '，。、；：！？）」』】》〉〕］｝”’…—·％'。
_CLOSE = "，。、；：！？）」』】》〉〕］｝”’…—·％"
# _WORD：word常量，集中定义以保持各处使用一致；此处设为 调用 re.compile（按变量插值得到的文本） 得到的结果。
_WORD = re.compile(f"\\s*(?:[{_OPEN}]*[{_CJK}][{_CLOSE}]*|[{_OPEN}{_CLOSE}]+"
                   f"|[^\\s{_CJK}{_OPEN}{_CLOSE}]+[{_CLOSE}]*)\\s*")


# _words：words；封装终端主题中的这一处理环节。
# 参数 text：当前文本。
def _words(text: str):
    # position：位置；此处设为 0。
    position = 0
    # match：正则匹配结果；此处设为 从起始位置尝试正则匹配：_WORD（text, position）。
    match = _WORD.match(text, position)
    # 循环条件：match 不是同一对象 空值 None 且 调用 match.end 得到的结果 大于 position；退出由条件变化、break 或返回控制。
    while match is not None and match.end() > position:
        # 逐项产出 包含 3 项的元组，由调用方按需消费。
        yield match.start(), match.end(), match.group(0)
        # 更新 position，采用 调用 match.end 得到的结果。
        position = match.end()
        # 更新 match，采用 从起始位置尝试正则匹配：_WORD（text, position）。
        match = _WORD.match(text, position)


# 更新 rich._wrap.words，写入 _words。
rich._wrap.words = _words

# _with_spectrum：附带spectrum；封装终端主题中的这一处理环节。
# 参数 roles：roles。
# 参数 stops：渐变控制点。
def _with_spectrum(roles: dict[str, str], stops: str) -> dict[str, str]:
    """A palette with the logo's ribbon in it as s1..s8, from its left tip to its right one (meter.spectrum)."""
    # 将 按字段组织的字典 返回给调用方；本函数到此结束。
    # 推导式变量 i：从 enumerate(stops.split(), 1) 逐项取得；仅在本推导式中使用。
    # 推导式变量 c：从 enumerate(stops.split(), 1) 逐项取得；仅在本推导式中使用。
    return {**roles, **{f"s{i}": c for i, c in enumerate(stops.split(), 1)}}


# PALETTES：palettes常量，集中定义以保持各处使用一致；此处设为 按字段组织的字典。
PALETTES: dict[str, dict[str, str]] = {
    "dark": _with_spectrum({
        "accent": "#A48BFF", "text": "#F5F5F2", "dim": "#9C9CA1", "rule": "#55555C", "ok": "#5CC98B",
        "err": "#FF6B6B", "warn": "#F2B84B", "code": "#8FB6FF", "shell": "#FF4D8D", "str": "#9AD9AE", "num": "#EDC27A",
        "add_bg": "#14361F", "del_bg": "#451A20", "add": "#7EE2A8", "del": "#FFA8B4", "band": "#26262B",
    }, "#FFC42E #FF8A2A #FF4A4A #FF4D8D #D43DD0 #7A4DFF #3A78FF #22C3F3"),
    # on paper the stops are a little deeper, so that a thin stroke in the lightest of them does not vanish
    "light": _with_spectrum({
        "accent": "#6B3FF2", "text": "#0B0B0C", "dim": "#66666B", "rule": "#B4B4AE", "ok": "#1A7F37",
        "err": "#CF222E", "warn": "#8F5F00", "code": "#2A5FD1", "shell": "#D92A5E", "str": "#22723F", "num": "#8A5300",
        "add_bg": "#DCF3E0", "del_bg": "#FBE2E0", "add": "#1A7F37", "del": "#CF222E", "band": "#E9E9E4",
    }, "#D49400 #E86A0C #EC3B3B #EC3A7C #C232BE #6B3FF2 #2F6BF0 #0FA3D6"),
}


# _asked：用户请求；此处设为 空列表。
_asked: list[str | None] = []


# ask_background：询问背景；封装终端主题中的这一处理环节。
# 参数 timeout：允许等待的最长时间。
def ask_background(timeout: float = 0.2) -> str | None:
    """Ask the terminal for its background colour (OSC 11): "dark", "light", or None when it does not answer."""
    # 分支条件：调用 sys.stdin.isatty 得到的结果 且 调用 sys.stdout.isatty 得到的结果 不成立。
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        # 将 空值 None 返回给调用方；本函数到此结束。
        return None
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
        import select
        import termios
        import tty
        # fd：文件描述符；此处设为 调用 sys.stdin.fileno 得到的结果。
        fd = sys.stdin.fileno()
        # old：旧值或旧状态；此处设为 调用 termios.tcgetattr（fd） 得到的结果。
        old = termios.tcgetattr(fd)
    # 捕获 Exception，在此执行对应的处理策略。
    except Exception:  # noqa: BLE001
        # 将 空值 None 返回给调用方；本函数到此结束。
        return None
    # reply：模型回复或服务响应；此处设为 b''。
    reply = b""
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # tty.setcbreak：执行setcbreak，传入 fd。
        tty.setcbreak(fd)
        # sys.stdout.write：把内容写到目标流。
        sys.stdout.write("\x1b]11;?\x1b\\")
        # sys.stdout.flush：把缓冲内容提交到目标。
        sys.stdout.flush()
        # end：结束位置；此处设为 由 time.monotonic() + timeout 计算得到的值。
        end = time.monotonic() + timeout
        # 循环条件：读取不受系统校时影响的计时值：time 小于 end 且 reply.endswith(b'\x07') 或 reply.endswith(b'\x1b\\') 不成立；退出由条件变化、break
        # 或返回控制。
        while time.monotonic() < end and not (reply.endswith(b"\x07") or reply.endswith(b"\x1b\\")):
            # 分支条件：调用 select.select（[fd], []） 得到的结果 中 0 对应的部分 不成立。
            if not select.select([fd], [], [], max(0.0, end - time.monotonic()))[0]:
                # 结束当前循环，转到循环后面的处理。
                break
            # 更新 reply：reply += os.read(fd, 64)；在原有值上应用本次变化。
            reply += os.read(fd, 64)
    # 捕获 Exception，在此执行对应的处理策略。
    except Exception:  # noqa: BLE001
        # 将 空值 None 返回给调用方；本函数到此结束。
        return None
    finally:
        # termios.tcsetattr：执行tcsetattr，传入 fd, termios.TCSADRAIN, old。
        termios.tcsetattr(fd, termios.TCSADRAIN, old)
    # m：当前元数据或正则匹配结果；此处设为 搜索正则匹配：re（b'rgb:[0-9a-fA-F]+/[0-9a-fA-F]+/[0-9a-fA-F]+', …）。
    m = re.search(rb"rgb:[0-9a-fA-F]+/[0-9a-fA-F]+/[0-9a-fA-F]+", reply)
    # 将 按 m 选择两个候选值之一 返回给调用方；本函数到此结束。
    return background_theme(m.group().decode("ascii")) if m else None


# background_theme：背景主题；封装终端主题中的这一处理环节。
# 参数 reply：模型回复或服务响应。
def background_theme(reply: str) -> str | None:
    """Decode an OSC 11 RGB reply, whether read at startup or through the interactive input parser."""
    # m：当前元数据或正则匹配结果；此处设为 检查整个文本是否符合规则：re（文本 '(?:\\x1b\\]11;)?rgb:([0-9a-fA-F]{1,4})…, re…）。
    m = re.fullmatch(r"(?:\x1b\]11;)?rgb:([0-9a-fA-F]{1,4})/([0-9a-fA-F]{1,4})/([0-9a-fA-F]{1,4})"
                     r"(?:\x07|\x1b\\)?", reply)
    # 分支条件：m 不成立。
    if not m:
        # 将 空值 None 返回给调用方；本函数到此结束。
        return None
    # r：当前记录或红色通道；此处设为 遍历并筛选后生成 int(x, 16) / (16 ** len(x) - 1)。
    # g：当前分组或绿色通道；此处设为 遍历并筛选后生成 int(x, 16) / (16 ** len(x) - 1)。
    # b：第二个操作数或当前对象；此处设为 遍历并筛选后生成 int(x, 16) / (16 ** len(x) - 1)。
    # 推导式变量 x：从 m.groups() 逐项取得；仅在本推导式中使用。
    r, g, b = (int(x, 16) / (16 ** len(x) - 1) for x in m.groups())
    # 将 按 由 0.2126 * r + 0.7152 * g + 0.0722 * b 计算得到的… 选择两个候选值之一 返回给调用方；本函数到此结束。
    return "light" if 0.2126 * r + 0.7152 * g + 0.0722 * b > 0.5 else "dark"


# THEMES：themes常量，集中定义以保持各处使用一致；此处设为 包含 2 项的元组。
THEMES = ("auto", *PALETTES)


# detect：detect；封装终端主题中的这一处理环节。
# 参数 setting：设置项。
def detect(setting: str | None = None) -> str:
    """The palette for *setting*: dark or light as named, else ("auto", or none) by the terminal's background."""
    # 分支条件：setting 属于 PALETTES。
    if setting in PALETTES:
        # 将 转换成文本（setting） 返回给调用方；本函数到此结束。
        return str(setting)
    # 分支条件：_asked 不成立。
    if not _asked:
        # _asked.append：追加到集合，留给后续步骤处理。
        _asked.append(ask_background())
    # 分支条件：_asked 中 0 对应的部分。
    if _asked[0]:
        # 将 转换成文本（_asked 中 0 对应的部分） 返回给调用方；本函数到此结束。
        return str(_asked[0])
    # fgbg：fgbg；此处设为 从 os.environ 读取键 文本 'COLORFGBG'，缺失时用 文本 ''。
    fgbg = os.environ.get("COLORFGBG", "")
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # background：背景；此处设为 转换成整数（按分隔符拆分文本：fgbg（';'） 中 -1 对应的部分）。
        background = int(fgbg.split(";")[-1])
    # 捕获 ValueError，在此执行对应的处理策略。
    except ValueError:
        # 将 文本 'dark' 返回给调用方；本函数到此结束。
        return "dark"
    # 将 按 background 属于 包含 2 项的元组 选择两个候选值之一 返回给调用方；本函数到此结束。
    return "light" if background in (7, 15) else "dark"


# rich_theme：富文本主题；封装终端主题中的这一处理环节。
# 参数 p：当前路径或处理对象。
def rich_theme(p: dict[str, str]) -> Theme:
    # 将 调用 Theme（按字段组织的字典） 得到的结果 返回给调用方；本函数到此结束。
    return Theme({
        "accent": p["accent"], "dim": p["dim"], "rule": p["rule"], "ok": p["ok"], "err": p["err"], "warn": p["warn"],
        "shell": p["shell"], "accent.bold": f"bold {p['accent']}", "shell.bold": f"bold {p['shell']}",
        "band": f"on {p['band']}", "title": "bold", "code": p["code"],
        "diff.add": f"on {p['add_bg']}", "diff.del": f"on {p['del_bg']}", "diff.add.sign": f"{p['add']} on {p['add_bg']}",
        "diff.del.sign": f"{p['del']} on {p['del_bg']}", "diff.hunk": p["accent"], "diff.file": "bold",
        "markdown.code": p["code"], "markdown.code_block": "none", "markdown.h1": "bold italic underline",
        "markdown.h2": "bold", "markdown.h3": "bold", "markdown.h4": "bold", "markdown.h5": "bold", "markdown.h6": "bold",
        "markdown.link": f"underline {p['accent']}", "markdown.link_url": p["dim"], "markdown.block_quote": f"italic {p['dim']}",
        "markdown.item.bullet": "none", "markdown.item.number": "none", "markdown.hr": p["rule"],
        "markdown.table.border": p["rule"], "markdown.table.header": "bold",
    })


# syntax_theme：syntax主题；封装终端主题中的这一处理环节。
# 参数 p：当前路径或处理对象。
def syntax_theme(p: dict[str, str]) -> "object":
    """Code blocks in the palette's own few colours, so they read the same on a dark and on a light terminal (a
    ready-made theme such as monokai is drawn for one background and is unreadable on the other)."""
    # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
    from pygments.token import Comment, Error, Generic, Keyword, Name, Number, Operator, String, Token
    from rich.syntax import ANSISyntaxTheme
    # 将 调用 ANSISyntaxTheme（按字段组织的字典） 得到的结果 返回给调用方；本函数到此结束。
    return ANSISyntaxTheme({
        Token: Style(), Comment: Style(color=p["dim"], italic=True), Keyword: Style(color=p["accent"]),
        Keyword.Constant: Style(color=p["num"]), Operator.Word: Style(color=p["accent"]),
        Name.Function: Style(color=p["code"]), Name.Class: Style(color=p["code"]),
        Name.Decorator: Style(color=p["code"]), Name.Tag: Style(color=p["accent"]),
        Name.Attribute: Style(color=p["code"]), Name.Builtin.Pseudo: Style(italic=True),
        String: Style(color=p["str"]), Number: Style(color=p["num"]), Error: Style(color=p["err"]),
        Generic.Inserted: Style(color=p["add"]), Generic.Deleted: Style(color=p["del"]),
        Generic.Heading: Style(bold=True), Generic.Subheading: Style(color=p["accent"]),
        Generic.Emph: Style(italic=True), Generic.Strong: Style(bold=True), Generic.Prompt: Style(color=p["shell"]),
    })


# pt_style：pt样式；封装终端主题中的这一处理环节。
# 参数 p：当前路径或处理对象。
def pt_style(p: dict[str, str]) -> "object":
    # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
    from prompt_toolkit.styles import Style as PtStyle
    # 将 调用 PtStyle.from_dict（按字段组织的字典） 得到的结果 返回给调用方；本函数到此结束。
    return PtStyle.from_dict({
        "rule": p["rule"], "rule.shell": p["shell"], "prompt": p["dim"], "prompt.shell": f"{p['shell']} bold",
        "placeholder": p["dim"], "dim": p["dim"], "accent": p["accent"], "accent.bold": f"{p['accent']} bold",
        "ok": p["ok"], "err": p["err"], "warn": p["warn"], "bold": "bold", "shell": p["shell"],
        # not "menu": prompt_toolkit's own style gives that class a grey background
        "suggest": "", "suggest.selected": f"{p['accent']} bold", "suggest.desc": p["dim"],
        "suggest.desc.selected": p["accent"], "suggest.mark": p["accent"], "title": "bold", "flash": p["warn"],
        "band": f"bg:{p['band']}", "key": p["accent"],
        # Ctrl-F's matches: every one underlined on a band, the one moved to in the accent
        "search": f"bg:{p['band']} {p['warn']} underline", "search.current": f"bg:{p['accent']} {p['band']} bold",
    })
