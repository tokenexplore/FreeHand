# 中文导读｜终端颜色探测：从终端输入流中识别主题查询响应，避免把控制序列当作用户输入。
# 主流程：发送颜色探测 → 增量解析响应 → 更新主题 → 将普通键盘数据继续交给输入层。
# 设计原因：探测与键盘共用输入通道，解析器必须支持分片和超时，不能吞掉用户真正输入的字符。
"""Terminal appearance reports share the keyboard's input stream, including while a picker is open."""
# 延后求值类型注解：注解先作为字符串保存，避免导入时解析尚未定义的类型；也支持运行时的 Python 3.9 边界。
# 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
from __future__ import annotations

import re
from typing import Any, Callable

from prompt_toolkit.input.vt100_parser import Vt100Parser
from prompt_toolkit.output.plain_text import PlainTextOutput

from freehand import style

# _REPORT：报告常量，集中定义以保持各处使用一致；此处设为 调用 re.compile（文本 '\\x1b\\[\\?997;([0-9;]*)n|\\x1b\\[\\?2…） 得到的结果。
_REPORT = re.compile(r"\x1b\[\?997;([0-9;]*)n|\x1b\[\?2031;([0-9;]*)\$y|"
                     r"\x1b\]11;([^\x07\x1b]*)(?:\x07|\x1b\\)")
# _STARTS：起始位置常量，集中定义以保持各处使用一致；此处设为 包含 3 项的元组。
_STARTS = ("\x1b[?997;", "\x1b[?2031;", "\x1b]11;")
# _PASTE：粘贴常量，集中定义以保持各处使用一致；此处设为 文本 '\x1b[200~'。
_PASTE = "\x1b[200~"
# _PARTIAL：partial常量，集中定义以保持各处使用一致；此处设为 调用 re.compile（文本 '\\x1b\\[\\?997;[0-9;]*|\\x1b\\[\\?2031…） 得到的结果。
_PARTIAL = re.compile(r"\x1b\[\?997;[0-9;]*|\x1b\[\?2031;[0-9;]*\$?|\x1b\]11;[^\x07\x1b]*\x1b?")


