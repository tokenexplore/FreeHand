# 中文导读｜终端布局与输入控件：实现滚动日志、底部输入区、选择器、复制和终端布局。
# 主流程：prompt_toolkit 接管输入 → 控件处理按键与光标 → 屏幕日志管理输出 → 请求重绘。
# 设计原因：布局控件与 Agent 分离；宽字符和选择范围按终端显示列处理，避免中文或 emoji 导致光标错位。
"""The live bottom of the interactive screen and the arrow-key pickers, built on prompt_toolkit.

Everything the agent prints scrolls above. Below it, while the model works, the thread's live end: an activity line
(what it is doing, for how long, what is queued); then the input between two rules; then either suggestions for `/`
commands and `@` files, the shortcut list (`?`), or a footer with the model, the context bar and cost on the left and
hints on the right.
When the model shrinks its context the bar moves up to a stage above the input, plays a slam there (meter.py) and
moves back.
"""
# 延后求值类型注解：注解先作为字符串保存，避免导入时解析尚未定义的类型；也支持运行时的 Python 3.9 边界。
# 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
from __future__ import annotations

import os
import re
import textwrap
import threading
import time
from typing import Any, Callable, Protocol

from prompt_toolkit.application import Application
from prompt_toolkit.buffer import Buffer
from prompt_toolkit.clipboard import ClipboardData
from prompt_toolkit.document import Document
from prompt_toolkit.enums import EditingMode
from prompt_toolkit.filters import Condition, vi_navigation_mode, vi_waiting_for_text_object_mode
from prompt_toolkit.formatted_text import ANSI, to_formatted_text
from prompt_toolkit.history import History
from prompt_toolkit.input.ansi_escape_sequences import ANSI_SEQUENCES
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.key_binding.bindings.vi import TextObjectType, create_operator_decorator, vi_register_names
from prompt_toolkit.key_binding.vi_state import InputMode
from prompt_toolkit.keys import Keys
from prompt_toolkit.layout import ConditionalContainer, HSplit, Layout, Window
from prompt_toolkit.layout.controls import BufferControl, FormattedTextControl, UIContent, UIControl
from prompt_toolkit.layout.dimension import Dimension
from prompt_toolkit.mouse_events import MouseButton, MouseEvent, MouseEventType
from prompt_toolkit.layout.processors import (
    AfterInput,
    ConditionalProcessor,
    PasswordProcessor,
    Processor,
    Transformation,
    TransformationInput,
)
from prompt_toolkit.layout.utils import explode_text_fragments
from prompt_toolkit.selection import PasteMode, SelectionState, SelectionType
from prompt_toolkit.utils import get_cwidth

from freehand import meter

# Fragments：Fragments；此处设为 list 中 tuple 中 包含 2 项的元组 对应的部分 对应的部分。
Fragments = list[tuple[str, str]]
# SHORTCUTS：shortcuts常量，集中定义以保持各处使用一致；此处设为 包含 18 项的列表。
SHORTCUTS = [("/", "commands"), ("@", "mention a file"), ("!", "shell command"),
             ("enter", "send"), ("alt+enter", "new line"), ("↑ ↓", "history"), ("ctrl+r", "search history"),
             ("ctrl+g", "edit in $EDITOR"), ("alt+p", "switch model"),
             ("esc", "stop the model"), ("esc esc", "rewind, or clear"), ("ctrl+o", "command output"),
             ("ctrl+v", "paste an image"), ("pgup pgdn", "scroll"), ("ctrl+f", "search"),
             ("alt+↑ ↓", "your messages"), ("ctrl+l", "redraw"), ("ctrl+d", "quit")]
