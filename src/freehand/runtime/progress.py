# 中文导读｜可选进度提醒：按时间和次数产生轻量提示，让已启用此选项的会话报告进度。
# 主流程：创建 Reminder → 在已有循环中检查时间 → 必要时追加提醒 → 不单独发起模型请求。
# 设计原因：提醒搭载现有请求，避免为了催进度多进行一次模型调用；提示字符串是模型可见内容，注释不能写进其中。
"""Opt-in progress communication; reminders ride existing model requests, never start their own."""
# 延后求值类型注解：注解先作为字符串保存，避免导入时解析尚未定义的类型；也支持运行时的 Python 3.9 边界。
# 依赖在本区域集中引入；运行时模块优先使用标准库，便于复制到任务容器执行。
from __future__ import annotations

import time
from typing import Callable

# PROMPT：发给模型的提示词模板；中文学习说明放在字符串外；此处设为 文本 "\n## Progress updates\nBefore your fir…。
PROMPT = """
## Progress updates
Before your first tool call, state in one sentence what you are about to do. While working, give short updates at
key moments: when you find something, change direction, or hit a blocker. Brief is good; silent is not. One sentence
per update is almost always enough. Use the person's language.
Share useful findings, decisions and next steps, not your internal deliberation. Group related operations into one
update rather than narrating each tool call. Do not invent progress or repeat an update when nothing has changed.
Before a lengthy operation, briefly say what you are doing and why. If work remains, include your update with the
next tool call in the same response: a reply without a tool call ends your turn. Finish with the result, not a promise
to keep working.
"""
# REMINDER：达到提醒条件后附加给模型的提示文本；此处设为 文本 "[harness] The user hasn't heard from y…。
REMINDER = ("[harness] The user hasn't heard from you in a while. As you continue, keep them updated when there's "
            "something to tell: a finding, a change of plan, or a blocker. One short sentence is enough; don't "
            "narrate internal deliberation or invent progress. If work remains, include the update with your next "
            "tool call in the same response.")
# SILENT_RESPONSES：触发提醒所需的连续沉默响应数；此处设为 5。
SILENT_RESPONSES = 5
# SILENT_SECONDS：触发提醒所需的沉默时长（秒）；此处设为 60。
SILENT_SECONDS = 60
# MAX_REMINDERS：同一次用户提交中最多发送的提醒次数；此处设为 3。
MAX_REMINDERS = 3


# Reminder：进度提醒计时器：记录沉默预算，仅在已有请求中附带提醒。
class Reminder:
    """One user turn's silence budget. Tool output and reasoning are not user-facing progress reports."""

    # __init__：初始化对象状态；把跨方法共享的数据保存在实例字段中。
    # 参数 clock：可替换的计时函数，测试时可以注入可控时钟。
    def __init__(self, clock: Callable[[], float] | None = None) -> None:
        # self.clock：可替换的计时函数，测试时可以注入可控时钟；此处设为 clock 或 time.monotonic。
        self.clock = clock or time.monotonic
        # self.since：上次进度更新或提醒的时间；此处设为 调用 self.clock 得到的结果。
        self.since = self.clock()
        # self.silent：连续没有可见进度更新的响应次数；此处设为 0。
        self.silent = 0
        # self.sent：已经发送的次数或序号；此处设为 0。
        self.sent = 0

    # observe：看到可见进度时重置沉默预算；纯工具输出或无文字响应不算用户已收到更新。
    # 参数 text：当前文本。
    def observe(self, text: str) -> None:
        # 分支条件：移除首尾指定字符：text。
        if text.strip():
            # self.since：上次进度更新或提醒的时间；此处设为 调用 self.clock 得到的结果。
            self.since = self.clock()
            # self.silent：连续没有可见进度更新的响应次数；此处设为 0。
            # self.sent：已经发送的次数或序号；此处设为 0。
            self.silent = self.sent = 0
        else:
            # 更新 self.silent：self.silent += 1；在原有值上应用本次变化。
            self.silent += 1

    # note：同时检查沉默次数、时长与提醒上限，必要时返回搭载下一次请求的提醒。
    def note(self) -> str | None:
        # 分支条件：self.silent 不成立 或 self.sent 不小于 MAX_REMINDERS。
        if not self.silent or self.sent >= MAX_REMINDERS:
            # 将 空值 None 返回给调用方；本函数到此结束。
            return None
        # 分支条件：self.silent 小于 SILENT_RESPONSES 且 由 self.clock() - self.since 计算得到的值 小于 SILENT_SECONDS。
        if self.silent < SILENT_RESPONSES and self.clock() - self.since < SILENT_SECONDS:
            # 将 空值 None 返回给调用方；本函数到此结束。
            return None
        # 更新 self.sent：self.sent += 1；在原有值上应用本次变化。
        self.sent += 1
        # Re-arm from this reminder, not from the original update, so time-based reminders cannot pile up.
        # self.silent：连续没有可见进度更新的响应次数；此处设为 0。
        self.silent = 0
        # self.since：上次进度更新或提醒的时间；此处设为 调用 self.clock 得到的结果。
        self.since = self.clock()
        # 将 REMINDER 返回给调用方；本函数到此结束。
        return REMINDER