# ColorParser：集中管理ColorParser相关状态与操作。
class ColorParser(Vt100Parser):
    """Keep reports out of key bindings without treating pasted escape sequences as terminal reports."""

    # __init__：初始化对象状态；把跨方法共享的数据保存在实例字段中。
    # 参数 keys：键集合。
    # 参数 report：报告。
    def __init__(self, keys: Callable[..., None], report: Callable[[re.Match[str]], None]) -> None:
        # self.report：报告；此处设为 report。
        self.report = report
        # super().__init__：执行init，传入 keys。
        super().__init__(keys)

    # reset：重置；封装终端颜色探测中的这一处理环节。
    # 参数 request：请求数据。
    def reset(self, request: bool = False) -> None:
        # self.pending：尚待处理的内容；此处设为 文本 ''。
        self.pending = ""
        # super().reset：恢复初始状态。
        super().reset(request)

    # feed：feed；封装终端颜色探测中的这一处理环节。
    # 参数 data：本次读写的数据。
    def feed(self, data: str) -> None:
        # 更新 self.pending：self.pending += data；在原有值上应用本次变化。
        self.pending += data
        # 循环条件：self.pending；退出由条件变化、break 或返回控制。
        while self.pending:
            # 分支条件：self._in_bracketed_paste。
            if self._in_bracketed_paste:
                # self.pending：尚待处理的内容；此处设为 文本 ''。
                data, self.pending = self.pending, ""
                # super().feed：执行feed，传入 data。
                super().feed(data)
                # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                continue
            # match：正则匹配结果；此处设为 从起始位置尝试正则匹配：_REPORT（self.pending）。
            match = _REPORT.match(self.pending)
            # 分支条件：match。
            if match:
                # 更新 self.pending，采用 self.pending 中 match.end(): 对应的部分。
                self.pending = self.pending[match.end():]
                # self.report：执行报告，传入 match。
                self.report(match)
            # 分支条件：调用 self.pending.startswith（_PASTE） 得到的结果。
            elif self.pending.startswith(_PASTE):
                # 更新 self.pending，采用 self.pending 中 len(_PASTE): 对应的部分。
                self.pending = self.pending[len(_PASTE):]
                # super().feed：执行feed，传入 _PASTE。
                super().feed(_PASTE)
            # 分支条件：调用 any（遍历并筛选后生成 start.startswith(self.pending)） 得到的结果。
            # 推导式变量 start：从 (*_STARTS, _PASTE) 逐项取得；仅在本推导式中使用。
            elif any(start.startswith(self.pending) for start in (*_STARTS, _PASTE)):
                # 结束当前循环，转到循环后面的处理。
                break
            # 分支条件：计算长度（self.pending） 不大于 256 且 检查整个文本是否符合规则：_PARTIAL（self.pending）。
            elif len(self.pending) <= 256 and _PARTIAL.fullmatch(self.pending):
                # 结束当前循环，转到循环后面的处理。
                break
            else:
                # end：结束位置；此处设为 调用 self.pending.find（文本 '\x1b', 1） 得到的结果。
                end = self.pending.find("\x1b", 1)
                # 更新 end，采用 按 end 小于 0 选择两个候选值之一。
                end = len(self.pending) if end < 0 else end
                # 更新 data, self.pending，采用 包含 2 项的元组。
                data, self.pending = self.pending[:end], self.pending[end:]
                # super().feed：执行feed，传入 data。
                super().feed(data)

    # flush：提交积累数据；封装终端颜色探测中的这一处理环节。
    def flush(self) -> None:
        # An incomplete report may span reads longer than the Escape-key timeout. A lone Esc must still work.
        # partial_report：partial报告；此处设为 调用 self.pending.startswith（_STARTS） 得到的结果 或 （len(self.pending) 不小于 3 且 调用
        # any…。
        # 推导式变量 start：从 _STARTS 逐项取得；仅在本推导式中使用。
        partial_report = self.pending.startswith(_STARTS) or (
            len(self.pending) >= 3 and any(start.startswith(self.pending) for start in _STARTS))
        # 分支条件：self.pending 且 partial_report 不成立。
        if self.pending and not partial_report:
            # data：本次读写的数据；此处设为 self.pending。
            # self.pending：尚待处理的内容；此处设为 文本 ''。
            data, self.pending = self.pending, ""
            # super().feed：执行feed，传入 data。
            super().feed(data)
        # super().flush：把缓冲内容提交到目标。
        super().flush()