# MENU_ROWS：menu行常量，集中定义以保持各处使用一致；此处设为 8。
MENU_ROWS = 8
# OSC：osc常量，集中定义以保持各处使用一致；此处设为 调用 re.compile（文本 '\\x1b\\][^\\x07\\x1b]*(?:\\x07|\\x1b\\…） 得到的结果。
OSC = re.compile(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")
# Shift-, Ctrl- and Alt-Enter as terminals that tell them apart send them (CSI u, xterm's modifyOtherKeys): insert a
# new line. prompt_toolkit reads the xterm ones as a plain Enter, which sent a half-written message.
# 遍历 文本 '235'；逐项处理以保留条目之间的对应关系。
# 循环变量 _mod：mod。
for _mod in "235":
    # 更新 ANSI_SEQUENCES[f'\x1b[13;{_mod}u'], ANSI_SEQUENCES[f'\x1b[2…，写入 Keys.ControlJ。
    ANSI_SEQUENCES[f"\x1b[13;{_mod}u"] = ANSI_SEQUENCES[f"\x1b[27;{_mod};13~"] = Keys.ControlJ
# BAR_MIN：进度条最小常量，集中定义以保持各处使用一致；此处设为 8。
BAR_MIN = 8                                           # cells: a context bar shorter than this is a percentage instead
# SPIN：spin常量，集中定义以保持各处使用一致；此处设为 文本 '◜◠◝◞◡◟'。
SPIN = "◜◠◝◞◡◟"                                       # a pen going round, for something being waited for
# REWIND：rewind常量，集中定义以保持各处使用一致；此处设为 文本 '\x00rewind'。
REWIND = "\x00rewind"                                 # what read() returns for Esc Esc on an empty input
# HISTORY：历史常量，集中定义以保持各处使用一致；此处设为 文本 '\x00history'。
HISTORY = "\x00history"                               # for Ctrl-R: search what was sent (self.left holds the input)
# MODEL：模型常量，集中定义以保持各处使用一致；此处设为 文本 '\x00model'。
MODEL = "\x00model"                                   # Alt-P: open the model picker
# what pasted text and images stand for in the input until it is sent: removed whole, never in part
# PLACEHOLDER：placeholder常量，集中定义以保持各处使用一致；此处设为 调用 re.compile（文本 '\\[Pasted text #\\d+ \\+\\d+ lines\\]|…） 得到的结果。
PLACEHOLDER = re.compile(r"\[Pasted text #\d+ \+\d+ lines\]|\[Image #\d+\]")
# the thread's marks at the start of a log line: left out of what a drag copies
# GUTTER：gutter常量，集中定义以保持各处使用一致；此处设为 调用 re.compile（文本 '^ (?:[├╰]─ |│ {0,2}|› )'） 得到的结果。
GUTTER = re.compile(r"^ (?:[├╰]─ |│ {0,2}|› )")
# Marks the full screen's log carries for a copy and never shows (no cell wide): where what is drawn beside the text
# ends (the thread, the › of your message), and the end of a line wrapped to the width, whose text goes on in the
# next one after a space or inside a word. A copy then takes the text as it was written, not as it was laid out.
# TEXT_START：文本开始常量，集中定义以保持各处使用一致；此处设为 文本 '\u2064'。
# WRAP_SPACE：包装space常量，集中定义以保持各处使用一致；此处设为 文本 '\u2063'。
# WRAP_JOIN：包装合并常量，集中定义以保持各处使用一致；此处设为 文本 '\u2062'。
TEXT_START, WRAP_SPACE, WRAP_JOIN = "\u2064", "\u2063", "\u2062"
# MARKS：标记常量，集中定义以保持各处使用一致；此处设为 调用 re.compile（文本 '[\u2062\u2063\u2064]'） 得到的结果。
MARKS = re.compile("[\u2062\u2063\u2064]")
# LEAD：开头常量，集中定义以保持各处使用一致；此处设为 调用 re.compile（文本 '\\s*[^\\w\\s]*\\s*'） 得到的结果。
LEAD = re.compile(r"\s*[^\w\s]*\s*")              # a wrapped line drawn again before each part
# WORD：word常量，集中定义以保持各处使用一致；此处设为 调用 re.compile（文本 '[\\w./~:@%+=-]+'） 得到的结果。
WORD = re.compile(r"[\w./~:@%+=-]+")                  # what a double click selects
# mouse_capture：mouse冻结；此处设为 包含 1 项的列表。
mouse_capture = [True]                                # off (/mouse): the terminal's own selection works
# _questions：questions；此处设为 空列表。
_questions: list[Application[Any]] = []                # the questions (pickers, waits) on screen, newest last


# pad：pad；封装终端布局与输入控件中的这一处理环节。
# 参数 text：当前文本。
# 参数 width：可用显示宽度。
def pad(text: str, width: int) -> str:
    """*text* padded with spaces to *width* terminal cells: str.ljust counts characters, and a row with CJK or an
    emoji in it came out wider than the rest."""
    # 将 由 text + ' ' * max(width - get_cwidth(text), 0) 计算得到的值 返回给调用方；本函数到此结束。
    return text + " " * max(width - get_cwidth(text), 0)


# redraw_questions：重绘questions；封装终端布局与输入控件中的这一处理环节。
def redraw_questions() -> None:
    """A question on screen draws the log above it again: what the model prints while a picker is open shows."""
    # 遍历 构造列表（_questions）；逐项处理以保留条目之间的对应关系。
    # 循环变量 app：终端或网页应用实例。
    for app in list(_questions):
        # 分支条件：app.is_running。
        if app.is_running:
            # app.invalidate：请求界面在下一个绘制周期重画。
            app.invalidate()


# run_question：运行问题；封装终端布局与输入控件中的这一处理环节。
# 参数 app：终端或网页应用实例。
# 参数 kwargs：按名称传入的附加参数字典。
def run_question(app: Application[Any], **kwargs: Any) -> Any:
    # _questions.append：追加到集合，留给后续步骤处理。
    _questions.append(app)
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # 将 调用 app.run 得到的结果 返回给调用方；本函数到此结束。
        return app.run(**kwargs)
    finally:
        # 分支条件：app 属于 _questions。
        if app in _questions:
            # _questions.remove：执行移除，传入 app。
            _questions.remove(app)


# Host：集中管理Host相关状态与操作。
class Host(Protocol):
    # busy：busy；此处先声明类型，实际值由后续流程提供。
    busy: bool
    # palette：调色板；此处先声明类型，实际值由后续流程提供。
    palette: dict[str, str]

    # activity：activity；封装终端布局与输入控件中的这一处理环节。
    def activity(self) -> Fragments: ...
    # footer_parts：页脚片段；封装终端布局与输入控件中的这一处理环节。
    def footer_parts(self) -> tuple[str, float | None, str]: ...
    # interrupt：interrupt；封装终端布局与输入控件中的这一处理环节。
    def interrupt(self) -> None: ...
    # on_paste：响应粘贴；封装终端布局与输入控件中的这一处理环节。
    # 参数 data：本次读写的数据。
    def on_paste(self, data: str) -> str: ...
    # paste_image：粘贴图片；封装终端布局与输入控件中的这一处理环节。
    def paste_image(self) -> str | None: ...
    # expand_last：展开上次；封装终端布局与输入控件中的这一处理环节。
    def expand_last(self) -> None: ...
    # take_back：取出back；封装终端布局与输入控件中的这一处理环节。
    def take_back(self) -> str | None: ...


# fit：适配；封装终端布局与输入控件中的这一处理环节。
# 参数 text：当前文本。
# 参数 width：可用显示宽度。
def fit(text: str, width: int) -> str:
    """Cut *text* to *width* terminal cells, ending with … when cut."""
    # 分支条件：调用 get_cwidth（text） 得到的结果 不大于 width。
    if get_cwidth(text) <= width:
        # 将 text 返回给调用方；本函数到此结束。
        return text
    # out：逐步构建的输出；此处设为 文本 ''。
    # used：已消耗的额度；此处设为 0。
    out, used = "", 0
    # 遍历 text；逐项处理以保留条目之间的对应关系。
    # 循环变量 ch：当前字符。
    for ch in text:
        # w：当前宽度或等待对象；此处设为 调用 get_cwidth（ch） 得到的结果。
        w = get_cwidth(ch)
        # 分支条件：由 used + w 计算得到的值 大于 由 width - 1 计算得到的值。
        if used + w > width - 1:
            # 结束当前循环，转到循环后面的处理。
            break
        # 更新 out, used，采用 包含 2 项的元组。
        out, used = out + ch, used + w
    # 将 由 out + '…' 计算得到的值 返回给调用方；本函数到此结束。
    return out + "…"


# hold_screen：hold屏幕；封装终端布局与输入控件中的这一处理环节。
# 参数 app：终端或网页应用实例。
def hold_screen(app: Application[Any]) -> None:
    """Keep the alternate screen when `app` ends: the session's apps run one after another on one fixed screen,
    and the host leaves it once, at the end. Erasing goes to the top left by absolute position: after a resize the
    terminal may have moved the cursor, and prompt_toolkit's relative moves would then draw everything askew."""
    # renderer：renderer；此处设为 app.renderer。
    renderer = app.renderer
    # reset：重置；此处设为 renderer.reset。
    # render：渲染；此处设为 renderer.render。
    reset, render = renderer.reset, renderer.render

    # render_unless_done：渲染unless完成；封装终端布局与输入控件中的这一处理环节。
    # 参数 app：终端或网页应用实例。
    # 参数 layout：layout。
    # 参数 is_done：记录是否完成。
    def render_unless_done(app: Any, layout: Any, is_done: bool = False) -> None:
        # 分支条件：is_done。
        if is_done:                    # the "done" frame moves the cursor below the screen, which scrolls it a line
            # renderer.output.cursor_goto：执行光标goto，传入 0, 0。
            renderer.output.cursor_goto(0, 0)
            # renderer.output.flush：把缓冲内容提交到目标。
            renderer.output.flush()
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # render：执行渲染，传入 app, layout, is_done。
        render(app, layout, is_done)

    # erase：erase；封装终端布局与输入控件中的这一处理环节。
    # 参数 leave_alternate_screen：leavealternate屏幕。
    def erase(leave_alternate_screen: bool = True) -> None:
        # out：逐步构建的输出；此处设为 renderer.output。
        out = renderer.output
        # out.reset_attributes：执行重置attributes，传入 。
        out.reset_attributes()
        # out.cursor_goto：执行光标goto，传入 0, 0。
        out.cursor_goto(0, 0)
        # out.erase_screen：执行erase屏幕，传入 。
        out.erase_screen()
        # out.flush：把缓冲内容提交到目标。
        out.flush()
        # reset：恢复初始状态。
        reset(False, False)

    # 更新 renderer.render，写入 render_unless_done。
    renderer.render = render_unless_done  # type: ignore[method-assign]
    # 更新 renderer.reset，写入 延后调用的匿名函数。
    # 回调参数 _scroll：scroll；调用匿名函数时才传入。
    # 回调参数 leave_alternate_screen：leavealternate屏幕；调用匿名函数时才传入。
    renderer.reset = lambda _scroll=False, leave_alternate_screen=True: reset(_scroll, False)  # type: ignore[method-assign]
    # 更新 renderer.erase，写入 erase。
    renderer.erase = erase  # type: ignore[method-assign]


# Pos：Pos；此处设为 tuple 中 包含 2 项的元组 对应的部分。
Pos = tuple[int, int]                          # (line in the log, cell in the line)


# ScreenLog：屏幕日志：管理滚动文本、可视范围与鼠标选择。
class ScreenLog:
    """Everything the session prints, for the full screen: the Console writes here as to a terminal and the pane
    above the input shows the newest lines, or earlier ones while scrolled back (wheel, PgUp/PgDn). Dragging over
    it selects text, copied when the button is released."""

    # __init__：初始化对象状态；把跨方法共享的数据保存在实例字段中。
    # 参数 on_change：响应change。
    def __init__(self, on_change: Callable[[], None] = lambda: None) -> None:
        # self.lines：文本行集合；此处设为 包含 1 项的列表。
        self.lines: list[str] = [""]
        # self.offset：偏移；此处设为 0。
        self.offset = 0                        # lines scrolled back from the newest
        # self.page：页面；此处设为 10。
        self.page = 10
        # self.top：top；此处设为 0。
        self.top = 0                           # the log line at the pane's first row, as last drawn
        # self.height：显示高度；此处设为 0。
        self.height = 0
        # self.width：可用显示宽度；此处设为 0。
        self.width = 0                         # of the pane, as last drawn
        # self.on_change：响应change；此处设为 on_change。
        self.on_change = on_change
        # self.on_width：响应宽度；此处设为 延后调用的匿名函数。
        # 回调参数 w：当前宽度或等待对象；调用匿名函数时才传入。
        self.on_width: Callable[[int], None] = lambda w: None
        # self.on_copy：响应复制；此处设为 延后调用的匿名函数。
        # 回调参数 text：当前文本；调用匿名函数时才传入。
        self.on_copy: Callable[[str], None] = lambda text: None
        # self.lock：互斥锁；此处设为 创建可重入互斥锁：threading。
        self.lock = threading.RLock()
        # self.sel：选中项；此处设为 空值 None。
        self.sel: tuple[Pos, Pos] | None = None   # (the cell the drag started on, the cell it is on), both taken
        # self.word：当前单词；此处设为 假值 False。
        self.word = False                      # a double click's word: one cell is a selection too
        # self._parsed：解析结果；此处设为 空字典。
        self._parsed: dict[str, tuple[Fragments, int, str | None]] = {}
        # self.query：查询参数或搜索文本；此处设为 文本 ''。
        self.query = ""                        # Ctrl-F: what is searched for, marked wherever it is shown
        # self.found：查询或匹配结果；此处设为 空值 None。
        self.found: Pos | None = None          # the match moved to last
        # self.marks：标记；此处设为 延后调用的匿名函数。
        self.marks: Callable[[], list[int]] = lambda: []   # the lines your messages start on (LogConsole)
        # self._pressed：pressed；此处设为 包含 2 项的元组。
        self._pressed = (0.0, (-1, -1))        # the last press, to tell a double click

    # a file for rich's Console
    # write：写入；封装终端布局与输入控件中的这一处理环节。
    # 参数 text：当前文本。
    def write(self, text: str) -> int:
        # 进入受管理区域：self.lock；退出时由上下文管理器收尾。
        with self.lock:
            # parts：拆分后的内容片段；此处设为 按分隔符拆分文本：text（文本 '\n'）。
            parts = text.split("\n")
            # 更新 self.lines[-1]：self.lines[-1] += parts[0]；在原有值上应用本次变化。
            self.lines[-1] += parts[0]
            # self.lines.extend：批量合并到集合，保留原有顺序。
            self.lines.extend(parts[1:])
            # 分支条件：self.offset。
            if self.offset:                    # reading earlier output: keep it where it is
                # 更新 self.offset：self.offset += len(parts) - 1；在原有值上应用本次变化。
                self.offset += len(parts) - 1
        # self.on_change：执行响应change，传入 。
        self.on_change()
        # 将 计算长度（text） 返回给调用方；本函数到此结束。
        return len(text)

    # flush：提交积累数据；封装终端布局与输入控件中的这一处理环节。
    def flush(self) -> None:
        # 此分支不追加操作；是否继续或结束由外层流程决定。
        pass

    # isatty：isatty；封装终端布局与输入控件中的这一处理环节。
    def isatty(self) -> bool:
        # 将 真值 True 返回给调用方；本函数到此结束。
        return True

    # mark：标记；封装终端布局与输入控件中的这一处理环节。
    def mark(self) -> int:
        """The line the next print starts on."""
        # 进入受管理区域：self.lock；退出时由上下文管理器收尾。
        with self.lock:
            # 将 由 len(self.lines) - 1 计算得到的值 返回给调用方；本函数到此结束。
            return len(self.lines) - 1

    # splice：splice；封装终端布局与输入控件中的这一处理环节。
    # 参数 start：起始位置或起始状态。
    # 参数 text：当前文本。
    # 参数 whole：完整内容。
    def splice(self, start: int, text: str, whole: bool = False) -> None:
        """The log from line *start* on, drawn again: all of it (*whole*: a new width, or ctrl+o), which starts at
        the newest lines, or its end, which keeps the view where it is while scrolled back."""
        # 进入受管理区域：self.lock；退出时由上下文管理器收尾。
        with self.lock:
            # before：变更前的状态；此处设为 计算长度（self.lines）。
            before = len(self.lines)
            # self.lines：文本行集合；此处设为 由 self.lines[:start] + text.split('\n') 计算得到的值。
            self.lines = self.lines[:start] + text.split("\n")
            # 分支条件：whole。
            if whole:
                # self.offset：偏移；此处设为 0。
                # self.sel：选中项；此处设为 空值 None。
                self.offset, self.sel = 0, None
            # 分支条件：self.offset。
            elif self.offset:
                # 更新 self.offset，采用 调用 max（0, 由 self.offset + len(self.lines) - before 计算得…） 得到的结果。
                self.offset = max(0, self.offset + len(self.lines) - before)
        # self.on_change：执行响应change，传入 。
        self.on_change()

    # scroll：scroll；封装终端布局与输入控件中的这一处理环节。
    # 参数 lines：文本行集合。
    def scroll(self, lines: int) -> None:
        # 进入受管理区域：self.lock；退出时由上下文管理器收尾。
        with self.lock:
            # self.offset：偏移；此处设为 调用 max（0, 由 self.offset + lines 计算得到的值） 得到的结果。
            self.offset = max(0, self.offset + lines)
        # self.on_change：执行响应change，传入 。
        self.on_change()

    # _count：数量；封装终端布局与输入控件中的这一处理环节。
    def _count(self) -> int:
        """The lines there are to show: a last line still empty is where the next print goes, not a line."""
        # 将 按 self.lines 中 -1 对应的部分 等于 文本 '' 选择两个候选值之一 返回给调用方；本函数到此结束。
        return len(self.lines) - 1 if self.lines[-1] == "" else len(self.lines)

    # view：view；封装终端布局与输入控件中的这一处理环节。
    # 参数 height：显示高度。
    def view(self, height: int) -> list[Fragments]:
        # 进入受管理区域：self.lock；退出时由上下文管理器收尾。
        with self.lock:
            # lines：文本行集合；此处设为 self.lines 中 :self._count() 对应的部分。
            lines = self.lines[:self._count()]
            # self.page：页面；此处设为 调用 max（由 height - 2 计算得到的值, 1） 得到的结果。
            # self.height：显示高度；此处设为 height。
            self.page, self.height = max(height - 2, 1), height
            # self.offset：偏移；此处设为 调用 min（self.offset, 调用 max（由 len(lines) - height 计算得到的…） 得到的结果。
            self.offset = min(self.offset, max(len(lines) - height, 0))
            # end：结束位置；此处设为 由 len(lines) - self.offset 计算得到的值。
            end = len(lines) - self.offset
            # self.top：top；此处设为 调用 max（由 end - height 计算得到的值, 0） 得到的结果。
            self.top = max(end - height, 0)
            # shown：最终展示内容；此处设为 lines 中 self.top:end 对应的部分。
            shown = lines[self.top:end]
            # sel：选中项；此处设为 调用 self._ordered 得到的结果。
            # query：查询参数或搜索文本；此处设为 转成小写便于比较：self.query。
            # found：查询或匹配结果；此处设为 self.found。
            sel, query, found = self._ordered(), self.query.lower(), self.found
        # out：逐步构建的输出；此处设为 空列表。
        out = []
        # 遍历 同时取得序号和元素（shown, self.top）；逐项处理以保留条目之间的对应关系。
        # 循环变量 n：数量或长度。
        # 循环变量 line：当前一行文本。
        for n, line in enumerate(shown, self.top):
            # frags：带样式的文本片段；此处设为 调用 self._parse（line） 得到的结果。
            frags = self._parse(line)
            # 分支条件：query。
            if query:
                # text：当前文本；此处设为 转成小写便于比较：''.join((t for _, t in frags))。
                # 推导式变量 _：从 frags 逐项取得；仅在本推导式中使用。
                # 推导式变量 t：从 frags 逐项取得；仅在本推导式中使用。
                text = "".join(t for _, t in frags).lower()
                # at：当前处理位置或索引；此处设为 调用 text.find（query） 得到的结果。
                at = text.find(query)
                # 循环条件：at 不小于 0；退出由条件变化、break 或返回控制。
                while at >= 0:
                    # start：起始位置或起始状态；此处设为 调用 get_cwidth（text 中 :at 对应的部分） 得到的结果。
                    start = get_cwidth(text[:at])
                    # current：当前有效对象；此处设为 found 等于 包含 2 项的元组。
                    current = found == (n, start)
                    # 更新 frags，采用 调用 highlight（frags, start） 得到的结果。
                    frags = highlight(frags, start, start + get_cwidth(query),
                                      " class:search.current" if current else " class:search")
                    # 更新 at，采用 调用 text.find（query, 由 at + len(query) 计算得到的值） 得到的结果。
                    at = text.find(query, at + len(query))
            # 分支条件：sel 且 sel[0] 中 0 对应的部分 不大于 n，且 不大于 sel[1] 中 0 对应的部分。
            if sel and sel[0][0] <= n <= sel[1][0]:
                # lo：lo；此处设为 调用 self._bounds（n） 得到的结果。
                # hi：hi；此处设为 调用 self._bounds（n） 得到的结果。
                lo, hi = self._bounds(n)
                # 更新 frags，采用 调用 highlight（frags, 调用 max（按 n == sel[0][0] 选择两个候选值之一, lo） 得…） 得到的结果。
                frags = highlight(frags, max(sel[0][1] if n == sel[0][0] else 0, lo),
                                  min(sel[1][1] if n == sel[1][0] else 10**6, hi))
            # out.append：追加到集合，留给后续步骤处理。
            out.append(frags)
        # 分支条件：self.offset 且 out。
        if self.offset and out:
            # 更新 out[-1]，写入 包含 1 项的列表。
            out[-1] = [("class:dim", f"  ↓ {self.offset} newer lines · scroll down, PgDn or End")]
        # 将 out 返回给调用方；本函数到此结束。
        return out

    # plain：纯文本；封装终端布局与输入控件中的这一处理环节。
    # 参数 n：数量或长度。
    def plain(self, n: int) -> str:
        # 将 拼接片段：''（遍历并筛选后生成 t） 返回给调用方；本函数到此结束。
        # 推导式变量 _：从 self._parse(self.lines[n]) 逐项取得；仅在本推导式中使用。
        # 推导式变量 t：从 self._parse(self.lines[n]) 逐项取得；仅在本推导式中使用。
        return "".join(t for _, t in self._parse(self.lines[n]))

    # show_line：显示行；封装终端布局与输入控件中的这一处理环节。
    # 参数 line：当前一行文本。
    # 参数 row：当前行。
    def show_line(self, line: int, row: int = 0) -> None:
        """Scroll so that log line *line* is on the pane's row *row* (as far as the log goes)."""
        # 进入受管理区域：self.lock；退出时由上下文管理器收尾。
        with self.lock:
            # height：显示高度；此处设为 self.height 或 20。
            height = self.height or 20
            # self.offset：偏移；此处设为 调用 max（0, 由 self._count() - (line - row) - height 计算得到…） 得到的结果。
            self.offset = max(0, self._count() - (line - row) - height)
        # self.on_change：执行响应change，传入 。
        self.on_change()

    # bottom：bottom；封装终端布局与输入控件中的这一处理环节。
    def bottom(self) -> None:
        # 进入受管理区域：self.lock；退出时由上下文管理器收尾。
        with self.lock:
            # self.offset：偏移；此处设为 0。
            self.offset = 0
        # self.on_change：执行响应change，传入 。
        self.on_change()

    # ---- Ctrl-F, and moving between your messages -------------------------------------------------------------- #
    # search：检索；封装终端布局与输入控件中的这一处理环节。
    # 参数 query：查询参数或搜索文本。
    # 参数 step：步长。
    def search(self, query: str, step: int = 0) -> tuple[int, int]:
        """Mark *query* everywhere and scroll to a match: the one moved to last while it still matches (as more is
        typed), else the nearest above it (*step* -1, as `less` searches up a log read from its end) or below it
        (+1). From the newest output at first; at either end it goes round. Returns (which match, how many)."""
        # 进入受管理区域：self.lock；退出时由上下文管理器收尾。
        with self.lock:
            # self.query：查询参数或搜索文本；此处设为 query。
            self.query = query
            # q：当前查询或队列；此处设为 转成小写便于比较：query。
            q = query.lower()
            # hits：命中项；此处设为 空列表。
            hits: list[Pos] = []
            # 分支条件：q。
            if q:
                # 遍历 生成整数遍历范围（调用 self._count 得到的结果）；逐项处理以保留条目之间的对应关系。
                # 循环变量 n：数量或长度。
                for n in range(self._count()):
                    # text：当前文本；此处设为 转成小写便于比较：self.plain(n)。
                    text = self.plain(n).lower()
                    # at：当前处理位置或索引；此处设为 调用 text.find（q） 得到的结果。
                    at = text.find(q)
                    # 循环条件：at 不小于 0；退出由条件变化、break 或返回控制。
                    while at >= 0:
                        # hits.append：追加到集合，留给后续步骤处理。
                        hits.append((n, get_cwidth(text[:at])))
                        # 更新 at，采用 调用 text.find（q, 由 at + len(q) 计算得到的值） 得到的结果。
                        at = text.find(q, at + len(q))
            # 分支条件：hits 不成立。
            if not hits:
                # self.found：查询或匹配结果；此处设为 空值 None。
                self.found = None
                # self.on_change：执行响应change，传入 。
                self.on_change()
                # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
                return 0, 0
            # here：当前位置；此处设为 self.found 或 包含 2 项的元组。
            here = self.found or (self._count(), 0)
            # 分支条件：step 等于 0 且 here 属于 hits。
            if step == 0 and here in hits:
                # pick：当前选择的候选项；此处设为 调用 hits.index（here） 得到的结果。
                pick = hits.index(here)
            # 分支条件：step 不大于 0。
            elif step <= 0:
                # before：变更前的状态；此处设为 遍历并筛选后生成 i。
                # 推导式变量 i：从 enumerate(hits) 逐项取得；仅在本推导式中使用。
                # 推导式变量 h：从 enumerate(hits) 逐项取得；仅在本推导式中使用。
                before = [i for i, h in enumerate(hits) if h < here]
                # 更新 pick，采用 按 before 选择两个候选值之一。
                pick = before[-1] if before else len(hits) - 1
            else:
                # after：变更后的状态；此处设为 遍历并筛选后生成 i。
                # 推导式变量 i：从 enumerate(hits) 逐项取得；仅在本推导式中使用。
                # 推导式变量 h：从 enumerate(hits) 逐项取得；仅在本推导式中使用。
                after = [i for i, h in enumerate(hits) if h > here]
                # 更新 pick，采用 按 after 选择两个候选值之一。
                pick = after[0] if after else 0
            # 更新 self.found，采用 hits 中 pick 对应的部分。
            self.found = hits[pick]
        # self.show_line：执行显示行，传入 self.found 中 0 对应的部分, 调用 max（由 (self.height or 20) // 2 - 1 计算得到…。
        self.show_line(self.found[0], max((self.height or 20) // 2 - 1, 0))
        # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
        return pick + 1, len(hits)

    # end_search：结束检索；封装终端布局与输入控件中的这一处理环节。
    def end_search(self) -> None:
        # 进入受管理区域：self.lock；退出时由上下文管理器收尾。
        with self.lock:
            # self.query：查询参数或搜索文本；此处设为 文本 ''。
            # self.found：查询或匹配结果；此处设为 空值 None。
            self.query, self.found = "", None
        # self.on_change：执行响应change，传入 。
        self.on_change()

    # to_mark：转为标记；封装终端布局与输入控件中的这一处理环节。
    # 参数 step：步长。
    def to_mark(self, step: int) -> bool:
        """Scroll to the start of your message before (*step* -1) or after (+1) the one at the top of the pane; past
        the last one, to the newest output. False when there is none that way."""
        # 进入受管理区域：self.lock；退出时由上下文管理器收尾。
        with self.lock:
            # marks：标记；此处设为 排序后生成新列表（调用 self.marks 得到的结果）。
            # top：top；此处设为 self.top。
            marks, top = sorted(self.marks()), self.top           # the pane's first line, as last drawn
        # ahead：领先提交数；此处设为 按 step 小于 0 选择两个候选值之一。
        # 推导式变量 m：从 marks 逐项取得；仅在本推导式中使用。
        ahead = [m for m in marks if m < top] if step < 0 else [m for m in marks if m > top]
        # 分支条件：ahead 不成立。
        if not ahead:
            # 分支条件：step 大于 0 且 self.offset。
            if step > 0 and self.offset:
                # self.bottom：执行bottom，传入 。
                self.bottom()
                # 将 真值 True 返回给调用方；本函数到此结束。
                return True
            # 将 假值 False 返回给调用方；本函数到此结束。
            return False
        # self.show_line：执行显示行，传入 按 step 小于 0 选择两个候选值之一。
        self.show_line(ahead[-1] if step < 0 else ahead[0])
        # 将 真值 True 返回给调用方；本函数到此结束。
        return True

    # _parse：解析；封装终端布局与输入控件中的这一处理环节。
    # 参数 line：当前一行文本。
    def _parse(self, line: str) -> Fragments:
        # 将 调用 self._read（line） 得到的结果 中 0 对应的部分 返回给调用方；本函数到此结束。
        return self._read(line)[0]

    # _read：读取；封装终端布局与输入控件中的这一处理环节。
    # 参数 line：当前一行文本。
    def _read(self, line: str) -> tuple[Fragments, int, str | None]:
        """*line* as drawn, the cell its text starts on, and what joins it to the next line when it was wrapped
        there (a space, or nothing inside a word; None at the end of a line of the text)."""
        # 分支条件：line 不属于 self._parsed。
        if line not in self._parsed:
            # 分支条件：计算长度（self._parsed） 大于 5000。
            if len(self._parsed) > 5000:
                # self._parsed.clear：清空已有状态，为下一阶段准备。
                self._parsed.clear()
            # text：当前文本；此处设为 调用 OSC.sub（文本 '', 调用 line.rsplit（'\r', 1） 得到的结果 中 -1 对应的部分） 得到的结果。
            text = OSC.sub("", line.rsplit("\r", 1)[-1])     # prompt_toolkit's ANSI reads no OSC: its words stay
            # frags：带样式的文本片段；此处设为 遍历并筛选后生成 (st, t)。
            # 推导式变量 st：从 to_formatted_text(ANSI(text)) 逐项取得；仅在本推导式中使用。
            # 推导式变量 t：从 to_formatted_text(ANSI(text)) 逐项取得；仅在本推导式中使用。
            # 推导式变量 _：从 to_formatted_text(ANSI(text)) 逐项取得；仅在本推导式中使用。
            frags = [(st, t) for st, t, *_ in to_formatted_text(ANSI(text))]
            # plain：纯文本；此处设为 拼接片段：''（遍历并筛选后生成 t）。
            # 推导式变量 _：从 frags 逐项取得；仅在本推导式中使用。
            # 推导式变量 t：从 frags 逐项取得；仅在本推导式中使用。
            plain = "".join(t for _, t in frags)
            # end：结束位置；此处设为 移除右侧指定字符：plain。
            end = plain.rstrip()
            # join：合并；此处设为 按 调用 end.endswith（WRAP_SPACE） 得到的结果 选择两个候选值之一。
            join = " " if end.endswith(WRAP_SPACE) else "" if end.endswith(WRAP_JOIN) else None
            # 分支条件：TEXT_START 属于 plain。
            if TEXT_START in plain:
                # start：起始位置或起始状态；此处设为 调用 get_cwidth（调用 MARKS.sub（文本 '', plain 中 :plain.rindex(TEXT_…） 得到的结果。
                start = get_cwidth(MARKS.sub("", plain[:plain.rindex(TEXT_START)]))
            else:                                      # printed without a mark: the thread is told by its look
                # mark：显示标记；此处设为 从起始位置尝试正则匹配：GUTTER（plain）。
                mark = GUTTER.match(plain)
                # 更新 start，采用 按 mark 选择两个候选值之一。
                start = mark.end() if mark else 0
            # 更新 frags，采用 遍历并筛选后生成 (st, MARKS.sub('', t))。
            # 推导式变量 st：从 frags 逐项取得；仅在本推导式中使用。
            # 推导式变量 t：从 frags 逐项取得；仅在本推导式中使用。
            frags = [(st, MARKS.sub("", t)) for st, t in frags if MARKS.sub("", t)]
            # 更新 self._parsed[line]，写入 包含 3 项的元组。
            self._parsed[line] = (frags, start, join)
        # 将 self._parsed 中 line 对应的部分 返回给调用方；本函数到此结束。
        return self._parsed[line]

    # _bounds：bounds；封装终端布局与输入控件中的这一处理环节。
    # 参数 n：数量或长度。
    def _bounds(self, n: int) -> tuple[int, int]:
        """The cells of log line *n* a selection takes: its text, not what is drawn beside it or after it."""
        # frags：带样式的文本片段；此处设为 调用 self._read（self.lines 中 n 对应的部分） 得到的结果。
        # start：起始位置或起始状态；此处设为 调用 self._read（self.lines 中 n 对应的部分） 得到的结果。
        # _：内部辅助操作；此处设为 调用 self._read（self.lines 中 n 对应的部分） 得到的结果。
        frags, start, _ = self._read(self.lines[n])
        # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
        # 推导式变量 _：从 frags 逐项取得；仅在本推导式中使用。
        # 推导式变量 t：从 frags 逐项取得；仅在本推导式中使用。
        return start, get_cwidth("".join(t for _, t in frags).rstrip())

    # ---- selection -------------------------------------------------------------------------------------------- #
    # _ordered：ordered；封装终端布局与输入控件中的这一处理环节。
    def _ordered(self) -> tuple[Pos, Pos] | None:
        """The selection from its first cell up to the cell after its last (a press and release on one cell, a
        click, selects nothing)."""
        # 分支条件：self.sel 不成立 或 （self.sel[0] 等于 self.sel[1] 且 self.word 不成立）。
        if not self.sel or (self.sel[0] == self.sel[1] and not self.word):
            # 将 空值 None 返回给调用方；本函数到此结束。
            return None
        # first：首项或首次处理标记；此处设为 调用 min（self.sel） 得到的结果。
        # last：最后一项或上次状态；此处设为 调用 max（self.sel） 得到的结果。
        first, last = min(self.sel), max(self.sel)
        # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
        return first, (last[0], last[1] + 1)

    # press：press；封装终端布局与输入控件中的这一处理环节。
    # 参数 row：当前行。
    # 参数 col：列。
    def press(self, row: int, col: int) -> None:
        # 进入受管理区域：self.lock；退出时由上下文管理器收尾。
        with self.lock:
            # at：当前处理位置或索引；此处设为 包含 2 项的元组。
            at = (self.top + row, col)
            # last：最后一项或上次状态；此处设为 self._pressed。
            # self._pressed：pressed；此处设为 包含 2 项的元组。
            last, self._pressed = self._pressed, (time.time(), at)
            # self.sel：选中项；此处设为 包含 2 项的元组。
            # self.word：当前单词；此处设为 假值 False。
            self.sel, self.word = (at, at), False
            # 分支条件：由 self._pressed[0] - last[0] 计算得到的值 小于 0.4 且 last 中 1 对应的部分 等于 at 且 at 中 0 对应的部分 小于
            # 计算长度（self.lines）。
            if self._pressed[0] - last[0] < 0.4 and last[1] == at and at[0] < len(self.lines):
                # text：当前文本；此处设为 调用 self.plain（at 中 0 对应的部分） 得到的结果。
                text = self.plain(at[0])               # a double click: the word under it
                # 遍历 调用 WORD.finditer（text） 得到的结果；逐项处理以保留条目之间的对应关系。
                # 循环变量 m：当前元数据或正则匹配结果。
                for m in WORD.finditer(text):
                    # start：起始位置或起始状态；此处设为 调用 get_cwidth（text 中 :m.start() 对应的部分） 得到的结果。
                    start = get_cwidth(text[:m.start()])
                    # end：结束位置；此处设为 由 start + get_cwidth(m.group(0)) 计算得到的值。
                    end = start + get_cwidth(m.group(0))
                    # 分支条件：start 不大于 col，且 小于 end。
                    if start <= col < end:
                        # 更新 self.sel, self.word，采用 包含 2 项的元组。
                        self.sel, self.word = ((at[0], start), (at[0], end - 1)), True
                        # 结束当前循环，转到循环后面的处理。
                        break
        # self.on_change：执行响应change，传入 。
        self.on_change()

    # drag：drag；封装终端布局与输入控件中的这一处理环节。
    # 参数 row：当前行。
    # 参数 col：列。
    def drag(self, row: int, col: int) -> None:
        # 进入受管理区域：self.lock；退出时由上下文管理器收尾。
        with self.lock:
            # 分支条件：self.sel 是同一对象 空值 None。
            if self.sel is None:
                # 将 空值 返回给调用方；本函数到此结束。
                return
            # 分支条件：row 不大于 0 且 self.top 大于 0。
            if row <= 0 and self.top > 0:                       # at an edge, the log scrolls under the drag
                # 更新 self.offset：self.offset += 1；在原有值上应用本次变化。
                self.offset += 1
            # 分支条件：row 不小于 由 self.height - 1 计算得到的值 且 self.offset。
            elif row >= self.height - 1 and self.offset:
                # 更新 self.offset：self.offset -= 1；在原有值上应用本次变化。
                self.offset -= 1
            # self.sel：选中项；此处设为 包含 2 项的元组。
            self.sel = (self.sel[0], (self.top + max(0, min(row, self.height - 1)), col))
        # self.on_change：执行响应change，传入 。
        self.on_change()

    # release：release；封装终端布局与输入控件中的这一处理环节。
    def release(self) -> None:
        # text：当前文本；此处设为 调用 self.selected 得到的结果。
        text = self.selected()
        # 分支条件：text。
        if text:
            # self.on_copy：执行响应复制，传入 text。
            self.on_copy(text)
        else:
            # 进入受管理区域：self.lock；退出时由上下文管理器收尾。
            with self.lock:
                # self.sel：选中项；此处设为 空值 None。
                self.sel = None
        # self.on_change：执行响应change，传入 。
        self.on_change()

    # selected：已选；封装终端布局与输入控件中的这一处理环节。
    def selected(self) -> str:
        # 进入受管理区域：self.lock；退出时由上下文管理器收尾。
        with self.lock:
            # sel：选中项；此处设为 调用 self._ordered 得到的结果。
            sel = self._ordered()
            # 分支条件：sel 不成立。
            if not sel:
                # 将 文本 '' 返回给调用方；本函数到此结束。
                return ""
            # lines：文本行集合；此处设为 self.lines 中 sel[0][0]:sel[1][0] + 1 对应的部分。
            lines = self.lines[sel[0][0]:sel[1][0] + 1]
        # out：逐步构建的输出；此处设为 空列表。
        out: list[str] = []
        # join：合并；此处设为 空值 None。
        join: str | None = None
        # lead：开头；此处设为 文本 ''。
        lead = ""                                      # what the line that was wrapped starts with: a quote's ▌
        # 遍历 同时取得序号和元素（lines, sel 中 0 对应的部分 中 0 对应的部分）；逐项处理以保留条目之间的对应关系。
        # 循环变量 n：数量或长度。
        # 循环变量 line：当前一行文本。
        for n, line in enumerate(lines, sel[0][0]):
            # frags：带样式的文本片段；此处设为 调用 self._read（line） 得到的结果。
            # start：起始位置或起始状态；此处设为 调用 self._read（line） 得到的结果。
            # wrapped：wrapped；此处设为 调用 self._read（line） 得到的结果。
            frags, start, wrapped = self._read(line)
            # 更新 start，采用 调用 max（按 n 等于 sel[0][0] 选择两个候选值之一, start） 得到的结果。
            start = max(sel[0][1] if n == sel[0][0] else 0, start)
            # text：当前文本；此处设为 调用 cells(''.join((t for _, t in frags)), start, sel[1][1] if n =… 得到的结果。
            # 推导式变量 _：从 frags 逐项取得；仅在本推导式中使用。
            # 推导式变量 t：从 frags 逐项取得；仅在本推导式中使用。
            text = cells("".join(t for _, t in frags), start, sel[1][1] if n == sel[1][0] else 10**6).rstrip()
            # 分支条件：join 不是同一对象 空值 None 且 out。
            if join is not None and out:               # the line before was wrapped here: the text goes on
                # 分支条件：移除首尾指定字符：lead 且 调用 text.startswith（lead） 得到的结果。
                if lead.strip() and text.startswith(lead):
                    # 更新 text，采用 text 中 len(lead): 对应的部分。
                    text = text[len(lead):]
                # 更新 out[-1]：out[-1] += join + text.lstrip() if out[-1] else text.lstrip()；在原有值上应用本次变化。
                out[-1] += join + text.lstrip() if out[-1] else text.lstrip()
            else:
                # out.append：追加到集合，留给后续步骤处理。
                out.append(text)
                # 更新 lead，采用 调用 LEAD.match(text).group 得到的结果。
                lead = LEAD.match(text).group()  # type: ignore[union-attr]
            # 更新 join，采用 wrapped。
            join = wrapped
        # 将 按 计算长度（out） 大于 1 选择两个候选值之一 返回给调用方；本函数到此结束。
        return textwrap.dedent("\n".join(out)) if len(out) > 1 else "\n".join(out)

    # window：窗口；封装终端布局与输入控件中的这一处理环节。
    def window(self) -> Window:
        # 将 调用 Window（调用 LogControl（self） 得到的结果） 得到的结果 返回给调用方；本函数到此结束。
        return Window(LogControl(self), wrap_lines=False)


# cells：显示单元；封装终端布局与输入控件中的这一处理环节。
# 参数 text：当前文本。
# 参数 start：起始位置或起始状态。
# 参数 end：结束位置。
def cells(text: str, start: int, end: int) -> str:
    """The characters of *text* that sit in terminal cells start..end (end not included)."""
    # out：逐步构建的输出；此处设为 空列表。
    # col：列；此处设为 0。
    out, col = [], 0
    # 遍历 text；逐项处理以保留条目之间的对应关系。
    # 循环变量 ch：当前字符。
    for ch in text:
        # 分支条件：start 不大于 col，且 小于 end。
        if start <= col < end:
            # out.append：追加到集合，留给后续步骤处理。
            out.append(ch)
        # 更新 col：col += get_cwidth(ch)；在原有值上应用本次变化。
        col += get_cwidth(ch)
    # 将 拼接片段：''（out） 返回给调用方；本函数到此结束。
    return "".join(out)


# highlight：highlight；封装终端布局与输入控件中的这一处理环节。
# 参数 frags：带样式的文本片段。
# 参数 start：起始位置或起始状态。
# 参数 end：结束位置。
# 参数 mark：显示标记。
def highlight(frags: Fragments, start: int, end: int, mark: str = " reverse") -> Fragments:
    """*frags* with cells start..end shown reversed (a selection), or in the style *mark* (a match)."""
    # out：逐步构建的输出；此处设为 空列表。
    out: Fragments = []
    # col：列；此处设为 0。
    col = 0
    # 遍历 frags；逐项处理以保留条目之间的对应关系。
    # 循环变量 st：当前状态。
    # 循环变量 text：当前文本。
    for st, text in frags:
        # 遍历 text；逐项处理以保留条目之间的对应关系。
        # 循环变量 ch：当前字符。
        for ch in text:
            # out.append：追加到集合，留给后续步骤处理。
            out.append((st + mark if start <= col < end else st, ch))
            # 更新 col：col += get_cwidth(ch)；在原有值上应用本次变化。
            col += get_cwidth(ch)
    # 将 out 返回给调用方；本函数到此结束。
    return out


# LogConsole：集中管理LogConsole相关状态与操作。
class LogConsole:
    """Wraps the session's rich Console on the full screen: every print is kept, with the log line it starts on, so
    the log can be drawn again from any print on: all of it at a new width, or from a block that changed (a run of
    commands growing, then folding into its summary line)."""

    # __init__：初始化对象状态；把跨方法共享的数据保存在实例字段中。
    # 参数 console：终端输出对象。
    # 参数 log：日志。
    def __init__(self, console: Any, log: ScreenLog) -> None:
        # self.console：终端输出对象；此处设为 console。
        # self.log：日志；此处设为 log。
        self.console, self.log = console, log
        # self.blocks：内容块列表；此处设为 空列表。
        self.blocks: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
        # self.starts：起始位置；此处设为 空列表。
        self.starts: list[int] = []
        # self.lock：互斥锁；此处设为 创建可重入互斥锁：threading。
        self.lock = threading.RLock()
        # original：操作前保留的原始对象；此处设为 console.print。
        original = console.print

        # print_：无界面输出；封装终端布局与输入控件中的这一处理环节。
        # 参数 objects：对象。
        # 参数 kwargs：按名称传入的附加参数字典。
        def print_(*objects: Any, **kwargs: Any) -> None:
            # 进入受管理区域：self.lock；退出时由上下文管理器收尾。
            with self.lock:
                # n：数量或长度；此处设为 计算长度（self.blocks）。
                n = len(self.blocks)
                # self.blocks.append：追加到集合，留给后续步骤处理。
                self.blocks.append((objects, kwargs))
                # self.starts.append：追加到集合，留给后续步骤处理。
                self.starts.append(log.mark())
                # original：执行原始，传入 *objects。
                original(*objects, **kwargs)
                # 遍历 objects；逐项处理以保留条目之间的对应关系。
                # 循环变量 obj：数据对象。
                for obj in objects:
                    # 分支条件：调用 hasattr（obj, 文本 'bind'） 得到的结果。
                    if hasattr(obj, "bind"):
                        # obj.bind：执行bind，传入 延后调用的匿名函数。
                        # 回调参数 n：数量或长度；调用匿名函数时才传入。
                        obj.bind(lambda n=n: self.redraw_from(n))
        # self.print：无界面输出；此处设为 original。
        self.print = original
        # 更新 console.print，写入 print_。
        console.print = print_
        # 更新 log.on_width，写入 self.reflow。
        log.on_width = self.reflow
        # 更新 log.marks，写入 self.marks。
        log.marks = self.marks

    # clear：清空；封装终端布局与输入控件中的这一处理环节。
    def clear(self) -> None:
        # 进入受管理区域：self.lock；退出时由上下文管理器收尾。
        with self.lock:
            # self.blocks：内容块列表；此处设为 空列表。
            # self.starts：起始位置；此处设为 空列表。
            self.blocks, self.starts = [], []
            # self.log.splice：执行splice，传入 0, 文本 ''。
            self.log.splice(0, "", whole=True)

    # mark：标记；封装终端布局与输入控件中的这一处理环节。
    def mark(self) -> int:
        """The print the next one will be, for drop_from."""
        # 进入受管理区域：self.lock；退出时由上下文管理器收尾。
        with self.lock:
            # 将 计算长度（self.blocks） 返回给调用方；本函数到此结束。
            return len(self.blocks)

    # drop_from：drop来自；封装终端布局与输入控件中的这一处理环节。
    # 参数 n：数量或长度。
    def drop_from(self, n: int) -> None:
        """Take every print from *n* on off the screen: the part of a reply a cut connection left, before the
        retry writes the reply again."""
        # 进入受管理区域：self.lock；退出时由上下文管理器收尾。
        with self.lock:
            # 分支条件：n 不小于 计算长度（self.blocks）。
            if n >= len(self.blocks):
                # 将 空值 返回给调用方；本函数到此结束。
                return
            # line：当前一行文本；此处设为 self.starts 中 n 对应的部分。
            line = self.starts[n]
            # 删除 self.blocks[n:], self.starts[n:]，避免后续继续使用这些旧状态。
            del self.blocks[n:], self.starts[n:]
            # self.log.splice：执行splice，传入 line, 文本 ''。
            self.log.splice(line, "")

    # marks：标记；封装终端布局与输入控件中的这一处理环节。
    def marks(self) -> list[int]:
        """The log lines your messages start on."""
        # 进入受管理区域：self.lock；退出时由上下文管理器收尾。
        with self.lock:
            # 将 遍历并筛选后生成 self.starts[i] 返回给调用方；本函数到此结束。
            # 推导式变量 i：从 enumerate(self.blocks) 逐项取得；仅在本推导式中使用。
            # 推导式变量 objects：从 enumerate(self.blocks) 逐项取得；仅在本推导式中使用。
            # 推导式变量 _：从 enumerate(self.blocks) 逐项取得；仅在本推导式中使用。
            # 推导式变量 o：从 objects 逐项取得；仅在本推导式中使用。
            return [self.starts[i] for i, (objects, _) in enumerate(self.blocks)
                    if any(getattr(o, "tag", "") == "user" for o in objects)]

    # reflow：reflow；封装终端布局与输入控件中的这一处理环节。
    # 参数 width：可用显示宽度。
    # 参数 force：是否强制尝试此操作。
    def reflow(self, width: int, force: bool = False) -> None:
        """Draw it all again at a new *width*. While scrolled back the print at the top of the pane stays there (a
        resize jumped to the newest output); ctrl+o (*force*) shows the newest."""
        # 进入受管理区域：self.lock；退出时由上下文管理器收尾。
        with self.lock:
            # 分支条件：width 等于 self.console.width 且 force 不成立。
            if width == self.console.width and not force:
                # 将 空值 返回给调用方；本函数到此结束。
                return
            # 更新 self.console.width，写入 width。
            self.console.width = width
            # anchor：anchor；此处设为 空值 None。
            anchor = None
            # 分支条件：self.log.offset 且 force 不成立 且 self.starts。
            if self.log.offset and not force and self.starts:
                # top：top；此处设为 self.log.top。
                top = self.log.top
                # n：数量或长度；此处设为 调用 max（遍历并筛选后生成 i） 得到的结果。
                # 推导式变量 i：从 enumerate(self.starts) 逐项取得；仅在本推导式中使用。
                # 推导式变量 start：从 enumerate(self.starts) 逐项取得；仅在本推导式中使用。
                n = max((i for i, start in enumerate(self.starts) if start <= top), default=0)
                # 更新 anchor，采用 包含 2 项的元组。
                anchor = (n, top - self.starts[n])
            # self.redraw_from：执行重绘来自，传入 0。
            self.redraw_from(0)
            # 分支条件：anchor 不是同一对象 空值 None。
            if anchor is not None:
                # within：范围内；此处设为 anchor。
                n, within = anchor
                # end：结束位置；此处设为 按 由 n + 1 计算得到的值 小于 计算长度（self.starts） 选择两个候选值之一。
                end = self.starts[n + 1] if n + 1 < len(self.starts) else self.log._count()
                # self.log.show_line：执行显示行，传入 调用 min（由 self.starts[n] + within 计算得到的值, 调用 max（由 end …） 得到的结果。
                self.log.show_line(min(self.starts[n] + within, max(end - 1, self.starts[n])))

    # redraw_from：重绘来自；封装终端布局与输入控件中的这一处理环节。
    # 参数 n：数量或长度。
    # 参数 preserve_view：preserveview。
    def redraw_from(self, n: int, *, preserve_view: bool = False) -> None:
        # 进入受管理区域：self.lock；退出时由上下文管理器收尾。
        with self.lock:
            # 分支条件：n 不小于 计算长度（self.blocks）。
            if n >= len(self.blocks):
                # 将 空值 返回给调用方；本函数到此结束。
                return
            # texts：待合并文本集合；此处设为 空列表。
            texts = []
            # 遍历 self.blocks 中 n: 对应的部分；逐项处理以保留条目之间的对应关系。
            # 循环变量 objects：对象。
            # 循环变量 kwargs：按名称传入的附加参数字典。
            for objects, kwargs in self.blocks[n:]:
                # 进入受管理区域：调用 self.console.capture 得到的结果；退出时由上下文管理器收尾。
                # 区域变量 cap：本次允许的最大输出 token 数。
                with self.console.capture() as cap:
                    # self.print：输出到指定通道。
                    self.print(*objects, **kwargs)
                # texts.append：追加到集合，留给后续步骤处理。
                texts.append(cap.get())
            # line：当前一行文本；此处设为 self.starts 中 n 对应的部分。
            line = self.starts[n]
            # 遍历 同时取得序号和元素（texts）；逐项处理以保留条目之间的对应关系。
            # 循环变量 i：当前遍历位置。
            # 循环变量 text：当前文本。
            for i, text in enumerate(texts):
                # 更新 self.starts[n + i]，写入 line。
                self.starts[n + i] = line
                # 更新 line：line += text.count('\n')；在原有值上应用本次变化。
                line += text.count("\n")
            # self.log.splice：执行splice，传入 self.starts 中 n 对应的部分, 拼接片段：''（texts）。
            self.log.splice(self.starts[n], "".join(texts), whole=n == 0 and not preserve_view)


# LogControl：集中管理LogControl相关状态与操作。
class LogControl(UIControl):
    # __init__：初始化对象状态；把跨方法共享的数据保存在实例字段中。
    # 参数 log：日志。
    def __init__(self, log: ScreenLog) -> None:
        # self.log：日志；此处设为 log。
        self.log = log

    # create_content：把屏幕日志转换为 prompt_toolkit 所需的可视行，按当前窗口范围绘制。
    # 参数 width：可用显示宽度。
    # 参数 height：显示高度。
    def create_content(self, width: int, height: int) -> UIContent:
        # 分支条件：width 不等于 self.log.width。
        if width != self.log.width:
            # 更新 self.log.width，写入 width。
            self.log.width = width
            # self.log.on_width：执行响应宽度，传入 width。
            self.log.on_width(width)
        # lines：文本行集合；此处设为 调用 self.log.view（height） 得到的结果。
        lines = self.log.view(height)
        # 将 调用 UIContent 得到的结果 返回给调用方；本函数到此结束。
        # 回调参数 i：当前遍历位置；调用匿名函数时才传入。
        return UIContent(get_line=lambda i: lines[i], line_count=len(lines))

    # mouse_handler：将鼠标位置转换成日志选择或滚动动作，保持显示列与选择范围一致。
    # 参数 mouse_event：mouse事件。
    def mouse_handler(self, mouse_event: MouseEvent) -> Any:
        # kind：条目或事件类型；此处设为 mouse_event.event_type。
        # at：当前处理位置或索引；此处设为 mouse_event.position。
        kind, at = mouse_event.event_type, mouse_event.position
        # 分支条件：kind 等于 MouseEventType.SCROLL_UP。
        if kind == MouseEventType.SCROLL_UP:
            # self.log.scroll：执行scroll，传入 3。
            self.log.scroll(3)
        # 分支条件：kind 等于 MouseEventType.SCROLL_DOWN。
        elif kind == MouseEventType.SCROLL_DOWN:
            # self.log.scroll：执行scroll，传入 -3。
            self.log.scroll(-3)
        # 分支条件：kind 等于 MouseEventType.MOUSE_DOWN 且 mouse_event.button 等于 MouseButton.LEFT。
        elif kind == MouseEventType.MOUSE_DOWN and mouse_event.button == MouseButton.LEFT:
            # self.log.press：执行press，传入 at.y, at.x。
            self.log.press(at.y, at.x)
        # 分支条件：kind 等于 MouseEventType.MOUSE_MOVE 且 mouse_event.button 等于 MouseButton.LEFT。
        elif kind == MouseEventType.MOUSE_MOVE and mouse_event.button == MouseButton.LEFT:
            # self.log.drag：执行drag，传入 at.y, at.x。
            self.log.drag(at.y, at.x)
        # 分支条件：kind 等于 MouseEventType.MOUSE_UP。
        elif kind == MouseEventType.MOUSE_UP:
            # self.log.release：释放占用资源或锁，让其他等待方能够继续。
            self.log.release()
        else:
            # 将 NotImplemented 返回给调用方；本函数到此结束。
            return NotImplemented
        # 将 空值 None 返回给调用方；本函数到此结束。
        return None

    # is_focusable：判断是否focusable；封装终端布局与输入控件中的这一处理环节。
    def is_focusable(self) -> bool:
        # 将 假值 False 返回给调用方；本函数到此结束。
        return False


# copy_to_clipboard：复制转为剪贴板；封装终端布局与输入控件中的这一处理环节。
# 参数 text：当前文本。
# 参数 output：输出内容。
def copy_to_clipboard(text: str, output: Any) -> None:
    """pbcopy, xclip or wl-copy when there is one; otherwise OSC 52, which asks the terminal itself (also over ssh)."""
    # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
    import base64
    import shutil
    import subprocess
    # 遍历 包含 3 项的元组；逐项处理以保留条目之间的对应关系。
    # 循环变量 cmd：待启动命令。
    for cmd in (["pbcopy"], ["wl-copy"], ["xclip", "-selection", "clipboard"]):
        # 分支条件：调用 shutil.which（cmd 中 0 对应的部分） 得到的结果 且 从 os.environ 读取键 'SSH_CONNECTION'，缺失时得到 None 不成立。
        if shutil.which(cmd[0]) and not os.environ.get("SSH_CONNECTION"):
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # subprocess.run：执行运行，传入 cmd。
                subprocess.run(cmd, input=text.encode(), timeout=2, check=True)
                # 将 空值 返回给调用方；本函数到此结束。
                return
            # 捕获 (OSError, subprocess.SubprocessError)，在此执行对应的处理策略。
            except (OSError, subprocess.SubprocessError):
                # 结束当前循环，转到循环后面的处理。
                break
    # output.write_raw：执行写入原始，传入 由 '\x1b]52;c;' + base64.b64encode(text.encode()).decode() + '\x……。
    output.write_raw("\x1b]52;c;" + base64.b64encode(text.encode()).decode() + "\x07")
    # output.flush：把缓冲内容提交到目标。
    output.flush()


# ShellMark：集中管理ShellMark相关状态与操作。
class ShellMark(Processor):
    """In shell mode the `!` (or `!!`) the input starts with is the prompt: coloured, and set off from the command
    by a space where the `› ` was. Drawn after a mark of its own as well, it read "! !ls"."""

    # apply_transformation：applytransformation；封装终端布局与输入控件中的这一处理环节。
    # 参数 ti：ti。
    def apply_transformation(self, ti: TransformationInput) -> Transformation:
        # text：当前文本；此处设为 ti.document.text。
        text = ti.document.text
        # 分支条件：ti.lineno 不等于 0 或 调用 text.startswith（'!'） 得到的结果 不成立。
        if ti.lineno != 0 or not text.startswith("!"):
            # 将 调用 Transformation（ti.fragments） 得到的结果 返回给调用方；本函数到此结束。
            return Transformation(ti.fragments)
        # n：数量或长度；此处设为 按 调用 text.startswith（文本 '!!'） 得到的结果 选择两个候选值之一。
        n = 2 if text.startswith("!!") else 1
        # frags：带样式的文本片段；此处设为 调用 explode_text_fragments（ti.fragments） 得到的结果。
        frags = explode_text_fragments(ti.fragments)
        # 将 调用 Transformation（由 [('class:prompt.shell', '!' * n + ' ')] + lis…） 得到的结果 返回给调用方；本函数到此结束。
        # 回调参数 i：当前遍历位置；调用匿名函数时才传入。
        return Transformation([("class:prompt.shell", "!" * n + " ")] + list(frags[n:]),
                              source_to_display=lambda i: i if i < n else i + 1,
                              display_to_source=lambda i: min(i, n) if i <= n else i - 1)


# editor_command：编辑器命令；封装终端布局与输入控件中的这一处理环节。
# 参数 path：文件或资源路径。
# 参数 text：当前文本。
def editor_command(path: str, text: str) -> list[str]:
    """$VISUAL or $EDITOR (else nano or vi) on *path*, told to put the cursor at the end of *text* where its
    command line takes a place to start at: going on from where the input left off."""
    # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
    import shlex
    import shutil
    # raw：尚未解析或规范化的原始输入；此处设为 从 os.environ 读取键 文本 'VISUAL'，缺失时得到 None 或 从 os.environ 读取键 文本 'EDITOR'，缺失时得到 …。
    raw = os.environ.get("VISUAL") or os.environ.get("EDITOR") or ("nano" if shutil.which("nano") else "vi")
    # argv：命令行参数列表；此处设为 按分隔符拆分文本：shlex（raw） 或 包含 1 项的列表。
    argv = shlex.split(raw) or ["vi"]
    # lines：文本行集合；此处设为 按分隔符拆分文本：text（文本 '\n'）。
    lines = text.split("\n")
    # line：当前一行文本；此处设为 计算长度（lines）。
    # col：列；此处设为 由 len(lines[-1]) + 1 计算得到的值。
    line, col = len(lines), len(lines[-1]) + 1
    # found：查询或匹配结果；此处设为 调用 shutil.which（argv 中 0 对应的部分） 得到的结果。
    found = shutil.which(argv[0])
    # by what it is: macOS's nano is pico under another name, and takes a line but no column
    # name：当前名称；此处设为 调用 os.path.basename(os.path.realpath(found) if found else argv[0…（文本 '.'） 得到的…。
    name = os.path.basename(os.path.realpath(found) if found else argv[0]).split(".")[0]   # vim.basic is vim
    # 分支条件：name 属于 包含 4 项的元组。
    if name in ("vim", "nvim", "gvim", "mvim"):
        # argv.append：追加到集合，留给后续步骤处理。
        argv.append("+normal! G$")
    # 分支条件：name 属于 包含 3 项的元组。
    elif name in ("vi", "nvi", "pico"):
        # argv.append：追加到集合，留给后续步骤处理。
        argv.append(f"+{line}")
    # 分支条件：name 属于 包含 2 项的元组。
    elif name in ("nano", "rnano"):
        # argv.append：追加到集合，留给后续步骤处理。
        argv.append(f"+{line},{col}")
    # 分支条件：name 属于 包含 3 项的元组。
    elif name in ("emacs", "emacsclient", "micro"):
        # argv.append：追加到集合，留给后续步骤处理。
        argv.append(f"+{line}:{col}")
    # 将 由 argv + [path] 计算得到的值 返回给调用方；本函数到此结束。
    return argv + [path]


# InputBuffer：消息输入缓冲：在普通编辑动作之外维护粘贴内容与撤销状态。
class InputBuffer(Buffer):
    """Collapsed pastes and images are single editable units, including vi edits and the kill ring."""

    # _restoring：restoring；此处设为 假值 False。
    _restoring = False

    # span：span；封装终端布局与输入控件中的这一处理环节。
    # 参数 start：起始位置或起始状态。
    # 参数 end：结束位置。
    def span(self, start: int, end: int) -> tuple[int, int]:
        # 遍历 调用 PLACEHOLDER.finditer（self.text） 得到的结果；逐项处理以保留条目之间的对应关系。
        # 循环变量 token：当前认证令牌或协议标记。
        for token in PLACEHOLDER.finditer(self.text):
            # 分支条件：start 等于 end 且 调用 token.start 得到的结果 小于 start，且 小于 调用 token.end 得到的结果。
            if start == end and token.start() < start < token.end():
                # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
                return token.end(), token.end()
            # 分支条件：start 小于 调用 token.end 得到的结果 且 end 大于 调用 token.start 得到的结果。
            if start < token.end() and end > token.start():
                # 更新 start, end，采用 包含 2 项的元组。
                start, end = min(start, token.start()), max(end, token.end())
        # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
        return start, end

    # set_document：设置文档；封装终端布局与输入控件中的这一处理环节。
    # 参数 value：当前待处理的值。
    # 参数 bypass_readonly：bypassreadonly。
    def set_document(self, value: Document, bypass_readonly: bool = False) -> None:
        # old：旧值或旧状态；此处设为 self.text。
        # new：新值或新状态；此处设为 value.text。
        old, new = self.text, value.text
        # 分支条件：self._restoring 不成立 且 old 不等于 new 且 搜索正则匹配：PLACEHOLDER（old）。
        if not self._restoring and old != new and PLACEHOLDER.search(old):
            # start：起始位置或起始状态；此处设为 0。
            start = 0
            # 循环条件：start 小于 调用 min（len(old), len(new)） 得到的结果 且 old 中 start 对应的部分 等于 new 中 start 对应的部分；退出由条件变化、break
            # 或返回控制。
            while start < min(len(old), len(new)) and old[start] == new[start]:
                # 更新 start：start += 1；在原有值上应用本次变化。
                start += 1
            # end：结束位置；此处设为 计算长度（old）。
            # tail：保留的尾部；此处设为 计算长度（new）。
            end, tail = len(old), len(new)
            # 循环条件：end 大于 start 且 tail 大于 start 且 old 中 end - 1 对应的部分 等于 new 中 tail - 1 对应的部分；退出由条件变化、break 或返回控制。
            while end > start and tail > start and old[end - 1] == new[tail - 1]:
                # 更新 end, tail，采用 包含 2 项的元组。
                end, tail = end - 1, tail - 1
            # left：左侧内容或剩余量；此处设为 调用 self.span（start, end） 得到的结果。
            # right：右侧内容；此处设为 调用 self.span（start, end） 得到的结果。
            left, right = self.span(start, end)
            # 分支条件：包含 2 项的元组 不等于 包含 2 项的元组。
            if (left, right) != (start, end):
                # replacement：replacement；此处设为 new 中 start:tail 对应的部分。
                replacement = new[start:tail]
                # text：当前文本；此处设为 由 old[:left] + replacement + old[right:] 计算得到的值。
                text = old[:left] + replacement + old[right:]
                # cursor：光标；此处设为 value.cursor_position。
                cursor = value.cursor_position
                # 更新 cursor，采用 按 cursor 大于 tail 选择两个候选值之一。
                cursor = (cursor + len(text) - len(new) if cursor > tail else
                          left + len(replacement) if cursor >= start else min(cursor, left))
                # 更新 value，采用 调用 Document（text, 调用 max（0, 调用 min（cursor, len(text)） 得到的结果…） 得到的结果。
                value = Document(text, max(0, min(cursor, len(text))))
        # super().set_document：执行设置文档，传入 value。
        super().set_document(value, bypass_readonly=bypass_readonly)

    # text：文本；封装终端布局与输入控件中的这一处理环节。
    # 参数 value：当前待处理的值。
    @Buffer.text.setter
    def text(self, value: str) -> None:
        # self.set_document：执行设置文档，传入 调用 Document（value, 调用 min（self.cursor_position, 计算长度（value）…） 得到…。
        self.set_document(Document(value, min(self.cursor_position, len(value))))

    # restore_document：恢复文档；封装终端布局与输入控件中的这一处理环节。
    # 参数 value：当前待处理的值。
    def restore_document(self, value: Document) -> None:
        """Known complete input (history, an editor or a returned message) is not a partial token edit."""
        # super().set_document：执行设置文档，传入 value。
        super().set_document(value)

    # insert_text：插入文本；封装终端布局与输入控件中的这一处理环节。
    # 参数 data：本次读写的数据。
    # 参数 overwrite：overwrite。
    # 参数 move_cursor：move光标。
    # 参数 fire_event：fire事件。
    def insert_text(self, data: str, overwrite: bool = False, move_cursor: bool = True,
                    fire_event: bool = True) -> None:
        # 分支条件：overwrite。
        if overwrite:
            # super().insert_text：执行插入文本，传入 data。
            super().insert_text(data, overwrite=True, move_cursor=move_cursor, fire_event=fire_event)
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # self.cursor_position：光标位置；此处设为 调用 self.span（self.cursor_position, self.cursor_position） 得到的结果。
        # _：内部辅助操作；此处设为 调用 self.span（self.cursor_position, self.cursor_position） 得到的结果。
        self.cursor_position, _ = self.span(self.cursor_position, self.cursor_position)
        # self._restoring：restoring；此处设为 真值 True。
        self._restoring = True
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # super().insert_text：执行插入文本，传入 data。
            super().insert_text(data, move_cursor=move_cursor, fire_event=fire_event)
        finally:
            # 更新 self._restoring，采用 假值 False。
            self._restoring = False

    # paste_clipboard_data：粘贴剪贴板数据；封装终端布局与输入控件中的这一处理环节。
    # 参数 data：本次读写的数据。
    # 参数 paste_mode：粘贴mode。
    # 参数 count：已处理数量。
    def paste_clipboard_data(self, data: ClipboardData, paste_mode: PasteMode = PasteMode.EMACS,
                             count: int = 1) -> None:
        # original：操作前保留的原始对象；此处设为 self.document。
        original = self.document
        # 分支条件：data.type 等于 SelectionType.CHARACTERS。
        if data.type == SelectionType.CHARACTERS:
            # pos：位置；此处设为 调用 min（计算长度（self.text）, 由 self.cursor_position + (past…） 得到的结果。
            pos = min(len(self.text), self.cursor_position + (paste_mode == PasteMode.VI_AFTER))
            # _：内部辅助操作；此处设为 调用 self.span（pos, pos） 得到的结果。
            pos, _ = self.span(pos, pos)
            # text：当前文本；此处设为 由 self.text[:pos] + data.text * count + self.text[pos:] 计算得到的值。
            text = self.text[:pos] + data.text * count + self.text[pos:]
            # cursor：光标；此处设为 由 pos + len(data.text) * count - (paste_mode != PasteMode.EMACS) 计算得到的值。
            cursor = pos + len(data.text) * count - (paste_mode != PasteMode.EMACS)
            # self.restore_document：执行恢复文档，传入 调用 Document（text, 调用 max（0, cursor） 得到的结果） 得到的结果。
            self.restore_document(Document(text, max(0, cursor)))
        else:
            # self.restore_document：执行恢复文档，传入 调用 original.paste_clipboard_data（data） 得到的结果。
            self.restore_document(original.paste_clipboard_data(data, paste_mode=paste_mode, count=count))
        # self.document_before_paste：文档之前粘贴；此处设为 original。
        self.document_before_paste = original

    # undo：undo；封装终端布局与输入控件中的这一处理环节。
    def undo(self) -> None:
        # self._restoring：restoring；此处设为 真值 True。
        self._restoring = True
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # super().undo：执行undo，传入 。
            super().undo()
        finally:
            # 更新 self._restoring，采用 假值 False。
            self._restoring = False

    # redo：redo；封装终端布局与输入控件中的这一处理环节。
    def redo(self) -> None:
        # self._restoring：restoring；此处设为 真值 True。
        self._restoring = True
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # super().redo：执行redo，传入 。
            super().redo()
        finally:
            # 更新 self._restoring，采用 假值 False。
            self._restoring = False

    # cut_tokens：截取token；封装终端布局与输入控件中的这一处理环节。
    # 参数 document：文档。
    def cut_tokens(self, document: Document) -> tuple[Document, ClipboardData]:
        # ranges：ranges；此处设为 构造列表（调用 document.selection_ranges 得到的结果）。
        ranges = list(document.selection_ranges())
        # 分支条件：调用 any（遍历并筛选后生成 self.span(start, end) != (start, end)） 得到的结果 不成立。
        # 推导式变量 start：从 ranges 逐项取得；仅在本推导式中使用。
        # 推导式变量 end：从 ranges 逐项取得；仅在本推导式中使用。
        if not any(self.span(start, end) != (start, end) for start, end in ranges if start != end):
            # 将 调用 document.cut_selection 得到的结果 返回给调用方；本函数到此结束。
            return document.cut_selection()
        # remaining：剩余量；此处设为 空列表。
        # copied：已复制；此处设为 空列表。
        # last：最后一项或上次状态；此处设为 0。
        remaining, copied, last = [], [], 0
        # 遍历 ranges；逐项处理以保留条目之间的对应关系。
        # 循环变量 start：起始位置或起始状态。
        # 循环变量 end：结束位置。
        for start, end in ranges:
            # 更新 start, end，采用 按 start 不等于 end 选择两个候选值之一。
            start, end = self.span(start, end) if start != end else (start, end)
            # remaining.append：追加到集合，留给后续步骤处理。
            remaining.append(self.text[last:start])
            # copied.append：追加到集合，留给后续步骤处理。
            copied.append(self.text[start:end])
            # 更新 last，采用 end。
            last = end
        # remaining.append：追加到集合，留给后续步骤处理。
        remaining.append(self.text[last:])
        # kind：条目或事件类型；此处设为 document.selection.type。
        kind = document.selection.type
        # text：当前文本；此处设为 拼接片段：'\n'（copied）。
        text = "\n".join(copied)
        # 分支条件：kind 等于 SelectionType.LINES。
        if kind == SelectionType.LINES:
            # 更新 text，采用 调用 text.removesuffix（文本 '\n'） 得到的结果。
            text = text.removesuffix("\n")
        # _：内部辅助操作；此处设为 调用 self.span（*ranges[0]） 得到的结果。
        start, _ = self.span(*ranges[0])
        # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
        return Document("".join(remaining), start), ClipboardData(text, kind)

    # copy_selection：复制selection；封装终端布局与输入控件中的这一处理环节。
    # 参数 _cut：截断或切分位置。
    def copy_selection(self, _cut: bool = False) -> ClipboardData:
        # document：文档；此处设为 调用 self.cut_tokens（self.document） 得到的结果。
        # data：本次读写的数据；此处设为 调用 self.cut_tokens（self.document） 得到的结果。
        document, data = self.cut_tokens(self.document)
        # 分支条件：_cut。
        if _cut:
            # self.restore_document：执行恢复文档，传入 document。
            self.restore_document(document)
        # self.selection_state：selection状态；此处设为 空值 None。
        self.selection_state = None
        # 将 data 返回给调用方；本函数到此结束。
        return data

    # delete_before_cursor：删除之前光标；封装终端布局与输入控件中的这一处理环节。
    # 参数 count：已处理数量。
    def delete_before_cursor(self, count: int = 1) -> str:
        # 分支条件：count 不大于 0。
        if count <= 0:
            # 将 文本 '' 返回给调用方；本函数到此结束。
            return ""
        # start：起始位置或起始状态；此处设为 调用 self.span（调用 max（0, 由 self.cursor_position - count 计算得到的值…） 得到的结果。
        # end：结束位置；此处设为 调用 self.span（调用 max（0, 由 self.cursor_position - count 计算得到的值…） 得到的结果。
        start, end = self.span(max(0, self.cursor_position - count), self.cursor_position)
        # deleted：已删除；此处设为 self.text 中 start:end 对应的部分。
        deleted = self.text[start:end]
        # self.restore_document：执行恢复文档，传入 调用 Document（由 self.text[:start] + self.text[end:] 计算得到的值, s…） 得到…。
        self.restore_document(Document(self.text[:start] + self.text[end:], start))
        # 将 deleted 返回给调用方；本函数到此结束。
        return deleted

    # delete：删除；封装终端布局与输入控件中的这一处理环节。
    # 参数 count：已处理数量。
    def delete(self, count: int = 1) -> str:
        # 分支条件：count 不大于 0。
        if count <= 0:
            # 将 文本 '' 返回给调用方；本函数到此结束。
            return ""
        # start：起始位置或起始状态；此处设为 调用 self.span（self.cursor_position, 调用 min（计算长度（self.text）, 由…） 得到的结果。
        # end：结束位置；此处设为 调用 self.span（self.cursor_position, 调用 min（计算长度（self.text）, 由…） 得到的结果。
        start, end = self.span(self.cursor_position, min(len(self.text), self.cursor_position + count))
        # deleted：已删除；此处设为 self.text 中 start:end 对应的部分。
        deleted = self.text[start:end]
        # self.restore_document：执行恢复文档，传入 调用 Document（由 self.text[:start] + self.text[end:] 计算得到的值, s…） 得到…。
        self.restore_document(Document(self.text[:start] + self.text[end:], start))
        # 将 deleted 返回给调用方；本函数到此结束。
        return deleted


# InputArea：底部输入区域：组合按键、补全、搜索、提示与页脚布局。
class InputArea:
    """One Application, run once per message: `read()` returns the text when Enter sends it."""

    # __init__：初始化对象状态；把跨方法共享的数据保存在实例字段中。
    # 参数 host：目标主机名。
    # 参数 commands：命令集合。
    # 参数 files：文件集合。
    # 参数 history：历史。
    # 参数 style：样式定义。
    # 参数 needs_arg：needsarg。
    # 参数 input：输入。
    # 参数 output：输出内容。
    # 参数 log：日志。
    # 参数 vim：vim。
    def __init__(self, host: Host, *, commands: dict[str, str], files: Any, history: History, style: Any,
                 needs_arg: set[str] = frozenset(), input: Any = None, output: Any = None,
                 log: "ScreenLog | None" = None, vim: bool = False) -> None:
        # self.host：目标主机名；此处设为 host。
        # self.commands：命令集合；此处设为 commands。
        # self.files：文件集合；此处设为 files。
        # self.needs_arg：needsarg；此处设为 needs_arg。
        self.host, self.commands, self.files, self.needs_arg = host, commands, files, needs_arg
        # self.buffer：缓冲；此处设为 调用 InputBuffer 得到的结果。
        # 回调参数 _：内部辅助操作；调用匿名函数时才传入。
        self.buffer = InputBuffer(history=history, multiline=True, on_text_changed=lambda _: self._text_changed())
        # self.find：查找；此处设为 调用 Buffer 得到的结果。
        # 回调参数 _：内部辅助操作；调用匿名函数时才传入。
        self.find = Buffer(multiline=False, on_text_changed=lambda _: self._find_changed())   # Ctrl-F's query
        # self.finding：finding；此处设为 空值 None。
        self.finding: str | None = None        # Ctrl-F: "typing" the query, or "moving" between its matches
        # self.found：查询或匹配结果；此处设为 包含 2 项的元组。
        self.found = (0, 0)                    # (which match, how many)
        # self.left：左侧内容或剩余量；此处设为 文本 ''。
        self.left = ""                         # what was in the input when Ctrl-R left it
        # self.last_ctrl_d：上次ctrld；此处设为 0.0。
        self.last_ctrl_d = 0.0
        # self.menu：menu；此处设为 空列表。
        self.menu: list[tuple[str, str, str]] = []      # (text to insert, label, description)
        # self.menu_at：menu位置；此处设为 0。
        self.menu_at = 0
        # self.menu_closed：menuclosed；此处设为 假值 False。
        self.menu_closed = False
        # self.help：help；此处设为 假值 False。
        self.help = False
        # self.help_page：help页面；此处设为 0。
        self.help_page = 0
        # self.flash_text：flash文本；此处设为 文本 ''。
        # self.flash_until：flash终点；此处设为 0.0。
        self.flash_text, self.flash_until = "", 0.0
        # self.last_ctrl_c：上次ctrlc；此处设为 0.0。
        self.last_ctrl_c = 0.0
        # self.last_esc：上次esc；此处设为 0.0。
        self.last_esc = 0.0
        # self.slam：slam；此处设为 空值 None。
        self.slam: meter.Slam | None = None
        # self.bar_origin：进度条来源；此处设为 包含 2 项的元组。
        self.bar_origin = (0, 12)                          # where the footer's bar is: (column, cells)
        # self.bar_kind：进度条kind；此处设为 文本 'wide'。
        self.bar_kind = "wide"                             # meter.KINDS
        # self.log：日志；此处设为 log。
        self.log = log
        # self.app：终端或网页应用实例；此处设为 调用 Application 得到的结果。
        self.app = Application(layout=Layout(self._layout() if log is None else HSplit([log.window(), self._layout()]),
                                             focused_element=self.input_window),
                               key_bindings=self._bindings(), style=style, erase_when_done=log is None,
                               full_screen=log is not None, refresh_interval=0.12, input=input, output=output,
                               mouse_support=Condition(lambda: log is not None and mouse_capture[0]),
                               editing_mode=EditingMode.VI if vim else EditingMode.EMACS)
        # 分支条件：log 不是同一对象 空值 None。
        if log is not None:
            # hold_screen：执行hold屏幕，传入 self.app。
            hold_screen(self.app)

            # copied：已复制；封装终端布局与输入控件中的这一处理环节。
            # 参数 text：当前文本。
            def copied(text: str) -> None:
                # copy_to_clipboard：执行复制转为剪贴板，传入 text, self.app.output。
                copy_to_clipboard(text, self.app.output)
                # self.flash：执行flash，传入 按变量插值得到的文本, 2.0。
                self.flash(f"Copied {len(text)} characters", 2.0)
            # 更新 log.on_copy，写入 copied。
            log.on_copy = copied
        # 更新 self.app.ttimeoutlen，写入 0.1。
        self.app.ttimeoutlen = 0.1            # a lone Esc acts at once; Esc then Enter still adds a line
        # 更新 self.app.timeoutlen，写入 0.15。
        self.app.timeoutlen = 0.15            # (Esc is also the start of Esc-Enter: wait for that only briefly)
        # threading.Thread(target=self._animate, daemon=True).start：启动后台操作。
        threading.Thread(target=self._animate, daemon=True).start()

    # _animate：animate；封装终端布局与输入控件中的这一处理环节。
    def _animate(self) -> None:
        """While the model works the activity line's light moves: redraw it often enough to look smooth."""
        # 循环条件：真值 True；退出由条件变化、break 或返回控制。
        while True:
            # 分支条件：self.host.busy 且 self.app.is_running。
            if self.host.busy and self.app.is_running:
                # self.app.invalidate：请求界面在下一个绘制周期重画。
                self.app.invalidate()
                # time.sleep：等待指定时间，避免立即重试造成忙循环。
                time.sleep(1 / 30)
            else:
                # time.sleep：等待指定时间，避免立即重试造成忙循环。
                time.sleep(0.1)

    # ---- state ------------------------------------------------------------------------------------------------- #
    # read：读取；封装终端布局与输入控件中的这一处理环节。
    # 参数 prefill：prefill。
    def read(self, prefill: str = "") -> str:
        # self.buffer.reset：恢复初始状态。
        self.buffer.reset(Document(prefill, len(prefill)))
        # self.menu_closed：menuclosed；此处设为 假值 False。
        # self.help：help；此处设为 假值 False。
        self.menu_closed, self.help = False, False
        # self._text_changed：执行文本已变更，传入 。
        self._text_changed()
        # 分支条件：self.finding。
        if self.finding:
            # self.end_find：执行结束查找，传入 。
            self.end_find()
        # 分支条件：self.log 不是同一对象 空值 None。
        if self.log is not None:
            # 更新 self.log.offset，写入 0。
            self.log.offset = 0                # back to the newest output
        # 将 调用 self.app.run 得到的结果 返回给调用方；本函数到此结束。
        return self.app.run()

    # vim：vim；封装终端布局与输入控件中的这一处理环节。
    @property
    def vim(self) -> bool:
        # 将 self.app.editing_mode 等于 EditingMode.VI 返回给调用方；本函数到此结束。
        return self.app.editing_mode == EditingMode.VI

    # set_vim：设置vim；封装终端布局与输入控件中的这一处理环节。
    # 参数 on：响应。
    def set_vim(self, on: bool) -> None:
        # 更新 self.app.editing_mode，写入 按 on 选择两个候选值之一。
        self.app.editing_mode = EditingMode.VI if on else EditingMode.EMACS
        # 更新 self.app.vi_state.input_mode，写入 InputMode.INSERT。
        self.app.vi_state.input_mode = InputMode.INSERT

    # ---- Ctrl-F: search what is on the full screen ----------------------------------------------------------- #
    # start_find：开始查找；封装终端布局与输入控件中的这一处理环节。
    def start_find(self) -> None:
        # 分支条件：self.log 是同一对象 空值 None。
        if self.log is None:
            # self.flash：执行flash，传入 文本 'Search works on the full screen; scrol…, 2.0。
            self.flash("Search works on the full screen; scroll the terminal back instead", 2.0)
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # self.finding：finding；此处设为 文本 'typing'。
        self.finding = "typing"
        # self.find.reset：恢复初始状态。
        self.find.reset()
        # self.found：查询或匹配结果；此处设为 包含 2 项的元组。
        self.found = (0, 0)
        # self.app.layout.focus：执行focus，传入 self.find。
        self.app.layout.focus(self.find)

    # _find_changed：查找已变更；封装终端布局与输入控件中的这一处理环节。
    def _find_changed(self) -> None:
        # 分支条件：self.finding 且 self.log 不是同一对象 空值 None。
        if self.finding and self.log is not None:
            # self.finding：finding；此处设为 文本 'typing'。
            self.finding = "typing"
            # self.found：查询或匹配结果；此处设为 搜索正则匹配：self.log（self.find.text）。
            self.found = self.log.search(self.find.text)

    # step_find：步长查找；封装终端布局与输入控件中的这一处理环节。
    # 参数 step：步长。
    def step_find(self, step: int) -> None:
        # 分支条件：self.log 不是同一对象 空值 None 且 self.find.text。
        if self.log is not None and self.find.text:
            # self.found：查询或匹配结果；此处设为 搜索正则匹配：self.log（self.find.text, step）。
            self.found = self.log.search(self.find.text, step)

    # end_find：结束查找；封装终端布局与输入控件中的这一处理环节。
    def end_find(self) -> None:
        """Esc: the marks go; the log stays where the search left it (End or PgDn goes back to the newest)."""
        # self.finding：finding；此处设为 空值 None。
        self.finding = None
        # 分支条件：self.log 不是同一对象 空值 None。
        if self.log is not None:
            # self.log.end_search：执行结束检索，传入 。
            self.log.end_search()
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # self.app.layout.focus：执行focus，传入 self.buffer。
            self.app.layout.focus(self.buffer)
        # 捕获 ValueError，在此执行对应的处理策略。
        except ValueError:                     # not on the screen (a test without one)
            # 此分支不追加操作；是否继续或结束由外层流程决定。
            pass

    # edit_in_editor：编辑内部编辑器；封装终端布局与输入控件中的这一处理环节。
    def edit_in_editor(self) -> None:
        """Ctrl-G: the message in $VISUAL or $EDITOR, the cursor at its end where the editor takes a line; what is
        saved comes back into the input to read over and send. On the full screen the editor draws on the terminal's
        own screen; it is taken back after, and drawn whole (nano left a blank page until Ctrl-L)."""
        # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
        import shlex
        import subprocess
        import tempfile
        from prompt_toolkit.application import run_in_terminal

        # expand：展开；此处设为 调用 getattr（self.host, 文本 'expand_pastes'） 得到的结果。
        # 回调参数 text：当前文本；调用匿名函数时才传入。
        expand = getattr(self.host, "expand_pastes", lambda text: text)
        # text：当前文本；此处设为 调用 expand（self.buffer.text） 得到的结果。
        text = expand(self.buffer.text)
        # fd：文件描述符；此处设为 调用 tempfile.mkstemp 得到的结果。
        # path：文件或资源路径；此处设为 调用 tempfile.mkstemp 得到的结果。
        fd, path = tempfile.mkstemp(prefix="freehand-", suffix=".md")
        # 进入受管理区域：调用 os.fdopen（fd, 文本 'w'） 得到的结果；退出时由上下文管理器收尾。
        # 区域变量 f：当前文件句柄或回调。
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            # f.write：把内容写到目标流。
            f.write(text)
        # argv：命令行参数列表；此处设为 调用 editor_command（path, text） 得到的结果。
        argv = editor_command(path, text)
        # out：逐步构建的输出；此处设为 self.app.output。
        out = self.app.output

        # run：运行；封装终端布局与输入控件中的这一处理环节。
        def run() -> int | None:
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # 将 调用 subprocess.call（argv） 得到的结果 返回给调用方；本函数到此结束。
                return subprocess.call(argv)
            # 捕获 OSError，在此执行对应的处理策略。
            except OSError:
                # 将 空值 None 返回给调用方；本函数到此结束。
                return None
            finally:
                # 分支条件：self.log 不是同一对象 空值 None。
                if self.log is not None:
                    # out.write_raw：执行写入原始，传入 文本 '\x1b[?1049h\x1b[2J'。
                    out.write_raw("\x1b[?1049h\x1b[2J")   # back to the full screen, whichever screen the editor left
                    # out.flush：把缓冲内容提交到目标。
                    out.flush()

        # edit：编辑；封装终端布局与输入控件中的这一处理环节。
        async def edit() -> None:
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # code：状态码、代码文本或错误代号；此处设为 等待 调用 run_in_terminal（run） 得到的结果。
                code = await run_in_terminal(run, in_executor=True)
                # 分支条件：code 是同一对象 空值 None。
                if code is None:
                    # self.flash：执行flash，传入 按变量插值得到的文本, 4.0。
                    self.flash(f"Could not start the editor {shlex.join(argv[:1])}: set $VISUAL or $EDITOR", 4.0)
                # 分支条件：code 等于 0。
                elif code == 0:
                    # 进入受管理区域：调用 open（path） 得到的结果；退出时由上下文管理器收尾。
                    # 区域变量 f：当前文件句柄或回调。
                    with open(path, encoding="utf-8", errors="replace") as f:
                        # new：新值或新状态；此处设为 调用 f.read 得到的结果。
                        new = f.read()
                    # 更新 new，采用 按 调用 new.endswith（文本 '\n'） 得到的结果 选择两个候选值之一。
                    new = new[:-1] if new.endswith("\n") else new
                    # self.buffer.restore_document：执行恢复文档，传入 调用 Document（new, 计算长度（new）） 得到的结果。
                    self.buffer.restore_document(Document(new, len(new)))
            finally:
                # os.unlink：移除指定文件。
                os.unlink(path)
                # self.app.renderer.clear：清空已有状态，为下一阶段准备。
                self.app.renderer.clear()
                # self.app.invalidate：请求界面在下一个绘制周期重画。
                self.app.invalidate()
        # self.app.create_background_task：执行创建背景任务，传入 调用 edit 得到的结果。
        self.app.create_background_task(edit())

    # play_slam：playslam；封装终端布局与输入控件中的这一处理环节。
    # 参数 before：变更前的状态。
    # 参数 after：变更后的状态。
    # 参数 note：补充说明。
    # 参数 by_model：依据模型。
    # 参数 on_done：响应完成。
    def play_slam(self, before: float, after: float, note: str = "", by_model: bool = True,
                  on_done: Callable[[], None] | None = None) -> None:
        """Animate the context bar from `before` to `after` (shares of the window), redrawing at the slam's rate;
        `on_done` runs as the stage closes, also when it is cut short."""
        # slam：slam；此处设为 调用 meter.Slam（before, after） 得到的结果。
        # self.slam：slam；此处设为 调用 meter.Slam（before, after） 得到的结果。
        slam = self.slam = meter.Slam(before, after, note, by_model=by_model)

        # tick：tick；封装终端布局与输入控件中的这一处理环节。
        def tick() -> None:
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # 循环条件：self.slam 是同一对象 slam 且 调用 slam.done 得到的结果 不成立；退出由条件变化、break 或返回控制。
                while self.slam is slam and not slam.done():
                    # self.app.invalidate：请求界面在下一个绘制周期重画。
                    self.app.invalidate()
                    # time.sleep：等待指定时间，避免立即重试造成忙循环。
                    time.sleep(1 / meter.REFRESH)
            finally:
                # 分支条件：on_done。
                if on_done:
                    # on_done：执行响应完成，传入 。
                    on_done()
                # 分支条件：self.slam 是同一对象 slam。
                if self.slam is slam:
                    # self.slam：slam；此处设为 空值 None。
                    self.slam = None
                # self.app.invalidate：请求界面在下一个绘制周期重画。
                self.app.invalidate()
        # threading.Thread(target=tick, daemon=True).start：启动后台操作。
        threading.Thread(target=tick, daemon=True).start()

    # clear_input：清空输入；封装终端布局与输入控件中的这一处理环节。
    def clear_input(self) -> None:
        """Esc Esc or Ctrl-C on what is typed: cleared, not lost; ↑ brings it back, as it does a sent message."""
        # self.buffer.history.append_string：执行追加字符串，传入 self.buffer.text。
        self.buffer.history.append_string(self.buffer.text)
        # self.buffer.reset：恢复初始状态。
        self.buffer.reset()
        # self.flash：执行flash，传入 文本 'Cleared · ↑ brings it back', 2.0。
        self.flash("Cleared · ↑ brings it back", 2.0)

    # give_back：giveback；封装终端布局与输入控件中的这一处理环节。
    # 参数 text：当前文本。
    def give_back(self, text: str) -> None:
        """From the working thread: put *text* in the input, before whatever is being typed there."""
        # put：put；封装终端布局与输入控件中的这一处理环节。
        def put() -> None:
            # typed：typed；此处设为 self.buffer.text。
            typed = self.buffer.text
            # joined：joined；此处设为 由 text + ('\n\n' + typed if typed.strip() else '') 计算得到的值。
            joined = text + ("\n\n" + typed if typed.strip() else "")
            # self.buffer.restore_document：执行恢复文档，传入 调用 Document（joined, 计算长度（text）） 得到的结果。
            self.buffer.restore_document(Document(joined, len(text)))
            # self.app.invalidate：请求界面在下一个绘制周期重画。
            self.app.invalidate()
        # loop：loop；此处设为 调用 getattr（self.app, 文本 'loop'） 得到的结果。
        loop = getattr(self.app, "loop", None)
        # 分支条件：self.app.is_running 且 loop 不是同一对象 空值 None。
        if self.app.is_running and loop is not None:
            # loop.call_soon_threadsafe：执行调用soonthreadsafe，传入 put。
            loop.call_soon_threadsafe(put)
        else:
            # put：执行put，传入 。
            put()

    # flash：flash；封装终端布局与输入控件中的这一处理环节。
    # 参数 text：当前文本。
    # 参数 seconds：秒数。
    def flash(self, text: str, seconds: float = 4.0) -> None:
        # self.flash_text：flash文本；此处设为 text。
        # self.flash_until：flash终点；此处设为 由 time.time() + seconds 计算得到的值。
        self.flash_text, self.flash_until = text, time.time() + seconds
        # self.app.invalidate：请求界面在下一个绘制周期重画。
        self.app.invalidate()

    # shell_mode：shellmode；封装终端布局与输入控件中的这一处理环节。
    def shell_mode(self) -> bool:
        # 将 调用 self.buffer.text.startswith（文本 '!'） 得到的结果 返回给调用方；本函数到此结束。
        return self.buffer.text.startswith("!")

    # _text_changed：文本已变更；封装终端布局与输入控件中的这一处理环节。
    def _text_changed(self) -> None:
        # self.menu_closed：menuclosed；此处设为 假值 False。
        self.menu_closed = False
        # self.help：help；此处设为 假值 False。
        self.help = False
        # self.menu：menu；此处设为 调用 self._suggest（self.buffer.document.text_before_cursor） 得到的结果。
        # self.menu_at：menu位置；此处设为 0。
        self.menu, self.menu_at = self._suggest(self.buffer.document.text_before_cursor), 0

    # _suggest：suggest；封装终端布局与输入控件中的这一处理环节。
    # 参数 before：变更前的状态。
    def _suggest(self, before: str) -> list[tuple[str, str, str]]:
        # 分支条件：调用 before.startswith（文本 '/'） 得到的结果 且 文本 ' ' 不属于 before 且 文本 '\n' 不属于 before。
        if before.startswith("/") and " " not in before and "\n" not in before:
            # starts：起始位置；此处设为 遍历并筛选后生成 c。
            # 推导式变量 c：从 self.commands 逐项取得；仅在本推导式中使用。
            starts = [c for c in self.commands if c.startswith(before)]
            # inside：inside；此处设为 遍历并筛选后生成 c。
            # 推导式变量 c：从 self.commands 逐项取得；仅在本推导式中使用。
            inside = [c for c in self.commands if before[1:] and before[1:] in c[1:] and c not in starts]
            # 将 遍历并筛选后生成 (c, c, self.commands[c]) 返回给调用方；本函数到此结束。
            # 推导式变量 c：从 starts + inside 逐项取得；仅在本推导式中使用。
            return [(c, c, self.commands[c]) for c in starts + inside]
        # word：当前单词；此处设为 按 before 且 before[-1].isspace() 不成立 选择两个候选值之一。
        word = before.split()[-1] if before and not before[-1].isspace() else ""
        # 分支条件：调用 word.startswith（文本 '@'） 得到的结果 且 self.files 不是同一对象 空值 None。
        if word.startswith("@") and self.files is not None:
            # a folder goes in without the space after it, and the menu stays open on what is inside it
            # 将 遍历并筛选后生成 ('@' + p + ('' if p.endswith('/') else ' '), p,… 返回给调用方；本函数到此结束。
            # 推导式变量 p：从 self.files.matches(word[1:], 30) 逐项取得；仅在本推导式中使用。
            return [("@" + p + ("" if p.endswith("/") else " "), p, "folder" if p.endswith("/") else "")
                    for p in self.files.matches(word[1:], 30)]
        # 将 空列表 返回给调用方；本函数到此结束。
        return []

    # menu_visible：menu可见；封装终端布局与输入控件中的这一处理环节。
    def menu_visible(self) -> bool:
        # 将 转换成真假值（self.menu） 且 self.menu_closed 不成立 返回给调用方；本函数到此结束。
        return bool(self.menu) and not self.menu_closed

    # _accept_menu：acceptmenu；封装终端布局与输入控件中的这一处理环节。
    def _accept_menu(self) -> str:
        # insert：插入；此处设为 self.menu 中 self.menu_at 对应的部分 中 0 对应的部分。
        insert = self.menu[self.menu_at][0]
        # before：变更前的状态；此处设为 self.buffer.document.text_before_cursor。
        before = self.buffer.document.text_before_cursor
        # token：当前认证令牌或协议标记；此处设为 按 调用 insert.startswith（文本 '/'） 得到的结果 选择两个候选值之一。
        token = before if insert.startswith("/") else before.split()[-1]
        # self.buffer.delete_before_cursor：执行删除之前光标，传入 计算长度（token）。
        self.buffer.delete_before_cursor(len(token))
        # self.buffer.insert_text：执行插入文本，传入 insert。
        self.buffer.insert_text(insert)
        # self.menu_closed：menuclosed；此处设为 调用 insert.endswith（文本 '/'） 得到的结果 不成立。
        self.menu_closed = not insert.endswith("/")
        # 将 insert 返回给调用方；本函数到此结束。
        return insert

    # _submit：submit；封装终端布局与输入控件中的这一处理环节。
    def _submit(self) -> None:
        # text：当前文本；此处设为 self.buffer.text。
        text = self.buffer.text
        # 分支条件：移除首尾指定字符：text。
        if text.strip():
            # what a placeholder stands for: recalled later, "[Pasted text #1 +60 lines]" pointed at nothing
            # keep：保留；此处设为 调用 getattr（self.host, 文本 'for_history'） 得到的结果。
            keep = getattr(self.host, "for_history", None)
            # kept：保留下来的条目；此处设为 按 keep 选择两个候选值之一。
            kept = keep(text) if keep else text
            # strings：strings；此处设为 调用 self.buffer.history.get_strings 得到的结果。
            strings = self.buffer.history.get_strings()
            # 分支条件：移除首尾指定字符：kept 且 （strings 不成立 或 strings[-1] 不等于 kept）。
            if kept.strip() and (not strings or strings[-1] != kept):
                # self.buffer.history.append_string：执行追加字符串，传入 kept。
                self.buffer.history.append_string(kept)
        # self.app.exit：执行退出，传入 。
        self.app.exit(result=text)

    # _placeholder：placeholder；封装终端布局与输入控件中的这一处理环节。
    # 参数 before：变更前的状态。
    def _placeholder(self, before: bool) -> tuple[int, int] | None:
        """The span of the paste or image placeholder that Backspace (*before* the cursor) or Delete would cut."""
        # doc：doc；此处设为 self.buffer.document。
        doc = self.buffer.document
        # pos：位置；此处设为 doc.cursor_position。
        pos = doc.cursor_position
        # 遍历 调用 PLACEHOLDER.finditer（doc.text） 得到的结果；逐项处理以保留条目之间的对应关系。
        # 循环变量 m：当前元数据或正则匹配结果。
        for m in PLACEHOLDER.finditer(doc.text):
            # 分支条件：按 before 选择两个候选值之一。
            if (m.start() < pos <= m.end()) if before else (m.start() <= pos < m.end()):
                # 将 调用 m.span 得到的结果 返回给调用方；本函数到此结束。
                return m.span()
        # 将 空值 None 返回给调用方；本函数到此结束。
        return None

    # ---- keys -------------------------------------------------------------------------------------------------- #
    # _bindings：集中注册输入区按键，在编辑、菜单和运行状态间选择合适动作。
    def _bindings(self) -> KeyBindings:
        # kb：按键绑定；此处设为 调用 KeyBindings 得到的结果。
        kb = KeyBindings()
        # menu：menu；此处设为 调用 Condition（self.menu_visible） 得到的结果。
        menu = Condition(self.menu_visible)
        # empty：空；此处设为 调用 Condition（延后调用的匿名函数） 得到的结果。
        empty = Condition(lambda: not self.buffer.text)
        # finding：finding；此处设为 调用 Condition（延后调用的匿名函数） 得到的结果。
        finding = Condition(lambda: self.finding is not None)
        # moving：moving；此处设为 调用 Condition（延后调用的匿名函数） 得到的结果。
        moving = Condition(lambda: self.finding == "moving")
        # helping：helping；此处设为 调用 Condition（延后调用的匿名函数） 得到的结果。
        helping = Condition(lambda: self.help)
        # typing：typing；此处设为 ~finding。
        typing = ~finding                                   # the message input has the keys
        # operator：operator；此处设为 调用 create_operator_decorator（kb） 得到的结果。
        operator = create_operator_decorator(kb)

        # token_operator：令牌operator；封装终端布局与输入控件中的这一处理环节。
        # 参数 action：操作。
        # 参数 registered：registered。
        def token_operator(action: str, registered: bool) -> None:
            # keys：键集合；此处设为 按 registered 选择两个候选值之一。
            keys = ('"', Keys.Any, action) if registered else (action,)
            # tokens：token；此处设为 由 typing & Condition(lambda: bool(PLACEHOLDER.search(self.buffe… 计算得到的值。
            tokens = typing & Condition(lambda: bool(PLACEHOLDER.search(self.buffer.text)))

            # apply：apply；封装终端布局与输入控件中的这一处理环节。
            # 参数 event：当前事件。
            # 参数 text_object：文本对象。
            # 参数 register：登记。
            @operator(*keys, filter=tokens)
            def apply(event: Any, text_object: Any, register: str | None = None) -> None:
                # Vi builds its own selection instead of calling Buffer.cut_selection.
                # start：起始位置或起始状态；此处设为 调用 text_object.operator_range（self.buffer.document） 得到的结果。
                # end：结束位置；此处设为 调用 text_object.operator_range（self.buffer.document） 得到的结果。
                start, end = text_object.operator_range(self.buffer.document)
                # 更新 start, end，采用 包含 2 项的元组。
                start, end = start + self.buffer.cursor_position, end + self.buffer.cursor_position
                # 分支条件：text_object.type 不等于 TextObjectType.LINEWISE。
                if text_object.type != TextObjectType.LINEWISE:
                    # 更新 end：end -= 1；在原有值上应用本次变化。
                    end -= 1
                # selection：selection；此处设为 调用 SelectionState（start, text_object.selection_type） 得到的结果。
                selection = SelectionState(start, text_object.selection_type)
                # document：文档；此处设为 调用 self.buffer.cut_tokens（调用 Document（self.buffer.text, end） 得到的结果） 得到的结果。
                # data：本次读写的数据；此处设为 调用 self.buffer.cut_tokens（调用 Document（self.buffer.text, end） 得到的结果） 得到的结果。
                document, data = self.buffer.cut_tokens(Document(self.buffer.text, end, selection))
                # 分支条件：action 不等于 文本 'y'。
                if action != "y":
                    # self.buffer.restore_document：执行恢复文档，传入 document。
                    self.buffer.restore_document(document)
                # 分支条件：data.text。
                if data.text:
                    # 分支条件：registered。
                    if registered:
                        # name：当前名称；此处设为 按 register 不是同一对象 空值 None 选择两个候选值之一。
                        name = register if register is not None else event.key_sequence[1].data
                        # 分支条件：name 属于 vi_register_names。
                        if name in vi_register_names:
                            # 更新 event.app.vi_state.named_registers[name]，写入 data。
                            event.app.vi_state.named_registers[name] = data
                    else:
                        # event.app.clipboard.set_data：执行设置数据，传入 data。
                        event.app.clipboard.set_data(data)
                # 分支条件：action 等于 文本 'c'。
                if action == "c":
                    # 更新 event.app.vi_state.input_mode，写入 InputMode.INSERT。
                    event.app.vi_state.input_mode = InputMode.INSERT

            # 分支条件：registered。
            if registered:
                # begin：开始；封装终端布局与输入控件中的这一处理环节。
                # 参数 event：当前事件。
                @kb.add(*keys, filter=tokens & vi_navigation_mode & ~vi_waiting_for_text_object_mode)
                def begin(event: Any) -> None:
                    # The following motion has a different key sequence; keep the chosen register here.
                    # name：当前名称；此处设为 event.key_sequence[1].data。
                    name = event.key_sequence[1].data
                    # 更新 event.app.vi_state.operator_func，写入 延后调用的匿名函数。
                    # 回调参数 ev：当前事件；调用匿名函数时才传入。
                    # 回调参数 obj：数据对象；调用匿名函数时才传入。
                    event.app.vi_state.operator_func = lambda ev, obj: apply(ev, obj, name)
                    # 更新 event.app.vi_state.operator_arg，写入 event.arg。
                    event.app.vi_state.operator_arg = event.arg

        # 遍历 包含 3 项的元组；逐项处理以保留条目之间的对应关系。
        # 循环变量 action：操作。
        for action in ("d", "c", "y"):
            # token_operator：执行令牌operator，传入 action, 假值 False。
            token_operator(action, False)
            # token_operator：执行令牌operator，传入 action, 真值 True。
            token_operator(action, True)
        # scrolled：scrolled；此处设为 调用 Condition（延后调用的匿名函数） 得到的结果。
        scrolled = Condition(lambda: self.log is not None and self.log.offset > 0)
        # vi: Esc in insert mode goes to normal mode, as in vi; in normal mode it does what Esc does here
        # vi_insert：vi插入；此处设为 调用 Condition（延后调用的匿名函数） 得到的结果。
        vi_insert = Condition(lambda: self.vim and self.app.vi_state.input_mode == InputMode.INSERT)

        # _：内部辅助操作；封装终端布局与输入控件中的这一处理环节。
        # 参数 event：当前事件。
        @kb.add("enter", filter=menu & typing)
        def _(event: Any) -> None:
            # insert：插入；此处设为 self.menu 中 self.menu_at 对应的部分 中 0 对应的部分。
            insert = self.menu[self.menu_at][0]
            # 分支条件：调用 insert.startswith（文本 '/'） 得到的结果。
            if insert.startswith("/"):
                # 分支条件：insert 属于 self.needs_arg。
                if insert in self.needs_arg:
                    # self._accept_menu：执行acceptmenu，传入 。
                    self._accept_menu()
                    # self.buffer.insert_text：执行插入文本，传入 文本 ' '。
                    self.buffer.insert_text(" ")
                    # 将 空值 返回给调用方；本函数到此结束。
                    return
                # self._accept_menu：执行acceptmenu，传入 。
                self._accept_menu()
                # self._submit：执行submit，传入 。
                self._submit()
            else:
                # self._accept_menu：执行acceptmenu，传入 。
                self._accept_menu()

        # _：内部辅助操作；封装终端布局与输入控件中的这一处理环节。
        # 参数 event：当前事件。
        @kb.add("enter", filter=~menu & typing)
        def _(event: Any) -> None:
            # 分支条件：调用 self.buffer.document.text_before_cursor.endswith（文本 '\\'） 得到的结果。
            if self.buffer.document.text_before_cursor.endswith("\\"):   # a backslash before the cursor: a new line
                # self.buffer.delete_before_cursor：执行删除之前光标，传入 1。
                self.buffer.delete_before_cursor(1)
                # self.buffer.insert_text：执行插入文本，传入 文本 '\n'。
                self.buffer.insert_text("\n")
            else:
                # self._submit：执行submit，传入 。
                self._submit()

        # _：内部辅助操作；封装终端布局与输入控件中的这一处理环节。
        # 参数 event：当前事件。
        @kb.add("tab", filter=menu & typing)
        def _(event: Any) -> None:
            # self._accept_menu：执行acceptmenu，传入 。
            self._accept_menu()

        # with messages queued while the model works, ↑ on an empty input takes the last one back
        # taking：taking；此处设为 调用 Condition（延后调用的匿名函数） 得到的结果。
        taking = Condition(lambda: self.host.busy and bool(getattr(self.host, "queued", None)))

        # _：内部辅助操作；封装终端布局与输入控件中的这一处理环节。
        # 参数 event：当前事件。
        @kb.add("up", filter=~menu & empty & taking & typing)
        def _(event: Any) -> None:
            # text：当前文本；此处设为 调用 self.host.take_back 得到的结果。
            text = self.host.take_back()
            # 分支条件：text 是同一对象 空值 None。
            if text is None:
                # self.flash：执行flash，传入 文本 'The model has read it already', 2.0。
                self.flash("The model has read it already", 2.0)
            else:
                # 更新 self.buffer.document，写入 调用 Document（text, 计算长度（text）） 得到的结果。
                self.buffer.document = Document(text, len(text))

        # _：内部辅助操作；封装终端布局与输入控件中的这一处理环节。
        # 参数 event：当前事件。
        @kb.add("up", filter=menu & typing)
        @kb.add("c-p", filter=menu & typing)
        def _(event: Any) -> None:
            # self.menu_at：menu位置；此处设为 由 (self.menu_at - 1) % len(self.menu) 计算得到的值。
            self.menu_at = (self.menu_at - 1) % len(self.menu)

        # _：内部辅助操作；封装终端布局与输入控件中的这一处理环节。
        # 参数 event：当前事件。
        @kb.add("down", filter=menu & typing)
        @kb.add("c-n", filter=menu & typing)
        def _(event: Any) -> None:
            # self.menu_at：menu位置；此处设为 由 (self.menu_at + 1) % len(self.menu) 计算得到的值。
            self.menu_at = (self.menu_at + 1) % len(self.menu)

        # _：内部辅助操作；封装终端布局与输入控件中的这一处理环节。
        # 参数 event：当前事件。
        @kb.add("up", filter=~menu & ~(empty & taking) & typing & ~helping)
        def _(event: Any) -> None:
            # self.buffer.auto_up：执行autoup，传入 。
            self.buffer.auto_up(count=event.arg)

        # _：内部辅助操作；封装终端布局与输入控件中的这一处理环节。
        # 参数 event：当前事件。
        @kb.add("down", filter=~menu & typing & ~helping)
        def _(event: Any) -> None:
            # self.buffer.auto_down：执行autodown，传入 。
            self.buffer.auto_down(count=event.arg)

        # _：内部辅助操作；封装终端布局与输入控件中的这一处理环节。
        # 参数 event：当前事件。
        @kb.add("escape", "enter", filter=typing)
        @kb.add("c-j", filter=typing)
        def _(event: Any) -> None:
            # self.buffer.insert_text：执行插入文本，传入 文本 '\n'。
            self.buffer.insert_text("\n")

        # a paste or an image stands in the input as one placeholder: Backspace or Delete takes it out whole (cut
        # in part, its text went to the model as it stood)
        # _：内部辅助操作；封装终端布局与输入控件中的这一处理环节。
        # 参数 event：当前事件。
        @kb.add("backspace", filter=typing & Condition(lambda: self._placeholder(True) is not None))
        @kb.add("delete", filter=typing & Condition(lambda: self._placeholder(False) is not None))
        def _(event: Any) -> None:
            # start：起始位置或起始状态；此处设为 调用 self._placeholder（event.key_sequence[0].key 等于 Keys.ControlH） 得到的结果 或 包含 2…。
            # end：结束位置；此处设为 调用 self._placeholder（event.key_sequence[0].key 等于 Keys.ControlH） 得到的结果 或 包含 2…。
            start, end = self._placeholder(event.key_sequence[0].key == Keys.ControlH) or (0, 0)
            # text：当前文本；此处设为 self.buffer.text。
            text = self.buffer.text
            # self.buffer.restore_document：执行恢复文档，传入 调用 Document（由 text[:start] + text[end:] 计算得到的值, start） 得到的结果。
            self.buffer.restore_document(Document(text[:start] + text[end:], start))

        # _：内部辅助操作；封装终端布局与输入控件中的这一处理环节。
        # 参数 event：当前事件。
        @kb.add("c-z")
        def _(event: Any) -> None:
            # to the shell, as every terminal program goes (`fg` brings it back); it put a ^Z in the input
            # 分支条件：调用 hasattr（调用 __import__（文本 'signal'） 得到的结果, 文本 'SIGTSTP'） 得到的结果。
            if hasattr(__import__("signal"), "SIGTSTP"):
                # event.app.suspend_to_background：执行suspend转为背景，传入 。
                event.app.suspend_to_background()

        # _：内部辅助操作；封装终端布局与输入控件中的这一处理环节。
        # 参数 event：当前事件。
        @kb.add("c-g", filter=~menu & typing)
        @kb.add("c-x", "c-e", filter=~menu & typing)
        def _(event: Any) -> None:
            # edit a long message in $VISUAL or $EDITOR; what is saved comes back to send
            # self.edit_in_editor：执行编辑内部编辑器，传入 。
            self.edit_in_editor()

        # _：内部辅助操作；封装终端布局与输入控件中的这一处理环节。
        # 参数 event：当前事件。
        @kb.add("escape", filter=typing & ~vi_insert)
        def _(event: Any) -> None:
            # 分支条件：调用 self.menu_visible 得到的结果。
            if self.menu_visible():
                # self.menu_closed：menuclosed；此处设为 真值 True。
                self.menu_closed = True
            # 分支条件：self.help。
            elif self.help:
                # self.help：help；此处设为 假值 False。
                self.help = False
            # 分支条件：self.host.busy。
            elif self.host.busy:
                # self.host.interrupt：执行interrupt，传入 。
                self.host.interrupt()
            # 分支条件：由 time.time() - self.last_esc 计算得到的值 小于 1.0。
            elif time.time() - self.last_esc < 1.0:      # Esc Esc: clear the input, or rewind
                # self.last_esc：上次esc；此处设为 0.0。
                self.last_esc = 0.0
                # 分支条件：self.buffer.text。
                if self.buffer.text:
                    # self.clear_input：执行清空输入，传入 。
                    self.clear_input()
                else:
                    # self.app.exit：执行退出，传入 。
                    self.app.exit(result=REWIND)
            else:
                # 更新 self.last_esc，采用 读取当前时间戳：time。
                self.last_esc = time.time()
                # self.flash：执行flash，传入 按 self.buffer.text 选择两个候选值之一, 1.0。
                self.flash("Esc again to clear the input" if self.buffer.text else "Esc again to rewind", 1.0)

        # _：内部辅助操作；封装终端布局与输入控件中的这一处理环节。
        # 参数 event：当前事件。
        @kb.add("c-r", filter=~menu & typing)
        def _(event: Any) -> None:
            # also while the model works: looking through what was sent changes nothing it is doing
            # self.left：左侧内容或剩余量；此处设为 self.buffer.text。
            self.left = self.buffer.text
            # self.app.exit：执行退出，传入 。
            self.app.exit(result=HISTORY)

        # _：内部辅助操作；封装终端布局与输入控件中的这一处理环节。
        # 参数 event：当前事件。
        @kb.add("escape", "p", filter=typing)
        @kb.add("escape", "P", filter=typing)
        def _(event: Any) -> None:
            # 分支条件：self.host.busy。
            if self.host.busy:
                # self.flash：执行flash，传入 文本 'Alt-P switches the model once it is do…, 2.0。
                self.flash("Alt-P switches the model once it is done (esc stops it)", 2.0)
            else:
                # self.left：左侧内容或剩余量；此处设为 self.buffer.text。
                self.left = self.buffer.text
                # self.app.exit：执行退出，传入 。
                self.app.exit(result=MODEL)

        # _：内部辅助操作；封装终端布局与输入控件中的这一处理环节。
        # 参数 event：当前事件。
        @kb.add("c-c")
        def _(event: Any) -> None:
            # 分支条件：self.finding。
            if self.finding:
                # self.end_find：执行结束查找，传入 。
                self.end_find()
            # 分支条件：self.host.busy。
            elif self.host.busy:
                # self.host.interrupt：执行interrupt，传入 。
                self.host.interrupt()
            # 分支条件：self.buffer.text。
            elif self.buffer.text:
                # self.clear_input：执行清空输入，传入 。
                self.clear_input()
            # 分支条件：由 time.time() - self.last_ctrl_c 计算得到的值 小于 1.5。
            elif time.time() - self.last_ctrl_c < 1.5:
                # self.app.exit：执行退出，传入 。
                self.app.exit(exception=EOFError())
            else:
                # self.last_ctrl_c：上次ctrlc；此处设为 读取当前时间戳：time。
                self.last_ctrl_c = time.time()
                # self.flash：执行flash，传入 文本 'Press Ctrl-C again to quit', 1.5。
                self.flash("Press Ctrl-C again to quit", 1.5)

        # _：内部辅助操作；封装终端布局与输入控件中的这一处理环节。
        # 参数 event：当前事件。
        @kb.add("c-d", filter=typing)
        def _(event: Any) -> None:
            # 分支条件：self.buffer.text。
            if self.buffer.text:
                # self.buffer.delete：执行删除，传入 1。
                self.buffer.delete(1)
            # 分支条件：self.host.busy 且 由 time.time() - self.last_ctrl_d 计算得到的值 大于 3.0。
            elif self.host.busy and time.time() - self.last_ctrl_d > 3.0:
                # said here, not in the conversation: it is about this key, not about the work
                # self.last_ctrl_d：上次ctrld；此处设为 读取当前时间戳：time。
                self.last_ctrl_d = time.time()
                # self.flash：执行flash，传入 文本 'The model is working: Esc stops the tu…, 3.0。
                self.flash("The model is working: Esc stops the turn; Ctrl-D again stops it and quits", 3.0)
            else:
                # self.app.exit：执行退出，传入 。
                self.app.exit(exception=EOFError())

        # _：内部辅助操作；封装终端布局与输入控件中的这一处理环节。
        # 参数 event：当前事件。
        @kb.add("?", filter=empty & typing & ~Condition(lambda: self.vim and not vi_insert()))
        def _(event: Any) -> None:
            # self.help：help；此处设为 self.help 不成立。
            self.help = not self.help
            # self.help_page：help页面；此处设为 0。
            self.help_page = 0

        # _：内部辅助操作；封装终端布局与输入控件中的这一处理环节。
        # 参数 event：当前事件。
        @kb.add("up", filter=helping)
        def _(event: Any) -> None:
            # self.help_page：help页面；此处设为 调用 max（0, 由 self.help_page - 1 计算得到的值） 得到的结果。
            self.help_page = max(0, self.help_page - 1)

        # _：内部辅助操作；封装终端布局与输入控件中的这一处理环节。
        # 参数 event：当前事件。
        @kb.add("down", filter=helping)
        def _(event: Any) -> None:
            # 更新 self.help_page：self.help_page += 1；在原有值上应用本次变化。
            self.help_page += 1

        # _：内部辅助操作；封装终端布局与输入控件中的这一处理环节。
        # 参数 event：当前事件。
        @kb.add("c-v", filter=typing)
        def _(event: Any) -> None:
            # token：当前认证令牌或协议标记；此处设为 调用 self.host.paste_image 得到的结果。
            token = self.host.paste_image()
            # 分支条件：token。
            if token:
                # self.buffer.insert_text：执行插入文本，传入 token。
                self.buffer.insert_text(token)

        # _：内部辅助操作；封装终端布局与输入控件中的这一处理环节。
        # 参数 event：当前事件。
        @kb.add("c-o")
        def _(event: Any) -> None:
            # self.host.expand_last：执行展开上次，传入 。
            self.host.expand_last()

        # _：内部辅助操作；封装终端布局与输入控件中的这一处理环节。
        # 参数 event：当前事件。
        @kb.add("c-l")
        def _(event: Any) -> None:
            # event.app.renderer.clear：清空已有状态，为下一阶段准备。
            event.app.renderer.clear()                  # whatever drew over the screen (a crash, another program)
            # event.app.invalidate：请求界面在下一个绘制周期重画。
            event.app.invalidate()

        # _：内部辅助操作；封装终端布局与输入控件中的这一处理环节。
        # 参数 event：当前事件。
        @kb.add("pageup")
        def _(event: Any) -> None:
            # 分支条件：self.help。
            if self.help:
                # self.help_page：help页面；此处设为 调用 max（0, 由 self.help_page - 1 计算得到的值） 得到的结果。
                self.help_page = max(0, self.help_page - 1)
            # 分支条件：self.log 不是同一对象 空值 None。
            elif self.log is not None:
                # self.log.scroll：执行scroll，传入 self.log.page。
                self.log.scroll(self.log.page)

        # _：内部辅助操作；封装终端布局与输入控件中的这一处理环节。
        # 参数 event：当前事件。
        @kb.add("pagedown")
        def _(event: Any) -> None:
            # 分支条件：self.help。
            if self.help:
                # 更新 self.help_page：self.help_page += 1；在原有值上应用本次变化。
                self.help_page += 1
            # 分支条件：self.log 不是同一对象 空值 None。
            elif self.log is not None:
                # self.log.scroll：执行scroll，传入 -self.log.page。
                self.log.scroll(-self.log.page)

        # _：内部辅助操作；封装终端布局与输入控件中的这一处理环节。
        # 参数 event：当前事件。
        @kb.add("end", filter=scrolled)
        @kb.add("c-end", filter=scrolled)
        def _(event: Any) -> None:
            # self.log.bottom：执行bottom，传入 。
            self.log.bottom()                           # type: ignore[union-attr]

        # _：内部辅助操作；封装终端布局与输入控件中的这一处理环节。
        # 参数 event：当前事件。
        @kb.add("escape", "up")
        @kb.add("c-up")
        def _(event: Any) -> None:
            # 分支条件：self.log 不是同一对象 空值 None 且 调用 self.log.to_mark（-1） 得到的结果 不成立。
            if self.log is not None and not self.log.to_mark(-1):
                # self.flash：执行flash，传入 文本 'No earlier message of yours', 1.5。
                self.flash("No earlier message of yours", 1.5)

        # _：内部辅助操作；封装终端布局与输入控件中的这一处理环节。
        # 参数 event：当前事件。
        @kb.add("escape", "down")
        @kb.add("c-down")
        def _(event: Any) -> None:
            # 分支条件：self.log 不是同一对象 空值 None。
            if self.log is not None:
                # self.log.to_mark：执行转为标记，传入 1。
                self.log.to_mark(1)

        # ---- Ctrl-F -------------------------------------------------------------------------------------------- #
        # _：内部辅助操作；封装终端布局与输入控件中的这一处理环节。
        # 参数 event：当前事件。
        @kb.add("c-f", filter=~finding)
        def _(event: Any) -> None:
            # self.start_find：执行开始查找，传入 。
            self.start_find()

        # _：内部辅助操作；封装终端布局与输入控件中的这一处理环节。
        # 参数 event：当前事件。
        @kb.add("c-f", filter=finding)
        @kb.add("enter", filter=finding)
        @kb.add("up", filter=finding)
        @kb.add("c-p", filter=finding)
        @kb.add("n", filter=moving)
        def _(event: Any) -> None:
            # self.finding：finding；此处设为 文本 'moving'。
            self.finding = "moving"                     # n and N move from here on, as in less
            # self.step_find：执行步长查找，传入 -1。
            self.step_find(-1)

        # _：内部辅助操作；封装终端布局与输入控件中的这一处理环节。
        # 参数 event：当前事件。
        @kb.add("down", filter=finding)
        @kb.add("c-n", filter=finding)
        @kb.add("N", filter=moving)
        def _(event: Any) -> None:
            # self.finding：finding；此处设为 文本 'moving'。
            self.finding = "moving"
            # self.step_find：执行步长查找，传入 1。
            self.step_find(1)

        # _：内部辅助操作；封装终端布局与输入控件中的这一处理环节。
        # 参数 event：当前事件。
        @kb.add("escape", filter=finding, eager=True)
        def _(event: Any) -> None:
            # self.end_find：执行结束查找，传入 。
            self.end_find()

        # _：内部辅助操作；封装终端布局与输入控件中的这一处理环节。
        # 参数 event：当前事件。
        @kb.add(Keys.BracketedPaste)
        def _(event: Any) -> None:
            # 分支条件：self.finding。
            if self.finding:
                # self.find.insert_text：执行插入文本，传入 替换匹配片段：event.data（文本 '\n', 文本 ' '）。
                self.find.insert_text(event.data.replace("\n", " "))
                # 将 空值 返回给调用方；本函数到此结束。
                return
            # self.buffer.insert_text：执行插入文本，传入 调用 self.host.on_paste（替换匹配片段：event.data.replace('\r\n', '\n')（文本…。
            self.buffer.insert_text(self.host.on_paste(event.data.replace("\r\n", "\n").replace("\r", "\n")))

        # 将 kb 返回给调用方；本函数到此结束。
        return kb

    # ---- layout ------------------------------------------------------------------------------------------------ #
    # _layout：组合日志、输入和页脚控件，让底部输入与滚动输出各自拥有布局空间。
    def _layout(self) -> HSplit:
        # busy：busy；此处设为 调用 Condition（延后调用的匿名函数） 得到的结果。
        busy = Condition(lambda: self.host.busy)
        # staging：staging；此处设为 调用 Condition（延后调用的匿名函数） 得到的结果。
        staging = Condition(lambda: self.slam is not None)

        # prefix：前缀；封装终端布局与输入控件中的这一处理环节。
        # 参数 line：当前一行文本。
        # 参数 wrap：包装。
        def prefix(line: int, wrap: int) -> Fragments:
            # 分支条件：line 等于 0 且 wrap 等于 0。
            if line == 0 and wrap == 0:                 # in shell mode the typed ! is the mark (ShellMark)
                # 将 按 调用 self.shell_mode 得到的结果 选择两个候选值之一 返回给调用方；本函数到此结束。
                return [] if self.shell_mode() else [("class:accent.bold", "› ")]
            # 将 包含 1 项的列表 返回给调用方；本函数到此结束。
            return [("", "  ")]

        # placeholder：placeholder；封装终端布局与输入控件中的这一处理环节。
        def placeholder() -> Fragments:
            # 分支条件：self.host.busy。
            if self.host.busy:
                # 将 包含 1 项的列表 返回给调用方；本函数到此结束。
                return [("class:placeholder", "Write to the model; it reads this before its next step")]
            # 将 包含 1 项的列表 返回给调用方；本函数到此结束。
            return [("class:placeholder", "Ask anything · / commands · @ files")]

        # control：control；此处设为 调用 BufferControl 得到的结果。
        control = BufferControl(buffer=self.buffer, input_processors=[ConditionalProcessor(
            AfterInput(placeholder), filter=Condition(lambda: not self.buffer.text)), ShellMark()])
        # self.input_window：输入窗口；此处设为 调用 Window（control） 得到的结果。
        self.input_window = Window(control, height=Dimension(min=1, max=12), wrap_lines=True,
                                   get_line_prefix=prefix, dont_extend_height=True)
        # self.find_window：查找窗口；此处设为 调用 Window（调用 BufferControl 得到的结果） 得到的结果。
        # 回调参数 line：当前一行文本；调用匿名函数时才传入。
        # 回调参数 wrap：包装；调用匿名函数时才传入。
        self.find_window = Window(BufferControl(buffer=self.find), height=1,
                                  get_line_prefix=lambda line, wrap: [("class:accent.bold", "⌕ "),
                                                                      ("class:dim", "search: ")])
        # finding：finding；此处设为 调用 Condition（延后调用的匿名函数） 得到的结果。
        finding = Condition(lambda: self.finding is not None)
        # rule：rule；此处设为 延后调用的匿名函数。
        rule = lambda: "class:rule.shell" if self.shell_mode() else "class:rule"     # noqa: E731
        # 将 调用 HSplit（包含 10 项的列表） 得到的结果 返回给调用方；本函数到此结束。
        return HSplit([
            Window(FormattedTextControl(lambda: [("class:rule", " ┆")] if self.host.busy else []), height=1),
            ConditionalContainer(HSplit([Window(FormattedTextControl(self.host.activity), dont_extend_height=True,
                                                wrap_lines=False),
                                         Window(height=1)]), filter=busy & ~staging),
            ConditionalContainer(Window(FormattedTextControl(self._stage), height=meter.STAGE_ROWS), filter=staging),
            Window(char="─", height=1, style=rule),
            ConditionalContainer(self.input_window, filter=~finding),
            ConditionalContainer(self.find_window, filter=finding),
            Window(char="─", height=1, style=rule),
            ConditionalContainer(Window(FormattedTextControl(self._menu), dont_extend_height=True),
                                 filter=Condition(self.menu_visible)),
            ConditionalContainer(Window(FormattedTextControl(self._help), dont_extend_height=True),
                                 filter=Condition(lambda: self.help and not self.menu_visible())),
            ConditionalContainer(Window(FormattedTextControl(self._footer), height=1),
                                 filter=Condition(lambda: not self.menu_visible() and not self.help)),
        ])

    # _width：宽度；封装终端布局与输入控件中的这一处理环节。
    def _width(self) -> int:
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # 将 self.app.output.get_size().columns 返回给调用方；本函数到此结束。
            return self.app.output.get_size().columns
        # 捕获 Exception，在此执行对应的处理策略。
        except Exception:  # noqa: BLE001
            # 将 80 返回给调用方；本函数到此结束。
            return 80

    # _menu：menu；封装终端布局与输入控件中的这一处理环节。
    def _menu(self) -> Fragments:
        """The commands or files that match what is typed: the row Enter takes is marked and in the accent."""
        # 分支条件：self.menu 不成立。
        if not self.menu:
            # 将 空列表 返回给调用方；本函数到此结束。
            return []
        # start：起始位置或起始状态；此处设为 调用 max（0, 调用 min（由 self.menu_at - MENU_ROWS // 2 计算得到的…） 得到的结果。
        start = max(0, min(self.menu_at - MENU_ROWS // 2, len(self.menu) - MENU_ROWS))
        # rows：行记录或屏幕行数；此处设为 self.menu 中 start:start + MENU_ROWS 对应的部分。
        rows = self.menu[start:start + MENU_ROWS]
        # width：可用显示宽度；此处设为 调用 self._width 得到的结果。
        width = self._width()
        # as wide as the longest label of the whole list, so the descriptions do not shift while it scrolls
        # label_w：标签w；此处设为 调用 min（由 max((get_cwidth(r[1]) for r in self.menu)) + …） 得到的结果。
        # 推导式变量 r：从 self.menu 逐项取得；仅在本推导式中使用。
        label_w = min(max(get_cwidth(r[1]) for r in self.menu) + 3, 40, max(width - 4, 10))
        # out：逐步构建的输出；此处设为 空列表。
        out: Fragments = []
        # 遍历 同时取得序号和元素（rows, start）；逐项处理以保留条目之间的对应关系。
        # 循环变量 i：当前遍历位置。
        # 循环变量 _：内部辅助操作。
        # 循环变量 label：用于显示的简短标签。
        # 循环变量 desc：desc。
        for i, (_, label, desc) in enumerate(rows, start):
            # sel：选中项；此处设为 i 等于 self.menu_at。
            sel = i == self.menu_at
            # out.append：追加到集合，留给后续步骤处理。
            out.append(("class:suggest.mark", " ❯ ") if sel else ("", "   "))
            # out.append：追加到集合，留给后续步骤处理。
            out.append(("class:suggest.selected" if sel else "class:suggest", pad(fit(label, label_w - 1), label_w)))
            # 分支条件：desc 且 由 width - label_w - 4 计算得到的值 不小于 12。
            if desc and width - label_w - 4 >= 12:
                # out.append：追加到集合，留给后续步骤处理。
                out.append(("class:suggest.desc.selected" if sel else "class:suggest.desc",
                            fit(desc, width - label_w - 4)))
            # out.append：追加到集合，留给后续步骤处理。
            out.append(("", "\n"))
        # 分支条件：计算长度（self.menu） 大于 MENU_ROWS。
        if len(self.menu) > MENU_ROWS:
            # 将 由 out + [('class:dim', f' {self.menu_at + 1} of {len(self.menu)… 计算得到的值 返回给调用方；本函数到此结束。
            return out + [("class:dim", f"   {self.menu_at + 1} of {len(self.menu)} · ↑↓ for more")]
        # 将 out 中 :-1 对应的部分 返回给调用方；本函数到此结束。
        return out[:-1]

    # _help：help；封装终端布局与输入控件中的这一处理环节。
    def _help(self) -> Fragments:
        """The shortcuts in as many columns as fit, each key in its own column so the eye can run down them."""
        # width：可用显示宽度；此处设为 调用 self._width 得到的结果。
        width = self._width()
        # key_w：键w；此处设为 由 max((get_cwidth(k) for k, _ in SHORTCUTS)) + 1 计算得到的值。
        # 推导式变量 k：从 SHORTCUTS 逐项取得；仅在本推导式中使用。
        # 推导式变量 _：从 SHORTCUTS 逐项取得；仅在本推导式中使用。
        key_w = max(get_cwidth(k) for k, _ in SHORTCUTS) + 1
        # what_w：处理内容w；此处设为 由 max((get_cwidth(w) for _, w in SHORTCUTS)) + 1 计算得到的值。
        # 推导式变量 _：从 SHORTCUTS 逐项取得；仅在本推导式中使用。
        # 推导式变量 w：从 SHORTCUTS 逐项取得；仅在本推导式中使用。
        what_w = max(get_cwidth(w) for _, w in SHORTCUTS) + 1
        # cols：终端列数；此处设为 调用 max（1, 调用 min（3, 由 (width - 1) // (2 + key_w + what…） 得到的结果。
        cols = max(1, min(3, (width - 1) // (2 + key_w + what_w)))
        # rows：行记录或屏幕行数；此处设为 -(-len(SHORTCUTS) // cols)。
        rows = -(-len(SHORTCUTS) // cols)
        # lines：文本行集合；此处设为 空列表。
        lines: list[Fragments] = []
        # 遍历 生成整数遍历范围（rows）；逐项处理以保留条目之间的对应关系。
        # 循环变量 r：当前记录或红色通道。
        for r in range(rows):                                   # filled down the columns: related keys stay together
            # line：当前一行文本；此处设为 空列表。
            line: Fragments = []
            # 遍历 生成整数遍历范围（cols）；逐项处理以保留条目之间的对应关系。
            # 循环变量 c：当前字符或组件。
            for c in range(cols):
                # i：当前遍历位置；此处设为 由 c * rows + r 计算得到的值。
                i = c * rows + r
                # 分支条件：i 小于 计算长度（SHORTCUTS）。
                if i < len(SHORTCUTS):
                    # key：查找键；此处设为 SHORTCUTS 中 i 对应的部分。
                    # what：处理内容；此处设为 SHORTCUTS 中 i 对应的部分。
                    key, what = SHORTCUTS[i]
                    # 更新 line：line += [('class:key', ' ' + pad(key, key_w)), ('class:dim', …；在原有值上应用本次变化。
                    line += [("class:key", "  " + pad(key, key_w)), ("class:dim", pad(what, what_w))]
            # lines.append：追加到集合，留给后续步骤处理。
            lines.append(line)
        # available：可用；此处设为 调用 max（2, 由 _rows(self.app) - 5 - (2 if self.host.busy…） 得到的结果。
        available = max(2, _rows(self.app) - 5 - (2 if self.host.busy else 0))
        # paged：paged；此处设为 计算长度（lines） 大于 available。
        paged = len(lines) > available
        # count：已处理数量；此处设为 按 paged 选择两个候选值之一。
        count = available - 1 if paged else available
        # pages：pages；此处设为 调用 max（1, 由 (len(lines) + count - 1) // count 计算得到的值） 得到的结果。
        pages = max(1, (len(lines) + count - 1) // count)
        # self.help_page：help页面；此处设为 调用 min（self.help_page, 由 pages - 1 计算得到的值） 得到的结果。
        self.help_page = min(self.help_page, pages - 1)
        # shown：最终展示内容；此处设为 lines 中 self.help_page * count:(self.help_page + 1) * count 对应的部分。
        shown = lines[self.help_page * count:(self.help_page + 1) * count]
        # out：逐步构建的输出；此处设为 空列表。
        out: Fragments = []
        # 遍历 shown；逐项处理以保留条目之间的对应关系。
        for line in shown:
            # 更新 out：out += line + [('', '\n')]；在原有值上应用本次变化。
            out += line + [("", "\n")]
        # 分支条件：paged。
        if paged:
            # out.append：追加到集合，留给后续步骤处理。
            out.append(("class:dim", f" {self.help_page + 1}/{pages} · ↑↓ more · esc close"))
        # 分支条件：out。
        elif out:
            # out.pop：取出并移除已处理的成员。
            out.pop()
        # 将 out 返回给调用方；本函数到此结束。
        return out

    # _hints：hints；封装终端布局与输入控件中的这一处理环节。
    def _hints(self) -> Fragments:
        # 分支条件：self.finding。
        if self.finding:
            # which：目标类型；此处设为 self.found。
            # count：已处理数量；此处设为 self.found。
            which, count = self.found
            # got：已取得；此处设为 按 self.find.text 选择两个候选值之一。
            got = (f"{which} of {count}" if count else "no match") if self.find.text else "type to search"
            # 将 包含 2 项的列表 返回给调用方；本函数到此结束。
            return [("class:accent", got), ("class:dim", " · enter/n older · N newer · esc close")]
        # 分支条件：self.vim 且 self.app.vi_state.input_mode 不等于 InputMode.INSERT。
        if self.vim and self.app.vi_state.input_mode != InputMode.INSERT:
            # 将 包含 2 项的列表 返回给调用方；本函数到此结束。
            return [("class:accent", "-- NORMAL --"), ("class:dim", " · i or a to type")]
        # 分支条件：调用 self.shell_mode 得到的结果。
        if self.shell_mode():
            # 将 包含 2 项的列表 返回给调用方；本函数到此结束。
            return [("class:prompt.shell", "! shell"),
                    ("class:dim", " · the model sees the output · !! keeps it private")]
        # 分支条件：self.host.busy。
        if self.host.busy:
            # 将 包含 1 项的列表 返回给调用方；本函数到此结束。
            return [("class:dim", "enter queues a message")]
        # 将 包含 1 项的列表 返回给调用方；本函数到此结束。
        return [("class:dim", "? for shortcuts")]

    # _footer：页脚；封装终端布局与输入控件中的这一处理环节。
    def _footer(self) -> Fragments:
        """The model and a hint on the left; context and cost on the right. A row too short for all of it first
        shortens the bar, then gives things up in this order: the bar (a percentage stays), the cost, the hint, the
        rest of the right side. Something just said (a flash) takes the hint's place and is never given up. While a
        slam plays the bar is up on the stage, so its place here stays empty."""
        # width：可用显示宽度；此处设为 调用 self._width 得到的结果。
        width = self._width()
        # model：模型标识；此处设为 调用 self.host.footer_parts 得到的结果。
        # level：级别；此处设为 调用 self.host.footer_parts 得到的结果。
        # tail：保留的尾部；此处设为 调用 self.host.footer_parts 得到的结果。
        model, level, tail = self.host.footer_parts()
        # flash：flash；此处设为 读取当前时间戳：time 小于 self.flash_until。
        flash = time.time() < self.flash_until
        # hint：用户提示；此处设为 按 flash 且 self.finding 不成立 选择两个候选值之一。
        hint: Fragments = [("class:flash", self.flash_text)] if flash and not self.finding else self._hints()
        # 更新 flash，采用 flash 或 转换成真假值（self.finding）。
        flash = flash or bool(self.finding)                 # the search's count is never given up either
        # pieces：pieces；此处设为 遍历并筛选后生成 t。
        # 推导式变量 t：从 tail.split(' · ') 逐项取得；仅在本推导式中使用。
        pieces = [t for t in tail.split(" · ") if t]
        # cost：本次计算的费用；此处设为 遍历并筛选后生成 t。
        # 推导式变量 t：从 pieces 逐项取得；仅在本推导式中使用。
        cost = [t for t in pieces if "$" in t]
        # box：容器；此处设为 遍历并筛选后生成 t。
        # 推导式变量 t：从 pieces 逐项取得；仅在本推导式中使用。
        box = [t for t in pieces if "$" not in t]
        # size：当前大小；此处设为 延后调用的匿名函数。
        # 回调参数 frags：带样式的文本片段；调用匿名函数时才传入。
        # 推导式变量 _：从 frags 逐项取得；仅在本推导式中使用。
        # 推导式变量 t：从 frags 逐项取得；仅在本推导式中使用。
        size = lambda frags: sum(get_cwidth(t) for _, t in frags)            # noqa: E731
        # nominal：nominal；此处设为 按 level 不是同一对象 空值 None 选择两个候选值之一。
        nominal = meter.bar_width(width, self.bar_kind) if level is not None else 0

        # build：构建；封装终端布局与输入控件中的这一处理环节。
        # 参数 n：数量或长度。
        # 参数 with_cost：附带费用。
        # 参数 with_hint：附带提示。
        # 参数 with_box：附带容器。
        def build(n: int, with_cost: bool, with_hint: bool, with_box: bool) -> tuple[Fragments, Fragments, int, str]:
            # label：用于显示的简短标签；此处设为 按 n 选择两个候选值之一。
            label = "context " if n else f"{round(level * 100)}% context" if level is not None else ""
            # right：右侧内容；此处设为 按 label 选择两个候选值之一。
            right: Fragments = [("class:dim", label)] if label else []
            # 分支条件：n。
            if n:
                # cells：终端显示单元；此处设为 调用 meter.footer（level 或 0.0, n） 得到的结果。
                cells = meter.footer(level or 0.0, n, self.host.palette, self.bar_kind)
                # 更新 right：right += [('', ' ' * len(cells))] if self.slam else [(c.style…；在原有值上应用本次变化。
                # 推导式变量 c：从 cells 逐项取得；仅在本推导式中使用。
                right += [("", " " * len(cells))] if self.slam else [(c.style(), c.ch) for c in cells]
            # 遍历 由 (cost if with_cost else []) + (box if with_box else []) 计算得到的值；逐项处理以保留条目之间的对应关系。
            # 循环变量 text：当前文本。
            for text in (cost if with_cost else []) + (box if with_box else []):
                # right.append：追加到集合，留给后续步骤处理。
                right.append(("class:dim", ("   " if right else "") + text))
            # right.append：追加到集合，留给后续步骤处理。
            right.append(("", "  "))
            # left：左侧内容或剩余量；此处设为 由 [('class:dim', ' ' + model)] + ([('', ' ')] + hint if with_hi… 计算得到的值。
            left: Fragments = [("class:dim", "  " + model)] + ([("", "   ")] + hint if with_hint else [])
            # 将 包含 4 项的元组 返回给调用方；本函数到此结束。
            return left, right, n, label

        # 遍历 包含 5 项的元组；逐项处理以保留条目之间的对应关系。
        # 循环变量 bar：进度条。
        # 循环变量 with_cost：附带费用。
        # 循环变量 with_hint：附带提示。
        # 循环变量 with_box：附带容器。
        for bar, with_cost, with_hint, with_box in ((True, True, True, True), (False, True, True, True),
                                                    (False, False, True, True), (False, False, flash, True),
                                                    (False, False, flash, False)):
            # left：左侧内容或剩余量；此处设为 调用 build（按 bar 选择两个候选值之一, with_cost） 得到的结果。
            # right：右侧内容；此处设为 调用 build（按 bar 选择两个候选值之一, with_cost） 得到的结果。
            # n：数量或长度；此处设为 调用 build（按 bar 选择两个候选值之一, with_cost） 得到的结果。
            # label：用于显示的简短标签；此处设为 调用 build（按 bar 选择两个候选值之一, with_cost） 得到的结果。
            left, right, n, label = build(nominal if bar else 0, with_cost, with_hint, with_box)
            # over：over；此处设为 由 size(left) + size(right) + 2 - width 计算得到的值。
            over = size(left) + size(right) + 2 - width
            # 分支条件：over 大于 0 且 由 n - over 计算得到的值 不小于 BAR_MIN。
            if over > 0 and n - over >= BAR_MIN:
                # 更新 left, right, n, label，采用 调用 build（由 n - over 计算得到的值, with_cost） 得到的结果。
                left, right, n, label = build(n - over, with_cost, with_hint, with_box)
                # 更新 over，采用 0。
                over = 0
            # 分支条件：over 不大于 0。
            if over <= 0:
                # 结束当前循环，转到循环后面的处理。
                break
        else:                                                   # narrower still: what was just said, or the model
            # 更新 left, right，采用 包含 2 项的元组。
            left, right = ([("", "  ")] + hint if flash else [("class:dim", "  " + fit(model, max(width - 4, 1)))]), []
        # self.bar_origin：进度条来源；此处设为 包含 2 项的元组。
        self.bar_origin = (max(0, width - size(right)) + get_cwidth(label), n or 12)
        # 将 由 left + [('', ' ' * max(0, width - size(left) - size(right)))]… 计算得到的值 返回给调用方；本函数到此结束。
        return left + [("", " " * max(0, width - size(left) - size(right)))] + right

    # _stage：阶段；封装终端布局与输入控件中的这一处理环节。
    def _stage(self) -> Fragments:
        # 分支条件：self.slam 不成立。
        if not self.slam:
            # 将 空列表 返回给调用方；本函数到此结束。
            return []
        # rows：行记录或屏幕行数；此处设为 调用 meter.stage（self.slam, 调用 self._width 得到的结果） 得到的结果。
        rows = meter.stage(self.slam, self._width(), self.host.palette, self.bar_origin, kind=self.bar_kind)
        # out：逐步构建的输出；此处设为 空列表。
        out: Fragments = []
        # 遍历 同时取得序号和元素（rows）；逐项处理以保留条目之间的对应关系。
        # 循环变量 i：当前遍历位置。
        # 循环变量 row：当前行。
        for i, row in enumerate(rows):
            # 分支条件：i。
            if i:
                # out.append：追加到集合，留给后续步骤处理。
                out.append(("", "\n"))
            # 更新 out：out += [(c.style(), c.ch) for c in row]；在原有值上应用本次变化。
            # 推导式变量 c：从 row 逐项取得；仅在本推导式中使用。
            out += [(c.style(), c.ch) for c in row]
        # 将 out 返回给调用方；本函数到此结束。
        return out


# ---- pickers ---------------------------------------------------------------------------------------------------- #
# PICKER_ROWS：选择器行常量，集中定义以保持各处使用一致；此处设为 10。
PICKER_ROWS = 10
# PICKER_SHORT：选择器简短常量，集中定义以保持各处使用一致；此处设为 6。
PICKER_SHORT = 6                                      # rows: a list this short is shown whole, wrapped if need be
# PICKER_LABEL：选择器标签常量，集中定义以保持各处使用一致；此处设为 36。
PICKER_LABEL = 36                                     # cells: beside labels longer than this, details drift too far


# wrap：包装；封装终端布局与输入控件中的这一处理环节。
# 参数 text：当前文本。
# 参数 width：可用显示宽度。
def wrap(text: str, width: int) -> list[str]:
    """*text* in lines of at most *width* cells, broken at spaces where there are some: a command the person is
    asked about has to be readable to its end, however narrow the window."""
    # lines：文本行集合；此处设为 空列表。
    # line：当前一行文本；此处设为 文本 ''。
    lines, line = [], ""
    # 遍历 按分隔符拆分文本：text（文本 ' '）；逐项处理以保留条目之间的对应关系。
    # 循环变量 word：当前单词。
    for word in text.split(" "):
        # 循环条件：调用 get_cwidth（word） 得到的结果 大于 width；退出由条件变化、break 或返回控制。
        while get_cwidth(word) > width:                      # a word longer than the line is cut where the line ends
            # room：可用空间；此处设为 由 width - get_cwidth(line) - (1 if line else 0) 计算得到的值。
            room = width - get_cwidth(line) - (1 if line else 0)
            # head：保留的头部；此处设为 按 room 大于 0 选择两个候选值之一。
            head = cells(word, 0, room) if room > 0 else ""
            # lines.append：追加到集合，留给后续步骤处理。
            lines.append((line + " " if line and head else line) + head)
            # 更新 line, word，采用 包含 2 项的元组。
            line, word = "", word[len(head):]
        # 分支条件：line 且 由 get_cwidth(line) + 1 + get_cwidth(word) 计算得到的值 大于 width。
        if line and get_cwidth(line) + 1 + get_cwidth(word) > width:
            # lines.append：追加到集合，留给后续步骤处理。
            lines.append(line)
            # 更新 line，采用 word。
            line = word
        else:
            # 更新 line，采用 按 line 选择两个候选值之一。
            line = f"{line} {word}" if line else word
    # 将 按 line 或 lines 不成立 选择两个候选值之一 返回给调用方；本函数到此结束。
    return lines + [line] if line or not lines else lines


# picker_body：选择器正文；封装终端布局与输入控件中的这一处理环节。
# 参数 title：界面标题。
# 参数 rows：行记录或屏幕行数。
# 参数 shown：最终展示内容。
# 参数 at：当前处理位置或索引。
# 参数 width：可用显示宽度。
# 参数 subtitle：副标题。
# 参数 hint：用户提示。
# 参数 height：显示高度。
def picker_body(title: str, rows: list[tuple[str, str]], shown: list[int], at: int, width: int, *,
                subtitle: str = "", hint: str = "", height: int | None = None) -> Fragments:
    """What a picker draws: the question, what it is about, the rows (the chosen one marked, in the accent, on a
    band) and the keys. A short list is read whole: its labels wrap, and details that do not fit beside them (or
    would sit far from a short label) go under them. A long list keeps a row each and cuts what does not fit.
    Widths are in terminal cells, so rows with CJK or emoji in them line up with the rest."""
    # out：逐步构建的输出；此处设为 包含 1 项的列表。
    out: Fragments = [("class:title", f" {fit(title, max(width - 2, 8))}\n")]
    # 遍历 按换行拆分文本：subtitle；逐项处理以保留条目之间的对应关系。
    # 循环变量 para：para。
    for para in subtitle.splitlines():
        # 遍历 调用 wrap（移除首尾指定字符：para, 调用 max（由 width - 2 计算得到的值, 8） 得到…） 得到的结果；逐项处理以保留条目之间的对应关系。
        # 循环变量 line：当前一行文本。
        for line in wrap(para.strip(), max(width - 2, 8)):
            # out.append：追加到集合，留给后续步骤处理。
            out.append(("class:dim", f" {line}\n"))
    # out.append：追加到集合，留给后续步骤处理。
    out.append(("", "\n"))
    # 分支条件：shown 不成立。
    if not shown:
        # out.append：追加到集合，留给后续步骤处理。
        out.append(("class:dim", "   nothing matches\n"))
    # pos：位置；此处设为 按 at 属于 shown 选择两个候选值之一。
    pos = shown.index(at) if at in shown else 0
    # start：起始位置或起始状态；此处设为 调用 max（0, 调用 min（由 pos - PICKER_ROWS // 2 计算得到的值, 由 le…） 得到的结果。
    start = max(0, min(pos - PICKER_ROWS // 2, len(shown) - PICKER_ROWS))
    # room：可用空间；此处设为 调用 max（由 width - 4 计算得到的值, 12） 得到的结果。
    room = max(width - 4, 12)                                 # after the mark, and a cell free at the right edge
    # label_max：标签最大；此处设为 调用 max（遍历并筛选后生成 get_cwidth(rows[i][0]) 或 包含 1 项的列表） 得到的结果。
    # 推导式变量 i：从 shown 逐项取得；仅在本推导式中使用。
    label_max = max([get_cwidth(rows[i][0]) for i in shown] or [0])
    # detail_max：详情最大；此处设为 调用 max（遍历并筛选后生成 get_cwidth(rows[i][1]) 或 包含 1 项的列表） 得到的结果。
    # 推导式变量 i：从 shown 逐项取得；仅在本推导式中使用。
    detail_max = max([get_cwidth(rows[i][1]) for i in shown] or [0])
    # short：简短；此处设为 计算长度（rows） 不大于 PICKER_SHORT。
    short = len(rows) <= PICKER_SHORT
    # stacked：stacked；此处设为 转换成真假值（detail_max） 且 short 且 （label_max + 2 + detail_max 大于 room 或 label_max …。
    stacked = bool(detail_max) and short and (label_max + 2 + detail_max > room or label_max > PICKER_LABEL)
    # label_w：标签w；此处设为 调用 min（label_max, 按 stacked 或 not detail_max 选择两个候选值之一） 得到的结果。
    label_w = min(label_max, room if stacked or not detail_max else max(room - 14, 10))
    # detail_w：详情w；此处设为 按 stacked 选择两个候选值之一。
    detail_w = 0 if stacked else max(min(detail_max, room - label_w - 2), 0)
    # 遍历 shown 中 start:start + PICKER_ROWS 对应的部分；逐项处理以保留条目之间的对应关系。
    # 循环变量 i：当前遍历位置。
    for i in shown[start:start + PICKER_ROWS]:
        # sel：选中项；此处设为 i 等于 at。
        sel = i == at
        # label：用于显示的简短标签；此处设为 rows 中 i 对应的部分。
        # detail：详细信息；此处设为 rows 中 i 对应的部分。
        label, detail = rows[i]
        # band：band；此处设为 按 sel 选择两个候选值之一。
        band = " class:band" if sel else ""
        # desc：desc；此处设为 由 ('class:suggest.desc.selected' if sel else 'class:suggest.des… 计算得到的值。
        desc = ("class:suggest.desc.selected" if sel else "class:suggest.desc") + band
        # first：首项或首次处理标记；此处设为 按 short 选择两个候选值之一。
        # more：其余；此处设为 按 short 选择两个候选值之一。
        first, *more = wrap(label, label_w) if short else [fit(label, label_w)]
        # 更新 line，采用 包含 2 项的列表。
        line: Fragments = [("class:suggest.mark" + band, " ❯ ") if sel else ("", "   "),
                           (("class:suggest.selected" if sel else "class:suggest") + band, pad(first, label_w))]
        # 分支条件：detail_w。
        if detail_w:
            # line.append：追加到集合，留给后续步骤处理。
            line.append((desc, "  " + pad(fit(detail, detail_w), detail_w)))
        # used：已消耗的额度；此处设为 调用 sum（遍历并筛选后生成 get_cwidth(t)） 得到的结果。
        # 推导式变量 _：从 line 逐项取得；仅在本推导式中使用。
        # 推导式变量 t：从 line 逐项取得；仅在本推导式中使用。
        used = sum(get_cwidth(t) for _, t in line)
        # 更新 out：out += line + [(band.strip(), ' ' * max(width - used, 0) if s…；在原有值上应用本次变化。
        out += line + [(band.strip(), " " * max(width - used, 0) if sel else ""), ("", "\n")]
        # 遍历 more；逐项处理以保留条目之间的对应关系。
        # 循环变量 extra：附加。
        for extra in more:
            # 更新 out：out += [(('class:suggest.selected' if sel else 'class:suggest…；在原有值上应用本次变化。
            out += [(("class:suggest.selected" if sel else "class:suggest") + band,
                     pad("   " + extra, width if sel else 0)), ("", "\n")]
        # 分支条件：stacked 且 detail。
        if stacked and detail:
            # 遍历 调用 wrap（detail, 由 room - 2 计算得到的值） 得到的结果；逐项处理以保留条目之间的对应关系。
            for extra in wrap(detail, room - 2):
                # 更新 out：out += [(desc, pad(' ' + extra, width if sel else 0)), ('', '…；在原有值上应用本次变化。
                out += [(desc, pad("     " + extra, width if sel else 0)), ("", "\n")]
    # 分支条件：计算长度（shown） 大于 PICKER_ROWS。
    if len(shown) > PICKER_ROWS:
        # out.append：追加到集合，留给后续步骤处理。
        out.append(("class:dim", f"   {pos + 1} of {len(shown)}\n"))
    # out.append：追加到集合，留给后续步骤处理。
    out.append(("class:dim", "\n " + fit(hint, max(width - 2, 8))))
    # 分支条件：height 不是同一对象 空值 None 且 由 sum((text.count('\n') for _, text in out)) + 1 计算得到的值 大于 height。
    # 推导式变量 _：从 out 逐项取得；仅在本推导式中使用。
    # 推导式变量 text：从 out 逐项取得；仅在本推导式中使用。
    if height is not None and sum(text.count("\n") for _, text in out) + 1 > height:
        # A compact page keeps the selected choice and cancel key visible even in a split terminal.
        # 更新 out，采用 包含 1 项的列表。
        out = [("class:title", f" {fit(title, max(width - 2, 1))}\n")]
        # 分支条件：subtitle 且 height 不小于 6。
        if subtitle and height >= 6:
            # out.append：追加到集合，留给后续步骤处理。
            out.append(("class:dim", " " + fit(" ".join(subtitle.split()), max(width - 2, 1)) + "\n"))
        # count：已处理数量；此处设为 调用 max（1, 由 height - len(out) - 2 计算得到的值） 得到的结果。
        count = max(1, height - len(out) - 2)
        # 更新 start，采用 调用 max（0, 调用 min（由 pos - count // 2 计算得到的值, 由 len(show…） 得到的结果。
        start = max(0, min(pos - count // 2, len(shown) - count))
        # 遍历 shown 中 start:start + count 对应的部分；逐项处理以保留条目之间的对应关系。
        for i in shown[start:start + count]:
            # selected：已选；此处设为 i 等于 at。
            selected = i == at
            # 更新 out：out += [('class:suggest.mark' if selected else '', ' ❯ ' if s…；在原有值上应用本次变化。
            out += [("class:suggest.mark" if selected else "", " ❯ " if selected else "   "),
                    ("class:suggest.selected" if selected else "class:suggest",
                     fit(rows[i][0], max(width - 4, 1))), ("", "\n")]
        # 分支条件：shown 不成立。
        if not shown:
            # out.append：追加到集合，留给后续步骤处理。
            out.append(("class:dim", "   nothing matches\n"))
        # out.append：追加到集合，留给后续步骤处理。
        out.append(("class:dim", f" {pos + 1 if shown else 0} of {len(shown)}\n"))
        # out.append：追加到集合，留给后续步骤处理。
        out.append(("class:dim", " " + fit(hint, max(width - 2, 1))))
    # 将 out 返回给调用方；本函数到此结束。
    return out


# _modal：modal；封装终端布局与输入控件中的这一处理环节。
# 参数 parts：拆分后的内容片段。
# 参数 kb：按键绑定。
# 参数 style：样式定义。
# 参数 input：输入。
# 参数 output：输出内容。
# 参数 log：日志。
# 参数 focus：focus。
# 参数 refresh：刷新。
def _modal(parts: list[Any], kb: KeyBindings, *, style: Any, input: Any, output: Any, log: ScreenLog | None,
           focus: Any = None, refresh: float | None = None) -> Application[Any]:
    """One question on the screen in place of the input: under the log on the full screen, else where the input was."""
    # _：内部辅助操作；封装终端布局与输入控件中的这一处理环节。
    # 参数 event：当前事件。
    @kb.add("c-l")
    def _(event: Any) -> None:
        # event.app.renderer.clear：清空已有状态，为下一阶段准备。
        event.app.renderer.clear()

    # app：终端或网页应用实例；此处设为 调用 Application 得到的结果。
    app: Application[Any] = Application(
        layout=Layout(HSplit(parts if log is None else [log.window(), Window(height=1), *parts]),
                      focused_element=focus),
        key_bindings=kb, style=style, erase_when_done=log is None, full_screen=log is not None,
        mouse_support=Condition(lambda: log is not None and mouse_capture[0]), refresh_interval=refresh,
        input=input, output=output)
    # 分支条件：log 不是同一对象 空值 None。
    if log is not None:
        # hold_screen：执行hold屏幕，传入 app。
        hold_screen(app)
    # 更新 app.ttimeoutlen，写入 0.05。
    app.ttimeoutlen = 0.05
    # 将 app 返回给调用方；本函数到此结束。
    return app


# _columns：列；封装终端布局与输入控件中的这一处理环节。
# 参数 app：终端或网页应用实例。
def _columns(app: Application[Any]) -> int:
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # 将 app.output.get_size().columns 返回给调用方；本函数到此结束。
        return app.output.get_size().columns
    # 捕获 Exception，在此执行对应的处理策略。
    except Exception:  # noqa: BLE001
        # 将 80 返回给调用方；本函数到此结束。
        return 80


# select：选择；封装终端布局与输入控件中的这一处理环节。
# 参数 title：界面标题。
# 参数 rows：行记录或屏幕行数。
# 参数 style：样式定义。
# 参数 subtitle：副标题。
# 参数 initial：initial。
# 参数 filterable：filterable。
# 参数 input：输入。
# 参数 output：输出内容。
# 参数 log：日志。
# 参数 typed：typed。
# 参数 actions：操作。
# 参数 keys：键集合。
def select(title: str, rows: list[tuple[str, str]], *, style: Any, subtitle: str = "", initial: int = 0,
           filterable: bool = True, input: Any = None, output: Any = None, log: ScreenLog | None = None,
           typed: tuple[str, str] | None = None, actions: dict[str, str] | None = None, keys: str = "") -> Any:
    """An arrow-key list: ↑/↓ move, Enter picks, Esc cancels, typing filters. Returns the picked row's index.
    *typed* ("Use “{}”", detail): what was typed is offered as a row of its own when no label is exactly it, and
    returned as a str when picked. *actions* {key: name}: a key that ends the question with (name, index of the
    row it was on, or None); *keys* says them in the hint."""
    # state：当前状态；此处设为 按字段组织的字典。
    state = {"at": max(0, min(initial, len(rows) - 1)), "filter": ""}
    # extra：附加；此处设为 计算长度（rows）。
    extra = len(rows)                                        # the index of the typed row

    # offered：可选项；封装终端布局与输入控件中的这一处理环节。
    def offered() -> bool:
        # q：当前查询或队列；此处设为 移除首尾指定字符：state['filter']。
        q = state["filter"].strip()
        # 将 转换成真假值（typed 且 q 且 q 不属于 [label for label, _ in rows]） 返回给调用方；本函数到此结束。
        # 推导式变量 label：从 rows 逐项取得；仅在本推导式中使用。
        # 推导式变量 _：从 rows 逐项取得；仅在本推导式中使用。
        return bool(typed and q and q not in [label for label, _ in rows])

    # every：每项；封装终端布局与输入控件中的这一处理环节。
    def every() -> list[tuple[str, str]]:
        # 将 按 typed 且 调用 offered 得到的结果 选择两个候选值之一 返回给调用方；本函数到此结束。
        return rows + [(typed[0].format(state["filter"].strip()), typed[1])] if typed and offered() else rows

    # shown：已显示；封装终端布局与输入控件中的这一处理环节。
    def shown() -> list[int]:
        # q：当前查询或队列；此处设为 转成小写便于比较：state['filter']。
        q = state["filter"].lower()
        # found：查询或匹配结果；此处设为 遍历并筛选后生成 i。
        # 推导式变量 i：从 enumerate(rows) 逐项取得；仅在本推导式中使用。
        # 推导式变量 label：从 enumerate(rows) 逐项取得；仅在本推导式中使用。
        # 推导式变量 detail：从 enumerate(rows) 逐项取得；仅在本推导式中使用。
        found = [i for i, (label, detail) in enumerate(rows) if q in label.lower() or q in detail.lower()]
        # 将 按 调用 offered 得到的结果 选择两个候选值之一 返回给调用方；本函数到此结束。
        return found + [extra] if offered() else found

    # body：正文；封装终端布局与输入控件中的这一处理环节。
    def body() -> Fragments:
        # hint：用户提示；此处设为 由 '↑↓ move · enter select · esc cancel' + (f' · {keys}' if keys… 计算得到的值。
        hint = "↑↓ move · enter select · esc cancel" + (f" · {keys}" if keys else "")
        # 分支条件：filterable。
        if filterable:
            # 更新 hint：hint += f" · filter: {state['filter']}" if state['filter'] el…；在原有值上应用本次变化。
            hint += f" · filter: {state['filter']}" if state["filter"] else " · type to filter"
        # 将 调用 picker_body（title, 调用 every 得到的结果） 得到的结果 返回给调用方；本函数到此结束。
        return picker_body(title, every(), shown(), int(state["at"]), _columns(app), subtitle=subtitle, hint=hint,
                           height=max(4, _rows(app) - (2 if log is not None else 0)))

    # kb：按键绑定；此处设为 调用 KeyBindings 得到的结果。
    kb = KeyBindings()

    # move：move；封装终端布局与输入控件中的这一处理环节。
    # 参数 step：步长。
    def move(step: int) -> None:
        # idx：当前索引；此处设为 调用 shown 得到的结果。
        idx = shown()
        # 分支条件：idx。
        if idx:
            # pos：位置；此处设为 按 state 中 'at' 对应的部分 属于 idx 选择两个候选值之一。
            pos = idx.index(state["at"]) if state["at"] in idx else 0
            # 更新 state['at']，写入 idx 中 调用 max（0, 调用 min（len(idx) - 1, pos + step） 得到的结果） 得到的结果 对应…。
            state["at"] = idx[max(0, min(len(idx) - 1, pos + step))]

    # kb.add('up')：执行add('up')，传入 延后调用的匿名函数。
    # 回调参数 e：当前事件或异常；调用匿名函数时才传入。
    kb.add("up")(lambda e: move(-1))
    # kb.add('c-p')：执行add('c-p')，传入 延后调用的匿名函数。
    # 回调参数 e：当前事件或异常；调用匿名函数时才传入。
    kb.add("c-p")(lambda e: move(-1))
    # kb.add('down')：执行add('down')，传入 延后调用的匿名函数。
    # 回调参数 e：当前事件或异常；调用匿名函数时才传入。
    kb.add("down")(lambda e: move(1))
    # kb.add('c-n')：执行add('c-n')，传入 延后调用的匿名函数。
    # 回调参数 e：当前事件或异常；调用匿名函数时才传入。
    kb.add("c-n")(lambda e: move(1))
    # kb.add('pageup')：执行add('pageup')，传入 延后调用的匿名函数。
    # 回调参数 e：当前事件或异常；调用匿名函数时才传入。
    kb.add("pageup")(lambda e: move(-PICKER_ROWS))
    # kb.add('pagedown')：执行add('pagedown')，传入 延后调用的匿名函数。
    # 回调参数 e：当前事件或异常；调用匿名函数时才传入。
    kb.add("pagedown")(lambda e: move(PICKER_ROWS))

    # _：内部辅助操作；封装终端布局与输入控件中的这一处理环节。
    # 参数 event：当前事件。
    @kb.add("enter")
    def _(event: Any) -> None:
        # idx：当前索引；此处设为 调用 shown 得到的结果。
        idx = shown()
        # at：当前处理位置或索引；此处设为 按 state 中 'at' 对应的部分 属于 idx 选择两个候选值之一。
        at = state["at"] if state["at"] in idx else (idx[0] if idx else None)
        # event.app.exit：执行退出，传入 。
        event.app.exit(result=state["filter"].strip() if at == extra and offered() else at)

    # 遍历 调用 (actions or {}).items 得到的结果；逐项处理以保留条目之间的对应关系。
    # 循环变量 key：查找键。
    # 循环变量 name：当前名称。
    for key, name in (actions or {}).items():
        # act：act；封装终端布局与输入控件中的这一处理环节。
        # 参数 event：当前事件。
        # 参数 name：当前名称。
        def act(event: Any, name: str = name) -> None:
            # idx：当前索引；此处设为 调用 shown 得到的结果。
            idx = shown()
            # at：当前处理位置或索引；此处设为 按 state['at'] 属于 idx 且 state['at'] 不等于 extra 选择两个候选值之一。
            at = state["at"] if state["at"] in idx and state["at"] != extra else None
            # event.app.exit：执行退出，传入 。
            event.app.exit(result=(name, at))
        # kb.add(key, eager=True)：执行add(key, eager=True)，传入 act。
        kb.add(key, eager=True)(act)

    # _：内部辅助操作；封装终端布局与输入控件中的这一处理环节。
    # 参数 event：当前事件。
    @kb.add("escape", eager=True)                            # at once: no Alt-key is bound here to wait for
    @kb.add("c-c")
    def _(event: Any) -> None:
        # event.app.exit：执行退出，传入 。
        event.app.exit(result=None)

    # 分支条件：文本 'c-d' 不属于 actions 或 空字典。
    if "c-d" not in (actions or {}):
        # kb.add('c-d')：执行add('c-d')，传入 延后调用的匿名函数。
        # 回调参数 event：当前事件；调用匿名函数时才传入。
        kb.add("c-d")(lambda event: event.app.exit(result=None))

    # _：内部辅助操作；封装终端布局与输入控件中的这一处理环节。
    # 参数 event：当前事件。
    @kb.add("backspace")
    def _(event: Any) -> None:
        # 更新 state['filter']，写入 state 中 文本 'filter' 对应的部分 中 :-1 对应的部分。
        state["filter"] = state["filter"][:-1]

    # 分支条件：filterable。
    if filterable:
        # _：内部辅助操作；封装终端布局与输入控件中的这一处理环节。
        # 参数 event：当前事件。
        @kb.add(Keys.Any)
        def _(event: Any) -> None:
            # ch：当前字符；此处设为 event.data。
            ch = event.data
            # 分支条件：调用 ch.isprintable 得到的结果。
            if ch.isprintable():
                # 更新 state['filter']：state['filter'] += ch；在原有值上应用本次变化。
                state["filter"] += ch
                # idx：当前索引；此处设为 调用 shown 得到的结果。
                idx = shown()
                # 分支条件：idx 且 state 中 'at' 对应的部分 不属于 idx。
                if idx and state["at"] not in idx:
                    # 更新 state['at']，写入 idx 中 0 对应的部分。
                    state["at"] = idx[0]

    # app：终端或网页应用实例；此处设为 调用 _modal（包含 1 项的列表, kb） 得到的结果。
    app = _modal([Window(FormattedTextControl(body), dont_extend_height=True)], kb, style=style, input=input,
                 output=output, log=log)
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # 将 调用 run_question（app） 得到的结果 返回给调用方；本函数到此结束。
        return run_question(app)
    # 捕获 (KeyboardInterrupt, EOFError)，在此执行对应的处理策略。
    except (KeyboardInterrupt, EOFError):
        # 将 空值 None 返回给调用方；本函数到此结束。
        return None


# confirm：确认；封装终端布局与输入控件中的这一处理环节。
# 参数 question：问题。
# 参数 style：样式定义。
# 参数 yes：yes。
# 参数 no：no。
# 参数 input：输入。
# 参数 output：输出内容。
def confirm(question: str, *, style: Any, yes: str = "Yes", no: str = "No", input: Any = None,
            output: Any = None) -> bool:
    # 将 调用 select（question, 包含 2 项的列表） 得到的结果 等于 0 返回给调用方；本函数到此结束。
    return select(question, [(yes, ""), (no, "")], style=style, filterable=False, input=input, output=output) == 0


# secret：私密输入；封装终端布局与输入控件中的这一处理环节。
# 参数 title：界面标题。
# 参数 style：样式定义。
# 参数 subtitle：副标题。
# 参数 input：输入。
# 参数 output：输出内容。
# 参数 log：日志。
def secret(title: str, *, style: Any, subtitle: str = "", input: Any = None, output: Any = None,
           log: ScreenLog | None = None) -> str | None:
    """A line typed or pasted without being shown, a dot per character: Enter returns it, Esc gives it up (None).
    It is held in this one buffer only, which has no history and is gone when the question closes."""
    # 将 调用 ask（title） 得到的结果 返回给调用方；本函数到此结束。
    return ask(title, style=style, subtitle=subtitle, input=input, output=output, log=log, hidden=True)


# ask：询问；封装终端布局与输入控件中的这一处理环节。
# 参数 title：界面标题。
# 参数 style：样式定义。
# 参数 subtitle：副标题。
# 参数 default：未配置时采用的默认值。
# 参数 input：输入。
# 参数 output：输出内容。
# 参数 log：日志。
# 参数 hidden：隐藏。
def ask(title: str, *, style: Any, subtitle: str = "", default: str = "", input: Any = None, output: Any = None,
        log: ScreenLog | None = None, hidden: bool = False) -> str | None:
    """A line to type (*hidden*: shown as dots, its spaces dropped, as a key's are): Enter returns it, Esc gives it
    up (None)."""
    # buffer：缓冲；此处设为 调用 Buffer 得到的结果。
    buffer = Buffer(multiline=False, document=Document(default, len(default)))

    # head：head；封装终端布局与输入控件中的这一处理环节。
    def head() -> Fragments:
        # out：逐步构建的输出；此处设为 包含 1 项的列表。
        out: Fragments = [("class:title", f" {title}\n")]
        # 遍历 按换行拆分文本：subtitle；逐项处理以保留条目之间的对应关系。
        # 循环变量 para：para。
        for para in subtitle.splitlines():
            # 更新 out：out += [('class:dim', f' {line}\n') for line in wrap(para.str…；在原有值上应用本次变化。
            # 推导式变量 line：从 wrap(para.strip(), max(_columns(app) - 2, 8)) 逐项取得；仅在本推导式中使用。
            out += [("class:dim", f" {line}\n") for line in wrap(para.strip(), max(_columns(app) - 2, 8))]
        # 将 out 返回给调用方；本函数到此结束。
        return out

    # foot：foot；封装终端布局与输入控件中的这一处理环节。
    def foot() -> Fragments:
        # count：已处理数量；此处设为 按 buffer.text 且 hidden 选择两个候选值之一。
        count = f"{len(buffer.text)} characters · " if buffer.text and hidden else ""
        # 将 包含 1 项的列表 返回给调用方；本函数到此结束。
        return [("class:dim", f"\n {count}enter {'save' if hidden else 'done'} · esc cancel")]

    # kb：按键绑定；此处设为 调用 KeyBindings 得到的结果。
    kb = KeyBindings()

    # _：内部辅助操作；封装终端布局与输入控件中的这一处理环节。
    # 参数 event：当前事件。
    @kb.add("enter")
    def _(event: Any) -> None:
        # text：当前文本；此处设为 按 hidden 选择两个候选值之一。
        text = "".join(buffer.text.split()) if hidden else buffer.text.strip()
        # event.app.exit：执行退出，传入 。
        event.app.exit(result=text or None)

    # eager: the line editor's Alt bindings made a lone Esc wait a second for the key after it
    # _：内部辅助操作；封装终端布局与输入控件中的这一处理环节。
    # 参数 event：当前事件。
    @kb.add("escape", eager=True)
    @kb.add("c-c")
    @kb.add("c-d")
    def _(event: Any) -> None:
        # event.app.exit：执行退出，传入 。
        event.app.exit(result=None)

    # _：内部辅助操作；封装终端布局与输入控件中的这一处理环节。
    # 参数 event：当前事件。
    @kb.add(Keys.BracketedPaste)
    def _(event: Any) -> None:
        # a copied key often brings a line break along
        # buffer.insert_text：执行插入文本，传入 按 hidden 选择两个候选值之一。
        buffer.insert_text("".join(event.data.split()) if hidden else " ".join(event.data.split()))

    # field：字段；此处设为 调用 Window（调用 BufferControl 得到的结果） 得到的结果。
    # 回调参数 line：当前一行文本；调用匿名函数时才传入。
    # 回调参数 wrap_count：包装数量；调用匿名函数时才传入。
    field = Window(BufferControl(buffer=buffer, input_processors=[PasswordProcessor(char="•")] if hidden else []),
                   height=1, get_line_prefix=lambda line, wrap_count: [("class:accent.bold", " › ")])
    # app：终端或网页应用实例；此处设为 调用 _modal（包含 3 项的列表, kb） 得到的结果。
    app = _modal([Window(FormattedTextControl(head), dont_extend_height=True), field,
                  Window(FormattedTextControl(foot), dont_extend_height=True)], kb, style=style, input=input,
                 output=output, log=log, focus=field)
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # 将 调用 run_question（app） 得到的结果 返回给调用方；本函数到此结束。
        return run_question(app)
    # 捕获 (KeyboardInterrupt, EOFError)，在此执行对应的处理策略。
    except (KeyboardInterrupt, EOFError):
        # 将 空值 None 返回给调用方；本函数到此结束。
        return None
    finally:
        # buffer.reset：恢复初始状态。
        buffer.reset()


# TAIL_LINES：tail行常量，集中定义以保持各处使用一致；此处设为 5。
TAIL_LINES = 5                                        # of a running command's output, while it runs


# wait：等待；封装终端布局与输入控件中的这一处理环节。
# 参数 label：用于显示的简短标签。
# 参数 work：后台任务。
# 参数 style：样式定义。
# 参数 input：输入。
# 参数 output：输出内容。
# 参数 log：日志。
# 参数 tail：保留的尾部。
def wait(label: str, work: Callable[[], Any], *, style: Any, input: Any = None, output: Any = None,
         log: ScreenLog | None = None, tail: Callable[[], str] | None = None) -> tuple[bool, Any]:
    """Run *work* in a thread while a line says what is being waited for, so the screen stays alive (and on the
    full screen, what work prints to the log is seen). Returns (True, what work returned); an exception in work is
    raised here. Esc stops waiting and returns (False, None): the work is left to end by itself, unheard.
    *tail* gives the output so far (a command's): its last lines show under the line, all of it with ctrl+o."""
    # box：容器；此处设为 空字典。
    box: dict[str, Any] = {}
    # t0：计时起点；此处设为 读取当前时间戳：time。
    t0 = time.time()
    # whole：完整内容；此处设为 包含 1 项的列表。
    whole = [False]

    # body：正文；封装终端布局与输入控件中的这一处理环节。
    def body() -> Fragments:
        # secs：秒数；此处设为 由 time.time() - t0 计算得到的值。
        secs = time.time() - t0
        # width：可用显示宽度；此处设为 调用 _columns（app） 得到的结果。
        width = _columns(app)
        # keys：键集合；此处设为 由 ' · esc to stop waiting' + (' · ctrl+o all of it' if tail els… 计算得到的值。
        keys = " · esc to stop waiting" + (" · ctrl+o all of it" if tail else "")
        # out：逐步构建的输出；此处设为 包含 3 项的列表。
        out: Fragments = [("class:accent", f" {SPIN[int(secs * 8) % len(SPIN)]} "), ("", label),
                          ("class:dim", f"  {duration(secs)}{keys}")]
        # lines：文本行集合；此处设为 按换行拆分文本：(tail() if tail else '').rstrip('\n')。
        lines = (tail() if tail else "").rstrip("\n").splitlines()
        # rows：行记录或屏幕行数；此处设为 调用 _rows（app） 得到的结果。
        rows = _rows(app)
        # keep：保留；此处设为 按 whole 中 0 对应的部分 选择两个候选值之一。
        keep = max(rows - 6, 3) if whole[0] else TAIL_LINES
        # 分支条件：计算长度（lines） 大于 keep。
        if len(lines) > keep:
            # 更新 lines，采用 由 [f'… +{len(lines) - keep + 1} lines'] + lines[-(keep - 1):] 计算得到的值。
            lines = [f"… +{len(lines) - keep + 1} lines"] + lines[-(keep - 1):]
        # 遍历 lines；逐项处理以保留条目之间的对应关系。
        # 循环变量 line：当前一行文本。
        for line in lines:
            # 更新 out：out += [('', '\n'), ('class:rule', ' │ '), ('class:dim', fit(…；在原有值上应用本次变化。
            out += [("", "\n"), ("class:rule", "   │ "),
                    ("class:dim", fit(OSC.sub("", line).expandtabs(4), max(width - 6, 10)))]
        # 将 out 返回给调用方；本函数到此结束。
        return out

    # kb：按键绑定；此处设为 调用 KeyBindings 得到的结果。
    kb = KeyBindings()

    # _：内部辅助操作；封装终端布局与输入控件中的这一处理环节。
    # 参数 event：当前事件。
    @kb.add("escape", eager=True)
    @kb.add("c-c")
    @kb.add("c-d")
    def _(event: Any) -> None:
        # event.app.exit：执行退出，传入 。
        event.app.exit(result=False)

    # _：内部辅助操作；封装终端布局与输入控件中的这一处理环节。
    # 参数 event：当前事件。
    @kb.add("c-o")
    def _(event: Any) -> None:
        # 更新 whole[0]，写入 whole 中 0 对应的部分 不成立。
        whole[0] = not whole[0]

    # app：终端或网页应用实例；此处设为 调用 _modal（包含 1 项的列表, kb） 得到的结果。
    app = _modal([Window(FormattedTextControl(body), dont_extend_height=True, wrap_lines=False)], kb, style=style,
                 input=input, output=output, log=log, refresh=0.12)

    # finish：收尾；封装终端布局与输入控件中的这一处理环节。
    def finish() -> None:
        # 分支条件：app.is_running 且 app.is_done 不成立。
        if app.is_running and not app.is_done:
            # app.exit：执行退出，传入 。
            app.exit(result=True)

    # run：运行；封装终端布局与输入控件中的这一处理环节。
    def run() -> None:
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # 更新 box['result']，写入 调用 work 得到的结果。
            box["result"] = work()
        # 捕获 BaseException，在此执行对应的处理策略。
        # 异常变量 exc：保留本次失败原因，供此处理分支使用。
        except BaseException as exc:  # noqa: BLE001  -- handed to the caller, in its own thread
            # 更新 box['error']，写入 exc。
            box["error"] = exc
        finally:
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # app.loop.call_soon_threadsafe：执行调用soonthreadsafe，传入 finish。
                app.loop.call_soon_threadsafe(finish)        # type: ignore[union-attr]
            # 捕获 (AttributeError, RuntimeError)，在此执行对应的处理策略。
            except (AttributeError, RuntimeError):           # the question has already closed
                # 此分支不追加操作；是否继续或结束由外层流程决定。
                pass

    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # done：是否完成或已完成对象；此处设为 调用 run_question（app） 得到的结果。
        done = run_question(app, pre_run=lambda: threading.Thread(target=run, name="freehand-wait",
                                                                   daemon=True).start())
    # 捕获 (KeyboardInterrupt, EOFError)，在此执行对应的处理策略。
    except (KeyboardInterrupt, EOFError):
        # 更新 done，采用 假值 False。
        done = False
    # 分支条件：done 不成立。
    if not done:
        # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
        return False, None
    # 分支条件：文本 'error' 属于 box。
    if "error" in box:
        # 抛出 box 中 文本 'error' 对应的部分，让上层按错误路径处理。
        raise box["error"]
    # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
    return True, box.get("result")


# _rows：行；封装终端布局与输入控件中的这一处理环节。
# 参数 app：终端或网页应用实例。
def _rows(app: Application[Any]) -> int:
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # 将 app.output.get_size().rows 返回给调用方；本函数到此结束。
        return app.output.get_size().rows
    # 捕获 Exception，在此执行对应的处理策略。
    except Exception:  # noqa: BLE001
        # 将 24 返回给调用方；本函数到此结束。
        return 24


# ago：距今；封装终端布局与输入控件中的这一处理环节。
# 参数 ts：ts。
# 参数 now：当前时刻。
def ago(ts: float, now: Callable[[], float] = time.time) -> str:
    # s：当前字符串或状态对象；此处设为 调用 max（0, 转换成整数（由 now() - ts 计算得到的值）） 得到的结果。
    s = max(0, int(now() - ts))
    # 分支条件：s 小于 60。
    if s < 60:
        # 将 文本 'just now' 返回给调用方；本函数到此结束。
        return "just now"
    # 分支条件：s 小于 3600。
    if s < 3600:
        # 将 按变量插值得到的文本 返回给调用方；本函数到此结束。
        return f"{s // 60}m ago"
    # 分支条件：s 小于 86400。
    if s < 86400:
        # 将 按变量插值得到的文本 返回给调用方；本函数到此结束。
        return f"{s // 3600}h ago"
    # 分支条件：s 小于 由 2 * 86400 计算得到的值。
    if s < 2 * 86400:
        # 将 文本 'yesterday' 返回给调用方；本函数到此结束。
        return "yesterday"
    # 将 按 s 小于 由 30 * 86400 计算得到的值 选择两个候选值之一 返回给调用方；本函数到此结束。
    return f"{s // 86400}d ago" if s < 30 * 86400 else time.strftime("%Y-%m-%d", time.localtime(ts))


# duration：时长；封装终端布局与输入控件中的这一处理环节。
# 参数 seconds：秒数。
def duration(seconds: float) -> str:
    # s：当前字符串或状态对象；此处设为 转换成整数（seconds）。
    s = int(seconds)
    # 将 按 s 小于 60 选择两个候选值之一 返回给调用方；本函数到此结束。
    return f"{s}s" if s < 60 else f"{s // 60}m {s % 60:02d}s" if s < 3600 else f"{s // 3600}h {s % 3600 // 60:02d}m"