# TerminalTheme：集中管理TerminalTheme相关状态与操作。
class TerminalTheme:
    """Negotiate mode 2031; unsupported terminals still answer explicit OSC 11 refreshes if they can."""

    # __init__：初始化对象状态；把跨方法共享的数据保存在实例字段中。
    # 参数 input：输入。
    # 参数 output：输出内容。
    # 参数 changed：是否发生变化。
    def __init__(self, input: Any, output: Any, changed: Callable[[str], None]) -> None:
        # self.input：输入；此处设为 input。
        # self.output：输出内容；此处设为 output。
        # self.changed：是否发生变化；此处设为 changed。
        self.input, self.output, self.changed = input, output, changed
        # self.original：操作前保留的原始对象；此处设为 按 调用 isinstance（output, PlainTextOutput） 得到的结果 选择两个候选值之一。
        self.original = None if isinstance(output, PlainTextOutput) else getattr(input, "vt100_parser", None)
        # self.auto：auto；此处设为 假值 False。
        self.auto = False
        # self.mode：当前处理模式；此处设为 空值 None。
        self.mode: str | None = None
        # self.owns_mode：ownsmode；此处设为 假值 False。
        self.owns_mode = False
        # 分支条件：self.original 不是同一对象 空值 None。
        if self.original is not None:
            # 更新 input.vt100_parser，写入 调用 ColorParser（self.original.feed_key_callback, self.report） 得到的…。
            input.vt100_parser = ColorParser(self.original.feed_key_callback, self.report)

    # write：写入；封装终端颜色探测中的这一处理环节。
    # 参数 text：当前文本。
    def write(self, text: str) -> None:
        # 分支条件：self.original 不是同一对象 空值 None。
        if self.original is not None:
            # self.output.write_raw：执行写入原始，传入 text。
            self.output.write_raw(text)
            # self.output.flush：把缓冲内容提交到目标。
            self.output.flush()

    # set_auto：设置auto；封装终端颜色探测中的这一处理环节。
    # 参数 on：响应。
    def set_auto(self, on: bool) -> None:
        # 分支条件：self.auto 等于 on。
        if self.auto == on:
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # self.auto：auto；此处设为 on。
        self.auto = on
        # 分支条件：on。
        if on:
            # 分支条件：self.mode 是同一对象 空值 None。
            if self.mode is None:
                # self.write：把内容写到目标流。
                self.write("\x1b[?2031$p")
            else:
                # self.subscribe：执行subscribe，传入 。
                self.subscribe()
        # 分支条件：self.owns_mode。
        elif self.owns_mode:
            # self.write：把内容写到目标流。
            self.write("\x1b[?2031l")
            # self.owns_mode：ownsmode；此处设为 假值 False。
            self.owns_mode = False

    # subscribe：subscribe；封装终端颜色探测中的这一处理环节。
    def subscribe(self) -> None:
        # 分支条件：self.auto 不成立 或 self.mode 不属于 包含 3 项的元组。
        if not self.auto or self.mode not in ("1", "2", "3"):
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # 分支条件：self.mode 等于 文本 '2' 且 self.owns_mode 不成立。
        if self.mode == "2" and not self.owns_mode:
            # self.write：把内容写到目标流。
            self.write("\x1b[?2031h")
            # self.owns_mode：ownsmode；此处设为 真值 True。
            self.owns_mode = True
        # self.write：把内容写到目标流。
        self.write("\x1b[?996n")

    # refresh：刷新；封装终端颜色探测中的这一处理环节。
    def refresh(self) -> None:
        # self.write：把内容写到目标流。
        self.write("\x1b]11;?\x1b\\")

    # report：报告；封装终端颜色探测中的这一处理环节。
    # 参数 match：正则匹配结果。
    def report(self, match: re.Match[str]) -> None:
        # scheme：协议方案；此处设为 调用 match.groups 得到的结果。
        # mode：当前处理模式；此处设为 调用 match.groups 得到的结果。
        # background：背景；此处设为 调用 match.groups 得到的结果。
        scheme, mode, background = match.groups()
        # 分支条件：mode 不是同一对象 空值 None。
        if mode is not None:
            # 分支条件：self.mode 是同一对象 空值 None。
            if self.mode is None:                     # remember the original mode, not our own enablement
                # self.mode：当前处理模式；此处设为 mode。
                self.mode = mode
                # self.subscribe：执行subscribe，传入 。
                self.subscribe()
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # name：当前名称；此处设为 从 {'1': 'dark', '2': 'light'} 读取键 scheme 或 文本 ''，缺失时得到 None。
        name = {"1": "dark", "2": "light"}.get(scheme or "")
        # 分支条件：background 不是同一对象 空值 None。
        if background is not None:
            # 更新 name，采用 调用 style.background_theme（background） 得到的结果。
            name = style.background_theme(background)
        # 分支条件：name 不是同一对象 空值 None 且 self.auto。
        if name is not None and self.auto:
            # self.changed：执行已变更，传入 name。
            self.changed(name)

    # close：关闭；封装终端颜色探测中的这一处理环节。
    def close(self) -> None:
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # self.set_auto：执行设置auto，传入 假值 False。
            self.set_auto(False)
        finally:
            # 分支条件：self.original 不是同一对象 空值 None。
            if self.original is not None:
                # 更新 self.input.vt100_parser，写入 self.original。
                self.input.vt100_parser = self.original
