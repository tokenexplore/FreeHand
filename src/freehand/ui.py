# 中文导读｜终端会话界面：把用户输入、运行时事件、Markdown 输出和会话操作组合为终端交互。
# 主流程：Interactive 接收消息 → 调度 Agent → Renderer 消费流式事件 → 更新日志与页脚 → 等待下一次输入。
# 设计原因：Renderer 处理展示，Agent 处理执行；无界面模式复用事件输出，减少两种运行路径的差异。
"""Interactive terminal session and the activity display shared with headless runs.

The display is an observer on the runtime: it never changes what the model sees. What happened scrolls up as items:
your messages (`> …`), the model's replies (`● …`, rendered Markdown), each tool call as `● Bash(…)` with its output
under `⎿`, edits as coloured diffs, and the model's context edits. Interactively, the input area at the bottom
(tui.InputArea) shows what the model is doing right now; Esc or Ctrl-C stops the turn and Ctrl-D quits.
"""
# 延后求值类型注解：注解先作为字符串保存，避免导入时解析尚未定义的类型；也支持运行时的 Python 3.9 边界。
# 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
from __future__ import annotations

import contextlib
import difflib
import hashlib
import json
import math
import os
import re
import shlex
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

from rich import box
from rich._loop import loop_first
from rich.console import COLOR_SYSTEMS, Console, Group
from rich.containers import Lines
from rich.markdown import (
    CodeBlock,
    Heading,
    HorizontalRule,
    ListItem,
    Markdown,
    TableElement,
)
from rich.padding import Padding
from rich.segment import Segment
from rich.syntax import Syntax
from rich.table import Table
from rich.text import Text

from freehand import (__version__, attachments, brand, cli, connections, export, hooks, inputs, meter, session,
                      style, tui, usercommands)
from freehand.runtime import auth, providers
from freehand.runtime.agent import Agent, Cancelled, SessionBusy, image_part, plan_signs
from freehand.snapshots import SnapshotConflict, SnapshotError, Snapshots
from freehand.terminal_theme import TerminalTheme

# EFFORTS：推理强度常量，集中定义以保持各处使用一致；此处设为 包含 5 项的元组。
EFFORTS = ("low", "medium", "high", "xhigh", "max")      # offered for a model whose levels are not known
# the commands as /help groups them; the `/` menu lists them in this order
# COMMAND_GROUPS：命令分组常量，集中定义以保持各处使用一致；此处设为 包含 4 项的列表。
COMMAND_GROUPS = [
    ("Conversation", {
        "/diff": "file changes since your last message (/diff all: since the first; /diff PATH: one file)",
        "/undo": "put the files back as they were before your last message",
        "/copy": "copy the model's last reply (/copy 2: the one before it; /copy code: a code block in it)",
        "/fork": "copy this conversation into a new session and go on there (also /branch)",
        "/context": "open the model's editable transcript in $EDITOR",
        "/thinking": "show the model's reasoning summaries (full) or leave them out",
        "/export": "save this session as a web page (or Markdown: /export notes.md)",
    }),
    ("Session", {
        "/new": "start a new session in this directory",
        "/resume": "switch to an earlier session (ctrl+a: every folder's; ctrl+r renames, ctrl+d deletes)",
        "/rename": "give this session a title",
        "/status": "model, credentials, context and cost of this session",
        "/quit": "leave (Ctrl-D also works)",
    }),
    ("Model", {
        "/model": "switch the model",
        "/effort": "reasoning effort, among those the model takes",
        "/usage": "this session's tokens and cost (and your ChatGPT plan's page)",
    }),
    ("Setup", {
        "/login": "sign in with ChatGPT, or save an OpenAI or Anthropic API key",
        "/logout": "remove the ChatGPT sign-in or a saved API key",
        "/mcp": "your MCP servers and their tools",
        "/skills": "the skills a new session here is told about",
        "/theme": "dark or light colours, or auto (the terminal's)",
        "/vim": "vim keys in the input, or back to the usual ones",
        "/mouse": "turn mouse capture off (the terminal selects) or back on (wheel scrolls, drag copies)",
        "/help": "commands and keys",
    }),
]
# COMMANDS：命令常量，集中定义以保持各处使用一致；此处设为 遍历并筛选后生成 about。
# 推导式变量 _：从 COMMAND_GROUPS 逐项取得；仅在本推导式中使用。
# 推导式变量 group：从 COMMAND_GROUPS 逐项取得；仅在本推导式中使用。
# 推导式变量 name：从 group.items() 逐项取得；仅在本推导式中使用。
# 推导式变量 about：从 group.items() 逐项取得；仅在本推导式中使用。
COMMANDS = {name: about for _, group in COMMAND_GROUPS for name, about in group.items()}
# NEEDS_ARG：needsarg常量，集中定义以保持各处使用一致；此处设为 包含 1 项的集合。
NEEDS_ARG = {"/rename"}
# SCROLLBACK_LINES：scrollback行常量，集中定义以保持各处使用一致；此处设为 5000。
SCROLLBACK_LINES = 5000                   # of the conversation, written to the terminal on leaving the full screen
# the words other coding agents use for these, so that habit does not end in "no command"; not in the menu
# ALIASES：aliases常量，集中定义以保持各处使用一致；此处设为 按字段组织的字典。
ALIASES = {"/exit": "/quit", "/clear": "/new", "/branch": "/fork"}
# GATEWAY_DOC：gatewaydoc常量，集中定义以保持各处使用一致；此处设为 文本 'https://github.com/microsoft/FreeHand/…。
GATEWAY_DOC = "https://github.com/microsoft/FreeHand/blob/main/docs/gateway.md"
# the thread: a turn hangs off one vertical line; each step is a branch, the turn's receipt closes it
# DOT：dot常量，集中定义以保持各处使用一致；此处设为 文本 '●'。
# PIPE：pipe常量，集中定义以保持各处使用一致；此处设为 文本 ' │'。
# BRANCH：分支常量，集中定义以保持各处使用一致；此处设为 文本 ' ├─ '。
# CLOSE：关闭常量，集中定义以保持各处使用一致；此处设为 文本 ' ╰─ '。
DOT, PIPE, BRANCH, CLOSE = "●", " │", " ├─ ", " ╰─ "
# ELBOW：elbow常量，集中定义以保持各处使用一致；此处设为 文本 ' │ '。
# INDENT：indent常量，集中定义以保持各处使用一致；此处设为 文本 ' │ '。
ELBOW = INDENT = " │    "                              # tool output and diffs, under the thread
# FRAMES：帧常量，集中定义以保持各处使用一致；此处设为 tui.SPIN。
FRAMES = tui.SPIN
# FAILED_LINES：failed行常量，集中定义以保持各处使用一致；此处设为 8。
# FAILED_SHOWN：failed已显示常量，集中定义以保持各处使用一致；此处设为 3。
FAILED_LINES, FAILED_SHOWN = 8, 3                      # of a failed command's output; failed commands per run
# TAIL_LINES：tail行常量，集中定义以保持各处使用一致；此处设为 4。
TAIL_LINES = 4                                         # of a running command's output, under the activity line
# WAIT_NOTE_S：等待说明s常量，集中定义以保持各处使用一致；此处设为 5.0。
WAIT_NOTE_S = 5.0                                      # seconds without a byte back before "Waiting for …"
# MCP_TIMEOUT_S：mcp超时s常量，集中定义以保持各处使用一致；此处设为 30.0。
MCP_TIMEOUT_S = 30.0                                   # for a server to list its tools when /mcp asks
# PERMISSION_KEYS：权限键常量，集中定义以保持各处使用一致；此处设为 包含 1 项的元组。
PERMISSION_KEYS = ("project_instructions",)
# DIFF_LINES：差异行常量，集中定义以保持各处使用一致；此处设为 400。
DIFF_LINES = 400                                       # of /diff before it says how to narrow it
# REPLAY_STEPS：replay步骤常量，集中定义以保持各处使用一致；此处设为 40。
REPLAY_STEPS = 40                                      # of a resumed session drawn at first (ctrl+o: all of them)
# IRREGULAR：irregular常量，集中定义以保持各处使用一致；此处设为 按字段组织的字典。
IRREGULAR = {
    "being": "was", "beginning": "began", "breaking": "broke", "bringing": "brought", "building": "built",
    "buying": "bought", "catching": "caught", "choosing": "chose", "coming": "came", "cutting": "cut",
    "dealing": "dealt", "digging": "dug", "doing": "did", "drawing": "drew", "feeling": "felt", "finding": "found",
    "getting": "got", "giving": "gave", "going": "went", "having": "had", "hitting": "hit", "holding": "held",
    "keeping": "kept", "knowing": "knew", "laying": "laid", "leading": "led", "leaving": "left", "letting": "let",
    "losing": "lost", "making": "made", "meaning": "meant", "meeting": "met", "paying": "paid", "putting": "put",
    "reading": "read", "running": "ran", "saying": "said", "seeing": "saw", "seeking": "sought", "selling": "sold",
    "sending": "sent", "setting": "set", "shooting": "shot", "showing": "showed", "sitting": "sat",
    "speaking": "spoke", "spending": "spent", "splitting": "split", "standing": "stood", "sticking": "stuck",
    "taking": "took", "teaching": "taught", "telling": "told", "thinking": "thought", "understanding": "understood",
    "winning": "won", "writing": "wrote",
}
# NOT_VERBS：notverbs常量，集中定义以保持各处使用一致；此处设为 包含 13 项的集合。
NOT_VERBS = {"anything", "billing", "ceiling", "evening", "everything", "morning", "nothing", "pricing", "something",
             "spring", "string", "thing", "things"}


# compaction_note：上下文压缩说明；封装终端会话界面中的这一处理环节。
# 参数 data：本次读写的数据。
def compaction_note(data: dict[str, Any]) -> str:
    # 分支条件：从 data 读取键 文本 'error'，缺失时得到 None。
    if data.get("error"):
        # 将 由 'Context compaction skipped: ' + str(data['error']) 计算得到的值 返回给调用方；本函数到此结束。
        return "Context compaction skipped: " + str(data["error"])
    # head：保留的头部；此处设为 按 从 data 读取键 文本 'fallback'，缺失时得到 None 选择两个候选值之一。
    head = "Context nearly full, compacted as a fallback" if data.get("fallback") else "Context compacted"
    # 将 按变量插值得到的文本 返回给调用方；本函数到此结束。
    return (f"{head}: {int(data.get('tokens_before') or 0):,} → "
            f"~{int(data.get('estimated_tokens_after') or 0):,} tokens; original transcript archived")


# past_tense：pasttense；封装终端会话界面中的这一处理环节。
# 参数 title：界面标题。
def past_tense(title: str) -> str:
    """"Clarifying the task" -> "Clarified the task": a reasoning step's title once the step is over. Only a leading
    -ing word changes (and one joined to it by "and" or "or"); anything else is left as it is."""
    # words：单词集合；此处设为 按分隔符拆分文本：title（文本 ' '）。
    words = title.split(" ")

    # past：past；封装终端会话界面中的这一处理环节。
    # 参数 word：当前单词。
    def past(word: str) -> str | None:
        # low：low；此处设为 转成小写便于比较：word。
        low = word.lower()
        # 分支条件：调用 low.endswith（'ing'） 得到的结果 不成立 或 计算长度（low） 小于 5 或 调用 low.isalpha 得到的结果 不成立 或 low 属于 NOT_VERBS。
        if not low.endswith("ing") or len(low) < 5 or not low.isalpha() or low in NOT_VERBS:
            # 将 空值 None 返回给调用方；本函数到此结束。
            return None
        # 遍历 包含 7 项的元组；逐项处理以保留条目之间的对应关系。
        # 循环变量 prefix：前缀。
        for prefix in ("", "re", "un", "over", "out", "mis", "under"):
            # 分支条件：调用 low.startswith（prefix） 得到的结果 且 low 中 len(prefix): 对应的部分 属于 IRREGULAR。
            if low.startswith(prefix) and low[len(prefix):] in IRREGULAR:
                # done：是否完成或已完成对象；此处设为 由 prefix + IRREGULAR[low[len(prefix):]] 计算得到的值。
                done = prefix + IRREGULAR[low[len(prefix):]]
                # 结束当前循环，转到循环后面的处理。
                break
        else:
            # stem：stem；此处设为 low 中 :-3 对应的部分。
            stem = low[:-3]
            # 更新 done，采用 按 调用 stem.endswith（'y'） 得到的结果 且 stem[-2:-1] 不属… 选择两个候选值之一。
            done = (stem[:-1] + "ied" if stem.endswith("y") and stem[-2:-1] not in "aeiou" else
                    stem + "d" if stem.endswith("e") else stem + "ed")
        # 将 按 调用 word[0].isupper 得到的结果 选择两个候选值之一 返回给调用方；本函数到此结束。
        return done.capitalize() if word[0].isupper() else done

    # first：首项或首次处理标记；此处设为 按 words 选择两个候选值之一。
    first = past(words[0]) if words else None
    # 分支条件：first 是同一对象 空值 None。
    if first is None:
        # 将 title 返回给调用方；本函数到此结束。
        return title
    # 更新 words[0]，写入 first。
    words[0] = first
    # 遍历 生成整数遍历范围（1, 由 len(words) - 1 计算得到的值）；逐项处理以保留条目之间的对应关系。
    # 循环变量 i：当前遍历位置。
    for i in range(1, len(words) - 1):
        # 分支条件：words 中 i 对应的部分 属于 包含 2 项的元组 且 (joined := past(words[i + 1]))。
        # joined：joined；在条件计算时保存 调用 past（words 中 由 i + 1 计算得到的值 对应的部分） 得到的结果。
        if words[i] in ("and", "or") and (joined := past(words[i + 1])):
            # 更新 words[i + 1]，写入 joined。
            words[i + 1] = joined
    # 将 拼接片段：' '（words） 返回给调用方；本函数到此结束。
    return " ".join(words)


# size_text：大小文本；封装终端会话界面中的这一处理环节。
# 参数 n：数量或长度。
def size_text(n: int) -> str:
    """A file's size as people read it: "512 bytes", "12 KB", "3.4 MB" (an image under a kilobyte read "0 KB")."""
    # 将 按 n 小于 1024 选择两个候选值之一 返回给调用方；本函数到此结束。
    return f"{n} bytes" if n < 1024 else f"{n // 1024} KB" if n < 1024 * 1024 else f"{n / 1024 / 1024:.1f} MB"


# kfmt：kfmt；封装终端会话界面中的这一处理环节。
# 参数 n：数量或长度。
def kfmt(n: float) -> str:
    # 将 按 n 不小于 1000000.0 选择两个候选值之一 返回给调用方；本函数到此结束。
    return f"{n / 1e6:.1f}M" if n >= 1e6 else f"{n / 1e3:.1f}K" if n >= 1e3 else f"{int(n)}"


# edit_note：编辑说明；封装终端会话界面中的这一处理环节。
# 参数 data：本次读写的数据。
def edit_note(data: dict[str, Any]) -> str:
    """What a context edit did, in tokens: "48.2K → ≈9.6K tokens (-80%)"; in items when no request has reported
    usage yet."""
    # t0：计时起点；此处设为 转换成整数（从 data 读取键 'tokens_before'，缺失时得到 None 或 0）。
    # t1：计时终点；此处设为 从 data 读取键 文本 'tokens_after_est'，缺失时得到 None。
    t0, t1 = int(data.get("tokens_before") or 0), data.get("tokens_after_est")
    # 分支条件：t0 且 t1 不是同一对象 空值 None。
    if t0 and t1 is not None:
        # note：补充说明；此处设为 按变量插值得到的文本。
        note = f"{kfmt(t0)} → ≈{kfmt(t1)} tokens ({100 * (t1 - t0) / t0:+.0f}%)"
    else:
        # 更新 note，采用 按变量插值得到的文本。
        note = f"{data['before']} → {data['after']} items"
    # images：随消息携带的图片；此处设为 由 int(data.get('images_after') or 0) - int(data.get('images_bef… 计算得到的值。
    images = int(data.get("images_after") or 0) - int(data.get("images_before") or 0)
    # 分支条件：images。
    if images:
        # 更新 note：note += f" · {images:+d} image{('s' if abs(images) != 1 else …；在原有值上应用本次变化。
        note += f" · {images:+d} image{'s' if abs(images) != 1 else ''}"
    # 将 note 返回给调用方；本函数到此结束。
    return note


# viewed_note：viewed说明；封装终端会话界面中的这一处理环节。
# 参数 viewed：viewed。
def viewed_note(viewed: list[dict[str, Any]]) -> str:
    """The images a model put into its context to view them: "2 images · 1400×954, 1400×954"."""
    # sizes：sizes；此处设为 遍历并筛选后生成 f"{v['w']}×{v['h']}" if v.get('w') else f"{v.ge…。
    # 推导式变量 v：从 viewed 逐项取得；仅在本推导式中使用。
    sizes = [f"{v['w']}×{v['h']}" if v.get("w") else f"{v.get('kb', 0)} KB" for v in viewed]
    # shown：最终展示内容；此处设为 由 ', '.join(sizes[:3]) + (f', +{len(sizes) - 3}' if len(sizes) … 计算得到的值。
    shown = ", ".join(sizes[:3]) + (f", +{len(sizes) - 3}" if len(sizes) > 3 else "")
    # 将 按变量插值得到的文本 返回给调用方；本函数到此结束。
    return f"{len(viewed)} image{'s' if len(viewed) != 1 else ''} · {shown}"


# cost_text：费用文本；封装终端会话界面中的这一处理环节。
# 参数 agent：当前 Agent 实例。
# 参数 long：完整。
def cost_text(agent: Agent, long: bool = True) -> str:
    # m：当前元数据或正则匹配结果；此处设为 agent.meta。
    m = agent.meta
    # 分支条件：从 m 读取键 'cost_known'，缺失时用 True 不成立 或 m 中 'input_tokens' 对应的部分 不成立。
    if not m.get("cost_known", True) or not m["input_tokens"]:
        # 将 文本 '' 返回给调用方；本函数到此结束。
        return ""
    # 分支条件：从 m 读取键 文本 'auth'，缺失时得到 None 等于 文本 'chatgpt'。
    if m.get("auth") == "chatgpt":
        # 将 由 f"≈${m['cost_usd']:.2f}" + (' at API prices' if long else '') 计算得到的值 返回给调用方；本函数到此结束。
        return f"≈${m['cost_usd']:.2f}" + (" at API prices" if long else "")
    # 将 按变量插值得到的文本 返回给调用方；本函数到此结束。
    return f"${m['cost_usd']:.2f}"


# status_text：状态文本；封装终端会话界面中的这一处理环节。
# 参数 agent：当前 Agent 实例。
def status_text(agent: Agent) -> str:
    # m：当前元数据或正则匹配结果；此处设为 agent.meta。
    # cfg：运行配置；此处设为 agent.cfg。
    m, cfg = agent.meta, agent.cfg
    # cached：缓存读取结果或命中计数，具体结构由右侧来源确定；此处设为 按 m 中 文本 'input_tokens' 对应的部分 选择两个候选值之一。
    cached = f" ({100 * m['cached_tokens'] / m['input_tokens']:.0f}% cached)" if m["input_tokens"] else ""
    # cost：本次计算的费用；此处设为 按 调用 cost_text（agent） 得到的结果 选择两个候选值之一。
    cost = f" · {cost_text(agent)}" if cost_text(agent) else ""
    # window：窗口；此处设为 从 cfg 读取键 文本 'context_window'，缺失时得到 None。
    window = cfg.get("context_window")
    # used：已消耗的额度；此处设为 按 window 选择两个候选值之一。
    used = (f"{kfmt(m['last_context_tokens'])}/{kfmt(window)} ({100 * m['last_context_tokens'] / window:.0f}%)"
            if window else kfmt(m["last_context_tokens"]))
    # 将 按变量插值得到的文本 返回给调用方；本函数到此结束。
    return (f"{cfg['model']} · {cfg.get('reasoning_effort')} · context {used} · "
            f"session in {kfmt(m['input_tokens'])}{cached} out {kfmt(m['output_tokens'])}{cost}")


# context_share：上下文占比；封装终端会话界面中的这一处理环节。
# 参数 agent：当前 Agent 实例。
def context_share(agent: Agent) -> float | None:
    """The share of the context window the last request used, or None before the first one."""
    # window：窗口；此处设为 从 agent.cfg 读取键 文本 'context_window'，缺失时得到 None。
    # used：已消耗的额度；此处设为 从 agent.meta 读取键 文本 'last_context_tokens'，缺失时得到 None 或 0。
    window, used = agent.cfg.get("context_window"), agent.meta.get("last_context_tokens") or 0
    # 将 按 window 且 used 选择两个候选值之一 返回给调用方；本函数到此结束。
    return min(1.0, used / window) if window and used else None


# footer_parts：页脚片段；封装终端会话界面中的这一处理环节。
# 参数 agent：当前 Agent 实例。
def footer_parts(agent: Agent) -> tuple[str, str]:
    """The footer around its context bar: model and effort before it, cost after."""
    # m：当前元数据或正则匹配结果；此处设为 agent.meta。
    # cfg：运行配置；此处设为 agent.cfg。
    m, cfg = agent.meta, agent.cfg
    # after：变更后的状态；此处设为 空列表。
    after = []
    # 分支条件：调用 cost_text（agent） 得到的结果 且 从 m 读取键 'cost_usd'，缺失时用 0 不小于 0.01。
    if cost_text(agent, long=False) and m.get("cost_usd", 0) >= 0.01:
        # after.append：追加到集合，留给后续步骤处理。
        after.append(cost_text(agent, long=False))
    # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
    return f"{cfg.get('model')} · {cfg.get('reasoning_effort')}", " · ".join(after)


# key_text：键文本；封装终端会话界面中的这一处理环节。
# 参数 env：子进程环境变量。
def key_text(env: str) -> str:
    """The key a session signs with, named as /status lists the credentials: "NAME saved" or "NAME in the
    environment" ("" for none)."""
    # 将 按 env 且 从 os.environ 读取键 env，缺失时得到 None 选择两个候选值之一 返回给调用方；本函数到此结束。
    return f"{env} in the environment" if env and os.environ.get(env) else f"{env} saved" if \
        env and providers.api_key(env) else ""


# PLAN_SERVICES：planservices常量，集中定义以保持各处使用一致；此处设为 包含 2 项的元组。
PLAN_SERVICES = ("ChatGPT plan", "GitHub Copilot")      # subscriptions: paid by the month, not by the token


# service_text：服务文本；封装终端会话界面中的这一处理环节。
# 参数 cfg：运行配置。
# 参数 kind：条目或事件类型。
def service_text(cfg: dict[str, Any], kind: str = "") -> str:
    """The service a session's requests go to, in a few words for the sidebar: whose plan or key is being used.
    *kind* is the credential its last call was signed with, when it has made one."""
    # provider：模型协议适配器；此处设为 转换成文本（从 cfg 读取键 'provider'，缺失时得到 None 或 文本 'openai-re…）。
    provider = str(cfg.get("provider") or "openai-responses")
    # base：基准路径或基准状态；此处设为 移除右侧指定字符：str(cfg.get('api_base') or '')（文本 '/'）。
    base = str(cfg.get("api_base") or "").rstrip("/")
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # own：自身；此处设为 调用 str(getattr(providers.get(provider), 'api_base', '') or '').r…（文本 '/'） 得到的…。
        own = str(getattr(providers.get(provider), "api_base", "") or "").rstrip("/")
    # 捕获 Exception，在此执行对应的处理策略。
    except Exception:  # noqa: BLE001  a provider this version does not know
        # 更新 own，采用 文本 ''。
        own = ""
    # 分支条件：provider 等于 providers.COPILOT。
    if provider == providers.COPILOT:
        # 将 文本 'GitHub Copilot' 返回给调用方；本函数到此结束。
        return "GitHub Copilot"
    # 分支条件：base 且 own 且 base 不等于 own。
    if base and own and base != own:
        # a server of the person's own is one service whichever API it is spoken to in: a gateway that serves GPT
        # and Claude is not three
        # 将 调用 urlparse_host（base） 得到的结果 返回给调用方；本函数到此结束。
        return urlparse_host(base)
    # 分支条件：provider 等于 文本 'anthropic'。
    if provider == "anthropic":
        # 将 文本 'Anthropic API' 返回给调用方；本函数到此结束。
        return "Anthropic API"
    # 分支条件：provider 等于 文本 'openai-chat'。
    if provider == "openai-chat":
        # 遍历 调用 session.SERVICES.values 得到的结果；逐项处理以保留条目之间的对应关系。
        # 循环变量 spec：协议配置。
        for spec in session.SERVICES.values():
            # 分支条件：spec 中 'provider' 对应的部分 等于 provider 且 移除右侧指定字符：str(spec.get('api_base') or '')（'/'） 等于 base。
            if spec["provider"] == provider and str(spec.get("api_base") or "").rstrip("/") == base:
                # 将 按变量插值得到的文本 返回给调用方；本函数到此结束。
                return f"{spec['label']} API"
        # 将 按 base 选择两个候选值之一 返回给调用方；本函数到此结束。
        return urlparse_host(base) if base else "No service set"
    # 分支条件：kind 等于 文本 'chatgpt' 或 （kind 不成立 且 调用 plan_signs（cfg） 得到的结果）。
    if kind == "chatgpt" or (not kind and plan_signs(cfg)):
        # 将 文本 'ChatGPT plan' 返回给调用方；本函数到此结束。
        return "ChatGPT plan"
    # 将 文本 'OpenAI API' 返回给调用方；本函数到此结束。
    return "OpenAI API"


# NAME_A_KEY：名称a键常量，集中定义以保持各处使用一致；此处设为 文本 '--api-key-env names one'。
NAME_A_KEY = "--api-key-env names one"     # ends what plan_text says of another address that is sent no key


# plan_text：plan文本；封装终端会话界面中的这一处理环节。
# 参数 agent：当前 Agent 实例。
def plan_text(agent: Agent) -> str:
    """How this session signs its requests: which credential, and the service when it is not the provider's own
    (a gateway). Its words match /status's list of credentials, so the two never seem to disagree."""
    # provider：模型协议适配器；此处设为 转换成文本（从 agent.cfg 读取键 'provider'，缺失时得到 None 或 文本 'ope…）。
    provider = str(agent.cfg.get("provider") or "openai-responses")
    # env：子进程环境变量；此处设为 转换成文本（从 agent.cfg 读取键 'api_key_env'，缺失时得到 None 或 文本 ''）。
    env = str(agent.cfg.get("api_key_env") or "")
    # base：基准路径或基准状态；此处设为 移除右侧指定字符：str(agent.cfg.get('api_base') or '')（文本 '/'）。
    base = str(agent.cfg.get("api_base") or "").rstrip("/")
    # own：自身；此处设为 调用 str(getattr(providers.get(provider), 'api_base', '') or '').r…（文本 '/'） 得到的…。
    own = str(getattr(providers.get(provider), "api_base", "") or "").rstrip("/")
    # via：via；此处设为 按 base 且 own 且 base 不等于 own 选择两个候选值之一。
    via = f" via {urlparse_host(base)}" if base and own and base != own else ""
    # The provider's own key is not sent to another address, so "set OPENAI_API_KEY" would not help there.
    # unnamed：unnamed；此处设为 按 via 且 env 不成立 选择两个候选值之一。
    unnamed = f"no API key{via}: {NAME_A_KEY}" if via and not env else ""
    # 分支条件：provider 等于 文本 'anthropic'。
    if provider == "anthropic":
        # key：查找键；此处设为 调用 key_text（env） 得到的结果。
        key = key_text(env)
        # 将 按 key 选择两个候选值之一 返回给调用方；本函数到此结束。
        return (f"Anthropic API{via} · {key}" if key else f"Anthropic API · {unnamed}" if unnamed
                else "Anthropic API · no key: freehand login anthropic")
    # 分支条件：provider 等于 providers.COPILOT。
    if provider == providers.COPILOT:
        # 将 文本 'Using GitHub Copilot subscription (off… 返回给调用方；本函数到此结束。
        return "Using GitHub Copilot subscription (official SDK)"
    # 分支条件：provider 等于 文本 'openai-chat'。
    if provider == "openai-chat":
        # 将 按变量插值得到的文本 返回给调用方；本函数到此结束。
        return f"{agent.cfg.get('api_base') or 'set api_base'} · {key_text(env) or 'no API key'}"
    # kind：条目或事件类型；此处设为 从 agent.meta 读取键 文本 'auth'，缺失时得到 None 或 文本 ''。
    kind = agent.meta.get("auth") or ""
    # 分支条件：kind 等于 文本 'chatgpt' 或 （kind 不成立 且 调用 plan_signs（agent.cfg） 得到的结果）。
    if kind == "chatgpt" or (not kind and plan_signs(agent.cfg)):
        # 将 按变量插值得到的文本 返回给调用方；本函数到此结束。
        return f"Using ChatGPT plan · Manage usage: {auth.USAGE_URL}"
    # 分支条件：调用 key_text（env） 得到的结果。
    if key_text(env):
        # 将 按变量插值得到的文本 返回给调用方；本函数到此结束。
        return f"Using {key_text(env)}{via}"
    # 分支条件：kind 等于 文本 'api_key'。
    if kind == "api_key":
        # 将 按变量插值得到的文本 返回给调用方；本函数到此结束。
        return f"Using an API key{via}"
    # 将 按 unnamed 选择两个候选值之一 返回给调用方；本函数到此结束。
    return unnamed[0].upper() + unnamed[1:] if unnamed else "Not signed in: /login, or set OPENAI_API_KEY"


# user_item_text：用户条目文本；封装终端会话界面中的这一处理环节。
# 参数 item：当前条目。
def user_item_text(item: Any) -> str:
    """The text of a message the person sent (any provider's format); "" for other items."""
    # 分支条件：调用 isinstance（item, dict） 得到的结果 不成立 或 从 item 读取键 'role'，缺失时得到 None 不等于 文本 'user'。
    if not isinstance(item, dict) or item.get("role") != "user":
        # 将 文本 '' 返回给调用方；本函数到此结束。
        return ""
    # content：消息或文件内容；此处设为 从 item 读取键 文本 'content'，缺失时得到 None。
    content = item.get("content")
    # 分支条件：调用 isinstance（content, str） 得到的结果。
    if isinstance(content, str):
        # 将 content 返回给调用方；本函数到此结束。
        return content
    # 将 拼接片段：' '（遍历并筛选后生成 str(b.get('text', ''))） 返回给调用方；本函数到此结束。
    # 推导式变量 b：从 content or [] 逐项取得；仅在本推导式中使用。
    return " ".join(str(b.get("text", "")) for b in content or [] if isinstance(b, dict))


# short_path：简短路径；封装终端会话界面中的这一处理环节。
# 参数 p：当前路径或处理对象。
def short_path(p: Path) -> str:
    # home：用户数据目录；此处设为 转换成文本（调用 Path.home 得到的结果）。
    home = str(Path.home())
    # s：当前字符串或状态对象；此处设为 转换成文本（p）。
    s = str(p)
    # 将 按 s 等于 home 或 调用 s.startswith（home + os.sep） 得… 选择两个候选值之一 返回给调用方；本函数到此结束。
    return "~" + s[len(home):] if s == home or s.startswith(home + os.sep) else s


# ---- Markdown in the terminal ------------------------------------------------------------------------------------- #
# headings bold (the first level also italic and underlined) without their #s; code blocks unindented and unboxed;
# "-" and "1." for list items; tables in full boxes; a rule is "---"
# _Heading：集中管理Heading相关状态与操作。
class _Heading(Heading):
    # __rich_console__：富文本console；封装终端会话界面中的这一处理环节。
    # 参数 console：终端输出对象。
    # 参数 options：选项集合。
    def __rich_console__(self, console: Console, options: Any) -> Any:
        # 更新 self.text.justify，写入 文本 'left'。
        self.text.justify = "left"
        # 逐项产出 self.text，由调用方按需消费。
        yield self.text


# _CodeBlock：集中管理CodeBlock相关状态与操作。
class _CodeBlock(CodeBlock):
    # __rich_console__：富文本console；封装终端会话界面中的这一处理环节。
    # 参数 console：终端输出对象。
    # 参数 options：选项集合。
    def __rich_console__(self, console: Console, options: Any) -> Any:
        # code：状态码、代码文本或错误代号；此处设为 移除右侧指定字符：str(self.text)。
        code = str(self.text).rstrip()
        # 分支条件：self.lexer_name 属于 包含 4 项的元组。
        if self.lexer_name in ("", "text", "default", "plaintext"):
            # 逐项产出 调用 Text（code） 得到的结果，由调用方按需消费。
            yield Text(code, style="markdown.code")
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # 逐项产出 调用 Syntax（code, self.lexer_name） 得到的结果，由调用方按需消费。
        yield Syntax(code, self.lexer_name, theme=self.theme, word_wrap=True, background_color="default")


# _ListItem：集中管理ListItem相关状态与操作。
class _ListItem(ListItem):
    # render_bullet：渲染bullet；封装终端会话界面中的这一处理环节。
    # 参数 console：终端输出对象。
    # 参数 options：选项集合。
    def render_bullet(self, console: Console, options: Any) -> Any:
        # lines：文本行集合；此处设为 调用 console.render_lines（self.elements, 调用 options.update 得到的结果） 得到的结果。
        lines = console.render_lines(self.elements, options.update(width=options.max_width - 2), style=self.style)
        # 遍历 调用 loop_first（lines） 得到的结果；逐项处理以保留条目之间的对应关系。
        # 循环变量 first：首项或首次处理标记。
        # 循环变量 line：当前一行文本。
        for first, line in loop_first(lines):
            # 逐项产出 调用 Segment（按 first 选择两个候选值之一, 调用 console.get_style（文本 'mar…） 得到的结果，由调用方按需消费。
            yield Segment("- " if first else "  ", console.get_style("markdown.item.bullet", default="none"))
            # 逐项产出 line，由调用方按需消费。
            yield from line
            # 逐项产出 调用 Segment（文本 '\n'） 得到的结果，由调用方按需消费。
            yield Segment("\n")

    # render_number：渲染编号；封装终端会话界面中的这一处理环节。
    # 参数 console：终端输出对象。
    # 参数 options：选项集合。
    # 参数 number：编号。
    # 参数 last_number：上次编号。
    def render_number(self, console: Console, options: Any, number: int, last_number: int) -> Any:
        # width：可用显示宽度；此处设为 由 len(str(last_number)) + 2 计算得到的值。
        width = len(str(last_number)) + 2
        # lines：文本行集合；此处设为 调用 console.render_lines（self.elements, 调用 options.update 得到的结果） 得到的结果。
        lines = console.render_lines(self.elements, options.update(width=options.max_width - width), style=self.style)
        # 遍历 调用 loop_first（lines） 得到的结果；逐项处理以保留条目之间的对应关系。
        # 循环变量 first：首项或首次处理标记。
        # 循环变量 line：当前一行文本。
        for first, line in loop_first(lines):
            # 逐项产出 调用 Segment（按 first 选择两个候选值之一, 调用 console.get_style（文本 'mar…） 得到的结果，由调用方按需消费。
            yield Segment(f"{number}.".ljust(width) if first else " " * width,
                          console.get_style("markdown.item.number", default="none"))
            # 逐项产出 line，由调用方按需消费。
            yield from line
            # 逐项产出 调用 Segment（文本 '\n'） 得到的结果，由调用方按需消费。
            yield Segment("\n")


# _Table：集中管理Table相关状态与操作。
class _Table(TableElement):
    # __rich_console__：富文本console；封装终端会话界面中的这一处理环节。
    # 参数 console：终端输出对象。
    # 参数 options：选项集合。
    def __rich_console__(self, console: Console, options: Any) -> Any:
        # table：查询表；此处设为 调用 Table 得到的结果。
        table = Table(box=box.SQUARE, show_lines=True, style="markdown.table.border")
        # 分支条件：self.header 不是同一对象 空值 None 且 self.header.row 不是同一对象 空值 None。
        if self.header is not None and self.header.row is not None:
            # 遍历 self.header.row.cells；逐项处理以保留条目之间的对应关系。
            # 循环变量 column：column。
            for column in self.header.row.cells:
                # heading：heading；此处设为 建立浅副本，保留原容器：column.content。
                heading = column.content.copy()
                # 更新 heading.justify，写入 文本 'center'。
                heading.justify = "center"
                # table.add_column：执行加入column，传入 heading。
                table.add_column(heading)
        # 分支条件：self.body 不是同一对象 空值 None。
        if self.body is not None:
            # 遍历 self.body.rows；逐项处理以保留条目之间的对应关系。
            # 循环变量 row：当前行。
            for row in self.body.rows:
                # table.add_row：执行加入行，传入 *[cell.content for cell in row.cells]。
                # 推导式变量 cell：从 row.cells 逐项取得；仅在本推导式中使用。
                table.add_row(*[cell.content for cell in row.cells])
        # 逐项产出 table，由调用方按需消费。
        yield table


# _Rule：集中管理Rule相关状态与操作。
class _Rule(HorizontalRule):
    # __rich_console__：富文本console；封装终端会话界面中的这一处理环节。
    # 参数 console：终端输出对象。
    # 参数 options：选项集合。
    def __rich_console__(self, console: Console, options: Any) -> Any:
        # 逐项产出 调用 Text（文本 '---'） 得到的结果，由调用方按需消费。
        yield Text("---", style="markdown.hr")


# Md：集中管理Md相关状态与操作。
class Md(Markdown):
    # elements：elements；此处设为 按字段组织的字典。
    elements = {**Markdown.elements, "heading_open": _Heading, "fence": _CodeBlock, "code_block": _CodeBlock,
                "list_item_open": _ListItem, "table_open": _Table, "hr": _Rule}

    # __init__：初始化对象状态；把跨方法共享的数据保存在实例字段中。
    # 参数 text：当前文本。
    # 参数 code_theme：代码主题。
    def __init__(self, text: str, code_theme: Any = "ansi_dark") -> None:
        # show links as text and address: terminal hyperlinks (OSC 8) came out of the full screen as "8;id=…;https://…"
        # super().__init__：执行init，传入 调用 clean（text） 得到的结果。
        super().__init__(clean(text), code_theme=code_theme, hyperlinks=False)


# Deferred：集中管理Deferred相关状态与操作。
class Deferred:
    """A renderable built when it is drawn, at the width it is drawn at: the full screen draws its log again when
    the terminal's width changes (a resize, Cmd+/Cmd-), and what was fitted to the old width is fitted anew."""

    # __init__：初始化对象状态；把跨方法共享的数据保存在实例字段中。
    # 参数 build：构建。
    # 参数 tag：节点标签。
    def __init__(self, build: Any, tag: str = "") -> None:
        # self.build：构建；此处设为 build。
        self.build = build
        # self.redraw：重绘；此处设为 空值 None。
        self.redraw: Any = None              # set by the full screen's log once printed there
        # self.tag：节点标签；此处设为 tag。
        self.tag = tag                       # "user": a message of yours, which Alt-↑ and Alt-↓ move between

    # bind：bind；封装终端会话界面中的这一处理环节。
    # 参数 redraw：重绘。
    def bind(self, redraw: Any) -> None:
        # self.redraw：重绘；此处设为 redraw。
        self.redraw = redraw

    # changed：已变更；封装终端会话界面中的这一处理环节。
    def changed(self) -> None:
        """Draw it again where it was printed (the full screen only; elsewhere it is printed once, when final)."""
        # 分支条件：self.redraw。
        if self.redraw:
            # self.redraw：执行重绘，传入 。
            self.redraw()

    # __rich_console__：富文本console；封装终端会话界面中的这一处理环节。
    # 参数 console：终端输出对象。
    # 参数 options：选项集合。
    def __rich_console__(self, console: Console, options: Any) -> Any:
        # 逐项产出 调用 self.build 得到的结果，由调用方按需消费。
        yield self.build()


# a run of shell commands is summed up by kind: what it searched, read and listed, and what else it ran
# KINDS：kinds常量，集中定义以保持各处使用一致；此处设为 按字段组织的字典。
KINDS = {"search": ("Searching for", "Searched for", "pattern", "patterns"),
         "read": ("Reading", "Read", "file", "files"),
         "list": ("Listing", "Listed", "directory", "directories"),
         "run": ("Running", "Ran", "shell command", "shell commands")}
# SEARCH：检索常量，集中定义以保持各处使用一致；此处设为 包含 7 项的集合。
SEARCH = {"grep", "rg", "ag", "ack", "find", "fd", "git grep"}
# READ：读取常量，集中定义以保持各处使用一致；此处设为 包含 8 项的集合。
READ = {"cat", "head", "tail", "less", "more", "nl", "wc", "bat"}
# LIST：列表常量，集中定义以保持各处使用一致；此处设为 包含 5 项的集合。
LIST = {"ls", "tree", "du", "exa", "eza"}


# writes to a file (not to /dev/null or another descriptor): `cat > f << EOF` writes, it does not read
# WRITES：writes常量，集中定义以保持各处使用一致；此处设为 调用 re.compile（文本 '(?<![0-9&])>>?\\s*(?!/dev/null\\b|&)\\…） 得到的结果。
WRITES = re.compile(r"(?<![0-9&])>>?\s*(?!/dev/null\b|&)\S|\btee\b|\bsed\s+(?:-\w+\s+)*-i|\s-(?:delete|exec)\b")


# command_kind：命令kind；封装终端会话界面中的这一处理环节。
# 参数 command：要执行的命令。
def command_kind(command: str) -> str:
    """search, read, list or run, from the first command that is not a cd or an export. What writes a file is run."""
    # 分支条件：搜索正则匹配：WRITES（command）。
    if WRITES.search(command):
        # 将 文本 'run' 返回给调用方；本函数到此结束。
        return "run"
    # 遍历 按分隔符拆分文本：re（文本 '\\s*(?:&&|\\|\\||;|\\||\\n)\\s*', 移除首尾指定字符：…）；逐项处理以保留条目之间的对应关系。
    # 循环变量 seg：文本片段。
    for seg in re.split(r"\s*(?:&&|\|\||;|\||\n)\s*", command.strip()):
        # words：单词集合；此处设为 按分隔符拆分文本：seg。
        words = seg.split()
        # 分支条件：words 不成立 或 words 中 0 对应的部分 属于 包含 7 项的元组。
        if not words or words[0] in ("cd", "export", "set", "source", ".", "pushd", "popd"):
            # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
            continue
        # first：首项或首次处理标记；此处设为 按 words 中 :2 对应的部分 等于 包含 2 项的列表 选择两个候选值之一。
        first = "git grep" if words[:2] == ["git", "grep"] else words[0]
        # 将 按 first 属于 SEARCH 选择两个候选值之一 返回给调用方；本函数到此结束。
        return "search" if first in SEARCH else "read" if first in READ else "list" if first in LIST else "run"
    # 将 文本 'run' 返回给调用方；本函数到此结束。
    return "run"


# summary_text：摘要文本；封装终端会话界面中的这一处理环节。
# 参数 commands：命令集合。
# 参数 active：活跃。
def summary_text(commands: list[str], active: bool) -> Text:
    """ "Read 2 files, ran 1 shell command", or while one runs "Reading 2 files, running 1 shell command…"."""
    # counts：数量；此处设为 空字典。
    counts: dict[str, int] = {}
    # 遍历 commands；逐项处理以保留条目之间的对应关系。
    # 循环变量 c：当前字符或组件。
    for c in commands:
        # k：遍历时的键或位置；此处设为 调用 command_kind（c） 得到的结果。
        k = command_kind(c)
        # 更新 counts[k]，写入 由 counts.get(k, 0) + 1 计算得到的值。
        counts[k] = counts.get(k, 0) + 1
    # t：当前文本片段或时间值；此处设为 调用 Text 得到的结果。
    t = Text()
    # 遍历 同时取得序号和元素（遍历并筛选后生成 k）；逐项处理以保留条目之间的对应关系。
    # 循环变量 i：当前遍历位置。
    # 循环变量 kind：条目或事件类型。
    # 推导式变量 k：从 KINDS 逐项取得；仅在本推导式中使用。
    for i, kind in enumerate(k for k in KINDS if k in counts):
        # doing：当前活动；此处设为 KINDS 中 kind 对应的部分。
        # did：did；此处设为 KINDS 中 kind 对应的部分。
        # one：one；此处设为 KINDS 中 kind 对应的部分。
        # many：many；此处设为 KINDS 中 kind 对应的部分。
        doing, did, one, many = KINDS[kind]
        # verb：verb；此处设为 按 active 选择两个候选值之一。
        verb = doing if active else did
        # n：数量或长度；此处设为 counts 中 kind 对应的部分。
        n = counts[kind]
        # t.append：追加到集合，留给后续步骤处理。
        t.append((verb if i == 0 else ", " + verb[0].lower() + verb[1:]) + " ")
        # t.append：追加到集合，留给后续步骤处理。
        t.append(str(n), style="bold")
        # t.append：追加到集合，留给后续步骤处理。
        t.append(" " + (one if n == 1 else many))
    # 分支条件：active。
    if active:
        # t.append：追加到集合，留给后续步骤处理。
        t.append("…")
    # 将 t 返回给调用方；本函数到此结束。
    return t


# ESCAPES：escapes常量，集中定义以保持各处使用一致；此处设为 调用 re.compile（文本 '\\x1b\\[[0-9;?<>=]*[ -/]*[@-~]|\\x1b\\…） 得到的结果。
ESCAPES = re.compile(r"\x1b\[[0-9;?<>=]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[()][A-Z0-9]"
                     r"|[\x00-\x08\x0b-\x1f\x7f]")


# plain_line：纯文本行；封装终端会话界面中的这一处理环节。
# 参数 line：当前一行文本。
def plain_line(line: str) -> str:
    """A line of a command's output as text to show in a cell grid: its colours and other escapes left out."""
    # 将 调用 ESCAPES.sub（文本 '', 调用 line.expandtabs（4） 得到的结果） 得到的结果 返回给调用方；本函数到此结束。
    return ESCAPES.sub("", line.expandtabs(4))


# clean：清理；封装终端会话界面中的这一处理环节。
# 参数 text：当前文本。
def clean(text: Any) -> str:
    """Text from the model or a command with terminal control sequences removed: written raw, they act on the
    terminal (clear the screen, move the cursor, set the clipboard) instead of being read. Newlines and tabs stay."""
    # 将 调用 ESCAPES.sub（文本 '', 转换成文本（text）） 得到的结果 返回给调用方；本函数到此结束。
    return ESCAPES.sub("", str(text))


# paste_lines：粘贴行；封装终端会话界面中的这一处理环节。
# 参数 data：本次读写的数据。
def paste_lines(data: str) -> int:
    """Lines in pasted text as an editor counts them: a newline at the end starts no line of its own."""
    # 将 由 data.rstrip('\n').count('\n') + 1 计算得到的值 返回给调用方；本函数到此结束。
    return data.rstrip("\n").count("\n") + 1


# STOPPED：stopped常量，集中定义以保持各处使用一致；此处设为 文本 '[stopped]'。
STOPPED = "[stopped]"     # the result of a command the person stopped with Esc, which never sent one


# bash_parts：bash片段；封装终端会话界面中的这一处理环节。
# 参数 result：处理结果。
def bash_parts(result: str) -> tuple[str, bool, str]:
    """A bash result as (output, succeeded, status such as "2.0s" or "exit 1 · 2.0s")."""
    # body：请求、响应或文档正文；此处设为 调用 result.rpartition（文本 '\n'） 得到的结果。
    # _：内部辅助操作；此处设为 调用 result.rpartition（文本 '\n'） 得到的结果。
    # tail：保留的尾部；此处设为 调用 result.rpartition（文本 '\n'） 得到的结果。
    body, _, tail = result.rpartition("\n")
    # 分支条件：调用 tail.startswith（文本 '['） 得到的结果 不成立。
    if not tail.startswith("["):
        # 更新 body, tail，采用 包含 2 项的元组。
        body, tail = result, ""
    # ok：是否成功；此处设为 调用 tail.startswith（文本 '[exit 0'） 得到的结果。
    ok = tail.startswith("[exit 0")
    # parts：拆分后的内容片段；此处设为 按 tail 选择两个候选值之一。
    parts = tail.strip("[]").split(", ") if tail else ["not run"]
    # 将 包含 3 项的元组 返回给调用方；本函数到此结束。
    return body, ok, " · ".join(parts[1:] if ok else parts)


# Commands：集中管理Commands相关状态与操作。
class Commands:
    """The shell commands between two other things on the thread, shown as one summary line once they are done."""

    # __init__：初始化对象状态；把跨方法共享的数据保存在实例字段中。
    def __init__(self) -> None:
        # self.calls：本次工具调用集合；此处设为 空列表。
        self.calls: list[dict[str, Any]] = []      # command, result (None while it runs)
        # self.done：是否完成或已完成对象；此处设为 假值 False。
        self.done = False
        # self.block：当前内容块；此处设为 空值 None。
        self.block: Deferred | None = None
        # self.printed：printed；此处设为 假值 False。
        self.printed = False


# tail_lines：tail行；封装终端会话界面中的这一处理环节。
# 参数 body：请求、响应或文档正文。
# 参数 limit：本次操作上限。
# 参数 hint：用户提示。
def tail_lines(body: str, limit: int, hint: str = "") -> list[str]:
    """The last *limit* lines of a command's output, where a failure says why; what is left out is counted first."""
    # lines：文本行集合；此处设为 按换行拆分文本：body.rstrip('\n')。
    lines = body.rstrip("\n").splitlines()
    # 分支条件：计算长度（lines） 不大于 limit。
    if len(lines) <= limit:
        # 将 lines 返回给调用方；本函数到此结束。
        return lines
    # 将 由 [f'… +{len(lines) - limit + 1} earlier lines{hint}'] + lines[… 计算得到的值 返回给调用方；本函数到此结束。
    return [f"… +{len(lines) - limit + 1} earlier lines{hint}"] + lines[-(limit - 1):]


# _rich_wrap：富文本包装；此处设为 Text.wrap。
_rich_wrap = Text.wrap


# _wrap：包装；封装终端会话界面中的这一处理环节。
# 参数 console：终端输出对象。
# 参数 width：可用显示宽度。
# 参数 kwargs：按名称传入的附加参数字典。
def _wrap(self: Text, console: Console, width: int, **kwargs: Any) -> Lines:
    """Text.wrap, and on the full screen a mark at the end of each line it wrapped, which a copy joins to the next
    (rich wraps a line of the text on its own and does not say where it did)."""
    # 分支条件：调用 isinstance（console.file, tui.ScreenLog） 得到的结果 不成立。
    if not isinstance(console.file, tui.ScreenLog):
        # 将 调用 _rich_wrap（self, console） 得到的结果 返回给调用方；本函数到此结束。
        return _rich_wrap(self, console, width, **kwargs)
    # out：逐步构建的输出；此处设为 调用 Lines 得到的结果。
    out = Lines()
    # 遍历 按分隔符拆分文本：self；逐项处理以保留条目之间的对应关系。
    # 循环变量 piece：片段。
    for piece in self.split(allow_blank=True):
        # lines：文本行集合；此处设为 构造列表（调用 _rich_wrap（piece, console） 得到的结果）。
        lines = list(_rich_wrap(piece, console, width, **kwargs))
        # 分支条件：计算长度（lines） 大于 1。
        if len(lines) > 1:
            # source：原始来源；此处设为 建立浅副本，保留原容器：piece。
            source = piece.copy()
            # source.expand_tabs：执行展开tabs，传入 从 kwargs 读取键 文本 'tab_size'，缺失时用 8。
            source.expand_tabs(kwargs.get("tab_size", 8))
            # text：当前文本；此处设为 source.plain。
            # at：当前处理位置或索引；此处设为 0。
            text, at = source.plain, 0
            # 遍历 同时取得序号和元素（lines 中 :-1 对应的部分）；逐项处理以保留条目之间的对应关系。
            # 循环变量 k：遍历时的键或位置。
            # 循环变量 line：当前一行文本。
            for k, line in enumerate(lines[:-1]):
                # shown：最终展示内容；此处设为 移除首尾指定字符：line.plain。
                # after：变更后的状态；此处设为 移除首尾指定字符：lines[k + 1].plain。
                shown, after = line.plain.strip(), lines[k + 1].plain.strip()
                # 分支条件：shown 不成立 或 after 不成立。
                if not shown or not after:
                    # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                    continue
                # 更新 at，采用 调用 text.find（shown, at） 得到的结果。
                at = text.find(shown, at)
                # end：结束位置；此处设为 按 at 不小于 0 选择两个候选值之一。
                end = at + len(shown) if at >= 0 else -1
                # nxt：nxt；此处设为 按 end 不小于 0 选择两个候选值之一。
                nxt = text.find(after, end) if end >= 0 else -1
                # mark：显示标记；此处设为 按 nxt 等于 end，且 不小于 0 选择两个候选值之一。
                mark = tui.WRAP_JOIN if nxt == end >= 0 else tui.WRAP_SPACE
                # 更新 at，采用 调用 max（nxt, 0） 得到的结果。
                at = max(nxt, 0)
                # cut：截断或切分位置；此处设为 计算长度（移除右侧指定字符：line.plain）。
                cut = len(line.plain.rstrip())
                # head：保留的头部；此处设为 按 cut 小于 计算长度（line） 选择两个候选值之一。
                # tail：保留的尾部；此处设为 按 cut 小于 计算长度（line） 选择两个候选值之一。
                head, tail = line.divide([cut]) if cut < len(line) else (line, Text())
                # head.append：追加到集合，留给后续步骤处理。
                head.append(mark)
                # head.append_text：执行追加文本，传入 tail。
                head.append_text(tail)
                # 更新 lines[k]，写入 head。
                lines[k] = head
        # out.extend：批量合并到集合，保留原有顺序。
        out.extend(lines)
    # 将 out 返回给调用方；本函数到此结束。
    return out


# 更新 Text.wrap，写入 _wrap。
Text.wrap = _wrap  # type: ignore[method-assign]


# gutter：gutter；封装终端会话界面中的这一处理环节。
# 参数 console：终端输出对象。
# 参数 mark：显示标记。
# 参数 body：请求、响应或文档正文。
# 参数 rest：剩余待处理内容。
def gutter(console: Console, mark: Text, body: Any, rest: Text | None = None) -> Text:
    """*body* rendered beside *mark* (before its first line) and *rest* (before the others; blank by default),
    without padding: no trailing spaces, and no blank lines above or below (rich puts them around lists and tables)."""
    # 更新 rest，采用 按 rest 不是同一对象 空值 None 选择两个候选值之一。
    rest = rest if rest is not None else Text(" " * mark.cell_len)
    # screen：屏幕；此处设为 调用 isinstance（console.file, tui.ScreenLog） 得到的结果。
    screen = isinstance(console.file, tui.ScreenLog)
    # rows：行记录或屏幕行数；此处设为 空列表。
    rows = []
    # 遍历 调用 console.render_lines（body, 调用 console.options.update 得到的结果） 得到的结果；逐项处理以保留条目之间的对应关系。
    # 循环变量 line：当前一行文本。
    for line in console.render_lines(body, console.options.update(width=max(console.width - mark.cell_len, 10)), pad=False):
        # segs：segs；此处设为 遍历并筛选后生成 seg。
        # 推导式变量 seg：从 line 逐项取得；仅在本推导式中使用。
        segs = [seg for seg in line if not seg.control]
        # 循环条件：segs 且 移除右侧指定字符：segs[-1].text 不成立 且 调用 _shaded（segs[-1]） 得到的结果 不成立；退出由条件变化、break 或返回控制。
        while segs and not segs[-1].text.rstrip() and not _shaded(segs[-1]):
            # segs.pop：取出并移除已处理的成员。
            segs.pop()
        # 分支条件：segs 且 调用 _shaded（segs[-1]） 得到的结果 不成立。
        if segs and not _shaded(segs[-1]):
            # 更新 segs[-1]，写入 调用 Segment（移除右侧指定字符：segs[-1].text, segs[-1].style） 得到的结果。
            segs[-1] = Segment(segs[-1].text.rstrip(), segs[-1].style)
        # rows.append：追加到集合，留给后续步骤处理。
        rows.append(segs)
    # 循环条件：rows 且 rows 中 0 对应的部分 不成立；退出由条件变化、break 或返回控制。
    while rows and not rows[0]:
        # rows.pop：取出并移除已处理的成员。
        rows.pop(0)
    # 循环条件：rows 且 rows 中 -1 对应的部分 不成立；退出由条件变化、break 或返回控制。
    while rows and not rows[-1]:
        # rows.pop：取出并移除已处理的成员。
        rows.pop()
    # out：逐步构建的输出；此处设为 调用 Text 得到的结果。
    out = Text()
    # 遍历 同时取得序号和元素（rows）；逐项处理以保留条目之间的对应关系。
    # 循环变量 i：当前遍历位置。
    for i, segs in enumerate(rows):
        # 分支条件：i。
        if i:
            # out.append：追加到集合，留给后续步骤处理。
            out.append("\n")
        # out.append_text：执行追加文本，传入 按 i 等于 0 选择两个候选值之一。
        out.append_text(mark if i == 0 else rest)
        # 分支条件：screen。
        if screen:                         # a copy starts after it: the thread and the › are not the text
            # out.append：追加到集合，留给后续步骤处理。
            out.append(tui.TEXT_START)
        # 遍历 segs；逐项处理以保留条目之间的对应关系。
        # 循环变量 seg：文本片段。
        for seg in segs:
            # out.append：追加到集合，留给后续步骤处理。
            out.append(seg.text, seg.style)
    # 将 out 返回给调用方；本函数到此结束。
    return out


# _shaded：shaded；封装终端会话界面中的这一处理环节。
# 参数 seg：文本片段。
def _shaded(seg: Segment) -> bool:
    # bg：bg；此处设为 按 seg.style 选择两个候选值之一。
    bg = seg.style.bgcolor if seg.style else None
    # 将 bg 不是同一对象 空值 None 且 bg.is_default 不成立 返回给调用方；本函数到此结束。
    return bg is not None and not bg.is_default


# shimmer：shimmer；封装终端会话界面中的这一处理环节。
# 参数 text：当前文本。
# 参数 now：当前时刻。
# 参数 p：当前路径或处理对象。
# 参数 theme：当前主题。
def shimmer(text: str, now: float, p: dict[str, str], theme: str) -> list[tuple[str, str]]:
    """*text* with a slow band of light running along it, in the accent's own hue."""
    # 将 遍历并筛选后生成 (f'fg:{c}', ch) 返回给调用方；本函数到此结束。
    # 推导式变量 c：从 zip(meter.shimmer(len(text), now, p, theme == 'dark'),… 逐项取得；仅在本推导式中使用。
    # 推导式变量 ch：从 zip(meter.shimmer(len(text), now, p, theme == 'dark'),… 逐项取得；仅在本推导式中使用。
    return [(f"fg:{c}", ch) for c, ch in zip(meter.shimmer(len(text), now, p, theme == "dark"), text)]


# ----------------------------------------------------------------------------------------------------------------- #
# Spinner：集中管理Spinner相关状态与操作。
class Spinner:
    """The activity line for headless runs on a terminal (stderr); interactively the input area shows it instead."""

    # __init__：初始化对象状态；把跨方法共享的数据保存在实例字段中。
    # 参数 stream：流式连接。
    # 参数 draw：绘制。
    # 参数 paint：paint。
    def __init__(self, stream: Any, draw: bool = True, paint: Any = None) -> None:
        # self.stream：流式连接；此处设为 stream。
        self.stream = stream
        # (frame, words) as the text to write, colours included; without one, the terminal's own magenta and faint
        # self.paint：paint；此处设为 paint 或 延后调用的匿名函数。
        # 回调参数 frame：帧；调用匿名函数时才传入。
        # 回调参数 words：单词集合；调用匿名函数时才传入。
        self.paint = paint or (lambda frame, words: f"\033[35m{frame}\033[0m \033[2m{words}\033[0m")
        # self.enabled：已启用；此处设为 draw 且 转换成真假值（调用 getattr(stream, 'isatty', lambda: False) 得到的…）。
        self.enabled = draw and bool(getattr(stream, "isatty", lambda: False)())
        # self._stop：停止；此处设为 空值 None。
        self._stop: threading.Event | None = None
        # self._thread：thread；此处设为 空值 None。
        self._thread: threading.Thread | None = None
        # self.label：用于显示的简短标签；此处设为 空值 None。
        self.label: str | None = None
        # self.t0：计时起点；此处设为 0.0。
        self.t0 = 0.0

    # start：开始；封装终端会话界面中的这一处理环节。
    # 参数 label：用于显示的简短标签。
    def start(self, label: str) -> None:
        # self.stop：执行停止，传入 。
        self.stop()
        # self.label：用于显示的简短标签；此处设为 label。
        # self.t0：计时起点；此处设为 读取当前时间戳：time。
        self.label, self.t0 = label, time.time()
        # 分支条件：self.enabled 不成立。
        if not self.enabled:
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # stop：停止；此处设为 创建跨线程信号：threading。
        # t0：计时起点；此处设为 self.t0。
        stop, t0 = threading.Event(), self.t0

        # spin：spin；封装终端会话界面中的这一处理环节。
        def spin() -> None:
            # i：当前遍历位置；此处设为 0。
            i = 0
            # 循环条件：调用 stop.wait（0.12） 得到的结果 不成立；退出由条件变化、break 或返回控制。
            while not stop.wait(0.12):
                # self.stream.write：把内容写到目标流。
                self.stream.write("\r" + self.paint(FRAMES[i % len(FRAMES)],
                                                    f"{label}… {tui.duration(time.time() - t0)}") + "\033[K")
                # self.stream.flush：把缓冲内容提交到目标。
                self.stream.flush()
                # 更新 i：i += 1；在原有值上应用本次变化。
                i += 1
        # self._stop：停止；此处设为 stop。
        # self._thread：thread；此处设为 调用 threading.Thread 得到的结果。
        self._stop, self._thread = stop, threading.Thread(target=spin, daemon=True)
        # self._thread.start：启动后台操作。
        self._thread.start()

    # stop：停止；封装终端会话界面中的这一处理环节。
    def stop(self) -> None:
        # self.label：用于显示的简短标签；此处设为 空值 None。
        self.label = None
        # 分支条件：self._thread 且 self._stop。
        if self._thread and self._stop:
            # self._stop.set：发出信号或设置状态，通知其他等待方。
            self._stop.set()
            # self._thread.join：等待工作线程或进程结束。
            self._thread.join()
            # self._thread：thread；此处设为 空值 None。
            # self._stop：停止；此处设为 空值 None。
            self._thread = self._stop = None
            # self.stream.write：把内容写到目标流。
            self.stream.write("\r\033[K")
            # self.stream.flush：把缓冲内容提交到目标。
            self.stream.flush()


# Renderer：终端展示器：将流式运行事件转为文字、工具分组与进度反馈。
class Renderer:
    """Shows what the agent does. *live* (interactive): a tool call is printed once it ends, with its outcome, while
    the input area shows it running; otherwise its header is printed when it starts."""

    # THINKING：思考常量，集中定义以保持各处使用一致；此处设为 包含 3 项的元组。
    THINKING = ("titles", "full", "off")
    # TITLE：标题常量，集中定义以保持各处使用一致；此处设为 调用 re.compile（文本 '^\\s*\\*\\*(.+?)\\*\\*\\s*', re.S） 得到的结果。
    TITLE = re.compile(r"^\s*\*\*(.+?)\*\*\s*", re.S)

    # __init__：初始化对象状态；把跨方法共享的数据保存在实例字段中。
    # 参数 console：终端输出对象。
    # 参数 thinking：思考。
    # 参数 draw_spinner：绘制spinner。
    # 参数 live：存活状态。
    # 参数 workdir：任务工作目录。
    # 参数 theme：当前主题。
    def __init__(self, console: Console, thinking: str = "titles", draw_spinner: bool = True, *, live: bool = False,
                 workdir: Path | None = None, theme: str | None = None) -> None:
        # self.c：当前字符或组件；此处设为 console。
        self.c = console
        # self.live：存活状态；此处设为 live。
        self.live = live
        # self.workdir：任务工作目录；此处设为 按 workdir 选择两个候选值之一。
        self.workdir = Path(workdir) if workdir else Path.cwd()
        # self.spinner：spinner；此处设为 调用 Spinner（console.file） 得到的结果。
        self.spinner = Spinner(console.file, draw=draw_spinner and not live, paint=self.paint_spinner)
        # self.open：打开；此处设为 空值 None。
        self.open: str | None = None        # "text" or "reasoning" while streamed lines are in progress
        # self.partial：partial；此处设为 文本 ''。
        self.partial = ""                    # the streamed line not yet complete
        # self.md：Markdown；此处设为 空列表。
        self.md: list[str] = []              # reply lines waiting for the end of their Markdown block
        # self.fence：fence；此处设为 假值 False。
        self.fence = False                   # inside a ``` code block
        # self.in_reply：内部回复；此处设为 假值 False。
        self.in_reply = False                # the current reply already has its bullet
        # self.thinking：思考；此处设为 按 thinking 属于 self.THINKING 选择两个候选值之一。
        self.thinking = thinking if thinking in self.THINKING else "titles"
        # self.summary：摘要或简要状态；此处设为 文本 ''。
        self.summary = ""                    # the reasoning summary part being streamed
        # self.summary_shown：摘要已显示；此处设为 0。
        self.summary_shown = 0               # where the paragraph after its title starts
        # self.printed：printed；此处设为 假值 False。
        self.printed = False                 # anything on screen yet (items are separated by a line)
        # self.in_turn：内部轮次；此处设为 假值 False。
        self.in_turn = False                 # inside a turn: items hang off the thread, gaps are " │"
        # self.last_kind：上次kind；此处设为 空值 None。
        self.last_kind: str | None = None
        # self.phase：phase；此处设为 空值 None。
        self.phase: str | None = None        # thinking | writing | tool, for the live activity line
        # self.phase_t0：phaset0；此处设为 0.0。
        self.phase_t0 = 0.0
        # self.tool：工具；此处设为 空值 None。
        self.tool: tuple[str, dict[str, Any]] | None = None
        # self.title：界面标题；此处设为 空值 None。
        self.title: str | None = None        # the reasoning step under way, shown in the activity line until it ends
        # self.last_output：上次输出；此处设为 空值 None。
        self.last_output: tuple[Any, str] | None = None
        # self.group：分组；此处设为 空值 None。
        self.group: Commands | None = None      # the shell commands under way (live)
        # self.live_blocks：存活状态内容块；此处设为 假值 False。
        self.live_blocks = False             # the console can draw a printed block again (the full screen)
        # self.expanded：已展开；此处设为 假值 False。
        self.expanded = False                # ctrl+o on the full screen: every command with its whole output
        # self.stream_chars：流式数据字符；此处设为 0。
        self.stream_chars = 0                # streamed this turn, for the status line's token count
        # self.retrying：retrying；此处设为 空值 None。
        self.retrying: str | None = None     # why the model call is being tried again, for the activity line
        # self.retry_until：重试终点；此处设为 0.0。
        self.retry_until = 0.0               # when it is tried again, for the line's countdown
        # self.heard：heard；此处设为 假值 False。
        self.heard = False                   # a byte of this model call has come back
        # self.server：服务端对象；此处设为 文本 'the server'。
        self.server = "the server"           # who is waited for, by its host name
        # self.tool_file：工具文件；此处设为 空值 None。
        self.tool_file: str | None = None    # where the running command's output is being written
        # self._tail：保留的尾部；此处设为 包含 2 项的元组。
        self._tail: tuple[Any, list[str]] = (None, [])
        # self.logc：logc；此处设为 空值 None。
        self.logc: Any = None                # the full screen's LogConsole: lets a retry take a cut reply back
        # self.call_state：调用状态；此处设为 空值 None。
        self.call_state: tuple[Any, ...] | None = None
        # self.set_theme：执行设置主题，传入 调用 style.detect（theme） 得到的结果。
        self.set_theme(style.detect(theme))

    # paint_spinner：paintspinner；封装终端会话界面中的这一处理环节。
    # 参数 frame：帧。
    # 参数 words：单词集合。
    def paint_spinner(self, frame: str, words: str) -> str:
        """The headless activity line in the theme's colours, as far as this terminal can show them."""
        # system：系统；此处设为 从 COLOR_SYSTEMS 读取键 self.c.color_system 或 文本 ''，缺失时得到 None。
        system = COLOR_SYSTEMS.get(self.c.color_system or "")
        # 将 由 self.c.get_style('accent').render(frame, color_system=system)… 计算得到的值 返回给调用方；本函数到此结束。
        return (self.c.get_style("accent").render(frame, color_system=system) + " "
                + self.c.get_style("dim").render(words, color_system=system))

    # doing：当前活动；封装终端会话界面中的这一处理环节。
    def doing(self) -> str:
        """What the model is doing right now, for the activity line: the reasoning step under way by its title,
        else writing, running a command, or thinking. A call tried again counts down to its next attempt and says
        why; a call nothing has come back for yet says it waits for the server (no model thinks without a byte)."""
        # 分支条件：self.tool 且 self.tool 中 0 对应的部分 等于 文本 'bash'。
        if self.tool and self.tool[0] == "bash":
            # 将 文本 'Running' 返回给调用方；本函数到此结束。
            return "Running"
        # 分支条件：self.retrying。
        if self.retrying:
            # left：左侧内容或剩余量；此处设为 调用 math.ceil（由 self.retry_until - time.time() 计算得到的值） 得到的结果。
            left = math.ceil(self.retry_until - time.time())
            # 将 按 left 大于 0 选择两个候选值之一 返回给调用方；本函数到此结束。
            return f"Retrying in {left}s · {self.retrying}" if left > 0 else f"Retrying now · {self.retrying}"
        # 分支条件：self.phase 等于 文本 'thinking' 且 self.heard 不成立 且 由 time.time() - self.phase_t0 计算得到的值 大于 WAIT_NOTE_S。
        if self.phase == "thinking" and not self.heard and time.time() - self.phase_t0 > WAIT_NOTE_S:
            # 将 按变量插值得到的文本 返回给调用方；本函数到此结束。
            return f"Waiting for {self.server} to answer"
        # 将 self.title 或 从 {'writing': 'Writing'} 读取键 self.phase 或 ''，缺失时用 文本 'Thinking' 返回给调用方；本函数到此结束。
        return self.title or {"writing": "Writing"}.get(self.phase or "", "Thinking")

    # live_tail：存活状态tail；封装终端会话界面中的这一处理环节。
    # 参数 limit：本次操作上限。
    def live_tail(self, limit: int) -> list[str]:
        """The last lines the running command has written so far (read from its output file, at most every 0.2s)."""
        # path：文件或资源路径；此处设为 self.tool_file。
        path = self.tool_file
        # 分支条件：path 不成立 或 limit 不大于 0。
        if not path or limit <= 0:
            # 将 空列表 返回给调用方；本函数到此结束。
            return []
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # st：当前状态；此处设为 读取文件元数据：os（path）。
            st = os.stat(path)
        # 捕获 OSError，在此执行对应的处理策略。
        except OSError:
            # 将 空列表 返回给调用方；本函数到此结束。
            return []
        # key：查找键；此处设为 包含 3 项的元组。
        key = (path, st.st_size, int(time.time() * 5))
        # 分支条件：self._tail 中 0 对应的部分 不等于 key。
        if self._tail[0] != key:
            # 进入受管理区域：调用 open（path, 文本 'rb'） 得到的结果；退出时由上下文管理器收尾。
            # 区域变量 f：当前文件句柄或回调。
            with open(path, "rb") as f:
                # f.seek：执行seek，传入 调用 max（由 st.st_size - 16384 计算得到的值, 0） 得到的结果。
                f.seek(max(st.st_size - 16384, 0))
                # text：当前文本；此处设为 把字节解码为文本：f.read()（文本 'utf-8', 文本 'replace'）。
                text = f.read().decode("utf-8", "replace")
            # 分支条件：st.st_size 不大于 16384 且 self.tool。
            if st.st_size <= 16384 and self.tool:                  # the file starts with the "$ command" line
                # prefix：前缀；此处设为 按变量插值得到的文本。
                prefix = f"$ {self.tool[1].get('command', '')}\n"
                # 更新 text，采用 按 调用 text.startswith（prefix） 得到的结果 选择两个候选值之一。
                text = text[len(prefix):] if text.startswith(prefix) else text
            # lines：文本行集合；此处设为 遍历并筛选后生成 line.rsplit('\r', 1)[-1]。
            # 推导式变量 line：从 text.replace('\r\n', '\n').rstrip('\n').split('\n') 逐项取得；仅在本推导式中使用。
            lines = [line.rsplit("\r", 1)[-1] for line in text.replace("\r\n", "\n").rstrip("\n").split("\n")]
            # self._tail：保留的尾部；此处设为 包含 2 项的元组。
            # 推导式变量 line：从 lines 逐项取得；仅在本推导式中使用。
            self._tail = (key, [line for line in lines if line.strip()] if text.strip() else [])
        # 将 self._tail 中 1 对应的部分 中 -limit: 对应的部分 返回给调用方；本函数到此结束。
        return self._tail[1][-limit:]

    # output_so_far：输出sofar；封装终端会话界面中的这一处理环节。
    def output_so_far(self) -> str:
        """All the running command has written, for ctrl+o."""
        # path：文件或资源路径；此处设为 self.tool_file。
        path = self.tool_file
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # text：当前文本；此处设为 按 path 选择两个候选值之一。
            text = Path(path).read_text(encoding="utf-8", errors="replace") if path else ""
        # 捕获 OSError，在此执行对应的处理策略。
        except OSError:
            # 将 文本 '' 返回给调用方；本函数到此结束。
            return ""
        # 将 按 调用 text.startswith（'$ '） 得到的结果 且 '\n' 属于 text 选择两个候选值之一 返回给调用方；本函数到此结束。
        return text.split("\n", 1)[1] if text.startswith("$ ") and "\n" in text else text

    # set_theme：设置主题；封装终端会话界面中的这一处理环节。
    # 参数 name：当前名称。
    def set_theme(self, name: str) -> None:
        # 分支条件：调用 getattr（self, 文本 'theme'） 得到的结果 等于 name。
        if getattr(self, "theme", None) == name:
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # 分支条件：调用 hasattr（self, 文本 'theme'） 得到的结果。
        if hasattr(self, "theme"):
            # self.c.pop_theme：执行pop主题，传入 。
            self.c.pop_theme()
        # self.theme：当前主题；此处设为 name。
        self.theme = name
        # self.p：当前路径或处理对象；此处设为 style.PALETTES 中 name 对应的部分。
        self.p = style.PALETTES[name]
        # self.syntax：syntax；此处设为 调用 style.syntax_theme（self.p） 得到的结果。
        self.syntax = style.syntax_theme(self.p)
        # self.c.push_theme：执行推送主题，传入 调用 style.rich_theme（self.p） 得到的结果。
        self.c.push_theme(style.rich_theme(self.p))

    # ---- layout helpers ----------------------------------------------------------------------------------------- #
    # gap：gap；封装终端会话界面中的这一处理环节。
    # 参数 kind：条目或事件类型。
    # 参数 aside：aside。
    def gap(self, kind: str, aside: bool = False) -> None:
        # Something said aside (a command typed mid-turn, a notice) leaves a running command's line to finish where it
        # is: ended here it stayed "Running …" for good and the command's output was printed again below.
        # 分支条件：aside 且 self.group 且 调用 any（(c['result'] is None for c in self.group.calls)） 得到的结果 不成立。
        # 推导式变量 c：从 self.group.calls 逐项取得；仅在本推导式中使用。
        if not (aside and self.group and any(c["result"] is None for c in self.group.calls)):
            # self.end_group：执行结束分组，传入 。
            self.end_group()
        # 分支条件：kind 不等于 文本 'reply'。
        if kind != "reply":
            # self.in_reply：内部回复；此处设为 假值 False。
            self.in_reply = False
        # 分支条件：self.printed。
        if self.printed:
            # self.c.print：输出到指定通道。
            self.c.print(Text(PIPE, style="rule") if self.in_turn else "")
        # self.printed：printed；此处设为 真值 True。
        # self.last_kind：上次kind；此处设为 kind。
        self.printed, self.last_kind = True, kind

    # close_turn：关闭轮次；封装终端会话界面中的这一处理环节。
    # 参数 text：当前文本。
    def close_turn(self, text: Text) -> None:
        """End the thread with its closing branch: the turn's receipt, or what went wrong."""
        # self.close_line：执行关闭行，传入 。
        self.close_line()
        # self.gap：执行gap，传入 文本 'done'。
        self.gap("done")
        # self.c.print：输出到指定通道。
        self.c.print(Deferred(lambda: gutter(self.c, Text(CLOSE, style="rule"), text)), no_wrap=True, crop=False)
        # self.in_turn：内部轮次；此处设为 假值 False。
        self.in_turn = False

    # lead：开头；封装终端会话界面中的这一处理环节。
    def lead(self) -> Text:
        """What a line under the thread starts with: the thread while a turn is open, the same room without one."""
        # 将 按 self.in_turn 选择两个候选值之一 返回给调用方；本函数到此结束。
        return Text(PIPE + "  ", style="rule") if self.in_turn else Text("  ")

    # threaded：threaded；封装终端会话界面中的这一处理环节。
    # 参数 text：当前文本。
    # 参数 lead：开头。
    def threaded(self, text: Text, lead: Text | None = None) -> Deferred:
        """*text* under the thread, wrapped to the width with the thread running down beside every line of it."""
        # 更新 lead，采用 lead 或 调用 self.lead 得到的结果。
        lead = lead or self.lead()
        # 将 调用 Deferred（延后调用的匿名函数） 得到的结果 返回给调用方；本函数到此结束。
        return Deferred(lambda: gutter(self.c, lead, text, lead.copy()))

    # fit：适配；封装终端会话界面中的这一处理环节。
    # 参数 text：当前文本。
    # 参数 margin：margin。
    def fit(self, text: str, margin: int = 7) -> str:
        # 将 调用 tui.fit（text, 调用 max（由 self.c.width - margin 计算得到的值, 20…） 得到的结果 返回给调用方；本函数到此结束。
        return tui.fit(text, max(self.c.width - margin, 20))

    # rel：rel；封装终端会话界面中的这一处理环节。
    # 参数 path：文件或资源路径。
    def rel(self, path: str) -> str:
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # p：当前路径或处理对象；此处设为 构造路径对象（path）。
            p = Path(path)
            # 将 按 调用 p.is_absolute 得到的结果 且 调用 p.is_relative_to… 选择两个候选值之一 返回给调用方；本函数到此结束。
            return str(p.relative_to(self.workdir)) if p.is_absolute() and p.is_relative_to(self.workdir) else path
        # 捕获 ValueError，在此执行对应的处理策略。
        except ValueError:
            # 将 path 返回给调用方；本函数到此结束。
            return path

    # elbow：elbow；封装终端会话界面中的这一处理环节。
    # 参数 lines：文本行集合。
    # 参数 style_：样式。
    # 参数 indent：indent。
    def elbow(self, lines: list[str], style_: str = "dim", indent: str = INDENT) -> Text:
        # t：当前文本片段或时间值；此处设为 调用 Text 得到的结果。
        t = Text()
        # 遍历 同时取得序号和元素（lines）；逐项处理以保留条目之间的对应关系。
        # 循环变量 i：当前遍历位置。
        # 循环变量 line：当前一行文本。
        for i, line in enumerate(lines):
            # t.append：追加到集合，留给后续步骤处理。
            t.append("\n" if i else "")
            # t.append：追加到集合，留给后续步骤处理。
            t.append(indent, style="rule")
            # t.append：追加到集合，留给后续步骤处理。
            t.append(self.fit(clean(line), len(INDENT) + 1), style=style_)
        # 将 t 返回给调用方；本函数到此结束。
        return t

    # ---- streamed text ------------------------------------------------------------------------------------------ #
    # close_line：关闭行；封装终端会话界面中的这一处理环节。
    def close_line(self) -> None:
        # self.spinner.stop：执行停止，传入 。
        self.spinner.stop()
        # 分支条件：self.open。
        if self.open:
            # 分支条件：self.partial。
            if self.partial:
                # self.emit：执行发送事件，传入 self.partial, self.open。
                self.emit(self.partial, self.open)
            # self.partial：partial；此处设为 文本 ''。
            # self.open：打开；此处设为 空值 None。
            self.partial, self.open = "", None
        # self.flush_md：执行提交积累数据Markdown，传入 。
        self.flush_md()

    # flush_md：提交积累数据Markdown；封装终端会话界面中的这一处理环节。
    def flush_md(self) -> None:
        # 分支条件：self.md 不成立。
        if not self.md:
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # text：当前文本；此处设为 拼接片段：'\n'（self.md）。
        # self.md：Markdown；此处设为 空列表。
        # self.fence：fence；此处设为 假值 False。
        text, self.md, self.fence = "\n".join(self.md), [], False
        # self.reply：执行回复，传入 text。
        self.reply(text)

    # reply：回复；封装终端会话界面中的这一处理环节。
    # 参数 text：当前文本。
    # 参数 mark_style：标记样式。
    def reply(self, text: str, mark_style: str = "") -> None:
        # rest：剩余待处理内容；此处设为 调用 Text（由 PIPE + ' ' 计算得到的值） 得到的结果。
        rest = Text(PIPE + "  ", style="rule")
        # 分支条件：self.in_reply。
        if self.in_reply:
            # self.c.print：输出到指定通道。
            self.c.print(Text(PIPE, style="rule"))
            # mark：显示标记；此处设为 rest。
            mark = rest
        else:
            # self.gap：执行gap，传入 文本 'reply'。
            self.gap("reply")
            # self.in_reply：内部回复；此处设为 真值 True。
            self.in_reply = True
            # 更新 mark，采用 调用 Text（BRANCH） 得到的结果。
            mark = Text(BRANCH, style="rule")
            # 分支条件：mark_style。
            if mark_style:
                # mark.append：追加到集合，留给后续步骤处理。
                mark.append("✓ ", style=mark_style)
        # self.c.print：输出到指定通道。
        self.c.print(Deferred(lambda: gutter(self.c, mark, Md(text, self.syntax), rest)), no_wrap=True, crop=False)
        # self.last_kind：上次kind；此处设为 文本 'reply'。
        self.last_kind = "reply"

    # write：写入；封装终端会话界面中的这一处理环节。
    # 参数 text：当前文本。
    # 参数 kind：条目或事件类型。
    def write(self, text: str, kind: str) -> None:
        """Streamed text is shown a line at a time, as each line completes."""
        # 分支条件：self.open 不等于 kind。
        if self.open != kind:
            # self.close_line：执行关闭行，传入 。
            self.close_line()
            # self.open：打开；此处设为 kind。
            self.open = kind
        # 分支条件：kind 等于 文本 'text'。
        if kind == "text":
            # self.phase：phase；此处设为 文本 'writing'。
            self.phase = "writing"
        # 分支条件：self.spinner.enabled 不成立。
        if not self.spinner.enabled:
            # 更新 self.spinner.label，写入 self.spinner.label 或 按 kind 等于 'text' 选择两个候选值之一。
            self.spinner.label = self.spinner.label or ("writing" if kind == "text" else "thinking")
        else:
            # self.spinner.stop：执行停止，传入 。
            self.spinner.stop()
        # 更新 self.partial：self.partial += text；在原有值上应用本次变化。
        self.partial += text
        # 循环条件：文本 '\n' 属于 self.partial；退出由条件变化、break 或返回控制。
        while "\n" in self.partial:
            # line：当前一行文本；此处设为 按分隔符拆分文本：self.partial（文本 '\n', 1）。
            # self.partial：partial；此处设为 按分隔符拆分文本：self.partial（文本 '\n', 1）。
            line, self.partial = self.partial.split("\n", 1)
            # self.emit：执行发送事件，传入 line, kind。
            self.emit(line, kind)

    # emit：把运行事件转换为当前显示模式需要的输出，避免展示逻辑进入 Agent。
    # 参数 line：当前一行文本。
    # 参数 kind：条目或事件类型。
    def emit(self, line: str, kind: str) -> None:
        """Reply text is rendered as Markdown a block at a time: at a blank line, or when a code fence closes."""
        # 分支条件：kind 等于 文本 'reasoning'。
        if kind == "reasoning":
            # self.flush_md：执行提交积累数据Markdown，传入 。
            self.flush_md()
            # 分支条件：移除首尾指定字符：line。
            if line.strip():
                # self.c.print：输出到指定通道。
                self.c.print(self.threaded(Text(clean(line), style="dim italic"), Text(PIPE + " ", style="rule")))
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # stripped：移除包装后内容；此处设为 移除首尾指定字符：line。
        stripped = line.strip()
        # 分支条件：调用 stripped.startswith（包含 2 项的元组） 得到的结果。
        if stripped.startswith(("```", "~~~")):
            # self.md.append：追加到集合，留给后续步骤处理。
            self.md.append(line)
            # self.fence：fence；此处设为 self.fence 不成立。
            self.fence = not self.fence
            # 分支条件：self.fence 不成立。
            if not self.fence:
                # self.flush_md：执行提交积累数据Markdown，传入 。
                self.flush_md()
        # 分支条件：self.fence。
        elif self.fence:
            # self.md.append：追加到集合，留给后续步骤处理。
            self.md.append(line)
        # 分支条件：stripped 不成立。
        elif not stripped:
            # self.flush_md：执行提交积累数据Markdown，传入 。
            self.flush_md()
        else:
            # self.md.append：追加到集合，留给后续步骤处理。
            self.md.append(line)

    # retry：重试；封装终端会话界面中的这一处理环节。
    # 参数 data：本次读写的数据。
    # 参数 fallback：读取失败或缺失时的备用值。
    def retry(self, data: dict[str, Any], *, fallback: bool = False) -> None:
        """A model call is tried again. What the failed attempt had already streamed comes off the screen (the
        retry streams the whole reply again); on the full screen the activity line says why, elsewhere a line."""
        # self.spinner.stop：执行停止，传入 。
        self.spinner.stop()
        # streamed：streamed；此处设为 self.partial 或 self.md 或 self.open。
        streamed = self.partial or self.md or self.open
        # self.partial：partial；此处设为 文本 ''。
        # self.open：打开；此处设为 空值 None。
        # self.md：Markdown；此处设为 空列表。
        # self.fence：fence；此处设为 假值 False。
        self.partial, self.open, self.md, self.fence = "", None, [], False
        # self.summary：摘要或简要状态；此处设为 文本 ''。
        # self.summary_shown：摘要已显示；此处设为 0。
        # self.title：界面标题；此处设为 空值 None。
        self.summary, self.summary_shown, self.title = "", 0, None
        # 分支条件：self.call_state 不是同一对象 空值 None。
        if self.call_state is not None:
            # mark：显示标记；此处设为 self.call_state。
            # self.printed：printed；此处设为 self.call_state。
            # self.last_kind：上次kind；此处设为 self.call_state。
            # self.in_reply：内部回复；此处设为 self.call_state。
            # self.stream_chars：流式数据字符；此处设为 self.call_state。
            mark, self.printed, self.last_kind, self.in_reply, self.stream_chars = self.call_state
            # 分支条件：self.logc 不是同一对象 空值 None。
            if self.logc is not None:
                # self.logc.drop_from：执行drop来自，传入 mark。
                self.logc.drop_from(mark)
                # 更新 streamed，采用 假值 False。
                streamed = False
        # reason：状态或错误原因；此处设为 转换成文本（从 data 读取键 'reason'，缺失时得到 None 或 文本 ''）。
        reason = str(data.get("reason") or "")
        # status：操作状态；此处设为 按 从 data 读取键 文本 'status'，缺失时得到 None 选择两个候选值之一。
        status = (f"HTTP {data['status']}" if data.get("status") else "connection cut" if "cut" in reason
                  else "connection refused" if "refused" in reason
                  else "no answer" if "answer" in reason or "reach" in reason else reason or "failed")
        # detail：详细信息；此处设为 转换成文本（从 data 读取键 'detail'，缺失时得到 None 或 文本 ''）。
        detail = str(data.get("detail") or "")
        # 分支条件：文本 'refused' 属于 reason 且 从 data 读取键 'status'，缺失时得到 None 不成立。
        if "refused" in reason and not data.get("status"):
            # 更新 detail，采用 按变量插值得到的文本。
            detail = f"is the server running at {self.server}?"
        # self.retrying：retrying；此处设为 按 detail 选择两个候选值之一。
        self.retrying = f"{status}: {detail}" if detail else status
        # attempt：尝试；此处设为 从 data 读取键 文本 'attempt'，缺失时用 1。
        # maximum：maximum；此处设为 从 data 读取键 文本 'max_retries'，缺失时得到 None。
        attempt, maximum = data.get("attempt", 1), data.get("max_retries")
        # 分支条件：从 data 读取键 文本 'waiting_for_network'，缺失时得到 None。
        if data.get("waiting_for_network"):
            # 更新 self.retrying，采用 由 'Waiting for network · ' + self.retrying 计算得到的值。
            self.retrying = "Waiting for network · " + self.retrying
        # 分支条件：fallback 不成立。
        if not fallback:
            # 更新 self.retrying：self.retrying += f" · {data.get('layer', 'stream')} retry {at…；在原有值上应用本次变化。
            self.retrying += (f" · {data.get('layer', 'stream')} retry {attempt}/{maximum}" if maximum is not None
                              else f" · attempt {attempt + 1}")
        # self.retry_until：重试终点；此处设为 从 data 读取键 文本 'retry_at'，缺失时得到 None 或 由 time.time() + float(data.get('wait_s'…。
        self.retry_until = data.get("retry_at") or time.time() + float(data.get("wait_s") or 0)
        # 分支条件：fallback。
        if fallback:
            # self.notice：执行notice，传入 self.retrying, 文本 'warn'。
            self.notice(self.retrying, "warn")
        # 分支条件：self.live 不成立。
        elif not self.live:
            # said：已输出；此处设为 按 从 data 读取键 文本 'detail'，缺失时得到 None 选择两个候选值之一。
            said = f": {data['detail']}" if data.get("detail") else ""
            # count：已处理数量；此处设为 按 maximum 不是同一对象 空值 None 选择两个候选值之一。
            count = f"retry {attempt}/{maximum}" if maximum is not None else f"attempt {attempt + 1}"
            # self.notice：执行notice，传入 按变量插值得到的文本, 文本 'warn'。
            self.notice(f"⚠ {data.get('reason')}{said}; retrying in {data.get('wait_s', 0):.1f}s ({count})", "warn")
        # 分支条件：streamed。
        if streamed:                               # printed where it cannot be taken back
            # self.notice：执行notice，传入 文本 'The reply was cut off; it starts again…, 文本 'dim'。
            self.notice("The reply was cut off; it starts again below.", "dim")
        # self.spinner.start：启动后台操作。
        self.spinner.start("thinking")

    # __call__：调用；封装终端会话界面中的这一处理环节。
    # 参数 kind：条目或事件类型。
    # 参数 data：本次读写的数据。
    def __call__(self, kind: str, data: dict[str, Any]) -> None:
        # 分支条件：kind 等于 文本 'model_call'。
        if kind == "model_call":
            # self.settle：执行settle，传入 。
            self.settle()
            # self.in_reply：内部回复；此处设为 假值 False。
            self.in_reply = False
            # self.retrying：retrying；此处设为 空值 None。
            # self.heard：heard；此处设为 假值 False。
            self.retrying, self.heard = None, False
            # self.phase：phase；此处设为 文本 'thinking'。
            # self.phase_t0：phaset0；此处设为 读取当前时间戳：time。
            self.phase, self.phase_t0 = "thinking", time.time()
            # self.call_state：调用状态；此处设为 包含 5 项的元组。
            self.call_state = (self.logc.mark() if self.logc is not None else 0, self.printed, self.last_kind,
                               self.in_reply, self.stream_chars)
            # self.spinner.start：启动后台操作。
            self.spinner.start("thinking")
        # 分支条件：kind 等于 文本 'retry'。
        elif kind == "retry":
            # self.retry：执行重试，传入 data。
            self.retry(data)
        # 分支条件：kind 等于 文本 'transport_fallback'。
        elif kind == "transport_fallback":
            # self.retry：执行重试，传入 按字段组织的字典。
            self.retry({"reason": data["message"], "detail": data.get("detail", ""), "wait_s": 0}, fallback=True)
        # 分支条件：kind 等于 文本 'stream'。
        elif kind == "stream":
            # 更新 self.retrying, self.heard，采用 包含 2 项的元组。
            self.retrying, self.heard = None, True
            # event：当前事件；此处设为 data 中 文本 'event' 对应的部分。
            # d：当前目录或记录；此处设为 data 中 文本 'data' 对应的部分。
            event, d = data["event"], data["data"]
            # 分支条件：event 等于 文本 'response.output_text.delta'。
            if event == "response.output_text.delta":
                # self.settle：执行settle，传入 。
                self.settle()
                # 更新 self.stream_chars：self.stream_chars += len(d.get('delta', ''))；在原有值上应用本次变化。
                self.stream_chars += len(d.get("delta", ""))
                # self.write：把内容写到目标流。
                self.write(d.get("delta", ""), "text")
            # 分支条件：event 等于 文本 'response.reasoning_summary_part.added'。
            elif event == "response.reasoning_summary_part.added":
                # self.settle：执行settle，传入 。
                self.settle()
            # 分支条件：event 等于 文本 'response.reasoning_summary_text.delta'。
            elif event == "response.reasoning_summary_text.delta":
                # 更新 self.stream_chars：self.stream_chars += len(d.get('delta', ''))；在原有值上应用本次变化。
                self.stream_chars += len(d.get("delta", ""))
                # 更新 self.summary：self.summary += d.get('delta', '')；在原有值上应用本次变化。
                self.summary += d.get("delta", "")
                # self.find_title：执行查找标题，传入 。
                self.find_title(final=False)
            # 分支条件：event 等于 文本 'response.reasoning_summary_part.done'。
            elif event == "response.reasoning_summary_part.done":
                # self.find_title：执行查找标题，传入 。
                self.find_title(final=True)
            # 分支条件：event 属于 包含 2 项的元组。
            elif event in ("response.output_item.done", "response.completed"):
                # self.settle：执行settle，传入 。
                self.settle()
                # 分支条件：self.open。
                if self.open:
                    # self.close_line：执行关闭行，传入 。
                    self.close_line()
                    # 分支条件：event 不等于 文本 'response.completed'。
                    if event != "response.completed":
                        # self.spinner.start：启动后台操作。
                        self.spinner.start("thinking")
        # 分支条件：kind 等于 文本 'tool_start'。
        elif kind == "tool_start":
            # self.settle：执行settle，传入 。
            self.settle()
            # self.tool_file：工具文件；此处设为 从 data 读取键 文本 'output'，缺失时得到 None。
            # self._tail：保留的尾部；此处设为 包含 2 项的元组。
            self.tool_file, self._tail = data.get("output"), (None, [])
            # self.tool_start：执行工具开始，传入 data 中 文本 'name' 对应的部分, data 中 文本 'args' 对应的部分。
            self.tool_start(data["name"], data["args"])
        # 分支条件：kind 等于 文本 'tool_end'。
        elif kind == "tool_end":
            # self.tool_end：执行工具结束，传入 data 中 文本 'name' 对应的部分, data 中 文本 'args' 对应的部分, 转换成文本（data 中 文本 …。
            self.tool_end(data["name"], data["args"], str(data["result"]))
        # 分支条件：kind 等于 文本 'compaction_start'。
        elif kind == "compaction_start":
            # self.spinner.start：启动后台操作。
            self.spinner.start("compacting context")
        # 分支条件：kind 属于 包含 2 项的元组。
        elif kind in ("compaction", "compaction_failed"):
            # self.notice：执行notice，传入 调用 compaction_note（data） 得到的结果, 按 从 data 读取键 文本 'error'，缺失时得到 No…。
            self.notice(compaction_note(data), "warn" if data.get("error") else "dim")
            # self.spinner.start：启动后台操作。
            self.spinner.start("thinking")
        # 分支条件：kind 等于 文本 'transcript_edit'。
        elif kind == "transcript_edit":
            self.images_viewed(data) if data.get("viewed") else self.context_edit(data)
        # 分支条件：kind 等于 文本 'delivered'。
        elif kind == "delivered":
            # self.user：执行用户，传入 转换成文本（从 data 读取键 文本 'text'，缺失时用 文本 ''）。
            self.user(str(data.get("text", "")))

    # find_title：查找标题；封装终端会话界面中的这一处理环节。
    # 参数 final：最终值。
    def find_title(self, final: bool) -> None:
        """Reasoning summaries arrive as "**Title**" followed by a paragraph. While the step is under way its title is
        the activity line; a summary without a bold title gets its first line once complete."""
        # 分支条件：self.title 不是同一对象 空值 None。
        if self.title is not None:
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # match：正则匹配结果；此处设为 从起始位置尝试正则匹配：self.TITLE（self.summary）。
        match = self.TITLE.match(self.summary)
        # 分支条件：match。
        if match:
            # self.title：界面标题；此处设为 移除首尾指定字符：match.group(1)。
            # self.summary_shown：摘要已显示；此处设为 调用 match.end 得到的结果。
            self.title, self.summary_shown = match.group(1).strip(), match.end()
        # 分支条件：final 且 移除首尾指定字符：self.summary。
        elif final and self.summary.strip():
            # first：首项或首次处理标记；此处设为 按换行拆分文本：self.summary.strip() 中 0 对应的部分。
            first = self.summary.strip().splitlines()[0]
            # 更新 self.title, self.summary_shown，采用 包含 2 项的元组。
            self.title, self.summary_shown = first[:100], self.summary.index(first) + len(first)

    # settle：settle；封装终端会话界面中的这一处理环节。
    # 参数 finished：finished。
    def settle(self, finished: bool = True) -> None:
        """A reasoning step has ended: titles mode leaves one line in the past tense ("◇ Clarified …"), full mode
        adds the paragraph, off shows nothing. A step cut short keeps its -ing title. The full text stays in the
        transcript either way."""
        # self.find_title：执行查找标题，传入 。
        self.find_title(final=True)
        # title：界面标题；此处设为 self.title。
        # body：请求、响应或文档正文；此处设为 移除首尾指定字符：self.summary[self.summary_shown:]。
        title, body = self.title, self.summary[self.summary_shown:].strip()
        # self.title：界面标题；此处设为 空值 None。
        # self.summary：摘要或简要状态；此处设为 文本 ''。
        # self.summary_shown：摘要已显示；此处设为 0。
        self.title, self.summary, self.summary_shown = None, "", 0
        # the interactive conversation leaves thinking out unless /thinking full is set
        # 分支条件：title 是同一对象 空值 None 或 self.thinking 等于 文本 'off' 或 （self.live 且 self.thinking 不等于 'full'）。
        if title is None or self.thinking == "off" or (self.live and self.thinking != "full"):
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # self.close_line：执行关闭行，传入 。
        self.close_line()
        # self.gap：执行gap，传入 文本 'reasoning'。
        self.gap("reasoning")
        # self.c.print：输出到指定通道。
        self.c.print(Text(" ◇ " + clean(past_tense(title) if finished else title)))
        # 分支条件：self.thinking 等于 文本 'full'。
        if self.thinking == "full":
            # 遍历 按换行拆分文本：body；逐项处理以保留条目之间的对应关系。
            # 循环变量 line：当前一行文本。
            for line in body.splitlines():
                # 分支条件：移除首尾指定字符：line。
                if line.strip():                          # under its title, which starts a cell left of a reply
                    # self.c.print：输出到指定通道。
                    self.c.print(self.threaded(Text(clean(line), style="dim italic"), Text(PIPE + " ", style="rule")))
        # self.spinner.start：启动后台操作。
        self.spinner.start("thinking")

    # ---- people ------------------------------------------------------------------------------------------------- #
    # user：用户；封装终端会话界面中的这一处理环节。
    # 参数 text：当前文本。
    # 参数 attachments：附件。
    def user(self, text: str, attachments: list[str] | None = None) -> None:
        # self.close_line：执行关闭行，传入 。
        self.close_line()
        # self.gap：执行gap，传入 文本 'user'。
        self.gap("user")
        # lines：文本行集合；此处设为 按换行拆分文本：text 或 包含 1 项的列表。
        lines = text.splitlines() or [""]
        # 分支条件：计算长度（lines） 大于 12。
        if len(lines) > 12:            # the end stays in sight: a question asked after a long paste is there
            # 更新 lines，采用 由 lines[:6] + [f'… {len(lines) - 9} more lines'] + lines[-3:] 计算得到的值。
            lines = lines[:6] + [f"… {len(lines) - 9} more lines"] + lines[-3:]
        # body：请求、响应或文档正文；此处设为 调用 Text（拼接片段：'\n'（遍历并筛选后生成 clean(line)）） 得到的结果。
        # 推导式变量 line：从 lines 逐项取得；仅在本推导式中使用。
        body = Text("\n".join(clean(line) for line in lines), style="bold")
        # 遍历 attachments 或 空列表；逐项处理以保留条目之间的对应关系。
        # 循环变量 label：用于显示的简短标签。
        for label in attachments or []:
            # body.append：追加到集合，留给后续步骤处理。
            body.append("\n⎿  " + label, style="dim")
        # a shaded band across the full width sets what you sent apart from the thread (the input stays clear)
        # band_：band；封装终端会话界面中的这一处理环节。
        def band_() -> Text:
            # band：band；此处设为 调用 Text 得到的结果。
            band = Text(style="band")
            # 遍历 同时取得序号和元素（按分隔符拆分文本：gutter(self.c, Text(' › ', style='acce…）；逐项处理以保留条目之间的对应关系。
            # 循环变量 i：当前遍历位置。
            # 循环变量 line：当前一行文本。
            for i, line in enumerate(gutter(self.c, Text(" › ", style="accent.bold"), body).split("\n")):
                # line.pad_right：执行padright，传入 调用 max（由 self.c.width - line.cell_len 计算得到的值, 0） 得到的结果。
                line.pad_right(max(self.c.width - line.cell_len, 0))
                # band.append_text：执行追加文本，传入 按 i 选择两个候选值之一。
                band.append_text(Text("\n") + line if i else line)
            # 将 band 返回给调用方；本函数到此结束。
            return band
        # self.c.print：输出到指定通道。
        self.c.print(Deferred(band_, tag="user"), no_wrap=True, crop=True)
        # self.in_turn：内部轮次；此处设为 真值 True。
        self.in_turn = True

    # command：命令；封装终端会话界面中的这一处理环节。
    # 参数 text：当前文本。
    def command(self, text: str) -> None:
        """A slash command as it was typed. Not on a band and not the start of a turn: it is a word to Freehand,
        not to the model, and its answer follows right under it."""
        # self.close_line：执行关闭行，传入 。
        self.close_line()
        # self.gap：执行gap，传入 文本 'command'。
        self.gap("command", aside=True)
        # self.c.print：输出到指定通道。
        self.c.print(Deferred(lambda: gutter(self.c, Text(" › ", style="accent.bold"), Text(clean(text)))))

    # shell：shell；封装终端会话界面中的这一处理环节。
    # 参数 command：要执行的命令。
    # 参数 rc：子进程退出码。
    # 参数 output：输出内容。
    def shell(self, command: str, rc: int, output: str) -> None:
        # self.gap：执行gap，传入 文本 'shell'。
        self.gap("shell")
        # head：保留的头部；此处设为 调用 Text（文本 ' ! '） 得到的结果。
        head = Text(" ! ", style="shell.bold")
        # head.append：追加到集合，留给后续步骤处理。
        head.append(clean(command), style="shell")
        # self.c.print：输出到指定通道。
        self.c.print(head)
        # your own command between turns has no thread to hang on
        # you ran it to see it: most of a screen of it stays in sight, not the model's six lines
        # self.output_lines：执行输出行，传入 output, 按 rc 等于 0 选择两个候选值之一, 按 self.in_turn 选择两个候选值之一。
        self.output_lines(output, "" if rc == 0 else f"exit {rc}", INDENT if self.in_turn else " " * len(INDENT),
                          keep=max(self.c.height - 12, 20) if self.live else 40)
        # self.last_output：上次输出；此处设为 包含 2 项的元组。
        self.last_output = (head, output)

    # info：信息；封装终端会话界面中的这一处理环节。
    # 参数 renderable：renderable。
    # 参数 kind：条目或事件类型。
    def info(self, renderable: Any, kind: str = "info") -> None:
        """A command's answer, indented under the command (beside the thread when a turn is under way)."""
        # self.close_line：执行关闭行，传入 。
        self.close_line()
        # lead：开头；此处设为 调用 self.lead 得到的结果。
        lead = self.lead()
        # self.c.print：输出到指定通道。
        self.c.print(Deferred(lambda: gutter(self.c, lead, renderable, lead.copy())), no_wrap=True, crop=False)
        # self.printed：printed；此处设为 真值 True。
        # self.last_kind：上次kind；此处设为 kind。
        self.printed, self.last_kind = True, kind

    # notice：notice；封装终端会话界面中的这一处理环节。
    # 参数 text：当前文本。
    # 参数 style_：样式。
    def notice(self, text: str, style_: str = "dim") -> None:
        # self.close_line：执行关闭行，传入 。
        self.close_line()
        # self.gap：执行gap，传入 文本 'notice'。
        self.gap("notice", aside=True)
        # self.c.print：输出到指定通道。
        self.c.print(self.threaded(Text(clean(text), style=style_)))

    # interrupted：中断；封装终端会话界面中的这一处理环节。
    def interrupted(self) -> None:
        # 分支条件：self.group 且 self.group.calls 且 self.group.calls[-1] 中 'result' 对应的部分 是同一对象 空值 None。
        if self.group and self.group.calls and self.group.calls[-1]["result"] is None:
            # 更新 self.group.calls[-1]['result']，写入 STOPPED。
            self.group.calls[-1]["result"] = STOPPED      # its run reads "Ran …", not "Running …", from here on
        # self.settle：执行settle，传入 。
        self.settle(finished=False)
        # t：当前文本片段或时间值；此处设为 调用 Text（文本 'Interrupted'） 得到的结果。
        t = Text("Interrupted", style="err")
        # t.append：追加到集合，留给后续步骤处理。
        t.append(" · tell the model what to do instead", style="dim")
        # self.close_turn：执行关闭轮次，传入 t。
        self.close_turn(t)

    # ---- tools -------------------------------------------------------------------------------------------------- #
    # header_parts：header片段；封装终端会话界面中的这一处理环节。
    # 参数 name：当前名称。
    # 参数 args：解析后的参数。
    # 参数 room：可用空间。
    def header_parts(self, name: str, args: dict[str, Any], room: int) -> list[tuple[str, str]]:
        """A tool call as (style, text) pieces that fit in *room* cells: $ and the command (its first line, cut
        where the room ends), or the tool's name and arguments."""
        # 分支条件：name 等于 文本 'bash'。
        if name == "bash":
            # lines：文本行集合；此处设为 按换行拆分文本：clean(args.get('command', '')).strip() 或 包含 1 项的列表。
            lines = clean(args.get("command", "")).strip().splitlines() or [""]
            # notes：待追加说明集合；此处设为 空列表。
            notes = []
            # 分支条件：计算长度（lines） 大于 1。
            if len(lines) > 1:
                # notes.append：追加到集合，留给后续步骤处理。
                notes.append(("dim", f" +{len(lines) - 1} line{'s' * (len(lines) > 2)}"))
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # 分支条件：从 args 读取键 文本 'timeout_s'，缺失时得到 None。
                if args.get("timeout_s"):
                    # notes.append：追加到集合，留给后续步骤处理。
                    notes.append(("dim", f" · timeout {tui.duration(float(args['timeout_s']))}"))
            # 捕获 (TypeError, ValueError)，在此执行对应的处理策略。
            except (TypeError, ValueError):
                # 此分支不追加操作；是否继续或结束由外层流程决定。
                pass
            # 更新 room：room -= 2 + sum((len(text) for _, text in notes))；在原有值上应用本次变化。
            # 推导式变量 _：从 notes 逐项取得；仅在本推导式中使用。
            # 推导式变量 text：从 notes 逐项取得；仅在本推导式中使用。
            room -= 2 + sum(len(text) for _, text in notes)
            # 将 包含 3 项的列表 返回给调用方；本函数到此结束。
            return [("shell", "$ "), ("", tui.fit(lines[0], max(room, 12))), *notes]
        # shown：最终展示内容；此处设为 调用 tui.fit（调用 clean（序列化为 JSON 文本：json（args）） 得到的结果, 调用 max…） 得到的结果。
        shown = tui.fit(clean(json.dumps(args, ensure_ascii=False)), max(room - len(str(name)) - 2, 12))
        # 将 包含 2 项的列表 返回给调用方；本函数到此结束。
        return [("bold", str(name)), ("", f"({shown})")]

    # header：header；封装终端会话界面中的这一处理环节。
    # 参数 name：当前名称。
    # 参数 args：解析后的参数。
    # 参数 meta：会话统计与状态元数据。
    # 参数 parts：拆分后的内容片段。
    # 参数 lead：开头。
    def header(self, name: str, args: dict[str, Any], meta: Text | None = None,
               parts: list[tuple[str, str]] | None = None, lead: str = BRANCH) -> Text:
        """A branch of the thread: the tool call, and on its right what came of it. On a very wide terminal the
        right edge is taken as column 110, so the outcome stays within sight of the call."""
        # edge：edge；此处设为 由 min(self.c.width, 110) - 1 计算得到的值。
        edge = min(self.c.width, 110) - 1
        # t：当前文本片段或时间值；此处设为 调用 Text 得到的结果。
        t = Text()
        # t.append：追加到集合，留给后续步骤处理。
        t.append(lead, style="rule")
        # room：可用空间；此处设为 由 edge - len(lead) - (meta.cell_len + 2 if meta else 0) 计算得到的值。
        room = edge - len(lead) - (meta.cell_len + 2 if meta else 0)
        # 遍历 parts 或 调用 self.header_parts（name, args） 得到的结果；逐项处理以保留条目之间的对应关系。
        # 循环变量 st：当前状态。
        # 循环变量 piece：片段。
        for st, piece in parts or self.header_parts(name, args, room):
            # t.append：追加到集合，留给后续步骤处理。
            t.append(piece, style=st or None)
        # 分支条件：meta。
        if meta:
            # t.append：追加到集合，留给后续步骤处理。
            t.append(" " * max(2, edge - t.cell_len - meta.cell_len))
            # t.append_text：执行追加文本，传入 meta。
            t.append_text(meta)
        # 将 t 返回给调用方；本函数到此结束。
        return t

    # tool_start：工具开始；封装终端会话界面中的这一处理环节。
    # 参数 name：当前名称。
    # 参数 args：解析后的参数。
    def tool_start(self, name: str, args: dict[str, Any]) -> None:
        # self.close_line：执行关闭行，传入 。
        self.close_line()
        # self.tool：工具；此处设为 包含 2 项的元组。
        # self.phase：phase；此处设为 文本 'tool'。
        # self.phase_t0：phaset0；此处设为 读取当前时间戳：time。
        self.tool, self.phase, self.phase_t0 = (name, args), "tool", time.time()
        # 分支条件：self.live 且 name 等于 文本 'bash'。
        if self.live and name == "bash":
            # g：当前分组或绿色通道；此处设为 self.group。
            g = self.group
            # 分支条件：g 是同一对象 空值 None。
            if g is None:
                # self.gap：执行gap，传入 文本 'tool'。
                self.gap("tool")
                # self.group：分组；此处设为 调用 Commands 得到的结果。
                g = self.group = Commands()
                # 更新 g.block，写入 调用 Deferred（延后调用的匿名函数） 得到的结果。
                g.block = Deferred(lambda: self.group_text(g))
                # 分支条件：self.live_blocks。
                if self.live_blocks:
                    # self.c.print：输出到指定通道。
                    self.c.print(g.block, no_wrap=True, crop=False)
                    # 更新 g.printed，写入 真值 True。
                    g.printed = True
            # g.calls.append：追加到集合，留给后续步骤处理。
            g.calls.append({"command": str(args.get("command", "")), "args": args, "result": None})
            # g.block.changed：执行已变更，传入 。
            g.block.changed()
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # 分支条件：self.live。
        if self.live:
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # self.gap：执行gap，传入 文本 'tool'。
        self.gap("tool")
        # self.c.print：输出到指定通道。
        self.c.print(Deferred(lambda: self.header(name, args)))
        # 分支条件：name 等于 文本 'bash'。
        if name == "bash":
            # self.spinner.start：启动后台操作。
            self.spinner.start("running")

    # tool_end：工具结束；封装终端会话界面中的这一处理环节。
    # 参数 name：当前名称。
    # 参数 args：解析后的参数。
    # 参数 result：处理结果。
    def tool_end(self, name: str, args: dict[str, Any], result: str) -> None:
        # self.spinner.stop：执行停止，传入 。
        self.spinner.stop()
        # self.tool：工具；此处设为 空值 None。
        # self.phase：phase；此处设为 文本 'thinking'。
        # self.phase_t0：phaset0；此处设为 读取当前时间戳：time。
        self.tool, self.phase, self.phase_t0 = None, "thinking", time.time()
        # self.tool_file：工具文件；此处设为 空值 None。
        # self.heard：heard；此处设为 真值 True。
        self.tool_file, self.heard = None, True
        # 分支条件：name 等于 文本 'bash' 且 self.live 且 self.group。
        if name == "bash" and self.live and self.group:
            # g：当前分组或绿色通道；此处设为 self.group。
            g = self.group
            # running：running；此处设为 遍历并筛选后生成 c。
            # 推导式变量 c：从 g.calls 逐项取得；仅在本推导式中使用。
            running = [c for c in g.calls if c["result"] is None]
            # 分支条件：running。
            if running:
                # 更新 running[0]['result']，写入 result。
                running[0]["result"] = result
            # body：请求、响应或文档正文；此处设为 调用 bash_parts（result） 得到的结果。
            # ok：是否成功；此处设为 调用 bash_parts（result） 得到的结果。
            # status：操作状态；此处设为 调用 bash_parts（result） 得到的结果。
            body, ok, status = bash_parts(result)
            # self.last_output：上次输出；此处设为 包含 2 项的元组。
            self.last_output = (Deferred(lambda: self.header(name, args, Text(status, style="dim" if ok else "err"))),
                                result)
            # g.block.changed：执行已变更，传入 。
            g.block.changed()
        # 分支条件：name 等于 文本 'bash'。
        elif name == "bash":
            # 更新 body, ok, status，采用 调用 bash_parts（result） 得到的结果。
            body, ok, status = bash_parts(result)
            # head：保留的头部；此处设为 调用 Deferred（延后调用的匿名函数） 得到的结果。
            head = Deferred(lambda: self.header(name, args, Text(status, style="dim" if ok else "err")))
            # 分支条件：self.live。
            if self.live:
                # self.gap：执行gap，传入 文本 'tool'。
                self.gap("tool")
                # self.c.print：输出到指定通道。
                self.c.print(head)
            # self.output_lines：执行输出行，传入 body, 按 self.live 或 ok 选择两个候选值之一。
            self.output_lines(body, "" if self.live or ok else status)
            # 更新 self.last_output，采用 包含 2 项的元组。
            self.last_output = (head, result)
        else:
            # self.result：执行结果，传入 name, args, 假值 False, 按换行拆分文本：result 中 :3 对应的部分。
            self.result(name, args, False, result.splitlines()[:3])

    # end_group：结束分组；封装终端会话界面中的这一处理环节。
    def end_group(self) -> None:
        """The run of commands is over: it becomes its summary line (printed now where it could not be drawn live)."""
        # g：当前分组或绿色通道；此处设为 self.group。
        # self.group：分组；此处设为 空值 None。
        g, self.group = self.group, None
        # 分支条件：g 是同一对象 空值 None 或 g.block 是同一对象 空值 None。
        if g is None or g.block is None:
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # 更新 g.done，写入 真值 True。
        g.done = True
        # 分支条件：g.printed。
        if g.printed:
            # g.block.changed：执行已变更，传入 。
            g.block.changed()
        else:
            # self.c.print：输出到指定通道。
            self.c.print(g.block, no_wrap=True, crop=False)

    # group_text：分组文本；封装终端会话界面中的这一处理环节。
    # 参数 g：当前分组或绿色通道。
    def group_text(self, g: Commands) -> Text:
        """Summary line: "Ran 2 shell commands" once done, "Running …" while one runs (the activity line names
        it and times it). A command that failed stays in sight under the summary, with the end of its output; with
        ctrl+o every command is there, with its status and its whole output."""
        # 分支条件：self.expanded。
        if self.expanded:
            # 将 调用 self.group_detail（g） 得到的结果 返回给调用方；本函数到此结束。
            return self.group_detail(g)
        # commands：命令集合；此处设为 遍历并筛选后生成 c['command']。
        # 推导式变量 c：从 g.calls 逐项取得；仅在本推导式中使用。
        commands = [c["command"] for c in g.calls]
        # running：running；此处设为 转换成真假值（g.calls） 且 g.calls[-1] 中 'result' 对应的部分 是同一对象 空值 None。
        running = bool(g.calls) and g.calls[-1]["result"] is None
        # line：当前一行文本；此处设为 调用 summary_text（commands） 得到的结果。
        line = summary_text(commands, active=running)
        # failed：failed；此处设为 遍历并筛选后生成 c。
        # 推导式变量 c：从 g.calls 逐项取得；仅在本推导式中使用。
        failed = [c for c in g.calls if c["result"] not in (None, STOPPED) and not bash_parts(c["result"])[1]]
        # 分支条件：running 不成立。
        if not running:
            # line.stylize：执行stylize，传入 文本 'dim'。
            line.stylize("dim")
        # 分支条件：failed。
        if failed:
            # line.append：追加到集合，留给后续步骤处理。
            line.append(f" · {len(failed)} failed", style="err")
        # 分支条件：调用 any（遍历并筛选后生成 c['result'] == STOPPED） 得到的结果。
        # 推导式变量 c：从 g.calls 逐项取得；仅在本推导式中使用。
        if any(c["result"] == STOPPED for c in g.calls):
            # line.append：追加到集合，留给后续步骤处理。
            line.append(" · stopped", style="dim")
        # t：当前文本片段或时间值；此处设为 调用 gutter（self.c, 调用 Text（BRANCH） 得到的结果） 得到的结果。
        t = gutter(self.c, Text(BRANCH, style="rule"), line, Text(PIPE + "  ", style="rule"))
        # 遍历 failed 中 :FAILED_SHOWN 对应的部分；逐项处理以保留条目之间的对应关系。
        # 循环变量 c：当前字符或组件。
        for c in failed[:FAILED_SHOWN]:
            # t.append：追加到集合，留给后续步骤处理。
            t.append("\n")
            # t.append_text：执行追加文本，传入 调用 self.failure（c） 得到的结果。
            t.append_text(self.failure(c))
        # 分支条件：计算长度（failed） 大于 FAILED_SHOWN。
        if len(failed) > FAILED_SHOWN:
            # more：其余；此处设为 按变量插值得到的文本。
            more = f"… and {len(failed) - FAILED_SHOWN} more failed"
            # 更新 more：more += ' (ctrl+o for every command)' if self.live else ''；在原有值上应用本次变化。
            more += " (ctrl+o for every command)" if self.live else ""
            # lead：开头；此处设为 调用 Text（由 PIPE + ' ' 计算得到的值） 得到的结果。
            lead = Text(PIPE + "    ", style="rule")
            # t.append：追加到集合，留给后续步骤处理。
            t.append("\n")
            # t.append_text：执行追加文本，传入 调用 gutter（self.c, lead） 得到的结果。
            t.append_text(gutter(self.c, lead, Text(more, style="dim"), lead))
        # 将 t 返回给调用方；本函数到此结束。
        return t

    # failure：失败；封装终端会话界面中的这一处理环节。
    # 参数 c：当前字符或组件。
    def failure(self, c: dict[str, Any]) -> Text:
        """A failed command under its run's summary: the command, how it ended, and the end of its output, which is
        where the reason usually is."""
        # body：请求、响应或文档正文；此处设为 调用 bash_parts（c 中 文本 'result' 对应的部分） 得到的结果。
        # _：内部辅助操作；此处设为 调用 bash_parts（c 中 文本 'result' 对应的部分） 得到的结果。
        # status：操作状态；此处设为 调用 bash_parts（c 中 文本 'result' 对应的部分） 得到的结果。
        body, _, status = bash_parts(c["result"])
        # t：当前文本片段或时间值；此处设为 调用 self.header（文本 'bash', c 中 文本 'args' 对应的部分） 得到的结果。
        t = self.header("bash", c["args"], Text(status, style="err"), lead=PIPE + "    ")
        # hint：用户提示；此处设为 按 self.live 不成立 选择两个候选值之一。
        hint = "" if not self.live else " (ctrl+o for all of it)" if self.c.width >= 56 else " (ctrl+o)"
        # 遍历 调用 tail_lines（body, FAILED_LINES） 得到的结果；逐项处理以保留条目之间的对应关系。
        # 循环变量 line：当前一行文本。
        for line in tail_lines(body, FAILED_LINES, hint):
            # t.append：追加到集合，留给后续步骤处理。
            t.append("\n")
            # t.append：追加到集合，留给后续步骤处理。
            t.append(PIPE + "      ", style="rule")
            # t.append：追加到集合，留给后续步骤处理。
            t.append(self.fit(clean(line), 9), style="dim")
        # 将 t 返回给调用方；本函数到此结束。
        return t

    # group_detail：分组详情；封装终端会话界面中的这一处理环节。
    # 参数 g：当前分组或绿色通道。
    def group_detail(self, g: Commands) -> Text:
        """ctrl+o: each command whole (a heredoc's every line), how it ended and all of its output; the one running
        with what it has written so far."""
        # t：当前文本片段或时间值；此处设为 调用 Text 得到的结果。
        t = Text()
        # 遍历 同时取得序号和元素（g.calls）；逐项处理以保留条目之间的对应关系。
        # 循环变量 i：当前遍历位置。
        # 循环变量 c：当前字符或组件。
        for i, c in enumerate(g.calls):
            # 分支条件：i。
            if i:
                # t.append：追加到集合，留给后续步骤处理。
                t.append("\n")
                # t.append：追加到集合，留给后续步骤处理。
                t.append(PIPE, style="rule")
                # t.append：追加到集合，留给后续步骤处理。
                t.append("\n")
            # 分支条件：c 中 文本 'result' 对应的部分 是同一对象 空值 None。
            if c["result"] is None:
                # t.append_text：执行追加文本，传入 调用 self.header（文本 'bash', c 中 文本 'args' 对应的部分） 得到的结果。
                t.append_text(self.header("bash", c["args"], Text("running", style="accent")))
                # body：请求、响应或文档正文；此处设为 按 c 是同一对象 g.calls 中 -1 对应的部分 选择两个候选值之一。
                # ok：是否成功；此处设为 真值 True。
                body, ok = (self.output_so_far() if c is g.calls[-1] else ""), True
            else:
                # status：操作状态；此处设为 调用 bash_parts（c 中 文本 'result' 对应的部分） 得到的结果。
                body, ok, status = bash_parts(c["result"])
                # t.append_text：执行追加文本，传入 调用 self.header（文本 'bash', c 中 文本 'args' 对应的部分） 得到的结果。
                t.append_text(self.header("bash", c["args"], Text(status, style="dim" if ok else "err")))
            # 遍历 按换行拆分文本：str(c['args'].get('command', '')).strip() 中 1: 对应的部分；逐项处理以保留条目之间的对应关系。
            # 循环变量 line：当前一行文本。
            for line in str(c["args"].get("command", "")).strip().splitlines()[1:]:
                # t.append：追加到集合，留给后续步骤处理。
                t.append("\n")
                # t.append：追加到集合，留给后续步骤处理。
                t.append(PIPE + "  ", style="rule")
                # t.append：追加到集合，留给后续步骤处理。
                t.append(self.fit(clean("  " + line.expandtabs(4)), 5))
            # 分支条件：c 中 'result' 对应的部分 是同一对象 空值 None 且 移除首尾指定字符：body 不成立。
            if c["result"] is None and not body.strip():
                # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                continue
            # lines：文本行集合；此处设为 按换行拆分文本：body.rstrip('\n') 或 包含 1 项的列表。
            lines = body.rstrip("\n").splitlines() or ["(no output)"]
            # 分支条件：计算长度（lines） 大于 500。
            if len(lines) > 500:
                # 更新 lines，采用 由 lines[:500] + [f'… +{len(lines) - 500} lines'] 计算得到的值。
                lines = lines[:500] + [f"… +{len(lines) - 500} lines"]
            # 遍历 lines；逐项处理以保留条目之间的对应关系。
            for line in lines:
                # t.append：追加到集合，留给后续步骤处理。
                t.append("\n")
                # t.append：追加到集合，留给后续步骤处理。
                t.append(INDENT, style="rule")
                # t.append：追加到集合，留给后续步骤处理。
                t.append(self.fit(clean(line), len(INDENT) + 1), style="dim")
        # 将 t 返回给调用方；本函数到此结束。
        return t

    # result：结果；封装终端会话界面中的这一处理环节。
    # 参数 name：当前名称。
    # 参数 args：解析后的参数。
    # 参数 ok：是否成功。
    # 参数 lines：文本行集合。
    def result(self, name: str, args: dict[str, Any], ok: bool, lines: list[str]) -> None:
        # 分支条件：self.live。
        if self.live:
            # self.gap：执行gap，传入 文本 'tool'。
            self.gap("tool")
            # self.c.print：输出到指定通道。
            self.c.print(Deferred(lambda: self.header(name, args, None if ok else Text("failed", style="err"))))
        # self.c.print：输出到指定通道。
        self.c.print(Deferred(lambda: self.elbow(lines, "dim" if ok else "err")))

    # output_lines：输出行；封装终端会话界面中的这一处理环节。
    # 参数 body：请求、响应或文档正文。
    # 参数 status：操作状态。
    # 参数 indent：indent。
    # 参数 keep：保留。
    def output_lines(self, body: str, status: str = "", indent: str = INDENT, keep: int = 6) -> None:
        # lines：文本行集合；此处设为 按换行拆分文本：body.rstrip('\n')。
        lines = body.rstrip("\n").splitlines()
        # 分支条件：计算长度（lines） 大于 keep。
        if len(lines) > keep:
            # head：保留的头部；此处设为 由 keep // 2 计算得到的值。
            # tail：保留的尾部；此处设为 由 keep - keep // 2 - 1 计算得到的值。
            head, tail = keep // 2, keep - keep // 2 - 1
            # more：其余；此处设为 由 f'… +{len(lines) - head - tail} lines' + (' (ctrl+o for all o… 计算得到的值。
            more = f"… +{len(lines) - head - tail} lines" + (" (ctrl+o for all of it)" if self.live else "")
            # 更新 lines，采用 由 lines[:head] + [more] + lines[-tail:] 计算得到的值。
            lines = lines[:head] + [more] + lines[-tail:]

        # build：构建；封装终端会话界面中的这一处理环节。
        def build() -> Text:
            # out：逐步构建的输出；此处设为 调用 self.elbow（lines 或 包含 1 项的列表, 文本 'dim'） 得到的结果。
            out = self.elbow(lines or ["(no output)"], "dim", indent)
            # 分支条件：status。
            if status:
                # out.append：追加到集合，留给后续步骤处理。
                out.append("\n")
                # out.append：追加到集合，留给后续步骤处理。
                out.append(indent, style="rule")
                # out.append：追加到集合，留给后续步骤处理。
                out.append(clean(status), style="err")
            # 将 out 返回给调用方；本函数到此结束。
            return out
        # self.c.print：输出到指定通道。
        self.c.print(Deferred(build))

    # expand_last：展开上次；封装终端会话界面中的这一处理环节。
    def expand_last(self) -> None:
        # 分支条件：self.last_output 不成立。
        if not self.last_output:
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # head：保留的头部；此处设为 self.last_output。
        # text：当前文本；此处设为 self.last_output。
        head, text = self.last_output
        # self.close_line：执行关闭行，传入 。
        self.close_line()
        # self.gap：执行gap，传入 文本 'expand'。
        self.gap("expand")
        # self.c.print：输出到指定通道。
        self.c.print(head)
        # self.c.print：输出到指定通道。
        self.c.print(Deferred(lambda: self.elbow(text.rstrip("\n").splitlines() or [""])), no_wrap=True, crop=False)

    # context_edit：上下文编辑；封装终端会话界面中的这一处理环节。
    # 参数 data：本次读写的数据。
    def context_edit(self, data: dict[str, Any]) -> None:
        """The line the context-edit stage ends on, printed the same way (meter.Slam.line)."""
        # self.close_line：执行关闭行，传入 。
        self.close_line()
        # self.gap：执行gap，传入 文本 'edit'。
        self.gap("edit")
        # t：当前文本片段或时间值；此处设为 调用 Text（文本 ' ◆ '） 得到的结果。
        t = Text(" ◆ ")
        # t.append：追加到集合，留给后续步骤处理。
        t.append("You edited the context" if data.get("when") == "between turns" else "The model edited its own context",
                 style="bold")
        # t.append：追加到集合，留给后续步骤处理。
        t.append(" · ", style="dim")
        # t.append：追加到集合，留给后续步骤处理。
        t.append(edit_note(data))
        # self.c.print：输出到指定通道。
        self.c.print(t)

    # images_viewed：图片viewed；封装终端会话界面中的这一处理环节。
    # 参数 data：本次读写的数据。
    def images_viewed(self, data: dict[str, Any]) -> None:
        """A transcript edit that only put images in, the way the prompt tells the model to view one: a branch of the
        thread like a tool call, not the context-edit stage."""
        # self.close_line：执行关闭行，传入 。
        self.close_line()
        # self.gap：执行gap，传入 文本 'tool'。
        self.gap("tool")
        # t0：计时起点；此处设为 转换成整数（从 data 读取键 'tokens_before'，缺失时得到 None 或 0）。
        # t1：计时终点；此处设为 从 data 读取键 文本 'tokens_after_est'，缺失时得到 None。
        t0, t1 = int(data.get("tokens_before") or 0), data.get("tokens_after_est")
        # meta：会话统计与状态元数据；此处设为 按 t0 且 t1 不是同一对象 None 选择两个候选值之一。
        meta = Text(f"≈{'+' if t1 >= t0 else '-'}{kfmt(abs(t1 - t0))} tokens", style="dim") if t0 and t1 is not None else None
        # self.c.print：输出到指定通道。
        self.c.print(self.header("view_image", {}, meta, parts=[("accent", "◉ "), ("", "Viewed " + viewed_note(data["viewed"]))]))

    # ---- replay of a resumed session ---------------------------------------------------------------------------- #
    # cut_note：截取说明；封装终端会话界面中的这一处理环节。
    def cut_note(self) -> None:
        # self.c.print：输出到指定通道。
        self.c.print(self.threaded(Text("… the rest of this reply was not kept in the log (sessions before this "
                                        "version cut long replies)", style="dim"), Text(PIPE + "  ", style="rule")))

    # replay：replay；封装终端会话界面中的这一处理环节。
    # 参数 entry：当前记录。
    def replay(self, entry: dict[str, Any]) -> None:
        # k：遍历时的键或位置；此处设为 entry 中 文本 'kind' 对应的部分。
        k = entry["kind"]
        # 分支条件：k 等于 文本 'user'。
        if k == "user":
            # n：数量或长度；此处设为 转换成整数（从 entry 读取键 'images'，缺失时得到 None 或 0）。
            n = int(entry.get("images") or 0)
            # self.user：执行用户，传入 entry 中 文本 'text' 对应的部分, 按 n 选择两个候选值之一。
            self.user(entry["text"], [f"{n} image{'s' * (n != 1)}"] if n else None)
        # 分支条件：k 等于 文本 'assistant'。
        elif k == "assistant":
            # self.close_line：执行关闭行，传入 。
            self.close_line()
            # self.in_reply：内部回复；此处设为 假值 False。
            self.in_reply = False
            # self.write：把内容写到目标流。
            self.write(entry["text"] + "\n", "text")        # the same Markdown blocks as when it streamed
            # self.close_line：执行关闭行，传入 。
            self.close_line()
            # 分支条件：从 entry 读取键 文本 'partial'，缺失时得到 None。
            if entry.get("partial"):
                # self.cut_note：执行截取说明，传入 。
                self.cut_note()
        # 分支条件：k 等于 文本 'finish'。
        elif k == "finish":
            # 更新 self.in_reply，采用 假值 False。
            self.in_reply = False
            # 分支条件：移除首尾指定字符：entry['summary']。
            if entry["summary"].strip():
                # self.reply：执行回复，传入 entry 中 文本 'summary' 对应的部分。
                self.reply(entry["summary"], mark_style="ok")
            # 分支条件：从 entry 读取键 文本 'partial'，缺失时得到 None。
            if entry.get("partial"):
                # self.cut_note：执行截取说明，传入 。
                self.cut_note()
        # 分支条件：k 等于 文本 'edit'。
        elif k == "edit":
            # data：本次读写的数据；此处设为 按字段组织的字典。
            data = {"when": "between turns" if entry["you"] else "", "before": entry["before"], "after": entry["after"],
                    "tokens_before": entry.get("tokens_before"), "tokens_after_est": entry.get("tokens_after_est"),
                    "images_before": entry.get("images_before"), "images_after": entry.get("images_after"),
                    "viewed": entry.get("viewed")}
            self.images_viewed(data) if data["viewed"] else self.context_edit(data)
        # 分支条件：k 属于 包含 2 项的元组。
        elif k in ("compaction", "compaction_failed"):
            # self.notice：执行notice，传入 调用 compaction_note（entry） 得到的结果, 按 从 entry 读取键 文本 'error'，缺失时得到 …。
            self.notice(compaction_note(entry), "warn" if entry.get("error") else "dim")
        # 分支条件：k 等于 文本 'interrupt'。
        elif k == "interrupt":
            # self.interrupted：执行中断，传入 。
            self.interrupted()
        # 分支条件：k 等于 文本 'turn_end' 且 从 entry 读取键 'status'，缺失时得到 None 不属于 包含 3 项的元组。
        elif k == "turn_end" and entry.get("status") not in (None, "replied", "done"):
            # self.close_turn：执行关闭轮次，传入 调用 Text（移除右侧指定字符：f"{entry['status']}: {entry.get('summa…） 得到的结果。
            self.close_turn(Text(f"{entry['status']}: {entry.get('summary') or ''}".rstrip(": "), style="err"))
        # 分支条件：k 等于 文本 'bash' 且 从 entry 读取键 文本 'stopped'，缺失时得到 None 且 从 entry 读取键 'result'，缺失时得到 None 不成立 且 文本 '_t…。
        elif k == "bash" and entry.get("stopped") and not entry.get("result") and "_truncated" not in entry["args"]:
            # self.tool_start：执行工具开始，传入 文本 'bash', entry 中 文本 'args' 对应的部分。
            self.tool_start("bash", entry["args"])          # stopped with Esc: "Ran … · stopped", as it read live
            # self.tool_end：执行工具结束，传入 文本 'bash', entry 中 文本 'args' 对应的部分, STOPPED。
            self.tool_end("bash", entry["args"], STOPPED)
        # 分支条件：k 等于 文本 'bash' 且 从 entry 读取键 文本 'result'，缺失时得到 None 且 文本 '_truncated' 不属于 entry 中 'args' 对应的部分。
        elif k == "bash" and entry.get("result") and "_truncated" not in entry["args"]:
            # as it looked live: the call, its status, and the head and tail of the output
            # r：当前记录或红色通道；此处设为 entry 中 文本 'result' 对应的部分。
            r = entry["result"]
            # tail：保留的尾部；此处设为 按 从 r 读取键 文本 'killed'，缺失时得到 None 选择两个候选值之一。
            tail = (f"[killed after {r.get('duration_s')}s timeout]" if r.get("killed")
                    else f"[exit {r.get('exit_code')}, {float(r.get('duration_s') or 0):.1f}s]")
            # self.tool_start：执行工具开始，传入 文本 'bash', entry 中 文本 'args' 对应的部分。
            self.tool_start("bash", entry["args"])
            # self.tool_end：执行工具结束，传入 文本 'bash', entry 中 文本 'args' 对应的部分, 由 export.bash_output(entry).…。
            self.tool_end("bash", entry["args"], export.bash_output(entry).rstrip("\n") + "\n" + tail)
        # 分支条件：k 属于 包含 3 项的元组。
        elif k in ("bash", "apply_patch", "view_image"):
            # 更新 r，采用 从 entry 读取键 文本 'result'，缺失时得到 None 或 空字典。
            r = entry.get("result") or {}
            # ok：是否成功；此处设为 按 k 等于 文本 'bash' 选择两个候选值之一。
            ok = (r.get("exit_code") == 0 and not r.get("killed")) if k == "bash" else r.get("ok", True) is not False
            # self.gap：执行gap，传入 文本 'tool'。
            self.gap("tool")
            # args：解析后的参数；此处设为 按 文本 '_truncated' 不属于 entry 中 'args' 对应的部分 选择两个候选值之一。
            args = entry["args"] if "_truncated" not in entry["args"] else {"command": entry["args"]["_truncated"]}
            # self.c.print：输出到指定通道。
            self.c.print(Deferred(lambda: self.header(k, args, None if ok and r else Text("failed", style="err"))))


# ----------------------------------------------------------------------------------------------------------------- #
# said_item：已输出条目；封装终端会话界面中的这一处理环节。
# 参数 provider：模型协议适配器。
# 参数 text：当前文本。
def said_item(provider: str, text: str) -> dict[str, Any] | None:
    """What the model had written of a reply when it was stopped, as an item of its transcript in *provider*'s
    format (None for one this does not know): the model reads on from there, as the person saw it."""
    # 分支条件：provider 等于 providers.RESPONSES。
    if provider == providers.RESPONSES:
        # 将 按字段组织的字典 返回给调用方；本函数到此结束。
        return {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": text}]}
    # 分支条件：provider 等于 providers.CHAT。
    if provider == providers.CHAT:
        # 将 按字段组织的字典 返回给调用方；本函数到此结束。
        return {"role": "assistant", "content": text}
    # 分支条件：provider 等于 providers.ANTHROPIC。
    if provider == providers.ANTHROPIC:
        # 将 按字段组织的字典 返回给调用方；本函数到此结束。
        return {"role": "assistant", "content": [{"type": "text", "text": text}]}
    # 将 空值 None 返回给调用方；本函数到此结束。
    return None


# Interactive：终端会话协调器：把输入控件、执行器和展示器连接起来。
class Interactive:
    """The input stays at the bottom while the model works in a background thread. Enter while it works sends a
    message for its next step; Esc or Ctrl-C stops the turn; Ctrl-D quits when idle."""

    # BUSY_OK：busyok常量，集中定义以保持各处使用一致；此处设为 包含 11 项的集合。
    BUSY_OK = {"/help", "/status", "/usage", "/thinking", "/theme", "/skills", "/diff", "/copy", "/quit", "/vim",
               "/mouse"}

    # __init__：初始化对象状态；把跨方法共享的数据保存在实例字段中。
    # 参数 session_dir：当前会话目录。
    # 参数 cwd：命令执行的工作目录。
    # 参数 console：终端输出对象。
    # 参数 pt_input：pt输入。
    # 参数 pt_output：pt输出。
    # 参数 first：首项或首次处理标记。
    # 参数 overrides：本次调用覆盖默认配置的键值。
    def __init__(self, session_dir: Path, cwd: Path, *, console: Console | None = None,
                 pt_input: Any = None, pt_output: Any = None, first: str | None = None,
                 overrides: dict[str, Any] | None = None) -> None:
        # self.cwd：命令执行的工作目录；此处设为 cwd。
        self.cwd = cwd
        # --model, --effort and the rest as given to this process: /new and /fork keep them, as the first one had
        # self.overrides：本次调用覆盖默认配置的键值；此处设为 构造字典副本或新字典（overrides 或 空字典）。
        self.overrides = dict(overrides or {})
        # self.hidden_steps：隐藏步骤；此处设为 0。
        self.hidden_steps = 0                            # of a resumed session, not drawn (ctrl+o draws them)
        # in a terminal the session runs on one fixed full screen: what it prints goes to a log
        # shown above the input, which stays at the bottom; scrolling moves through the log, never the terminal
        # self.log：日志；此处设为 空值 None。
        self.log: tui.ScreenLog | None = None
        # self.logc：logc；此处设为 空值 None。
        self.logc: tui.LogConsole | None = None
        # 分支条件：console 是同一对象 空值 None 且 调用 sys.stdout.isatty 得到的结果 且 调用 sys.stdin.isatty 得到的结果。
        if console is None and sys.stdout.isatty() and sys.stdin.isatty():
            # 更新 self.log，采用 调用 tui.ScreenLog 得到的结果。
            self.log = tui.ScreenLog(on_change=lambda: self.refresh())
            # probe：探测；此处设为 调用 Console 得到的结果。
            probe = Console()
            # 更新 console，采用 调用 Console 得到的结果。
            console = Console(file=self.log, force_terminal=True, color_system=probe.color_system,  # type: ignore[arg-type]
                              width=probe.width, highlight=False)
            # 更新 self.logc，采用 调用 tui.LogConsole（console, self.log） 得到的结果。
            self.logc = tui.LogConsole(console, self.log)   # keeps every print, to draw the log again
        # self.c：当前字符或组件；此处设为 console 或 调用 Console 得到的结果。
        self.c = console or Console(highlight=False)
        # settings：用户设置；此处设为 调用 session.load_settings 得到的结果。
        settings = session.load_settings()
        # self.renderer：renderer；此处设为 调用 Renderer（self.c） 得到的结果。
        self.renderer = Renderer(self.c, thinking=str(settings.get("show_thinking", "titles")), draw_spinner=False,
                                 live=True, workdir=cwd, theme=settings.get("theme"))
        # self.theme_setting：主题设置项；此处设为 转换成文本（从 settings 读取键 'theme'，缺失时得到 None 或 文本 'auto'）。
        self.theme_setting = str(settings.get("theme") or "auto")
        # self.terminal_theme：终端主题；此处设为 空值 None。
        self.terminal_theme: TerminalTheme | None = None
        # 更新 tui.mouse_capture[0]，写入 从 settings 读取键 文本 'mouse'，缺失时用 真值 True 不是同一对象 假值 False。
        tui.mouse_capture[0] = settings.get("mouse", True) is not False
        # 更新 self.renderer.live_blocks，写入 self.logc 不是同一对象 空值 None。
        self.renderer.live_blocks = self.logc is not None
        # 更新 self.renderer.logc，写入 self.logc。
        self.renderer.logc = self.logc
        # self.pt_input：pt输入；此处设为 pt_input。
        # self.pt_output：pt输出；此处设为 pt_output。
        self.pt_input, self.pt_output = pt_input, pt_output
        # self.prompt：系统提示词或输入提示；此处设为 空值 None。
        self.prompt: tui.InputArea | None = None
        # self.worker：工作进程；此处设为 空值 None。
        self.worker: threading.Thread | None = None
        # self.busy：busy；此处设为 假值 False。
        self.busy = False
        # self.stopping：stopping；此处设为 假值 False。
        self.stopping = False
        # self.quit_requested：quitrequested；此处设为 假值 False。
        self.quit_requested = False
        # self.turns_started：turns开始时间；此处设为 0。
        self.turns_started = 0
        # self.turn_t0：轮次t0；此处设为 0.0。
        self.turn_t0 = 0.0
        # self.queued：已排队；此处设为 空列表。
        self.queued: list[str] = []
        # self.queue_lock：协调队列访问的互斥锁；此处设为 创建可重入互斥锁：threading。
        self.queue_lock = threading.RLock()
        # self.sent_as：已发送as；此处设为 空字典。
        self.sent_as: dict[str, str] = {}       # a queued message as typed -> as the model gets it (@ expanded)
        # self.images：随消息携带的图片；此处设为 空字典。
        self.images: dict[int, tuple[str, bytes]] = {}
        # self.image_paths：图片路径；此处设为 空字典。
        self.image_paths: dict[int, str] = {}          # an image pasted as a file: its path, for the history
        # self.pastes：pastes；此处设为 空字典。
        self.pastes: dict[int, str] = {}
        # self.prefill：prefill；此处设为 文本 ''。
        self.prefill = ""
        # self.model_cache：模型缓存；此处设为 空字典。
        self.model_cache: dict[tuple[Any, Any], list[str]] = {}
        # self.resumed：恢复状态；此处设为 假值 False。
        self.resumed = False
        # self.context_estimate：上下文估算；此处设为 空值 None。
        self.context_estimate: tuple[float, Any] | None = None
        # self.hold_lock：协调hold访问的互斥锁；此处设为 创建可重入互斥锁：threading。
        self.hold_lock = threading.RLock()
        # self.held：已持有；此处设为 空值 None。
        self.held: list[tuple[str, dict[str, Any]]] | None = None   # events printed after the stage's line
        # self.stage_closed：阶段closed；此处设为 创建跨线程信号：threading。
        self.stage_closed = threading.Event()
        # self.snap_lock：协调快照访问的互斥锁；此处设为 创建互斥锁以协调并发访问：threading。
        self.snap_lock = threading.Lock()                 # one git at a time in the snapshot repository
        # self._last_snap：上次快照；此处设为 空值 None。
        self._last_snap: threading.Event | None = None    # latest background snapshot, awaited by undo/rewind/diff
        # self.asking：asking；此处设为 空值 None。
        self.asking: str | None = None                    # the question on screen in place of the input, by its title
        # self.open：执行打开，传入 session_dir。
        self.open(session_dir)
        # self.setup_due：setupdue；此处设为 调用 session.credentials_problem（self.agent.cfg） 得到的结果 不是同一对象 空值 None。
        self.setup_due = session.credentials_problem(self.agent.cfg) is not None   # the sign-in is offered once
        # `freehand "task"`: sent at once, or waiting in the input while the person signs in first
        # self.first：首项或首次处理标记；此处设为 按 self.setup_due 选择两个候选值之一。
        self.first = None if self.setup_due else first
        # 分支条件：first 且 self.setup_due。
        if first and self.setup_due:
            # 更新 self.prefill，采用 first。
            self.prefill = first

    # open：打开；封装终端会话界面中的这一处理环节。
    # 参数 session_dir：当前会话目录。
    def open(self, session_dir: Path) -> None:
        # self.dir：目录；此处设为 session_dir。
        self.dir = session_dir
        # self.agent：当前 Agent 实例；此处设为 调用 Agent（session_dir） 得到的结果。
        self.agent = Agent(session_dir)
        # 更新 self.agent.log_to_stderr，写入 假值 False。
        self.agent.log_to_stderr = False
        # 更新 self.agent.login_hint，写入 文本 '/login'。
        self.agent.login_hint = "/login"           # a failed sign-in is fixed from here, without leaving
        # 更新 self.agent.observer，写入 self.observe。
        self.agent.observer = self.observe
        # 更新 self.agent.steerable，写入 真值 True。
        self.agent.steerable = True                # someone types here: a message can steer a running response
        # hooks.attach：执行挂接，传入 self.agent, session_dir, self.cwd。
        hooks.attach(self.agent, session_dir, self.cwd)
        # self.resumed：恢复状态；此处设为 转换成真假值（调用 self.agent.start 得到的结果）。
        self.resumed = bool(self.agent.start())
        # self.fresh：强制刷新；此处设为 self.resumed 不成立 或 self.agent.items 不成立。
        self.fresh = not self.resumed or not self.agent.items
        # 更新 self.renderer.workdir，写入 构造路径对象（从 self.agent.cfg 读取键 'workdir'，缺失时得到 None 或 sel…）。
        self.renderer.workdir = Path(self.agent.cfg.get("workdir") or self.cwd)
        # 更新 self.renderer.server，写入 调用 urlparse_host（从 self.agent.cfg 读取键 文本 'api_base'，缺失时得到 None） …。
        self.renderer.server = urlparse_host(self.agent.cfg.get("api_base"))
        # self.snaps：snaps；此处设为 调用 Snapshots（session_dir, 构造路径对象（self.agent.cfg.get('workdir…） 得到的结果。
        self.snaps = Snapshots(session_dir, Path(self.agent.cfg.get("workdir") or self.cwd))
        # self.snap_warned：快照warned；此处设为 假值 False。
        self.snap_warned = False
        # self._said：已输出；此处设为 文本 ''。
        # self._said_at：已输出位置；此处设为 -1。
        self._said, self._said_at = "", -1                # the reply being streamed, and the items before it

    # observe：通知观察器；封装终端会话界面中的这一处理环节。
    # 参数 kind：条目或事件类型。
    # 参数 data：本次读写的数据。
    def observe(self, kind: str, data: dict[str, Any]) -> None:
        # 分支条件：kind 等于 文本 'delivered'。
        if kind == "delivered":
            # 进入受管理区域：self.queue_lock；退出时由上下文管理器收尾。
            with self.queue_lock:
                # 分支条件：self.queued。
                if self.queued:
                    # self.queued.pop：取出并移除已处理的成员。
                    self.queued.pop(0)
        # 分支条件：kind 等于 文本 'model_call'。
        if kind == "model_call":
            # self._said：已输出；此处设为 文本 ''。
            # self._said_at：已输出位置；此处设为 计算长度（self.agent.items）。
            self._said, self._said_at = "", len(self.agent.items)
        # 分支条件：kind 等于 文本 'stream' 且 从 data 读取键 'event'，缺失时得到 None 等于 文本 'response.output_text.delta'。
        elif kind == "stream" and data.get("event") == "response.output_text.delta":
            # 更新 self._said：self._said += (data.get('data') or {}).get('delta', '')；在原有值上应用本次变化。
            self._said += (data.get("data") or {}).get("delta", "")
        # 分支条件：kind 属于 包含 5 项的元组。
        elif kind in ("retry", "transport_fallback", "compaction_start", "compaction", "compaction_failed"):
            # 更新 self._said，采用 文本 ''。
            self._said = ""                               # the call streams the whole reply again
        # 进入受管理区域：self.hold_lock；退出时由上下文管理器收尾。
        with self.hold_lock:
            # 分支条件：kind 等于 文本 'transcript_edit' 且 self.held 是同一对象 空值 None 且 调用 self.context_edited（data） 得到的结果。
            if kind == "transcript_edit" and self.held is None and self.context_edited(data):
                # 将 空值 返回给调用方；本函数到此结束。
                return
            # 分支条件：kind 等于 文本 'transcript_edit'。
            if kind == "transcript_edit":                 # one stage at a time: a second edit just moves the bar
                # self.context_edited：执行上下文已编辑，传入 data。
                self.context_edited(data, play=False)
            # 分支条件：self.held 不是同一对象 空值 None。
            if self.held is not None:                     # the stage is up: the scrollback waits for its line
                # self.held.append：追加到集合，留给后续步骤处理。
                self.held.append((kind, data))
                # 将 空值 返回给调用方；本函数到此结束。
                return
        # self.renderer：执行renderer，传入 kind, data。
        self.renderer(kind, data)

    # context_edited：响应模型历史编辑，更新界面用量反馈和上下文变化展示。
    # 参数 data：本次读写的数据。
    # 参数 play：play。
    def context_edited(self, data: dict[str, Any], play: bool = True) -> bool:
        """Until the next request reports real usage, the bar shows the runtime's token estimate of the edited
        context (not its byte size: an image is hundreds of KB of base64 but only a couple thousand tokens). When the
        move is big enough to see it plays on the stage, and the stage's last line goes to the scrollback when it
        closes, with whatever the model printed meanwhile after it (True)."""
        # before：变更前的状态；此处设为 调用 self.context_level 得到的结果。
        # window：窗口；此处设为 从 self.agent.cfg 读取键 文本 'context_window'，缺失时得到 None。
        # t1：计时终点；此处设为 从 data 读取键 文本 'tokens_after_est'，缺失时得到 None。
        before, window, t1 = self.context_level(), self.agent.cfg.get("context_window"), data.get("tokens_after_est")
        # 分支条件：before 是同一对象 空值 None 或 window 不成立 或 t1 是同一对象 空值 None。
        if before is None or not window or t1 is None:
            # 将 假值 False 返回给调用方；本函数到此结束。
            return False
        # after：变更后的状态；此处设为 调用 min（1.0, 由 t1 / window 计算得到的值） 得到的结果。
        after = min(1.0, t1 / window)
        # self.context_estimate：上下文估算；此处设为 包含 2 项的元组。
        self.context_estimate = (after, self.agent.meta.get("last_context_tokens"))
        # 分支条件：play 不成立 或 self.prompt 不成立 或 从 data 读取键 文本 'viewed'，缺失时得到 None 或 调用 abs（after - before） 得到的结果 不大于 0…。
        if not play or not self.prompt or data.get("viewed") or abs(after - before) <= 0.005:
            # 将 假值 False 返回给调用方；本函数到此结束。
            return False
        # self.held：已持有；此处设为 空列表。
        self.held = []
        # self.stage_closed.clear：清空已有状态，为下一阶段准备。
        self.stage_closed.clear()
        # self.prompt.play_slam：执行playslam，传入 before, after, 调用 edit_note（data） 得到的结果。
        self.prompt.play_slam(before, after, edit_note(data), by_model=data.get("when") != "between turns",
                              on_done=lambda: self.release(("transcript_edit", data)))
        # 将 真值 True 返回给调用方；本函数到此结束。
        return True

    # release：release；封装终端会话界面中的这一处理环节。
    # 参数 first：首项或首次处理标记。
    def release(self, first: tuple[str, dict[str, Any]] | None = None) -> None:
        """The stage has closed: print its line, then what was held back behind it, in order."""
        # 进入受管理区域：self.hold_lock；退出时由上下文管理器收尾。
        with self.hold_lock:
            # held：已持有；此处设为 self.held 或 空列表。
            # self.held：已持有；此处设为 空值 None。
            held, self.held = self.held or [], None
            # 遍历 由 ([first] if first else []) + held 计算得到的值；逐项处理以保留条目之间的对应关系。
            # 循环变量 kind：条目或事件类型。
            # 循环变量 data：本次读写的数据。
            for kind, data in ([first] if first else []) + held:
                # self.renderer：执行renderer，传入 kind, data。
                self.renderer(kind, data)
            # self.stage_closed.set：发出信号或设置状态，通知其他等待方。
            self.stage_closed.set()

    # wait_stage：等待阶段；封装终端会话界面中的这一处理环节。
    # 参数 cut：截断或切分位置。
    def wait_stage(self, cut: bool = False) -> None:
        """Before a turn's last lines: let the context-edit stage close (or cut it short) so its line comes first."""
        # 分支条件：self.held 是同一对象 空值 None。
        if self.held is None:
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # 分支条件：cut 且 self.prompt。
        if cut and self.prompt:
            # 更新 self.prompt.slam，写入 空值 None。
            self.prompt.slam = None                       # its ticker stops and releases what it held
        # self.stage_closed.wait：等待操作结束或收到信号。
        self.stage_closed.wait(meter.TOTAL / meter.FPS + 1)

    # style：样式；封装终端会话界面中的这一处理环节。
    @property
    def style(self) -> Any:
        # 将 调用 style.pt_style（self.renderer.p） 得到的结果 返回给调用方；本函数到此结束。
        return style.pt_style(self.renderer.p)

    # apply_theme：apply主题；封装终端会话界面中的这一处理环节。
    # 参数 name：当前名称。
    def apply_theme(self, name: str) -> None:
        # 分支条件：name 等于 self.renderer.theme。
        if name == self.renderer.theme:
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # 进入受管理区域：按 self.logc 选择两个候选值之一；退出时由上下文管理器收尾。
        with self.logc.lock if self.logc else contextlib.nullcontext():
            # self.renderer.set_theme：执行设置主题，传入 name。
            self.renderer.set_theme(name)
            # 分支条件：self.logc。
            if self.logc:
                # self.logc.redraw_from：执行重绘来自，传入 0。
                self.logc.redraw_from(0, preserve_view=True)
        # 分支条件：self.prompt。
        if self.prompt:
            # 更新 self.prompt.app.style，写入 self.style。
            self.prompt.app.style = self.style
        # 遍历 构造列表（tui._questions）；逐项处理以保留条目之间的对应关系。
        # 循环变量 question：问题。
        for question in list(tui._questions):
            # 分支条件：question.input 是同一对象 self.pt_input。
            if question.input is self.pt_input:
                # 更新 question.style，写入 self.style。
                question.style = self.style
        # self.refresh：刷新展示或缓存。
        self.refresh()

    # terminal_appearance：终端appearance；封装终端会话界面中的这一处理环节。
    # 参数 name：当前名称。
    def terminal_appearance(self, name: str) -> None:
        # 分支条件：self.theme_setting 不属于 style.PALETTES。
        if self.theme_setting not in style.PALETTES:
            # 更新 style._asked[:]，写入 包含 1 项的列表。
            style._asked[:] = [name]
            # self.apply_theme：执行apply主题，传入 name。
            self.apply_theme(name)

    # ---- what the input area shows ---------------------------------------------------------------------------------- #
    # activity：activity；封装终端会话界面中的这一处理环节。
    def activity(self) -> tui.Fragments:
        """While the model works: a dot that breathes in the accent; what the model is doing (the reasoning
        step by its title, writing, running a command) with a band of light running along it; how long the turn
        has taken, how much has streamed and the key that stops it (here, since a narrow footer has no room for
        it). Under it the command that is running, with its own clock, and the messages waiting for the model's
        next step."""
        # r：当前记录或红色通道；此处设为 self.renderer。
        # p：当前路径或处理对象；此处设为 self.renderer.p。
        # now：当前时刻；此处设为 读取当前时间戳：time。
        # width：可用显示宽度；此处设为 self.c.width。
        r, p, now, width = self.renderer, self.renderer.p, time.time(), self.c.width
        # pulse：pulse；此处设为 由 0.5 + 0.5 * math.sin(now * 2 * math.pi / meter.BREATH) 计算得到的值。
        pulse = 0.5 + 0.5 * math.sin(now * 2 * math.pi / meter.BREATH)
        # out：逐步构建的输出；此处设为 包含 1 项的列表。
        out: tui.Fragments = [(f"fg:{meter.tint(p['dim'], p['accent'], 0.35 + 0.65 * pulse)}", " " + DOT + " ")]
        # parts：拆分后的内容片段；此处设为 包含 1 项的列表。
        parts = [tui.duration(now - self.turn_t0)]
        # tokens：token；此处设为 调用 round（由 r.stream_chars / 4 计算得到的值） 得到的结果。
        tokens = round(r.stream_chars / 4)
        # 分支条件：tokens。
        if tokens:
            # parts.append：追加到集合，留给后续步骤处理。
            parts.append(f"↓ {kfmt(tokens).lower()} tokens")
        # 分支条件：self.stopping 不成立。
        if not self.stopping:
            # parts.append：追加到集合，留给后续步骤处理。
            parts.append("esc to interrupt")
        # doing：当前活动；此处设为 按 self.stopping 选择两个候选值之一。
        doing = "Stopping" if self.stopping else r.doing()
        # 循环条件：计算长度（parts） 大于 1 且 由 tui.get_cwidth(doing) + len(' ' + ' · '.join(parts)) + 5 计算得到的值 大于
        # width；退出由条件变化、break 或返回控制。
        while len(parts) > 1 and tui.get_cwidth(doing) + len("  " + " · ".join(parts)) + 5 > width:
            # parts.pop：取出并移除已处理的成员。
            parts.pop()                                   # what is being done comes before the key and the count
        # tail：保留的尾部；此处设为 由 ' ' + ' · '.join(parts) 计算得到的值。
        tail = "  " + " · ".join(parts)
        # 更新 doing，采用 调用 tui.fit（doing, 调用 max（由 width - len(tail) - 6 计算得到的值, 1…） 得到的结果。
        doing = tui.fit(doing, max(width - len(tail) - 6, 12))
        # 更新 out：out += shimmer(doing if doing.endswith('…') else doing + '…',…；在原有值上应用本次变化。
        out += shimmer(doing if doing.endswith("…") else doing + "…", now, p, r.theme)
        # out.append：追加到集合，留给后续步骤处理。
        out.append(("class:dim", tail))
        # tool：工具；此处设为 r.tool。
        # started：开始时间；此处设为 r.phase_t0。
        tool, started = r.tool, r.phase_t0
        # 分支条件：tool 且 tool 中 0 对应的部分 等于 文本 'bash'。
        if tool and tool[0] == "bash":
            # clock：可替换的计时函数，测试时可以注入可控时钟；此处设为 由 ' · ' + tui.duration(now - started) 计算得到的值。
            clock = " · " + tui.duration(now - started)
            # first：首项或首次处理标记；此处设为 按换行拆分文本：str(tool[1].get('command', '')).strip() 或 包含 1 项的列表 中 0 对应的部分。
            first = (str(tool[1].get("command", "")).strip().splitlines() or [""])[0]
            # 更新 out：out += [('class:rule', '\n' + PIPE + ' '), ('class:shell', '$…；在原有值上应用本次变化。
            out += [("class:rule", "\n" + PIPE + "  "), ("class:shell", "$ "),
                    ("", tui.fit(first, max(width - 8 - len(clock), 12))), ("class:dim", clock)]
            # the tail of what it has written so far (ctrl+o shows all of it, above)
            # 遍历 按 r.expanded 且 self.logc 不是同一对象 None 选择两个候选值之一；逐项处理以保留条目之间的对应关系。
            # 循环变量 line：当前一行文本。
            for line in [] if r.expanded and self.logc is not None else r.live_tail(TAIL_LINES):
                # 更新 out：out += [('class:rule', '\n' + PIPE + ' '), ('class:dim', tui.…；在原有值上应用本次变化。
                out += [("class:rule", "\n" + PIPE + "    "),
                        ("class:dim", tui.fit(plain_line(line), max(width - 8, 12)))]
        # 遍历 同时取得序号和元素（self.queued）；逐项处理以保留条目之间的对应关系。
        # 循环变量 n：数量或长度。
        # 循环变量 text：当前文本。
        for n, text in enumerate(self.queued):
            # 更新 first，采用 按 text 选择两个候选值之一。
            first = text.splitlines()[0] if text else ""
            # note：补充说明；此处设为 文本 ' · at the next step'。
            note = " · at the next step"
            # 分支条件：n 等于 由 len(self.queued) - 1 计算得到的值 且 由 tui.get_cwidth(first) + len(note) + 26 计算得到的值 不大于 width。
            if n == len(self.queued) - 1 and tui.get_cwidth(first) + len(note) + 26 <= width:   # only where it fits
                # 更新 note：note += ' · ↑ takes it back'；在原有值上应用本次变化。
                note += " · ↑ takes it back"
            # 更新 out：out += [('class:rule', '\n' + PIPE + ' '), ('class:accent', '…；在原有值上应用本次变化。
            out += [("class:rule", "\n" + PIPE + "  "), ("class:accent", "↳ "),
                    ("class:dim", tui.fit(first, max(width - 8 - len(note), 12)) + note)]
        # 将 out 返回给调用方；本函数到此结束。
        return out

    # palette：调色板；封装终端会话界面中的这一处理环节。
    @property
    def palette(self) -> dict[str, str]:
        # 将 self.renderer.p 返回给调用方；本函数到此结束。
        return self.renderer.p

    # context_level：上下文级别；封装终端会话界面中的这一处理环节。
    def context_level(self) -> float | None:
        # 分支条件：self.context_estimate 且 self.context_estimate 中 1 对应的部分 等于 从 self.agent.meta 读取键 'last_context_toke…。
        if self.context_estimate and self.context_estimate[1] == self.agent.meta.get("last_context_tokens"):
            # 将 self.context_estimate 中 0 对应的部分 返回给调用方；本函数到此结束。
            return self.context_estimate[0]
        # 将 调用 context_share（self.agent） 得到的结果 返回给调用方；本函数到此结束。
        return context_share(self.agent)

    # footer_parts：页脚片段；封装终端会话界面中的这一处理环节。
    def footer_parts(self) -> tuple[str, float | None, str]:
        # head：保留的头部；此处设为 调用 footer_parts（self.agent） 得到的结果。
        # tail：保留的尾部；此处设为 调用 footer_parts（self.agent） 得到的结果。
        head, tail = footer_parts(self.agent)
        # 将 包含 3 项的元组 返回给调用方；本函数到此结束。
        return head, self.context_level(), tail

    # interrupt：interrupt；封装终端会话界面中的这一处理环节。
    def interrupt(self) -> None:
        # 分支条件：self.busy。
        if self.busy:
            # self.stopping：stopping；此处设为 真值 True。
            self.stopping = True
            # self.refresh：刷新展示或缓存。
            self.refresh()
            # self.agent.cancel：发送取消请求，使正在等待的操作尽快停止。
            self.agent.cancel()

    # _wait_snapshot：等待快照；封装终端会话界面中的这一处理环节。
    def _wait_snapshot(self) -> None:
        # snap：快照；此处设为 self._last_snap。
        snap = self._last_snap
        # 分支条件：snap 不是同一对象 空值 None。
        if snap is not None:
            # snap.wait：等待操作结束或收到信号。
            snap.wait()

    # add_image：加入图片；封装终端会话界面中的这一处理环节。
    # 参数 data：本次读写的数据。
    # 参数 label：用于显示的简短标签。
    def add_image(self, data: bytes, label: str) -> str:
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # 更新 data，采用 调用 attachments.prepare（data, 调用 attachments.budget（self.agent.cfg） 得到的…） 得到的结果。
            data = attachments.prepare(data, attachments.budget(self.agent.cfg))
        # 捕获 ValueError，在此执行对应的处理策略。
        # 异常变量 exc：保留本次失败原因，供此处理分支使用。
        except ValueError as exc:
            # self.flash：执行flash，传入 按变量插值得到的文本。
            self.flash(f"{label} was not attached ({exc})")
            # 将 文本 '' 返回给调用方；本函数到此结束。
            return ""
        # n：数量或长度；此处设为 由 len(self.images) + 1 计算得到的值。
        n = len(self.images) + 1
        # 更新 self.images[n]，写入 包含 2 项的元组。
        self.images[n] = (label, data)
        # 将 按变量插值得到的文本 返回给调用方；本函数到此结束。
        return f"[Image #{n}]"

    # expand_pastes：展开pastes；封装终端会话界面中的这一处理环节。
    # 参数 text：当前文本。
    def expand_pastes(self, text: str) -> str:
        # 遍历 调用 self.pastes.items 得到的结果；逐项处理以保留条目之间的对应关系。
        # 循环变量 n：数量或长度。
        # 循环变量 body：请求、响应或文档正文。
        for n, body in self.pastes.items():
            # 更新 text，采用 替换匹配片段：text（按变量插值得到的文本, body）。
            text = text.replace(f"[Pasted text #{n} +{paste_lines(body)} lines]", body)
        # 将 text 返回给调用方；本函数到此结束。
        return text

    # for_history：用于历史；封装终端会话界面中的这一处理环节。
    # 参数 text：当前文本。
    def for_history(self, text: str) -> str:
        """What ↑ brings back of a sent message: pasted text whole, an image file by its path (it attaches again);
        a clipboard image, which nothing can bring back, is left out."""
        # 更新 text，采用 调用 self.expand_pastes（text） 得到的结果。
        text = self.expand_pastes(text)
        # 遍历 调用 self.image_paths.items 得到的结果；逐项处理以保留条目之间的对应关系。
        # 循环变量 n：数量或长度。
        # 循环变量 path：文件或资源路径。
        for n, path in self.image_paths.items():
            # 更新 text，采用 替换匹配片段：text（按变量插值得到的文本, 调用 shlex.quote（path） 得到的结果）。
            text = text.replace(f"[Image #{n}]", shlex.quote(path))
        # 将 调用 re.sub（文本 '\\[Image #\\d+\\] ?', 文本 ''） 得到的结果 返回给调用方；本函数到此结束。
        return re.sub(r"\[Image #\d+\] ?", "", text)

    # paste_image：粘贴图片；封装终端会话界面中的这一处理环节。
    def paste_image(self) -> str | None:
        # data：本次读写的数据；此处设为 调用 inputs.clipboard_image 得到的结果。
        data = inputs.clipboard_image()
        # 分支条件：data 不成立。
        if not data:
            # self.flash：执行flash，传入 文本 'No image on the clipboard (Cmd+V paste…。
            self.flash("No image on the clipboard (Cmd+V pastes text)")
            # 将 空值 None 返回给调用方；本函数到此结束。
            return None
        # token：当前认证令牌或协议标记；此处设为 调用 self.add_image（data, 文本 'clipboard'） 得到的结果。
        token = self.add_image(data, "clipboard")
        # 将 按 token 选择两个候选值之一 返回给调用方；本函数到此结束。
        return token + " " if token else None

    # on_paste：响应粘贴；封装终端会话界面中的这一处理环节。
    # 参数 data：本次读写的数据。
    def on_paste(self, data: str) -> str:
        # path：文件或资源路径；此处设为 调用 inputs.image_path（data, self.cwd） 得到的结果。
        path = inputs.image_path(data, self.cwd)
        # 分支条件：path。
        if path:
            # token：当前认证令牌或协议标记；此处设为 调用 self.add_image（调用 attachments.read（path） 得到的结果, path.name） 得到的结果。
            token = self.add_image(attachments.read(path), path.name)
            # 分支条件：token。
            if token:
                # 更新 self.image_paths[len(self.images)]，写入 转换成文本（path）。
                self.image_paths[len(self.images)] = str(path)
                # 将 由 token + ' ' 计算得到的值 返回给调用方；本函数到此结束。
                return token + " "
        # lines：文本行集合；此处设为 调用 paste_lines（data） 得到的结果。
        lines = paste_lines(data)
        # 分支条件：计算长度（data） 大于 1500 或 lines 大于 20。
        if len(data) > 1500 or lines > 20:
            # n：数量或长度；此处设为 由 len(self.pastes) + 1 计算得到的值。
            n = len(self.pastes) + 1
            # 更新 self.pastes[n]，写入 data。
            self.pastes[n] = data
            # 将 按变量插值得到的文本 返回给调用方；本函数到此结束。
            return f"[Pasted text #{n} +{lines} lines] "
        # 将 data 返回给调用方；本函数到此结束。
        return data

    # expand_last：展开上次；封装终端会话界面中的这一处理环节。
    def expand_last(self) -> None:
        """ctrl+o: on the full screen, every run of commands opens up to each command and its whole output (again to
        fold them back); inline, the last command's whole output is printed."""
        # 分支条件：self.logc 是同一对象 空值 None。
        if self.logc is None:
            # self.renderer.expand_last：执行展开上次，传入 。
            self.renderer.expand_last()
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # 更新 self.renderer.expanded，写入 self.renderer.expanded 不成立。
        self.renderer.expanded = not self.renderer.expanded
        # 分支条件：self.renderer.expanded 且 self.hidden_steps 且 self.busy 不成立。
        if self.renderer.expanded and self.hidden_steps and not self.busy:
            # self.redraw_conversation：执行重绘conversation，传入 。
            self.redraw_conversation(every=True)          # the earlier steps of a resumed session too
            # self.flash：执行flash，传入 文本 'Showing every step and command · ctrl+…。
            self.flash("Showing every step and command · ctrl+o to fold the commands")
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # self.logc.reflow：执行reflow，传入 self.c.width。
        self.logc.reflow(self.c.width, force=True)
        # self.flash：执行flash，传入 按 self.renderer.expanded 选择两个候选值之一。
        self.flash("Showing every command and its output · ctrl+o to fold" if self.renderer.expanded
                   else "Commands folded · ctrl+o to show them")

    # flash：flash；封装终端会话界面中的这一处理环节。
    # 参数 text：当前文本。
    def flash(self, text: str) -> None:
        # 分支条件：self.prompt。
        if self.prompt:
            # self.prompt.flash：执行flash，传入 text。
            self.prompt.flash(text)

    # ---- loop ------------------------------------------------------------------------------------------------------- #
    # make_prompt：构建提示；封装终端会话界面中的这一处理环节。
    def make_prompt(self) -> tui.InputArea:
        # auth.home().mkdir：创建所需目录。
        auth.home().mkdir(parents=True, exist_ok=True)
        # settings：用户设置；此处设为 调用 session.load_settings 得到的结果。
        settings = session.load_settings()
        # area：area；此处设为 调用 tui.InputArea（self） 得到的结果。
        area = tui.InputArea(self, commands=COMMANDS, files=inputs.FileIndex(self.cwd),
                             history=inputs.ProjectHistory(str(auth.home() / "history"), self.cwd), style=self.style,
                             needs_arg=NEEDS_ARG, input=self.pt_input, output=self.pt_output, log=self.log,
                             vim=settings.get("editor_mode") == "vim")
        # kind：条目或事件类型；此处设为 从 settings 读取键 文本 'context_bar'，缺失时得到 None。
        kind = settings.get("context_bar")
        # 更新 area.bar_kind，写入 按 kind 属于 meter.KINDS 选择两个候选值之一。
        area.bar_kind = kind if kind in meter.KINDS else "wide"
        # 将 area 返回给调用方；本函数到此结束。
        return area

    # banner：banner；封装终端会话界面中的这一处理环节。
    def banner(self) -> None:
        """The welcome at the top of a clean page, then the resumed conversation if there is one."""
        # 分支条件：self.log 不是同一对象 空值 None。
        if self.log is not None:
            # 此分支不追加操作；是否继续或结束由外层流程决定。
            pass                                   # the full screen starts empty
        # 分支条件：self.c.is_terminal。
        elif self.c.is_terminal:
            # start on a clean page: clear the screen and the scrollback, so the shell
            # commands that came before are gone and the welcome sits at the top
            # self.c.file.write：把内容写到目标流。
            self.c.file.write("\x1b[2J\x1b[3J\x1b[H")
            # self.c.file.flush：把缓冲内容提交到目标。
            self.c.file.flush()
        else:
            # self.c.print：输出到指定通道。
            self.c.print()
        # self.print_banner：执行无界面输出banner，传入 self.c。
        self.print_banner(self.c)
        # 更新 (self.renderer.printed, self.renderer.last_kind)，写入 包含 2 项的元组。
        self.renderer.printed, self.renderer.last_kind = True, "banner"
        # 分支条件：self.resumed 且 self.agent.items。
        if self.resumed and self.agent.items:
            # self.replay：执行replay，传入 。
            self.replay()

    # print_banner：无界面输出banner；封装终端会话界面中的这一处理环节。
    # 参数 c：当前字符或组件。
    def print_banner(self, c: Console) -> None:
        """The logo's f with the name and the slogan beside it, then what this session is: the model and the
        sign-in, and the folder. Where the row is too short the sign-in goes first, then the provider: the model is
        what a glance is for. A long folder keeps its end, which is what tells it apart."""
        # cfg：运行配置；此处设为 self.agent.cfg。
        # plan：plan；此处设为 调用 plan_text(self.agent).split(' · Manage')[0].removeprefix（文本 'Using '） 得到的结果。
        cfg, plan = self.agent.cfg, plan_text(self.agent).split(" · Manage")[0].removeprefix("Using ")
        # provider：模型协议适配器；此处设为 转换成文本（从 cfg 读取键 'provider'，缺失时得到 None 或 文本 'openai-re…）。
        provider = str(cfg.get("provider") or "openai-responses")
        # drawn：drawn；此处设为 c.options.ascii_only 不成立 且 c.width 不小于 由 brand.WIDTH + 24 计算得到的值。
        drawn = not c.options.ascii_only and c.width >= brand.WIDTH + 24      # the f needs braille, and some room
        # room：可用空间；此处设为 由 c.width - (brand.WIDTH + 5 if drawn else 2) - 1 计算得到的值。
        room = c.width - (brand.WIDTH + 5 if drawn else 2) - 1
        # parts：拆分后的内容片段；此处设为 包含 2 项的列表。
        parts = [str(cfg.get("model")), str(cfg.get("reasoning_effort"))]
        # extra：附加；此处设为 由 ([provider] if provider != 'openai-responses' else []) + [pla… 计算得到的值。
        extra = ([provider] if provider != "openai-responses" else []) + [plan]
        # 循环条件：extra 且 调用 tui.get_cwidth（' · '.join(parts + extra)） 得到的结果 大于 room；退出由条件变化、break 或返回控制。
        while extra and tui.get_cwidth(" · ".join(parts + extra)) > room:
            # extra.pop：取出并移除已处理的成员。
            extra.pop()
        # about：说明；此处设为 调用 Text（拼接片段：' · '（由 parts + extra 计算得到的值）） 得到的结果。
        about = Text(" · ".join(parts + extra), style="dim")
        # where：目标位置；此处设为 调用 short_path（self.cwd） 得到的结果。
        where = short_path(self.cwd)
        # 分支条件：调用 tui.get_cwidth（where） 得到的结果 大于 room。
        if tui.get_cwidth(where) > room:
            # 更新 where，采用 由 '…' + tui.cells(where, tui.get_cwidth(where) - room + 1, tui.… 计算得到的值。
            where = "…" + tui.cells(where, tui.get_cwidth(where) - room + 1, tui.get_cwidth(where))
        # lines：文本行集合；此处设为 包含 2 项的列表。
        lines = [about, Text(where, style="dim")]
        # c.print：输出到指定通道。
        c.print(Deferred(lambda: Group(*brand.banner(self.renderer.p, __version__, lines, drawn=drawn))),
                overflow="ellipsis", no_wrap=True)

    # replay：replay；封装终端会话界面中的这一处理环节。
    # 参数 resumed：恢复状态。
    # 参数 every：每项。
    def replay(self, resumed: bool = True, every: bool = False) -> None:
        """The conversation so far, drawn as it looked live: each turn closed by its receipt ("Worked for …", as
        long as it took from your message to its last step), or by how it ended. The last REPLAY_STEPS steps, unless
        *every* (ctrl+o draws them all)."""
        # entries：记录列表；此处设为 遍历并筛选后生成 e。
        # 推导式变量 e：从 export.timeline(self.dir) 逐项取得；仅在本推导式中使用。
        entries = [e for e in export.timeline(self.dir) if e["kind"] not in ("step", "shared", "refusal")]
        # r：当前记录或红色通道；此处设为 self.renderer。
        r = self.renderer
        # self.hidden_steps：隐藏步骤；此处设为 按 every 选择两个候选值之一。
        self.hidden_steps = 0 if every else max(len(entries) - REPLAY_STEPS, 0)
        # 分支条件：self.hidden_steps。
        if self.hidden_steps:
            # r.notice：执行notice，传入 按变量插值得到的文本。
            r.notice(f"… {self.hidden_steps} earlier steps · ctrl+o shows them (/export the whole session)")
            # 更新 entries，采用 entries 中 -REPLAY_STEPS: 对应的部分。
            entries = entries[-REPLAY_STEPS:]
            # 循环条件：entries 且 entries[0] 中 'kind' 对应的部分 不等于 文本 'user'；退出由条件变化、break 或返回控制。
            while entries and entries[0]["kind"] != "user":     # from the start of a turn, not halfway into one
                # 更新 self.hidden_steps：self.hidden_steps += 1；在原有值上应用本次变化。
                self.hidden_steps += 1
                # entries.pop：取出并移除已处理的成员。
                entries.pop(0)
        # started：开始时间；此处设为 空值 None。
        # last：最后一项或上次状态；此处设为 空值 None。
        started = last = None

        # close：关闭；封装终端会话界面中的这一处理环节。
        def close() -> None:
            # 分支条件：r.in_turn。
            if r.in_turn:
                # took：took；此处设为 按 started 且 last 且 last 不小于 started 选择两个候选值之一。
                took = f"Worked for {tui.duration(last - started)}" if started and last and last >= started else "Done"
                # r.close_turn：执行关闭轮次，传入 调用 Text.assemble（包含 2 项的元组, 包含 2 项的元组） 得到的结果。
                r.close_turn(Text.assemble(("✓ ", "ok"), (took, "dim")))

        # 遍历 entries；逐项处理以保留条目之间的对应关系。
        # 循环变量 e：当前事件或异常。
        for e in entries:
            # 分支条件：e 中 'kind' 对应的部分 等于 文本 'user' 且 从 e 读取键 'queued'，缺失时得到 None 不成立。
            if e["kind"] == "user" and not e.get("queued"):
                # close：关闭资源，释放连接或文件句柄。
                close()
                # 更新 started，采用 从 e 读取键 文本 'ts'，缺失时得到 None。
                started = e.get("ts")
            # r.replay：执行replay，传入 e。
            r.replay(e)
            # 更新 last，采用 从 e 读取键 文本 'ts'，缺失时得到 None 或 从 e.get('result') or {} 读取键 文本 'ts'，缺失时得到 None 或 l…。
            last = e.get("ts") or (e.get("result") or {}).get("ts") or last
        # r.end_group：执行结束分组，传入 。
        r.end_group()
        # close：关闭资源，释放连接或文件句柄。
        close()
        # 分支条件：resumed 不成立。
        if not resumed:
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # head：保留的头部；此处设为 调用 footer_parts（self.agent） 得到的结果。
        # tail：保留的尾部；此处设为 调用 footer_parts（self.agent） 得到的结果。
        head, tail = footer_parts(self.agent)
        # share：占比；此处设为 调用 context_share（self.agent） 得到的结果。
        share = context_share(self.agent)
        # self.renderer.notice：执行notice，传入 由 f"Resumed · {self.agent.meta['turn']} model calls so far · {h……。
        self.renderer.notice(f"Resumed · {self.agent.meta['turn']} model calls so far · {head}"
                             + (f" · {share:.0%} context" if share else "") + (f" · {tail}" if tail else ""))

    # refresh_models_later：刷新模型稍后；封装终端会话界面中的这一处理环节。
    def refresh_models_later(self) -> None:
        # work：后台任务；封装终端会话界面中的这一处理环节。
        def work() -> None:
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # 分支条件：调用 session.models_stale 得到的结果 且 调用 auth.Store().has_login 得到的结果。
                if session.models_stale() and auth.Store().has_login():
                    # session.refresh_models：执行刷新模型，传入 调用 auth.Store().access_token 得到的结果, self.agent.cfg 中 文本
                    # 'api_bas…。
                    session.refresh_models(auth.Store().access_token(), self.agent.cfg["api_base"])
                    # window：窗口；此处设为 调用 session.context_window（转换成文本（self.agent.cfg 中 'model' 对应的部分）） 得到的结果。
                    window = session.context_window(str(self.agent.cfg["model"]))
                    # 分支条件：window 且 window 不等于 从 self.agent.cfg 读取键 'context_window'，缺失时得到 None。
                    if window and window != self.agent.cfg.get("context_window"):
                        # self.set_session_config：执行设置会话配置，传入 文本 'context_window', window。
                        self.set_session_config("context_window", window)
            # 捕获 Exception，在此执行对应的处理策略。
            except Exception:  # noqa: BLE001  (offline or signed out: the built-in table stays in use)
                # 此分支不追加操作；是否继续或结束由外层流程决定。
                pass
        # threading.Thread(target=work, name='freehand-models', daemon=…：执行Thread(target=work, name='freehand-models',
        # daemon=…，传入 。
        threading.Thread(target=work, name="freehand-models", daemon=True).start()

    # run：运行；封装终端会话界面中的这一处理环节。
    def run(self) -> int:
        # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
        from prompt_toolkit.patch_stdout import patch_stdout
        # 分支条件：self.log 不是同一对象 空值 None。
        if self.log is not None:
            # sys.stdout.write：把内容写到目标流。
            sys.stdout.write("\x1b[?1049h")    # the alternate screen, left once at the end
            # sys.stdout.flush：把缓冲内容提交到目标。
            sys.stdout.flush()
        # self.banner：执行banner，传入 。
        self.banner()
        # self.refresh_models_later：执行刷新模型稍后，传入 。
        self.refresh_models_later()
        # 分支条件：调用 connections.saved_models（self.agent.cfg） 得到的结果 是同一对象 空值 None。
        if connections.saved_models(self.agent.cfg) is None:
            # warm_models：执行预热模型，传入 self.agent.cfg。
            warm_models(self.agent.cfg)              # /model and Alt-P then open at once
        # self.prompt：系统提示词或输入提示；此处设为 调用 self.make_prompt 得到的结果。
        self.prompt = self.make_prompt()
        # self.pt_input：pt输入；此处设为 self.prompt.app.input。
        # self.pt_output：pt输出；此处设为 self.prompt.app.output。
        self.pt_input, self.pt_output = self.prompt.app.input, self.prompt.app.output
        # self.terminal_theme：终端主题；此处设为 调用 TerminalTheme（self.pt_input, self.pt_output） 得到的结果。
        self.terminal_theme = TerminalTheme(self.pt_input, self.pt_output, self.terminal_appearance)
        # threading.Thread(target=self.follow_output, name='freehand-fo…：执行followoutput, name='freehand-fo…，传入 。
        threading.Thread(target=self.follow_output, name="freehand-follow", daemon=True).start()
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # Replies can arrive between prompts too; cooked mode would echo them into the conversation.
            # 进入受管理区域：调用 self.pt_input.raw_mode 得到的结果；退出时由上下文管理器收尾。
            with self.pt_input.raw_mode():
                # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
                try:
                    # self.terminal_theme.set_auto：执行设置auto，传入 self.theme_setting 不属于 style.PALETTES。
                    self.terminal_theme.set_auto(self.theme_setting not in style.PALETTES)
                    # 将 调用 self.loop（patch_stdout） 得到的结果 返回给调用方；本函数到此结束。
                    return self.loop(patch_stdout)
                finally:
                    # self.terminal_theme.close：关闭资源，释放连接或文件句柄。
                    self.terminal_theme.close()
        finally:
            # 分支条件：self.log 不是同一对象 空值 None。
            if self.log is not None:
                # prompt_toolkit turns line wrapping off while it draws and back on only in a "done" frame, which
                # hold_screen skips; left off, every long line in the shell afterwards is cut at the edge.
                # sys.stdout.write：把内容写到目标流。
                sys.stdout.write("\x1b[?1049l\x1b[?7h\x1b[?25h")
                # the conversation stays in the terminal's scrollback, as other coding agents leave it: on the
                # alternate screen it went with it, and nothing of the session was left to scroll back to or find
                # 遍历 self.log.lines 中 -SCROLLBACK_LINES: 对应的部分；逐项处理以保留条目之间的对应关系。
                # 循环变量 line：当前一行文本。
                for line in self.log.lines[-SCROLLBACK_LINES:]:
                    # sys.stdout.write：把内容写到目标流。
                    sys.stdout.write(tui.MARKS.sub("", line.rsplit("\r", 1)[-1]) + "\x1b[0m\n")
                # sys.stdout.flush：把缓冲内容提交到目标。
                sys.stdout.flush()
                # Console(highlight=False).print：输出到指定通道。
                Console(highlight=False).print(Text(self.goodbye(), style="dim"), soft_wrap=True)

    # goodbye：goodbye；封装终端会话界面中的这一处理环节。
    def goodbye(self) -> str:
        """The line left in the terminal: what the session used, and how to come back to it."""
        # m：当前元数据或正则匹配结果；此处设为 self.agent.meta。
        m = self.agent.meta
        # used：已消耗的额度；此处设为 按 从 m 读取键 文本 'input_tokens'，缺失时得到 None 选择两个候选值之一。
        used = [f"{kfmt(m['input_tokens'])} in · {kfmt(m['output_tokens'])} out"] if m.get("input_tokens") else []
        # cost：本次计算的费用；此处设为 调用 cost_text（self.agent） 得到的结果。
        cost = cost_text(self.agent, long=False)
        # 将 拼接片段：' · '（包含 4 项的列表） 返回给调用方；本函数到此结束。
        return " · ".join(["Session saved", *used, *([cost] if cost else []),
                           f"freehand -c resumes it here (or --resume {self.dir.name})"])

    # follow_output：follow输出；封装终端会话界面中的这一处理环节。
    def follow_output(self) -> None:
        """With ctrl+o open, the running command's whole output grows in the log as it comes."""
        # 循环条件：真值 True；退出由条件变化、break 或返回控制。
        while True:
            # time.sleep：等待指定时间，避免立即重试造成忙循环。
            time.sleep(0.5)
            # r：当前记录或红色通道；此处设为 self.renderer。
            r = self.renderer
            # g：当前分组或绿色通道；此处设为 r.group。
            g = r.group
            # 分支条件：r.expanded 且 g 不是同一对象 空值 None 且 g.block 不是同一对象 空值 None 且 g.printed 且 r.tool_file 且 g.calls 且
            # g.call…。
            if r.expanded and g is not None and g.block is not None and g.printed and r.tool_file \
                    and g.calls and g.calls[-1]["result"] is None:
                # g.block.changed：执行已变更，传入 。
                g.block.changed()

    # loop：loop；封装终端会话界面中的这一处理环节。
    # 参数 patch_stdout：补丁标准输出。
    def loop(self, patch_stdout: Any) -> int:
        assert self.prompt is not None
        # inline, output from the working thread appears above the input; on the full screen it goes to the log
        # 进入受管理区域：按 self.log 是同一对象 空值 None 选择两个候选值之一；退出时由上下文管理器收尾。
        with patch_stdout(raw=True) if self.log is None else contextlib.nullcontext():
            # 循环条件：真值 True；退出由条件变化、break 或返回控制。
            while True:
                # 分支条件：self.setup_due。
                if self.setup_due:                      # nothing to sign a request with: offer the ways to get it
                    # self.setup_due：setupdue；此处设为 假值 False。
                    self.setup_due = False
                    # self.login：执行登录，传入 。
                    self.login()
                    # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                    continue
                # prefill：prefill；此处设为 self.prefill。
                # self.prefill：prefill；此处设为 文本 ''。
                prefill, self.prefill = self.prefill, ""
                # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
                try:
                    # 更新 self.prompt.commands，写入 调用 self.menu_commands 得到的结果。
                    self.prompt.commands = self.menu_commands()
                # 捕获 Exception，在此执行对应的处理策略。
                except Exception:  # noqa: BLE001  (a command file that cannot be read: the built-ins stay)
                    # 更新 self.prompt.commands，写入 COMMANDS。
                    self.prompt.commands = COMMANDS
                # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
                try:
                    # text：当前文本；此处设为 按 self.first 选择两个候选值之一。
                    # self.first：首项或首次处理标记；此处设为 按 self.first 选择两个候选值之一。
                    text, self.first = (self.first, None) if self.first else (self.prompt.read(prefill), None)
                # 捕获 KeyboardInterrupt，在此执行对应的处理策略。
                except KeyboardInterrupt:
                    # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                    continue
                # 捕获 EOFError，在此执行对应的处理策略。
                except EOFError:                        # (while the model works the input asked first, in a flash)
                    # 结束当前循环，转到循环后面的处理。
                    break
                # 分支条件：text 等于 tui.REWIND。
                if text == tui.REWIND:
                    # self.rewind：执行rewind，传入 。
                    self.rewind()
                    # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                    continue
                # 分支条件：text 等于 tui.HISTORY。
                if text == tui.HISTORY:
                    # self.search_history：执行检索历史，传入 。
                    self.search_history()
                    # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                    continue
                # 分支条件：text 等于 tui.MODEL。
                if text == tui.MODEL:                   # Alt-P
                    # 更新 self.prefill，采用 self.prompt.left。
                    self.prefill = self.prompt.left
                    # self.handle：执行处理，传入 文本 '/model'。
                    self.handle("/model")
                    # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                    continue
                # 分支条件：移除首尾指定字符：text 不成立。
                if not text.strip():
                    # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                    continue
                # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
                try:
                    # 分支条件：调用 self.handle（text） 得到的结果 等于 文本 'quit'。
                    if self.handle(text) == "quit":
                        # 结束当前循环，转到循环后面的处理。
                        break
                # 捕获 KeyboardInterrupt，在此执行对应的处理策略。
                except KeyboardInterrupt:
                    # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                    continue
            # 分支条件：self.busy。
            if self.busy:
                # self.interrupt：执行interrupt，传入 。
                self.interrupt()
                # 分支条件：self.worker。
                if self.worker:
                    # self.worker.join：等待工作线程或进程结束。
                    self.worker.join(30)
            # self.wait_stage：执行等待阶段，传入 。
            self.wait_stage(cut=True)
            # self.release：释放占用资源或锁，让其他等待方能够继续。
            self.release()
        # 分支条件：self.log 是同一对象 空值 None。
        if self.log is None:
            # self.renderer.notice：执行notice，传入 文本 'Session saved · freehand -c resumes it…。
            self.renderer.notice("Session saved · freehand -c resumes it here")
        # 将 0 返回给调用方；本函数到此结束。
        return 0

    # compose：compose；封装终端会话界面中的这一处理环节。
    # 参数 text：当前文本。
    def compose(self, text: str) -> tuple[str, list[tuple[str, bytes]], list[str], list[str]]:
        """What the model receives: pasted text expanded, `[Image #n]` and named image files attached. Returns
        (text, images as (label, bytes), attachment labels to show, problems)."""
        # 更新 text，采用 调用 self.expand_pastes（text） 得到的结果。
        text = self.expand_pastes(text)
        # images：随消息携带的图片；此处设为 空列表。
        images: list[tuple[str, bytes]] = []
        # labels：labels；此处设为 空列表。
        labels: list[str] = []
        # budget：本次操作预算；此处设为 调用 attachments.budget（self.agent.cfg） 得到的结果。
        budget = attachments.budget(self.agent.cfg)
        # problems：问题；此处设为 空列表。
        problems: list[str] = []
        # 遍历 调用 dict.fromkeys（遍历并筛选后生成 int(x)） 得到的结果；逐项处理以保留条目之间的对应关系。
        # 循环变量 n：数量或长度。
        # 推导式变量 x：从 re.findall('\\[Image #(\\d+)\\]', text) 逐项取得；仅在本推导式中使用。
        for n in dict.fromkeys(int(x) for x in re.findall(r"\[Image #(\d+)\]", text)):
            # 分支条件：n 属于 self.images。
            if n in self.images:
                # 分支条件：计算长度（images） 不小于 attachments.IMAGES_MAX。
                if len(images) >= attachments.IMAGES_MAX:
                    # problems.append：追加到集合，留给后续步骤处理。
                    problems.append(f"Only {attachments.IMAGES_MAX} images can be attached per message.")
                    # 将 包含 4 项的元组 返回给调用方；本函数到此结束。
                    return text, images, labels, problems
                # label：用于显示的简短标签；此处设为 self.images 中 n 对应的部分。
                # data：本次读写的数据；此处设为 self.images 中 n 对应的部分。
                label, data = self.images[n]
                # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
                try:
                    # 更新 data，采用 调用 attachments.prepare（data, budget） 得到的结果。
                    data = attachments.prepare(data, budget)  # the model may have changed since paste
                # 捕获 ValueError，在此执行对应的处理策略。
                # 异常变量 exc：保留本次失败原因，供此处理分支使用。
                except ValueError as exc:
                    # problems.append：追加到集合，留给后续步骤处理。
                    problems.append(f"{label} was not attached ({exc})")
                    # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                    continue
                # images.append：追加到集合，留给后续步骤处理。
                images.append((label, data))
                # labels.append：追加到集合，留给后续步骤处理。
                labels.append(f"[Image #{n}] {label} · {size_text(len(data))}")
        # found：查询或匹配结果；此处设为 调用 inputs.find_images（text, self.cwd） 得到的结果。
        # notes：待追加说明集合；此处设为 调用 inputs.find_images（text, self.cwd） 得到的结果。
        found, notes = inputs.find_images(text, self.cwd, budget, remaining=attachments.IMAGES_MAX - len(images))
        # problems.extend：批量合并到集合，保留原有顺序。
        problems.extend(notes)
        # 遍历 found；逐项处理以保留条目之间的对应关系。
        # 循环变量 path：文件或资源路径。
        for path, data in found:
            # images.append：追加到集合，留给后续步骤处理。
            images.append((path.name, data))
            # labels.append：追加到集合，留给后续步骤处理。
            labels.append(f"{short_path(path)} · {size_text(len(data))}")
        # 将 包含 4 项的元组 返回给调用方；本函数到此结束。
        return text, images, labels, problems

    # handle：处理；封装终端会话界面中的这一处理环节。
    # 参数 text：当前文本。
    def handle(self, text: str) -> str | None:
        # stripped：移除包装后内容；此处设为 移除首尾指定字符：text。
        stripped = text.strip()
        # literal：字面值；此处设为 转换成真假值（调用 text[:1].isspace 得到的结果）。
        literal = bool(text[:1].isspace())
        # 分支条件：literal 不成立 且 调用 stripped.startswith（文本 '!'） 得到的结果。
        if not literal and stripped.startswith("!"):
            # self.shell：执行shell，传入 stripped。
            self.shell(stripped)
            # 将 空值 None 返回给调用方；本函数到此结束。
            return None
        # cmd：待启动命令；此处设为 按 stripped 且 literal 不成立 选择两个候选值之一。
        cmd = stripped.split()[0] if stripped and not literal else ""
        # 分支条件：cmd 属于 ALIASES。
        if cmd in ALIASES:
            # 更新 stripped，采用 由 ALIASES[cmd] + stripped[len(cmd):] 计算得到的值。
            stripped = ALIASES[cmd] + stripped[len(cmd):]
            # 更新 cmd，采用 ALIASES 中 cmd 对应的部分。
            cmd = ALIASES[cmd]
        # 分支条件：调用 stripped.startswith（文本 '/'） 得到的结果 且 cmd 属于 COMMANDS。
        if stripped.startswith("/") and cmd in COMMANDS:
            # self.renderer.command：执行命令，传入 stripped。
            self.renderer.command(stripped)
            # 分支条件：self.busy 且 cmd 不属于 self.BUSY_OK。
            if self.busy and cmd not in self.BUSY_OK:
                # it cannot run mid-turn; back in the input, Enter runs it once the model is done
                # self.prefill：prefill；此处设为 stripped。
                self.prefill = stripped
                # self.renderer.info：执行信息，传入 调用 Text（按变量插值得到的文本） 得到的结果。
                self.renderer.info(Text(f"{cmd} runs once the model is done; it is back in the input (esc stops "
                                        "the model)", style="dim"))
                # 将 空值 None 返回给调用方；本函数到此结束。
                return None
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # 将 调用 self.command（stripped） 得到的结果 返回给调用方；本函数到此结束。
                return self.command(stripped)
            # 捕获 session.SettingsError，在此执行对应的处理策略。
            # 异常变量 exc：保留本次失败原因，供此处理分支使用。
            except session.SettingsError as exc:      # config.json broke while the session was open
                # self.say：执行say，传入 按变量插值得到的文本, 文本 'err'。
                self.say(f"Not saved as a default: {exc}", "err")
                # 将 空值 None 返回给调用方；本函数到此结束。
                return None
            # 捕获 OSError，在此执行对应的处理策略。
            # 异常变量 exc：保留本次失败原因，供此处理分支使用。
            except OSError as exc:                    # a path that is not there, an editor that is not: said, not fatal
                # where：目标位置；此处设为 按 exc.filename 选择两个候选值之一。
                where = f": {exc.filename}" if exc.filename else ""
                # self.say：执行say，传入 按变量插值得到的文本, 文本 'err'。
                self.say(f"{cmd} failed, {exc.strerror or exc}{where}", "err")
                # 将 空值 None 返回给调用方；本函数到此结束。
                return None
        # model_text：模型文本；此处设为 空值 None。
        model_text: str | None = None
        # 分支条件：检查整个文本是否符合规则：re（文本 '/[a-z0-9][a-z0-9_-]*', cmd）。
        if re.fullmatch(r"/[a-z0-9][a-z0-9_-]*", cmd):
            # a command of your own, a skill by name, /init or /review: its text is the message
            # 更新 model_text，采用 调用 usercommands.expand（self.cwd, stripped） 得到的结果。
            model_text = usercommands.expand(self.cwd, stripped, project=self.trusted(), taken=COMMANDS)
        # 分支条件：model_text 是同一对象 空值 None 且 检查整个文本是否符合规则：re（文本 '/[a-z0-9_-]+', cmd）。
        if model_text is None and re.fullmatch(r"/[a-z0-9_-]+", cmd):
            # near：near；此处设为 调用 difflib.get_close_matches（cmd, 构造列表（调用 self.menu_commands 得到的结果）） 得到的结果。
            near = difflib.get_close_matches(cmd, list(self.menu_commands()), n=1)
            # self.renderer.command：执行命令，传入 stripped。
            self.renderer.command(stripped)
            # meant：meant；此处设为 按 near 选择两个候选值之一。
            meant = f" Did you mean {near[0]}?" if near else ""
            # self.say：执行say，传入 按变量插值得到的文本, 文本 'warn'。
            self.say(f"No command {cmd}.{meant} /help lists them; a space first sends it to the model.", "warn")
            # 更新 self.prefill，采用 stripped。
            self.prefill = stripped                   # to correct: a guess put there, Enter would run it (/quit)
            # 将 空值 None 返回给调用方；本函数到此结束。
            return None
        # 分支条件：self.busy 不成立 且 调用 session.credentials_problem（self.agent.cfg） 得到的结果。
        if not self.busy and session.credentials_problem(self.agent.cfg):
            # 更新 self.prefill，采用 text。
            self.prefill = text                       # the message waits in the input while the person signs in
            # 分支条件：调用 self.login 得到的结果。
            if self.login():
                # self.say：执行say，传入 文本 'Your message is back in the input: Ent…, 文本 'dim'。
                self.say("Your message is back in the input: Enter sends it.", "dim")
            # 将 空值 None 返回给调用方；本函数到此结束。
            return None
        # images：随消息携带的图片；此处设为 调用 self.compose（model_text 或 text） 得到的结果。
        # labels：labels；此处设为 调用 self.compose（model_text 或 text） 得到的结果。
        # problems：问题；此处设为 调用 self.compose（model_text 或 text） 得到的结果。
        model_text, images, labels, problems = self.compose(model_text or text)
        # 进入受管理区域：self.queue_lock；退出时由上下文管理器收尾。
        with self.queue_lock:
            # 分支条件：self.busy。
            if self.busy:
                # 分支条件：images。
                if images:
                    # self.renderer.notice：执行notice，传入 文本 'Images go with a new message once the …, 文本 'warn'。
                    self.renderer.notice("Images go with a new message once the model is done (esc stops it); your "
                                         "message is back in the input.", "warn")
                    # 更新 self.prefill，采用 text。
                    self.prefill = text
                    # 将 空值 None 返回给调用方；本函数到此结束。
                    return None
                # self.queued.append：追加到集合，留给后续步骤处理。
                self.queued.append(text)
                # 更新 self.sent_as[text]，写入 model_text。
                self.sent_as[text] = model_text
                # self.agent.queue_message：执行队列消息，传入 model_text。
                self.agent.queue_message(model_text)
                # 将 空值 None 返回给调用方；本函数到此结束。
                return None
        # self.renderer.user：执行用户，传入 stripped, labels。
        self.renderer.user(stripped, labels)
        # 遍历 problems；逐项处理以保留条目之间的对应关系。
        # 循环变量 note：补充说明。
        for note in problems:
            # self.renderer.info：执行信息，传入 调用 Text（note） 得到的结果。
            self.renderer.info(Text(note, style="warn"))
        # self.start_turn：执行开始轮次，传入 model_text, images。
        self.start_turn(model_text, images)
        # 将 空值 None 返回给调用方；本函数到此结束。
        return None

    # shell：shell；封装终端会话界面中的这一处理环节。
    # 参数 text：当前文本。
    def shell(self, text: str) -> None:
        """`!command` runs in your shell and the model gets the output with your next message; `!!command` only runs."""
        # share：占比；此处设为 调用 text.startswith（文本 '!!'） 得到的结果 不成立。
        share = not text.startswith("!!")
        # command：要执行的命令；此处设为 按 share 选择两个候选值之一。
        command = text[1:].strip() if share else text[2:].strip()
        # 分支条件：command 不成立。
        if not command:
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # limit：本次操作上限；此处设为 转换成整数（从 self.agent.cfg 读取键 'tool_output_max_chars'，缺失…）。
        limit = int(self.agent.cfg.get("tool_output_max_chars") or 40000)
        # procs：procs；此处设为 空列表。
        procs: list[Any] = []
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # 分支条件：self.prompt 是同一对象 空值 None。
            if self.prompt is None:                       # no screen to keep alive (a test, a pipe)
                # rc：子进程退出码；此处设为 调用 inputs.run_shell（command, self.cwd） 得到的结果。
                # output：输出内容；此处设为 调用 inputs.run_shell（command, self.cwd） 得到的结果。
                rc, output = inputs.run_shell(command, self.cwd, limit)
            else:
                # in a thread, with a line saying it runs: the screen froze, and Esc could not stop it
                # (it has no keyboard: an editor or a password prompt waits until Esc)
                # chunks：已收到的数据片段；此处设为 空列表。
                chunks: list[bytes] = []
                # done：是否完成或已完成对象；此处设为 调用 self.wait（按变量插值得到的文本, 延后调用的匿名函数） 得到的结果。
                # got：已取得；此处设为 调用 self.wait（按变量插值得到的文本, 延后调用的匿名函数） 得到的结果。
                done, got = self.wait(f"Running {command.splitlines()[0][:48]}",
                                      lambda: inputs.run_shell(command, self.cwd, limit, started=procs.append,
                                                               output=chunks),
                                      tail=lambda: inputs.shown_so_far(chunks))
                # 分支条件：done 不成立。
                if not done:
                    # 分支条件：procs。
                    if procs:
                        # inputs.stop_shell：执行停止shell，传入 procs 中 0 对应的部分。
                        inputs.stop_shell(procs[0])
                    # self.renderer.notice：执行notice，传入 按变量插值得到的文本, 文本 'warn'。
                    self.renderer.notice(f"stopped: {command.splitlines()[0][:60]}", "warn")
                    # 将 空值 返回给调用方；本函数到此结束。
                    return
                # 更新 rc, output，采用 got。
                rc, output = got
        # 捕获 KeyboardInterrupt，在此执行对应的处理策略。
        except KeyboardInterrupt:
            # self.renderer.notice：执行notice，传入 文本 'stopped', 文本 'warn'。
            self.renderer.notice("stopped", "warn")
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # self.renderer.shell：执行shell，传入 command, rc, output。
        self.renderer.shell(command, rc, output)
        # 分支条件：share 不成立。
        if not share:
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # shared：共享；此处设为 按变量插值得到的文本。
        shared = f"I ran this command myself:\n$ {command}\n{output.rstrip()}\n[exit {rc}]"
        # 分支条件：self.busy。
        if self.busy:
            # self.agent.queue_message：执行队列消息，传入 shared。
            self.agent.queue_message(shared)
        else:
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # self.agent.add_user_context：执行加入用户上下文，传入 shared。
                self.agent.add_user_context(shared)
            # 捕获 SessionBusy，在此执行对应的处理策略。
            except SessionBusy:
                # self.renderer.notice：执行notice，传入 文本 'The model is working on this session i…, 文本 'warn'。
                self.renderer.notice("The model is working on this session in another Freehand window or terminal; "
                                     "this output was not shared.", "warn")
                # 将 空值 返回给调用方；本函数到此结束。
                return
        # later：稍后；此处设为 按 self.busy 选择两个候选值之一。
        later = "at its next step" if self.busy else "with your next message"
        # self.renderer.info：执行信息，传入 调用 Text（按变量插值得到的文本） 得到的结果。
        self.renderer.info(Text(f"The model will see this output {later} (!! runs without sharing).", style="dim"))

    # trusted：可信；封装终端会话界面中的这一处理环节。
    def trusted(self) -> bool:
        """Whether this folder's own instructions, skills and commands are used (decided when the session began)."""
        # 将 从 self.agent.cfg 读取键 文本 'project_instructions'，缺失时用 真值 True 不是同一对象 假值 False 返回给调用方；本函数到此结束。
        return self.agent.cfg.get("project_instructions", True) is not False

    # menu_commands：menu命令；封装终端会话界面中的这一处理环节。
    def menu_commands(self) -> dict[str, str]:
        """The `/` menu: Freehand's commands, then the ones that are messages (yours, the project's when it is
        trusted, the skills by name, /init and /review)."""
        # mine：本方内容；此处设为 遍历并筛选后生成 c['description'] + (' (skill)' if c['kind'] == …。
        # 推导式变量 c：从 usercommands.available(self.cwd, project=self.trusted(… 逐项取得；仅在本推导式中使用。
        mine = {"/" + c["name"]: c["description"] + (" (skill)" if c["kind"] == "skill" else "")
                for c in usercommands.available(self.cwd, project=self.trusted(), taken=COMMANDS)}
        # 将 按字段组织的字典 返回给调用方；本函数到此结束。
        return {**COMMANDS, **mine}

    # start_turn：在启动运行时前协调用户消息和文件快照，建立本轮可撤销的边界。
    # 参数 text：当前文本。
    # 参数 images：随消息携带的图片。
    def start_turn(self, text: str, images: list[tuple[str, bytes]] | None = None) -> None:
        # self.agent.reset_cancel：执行重置取消，传入 。
        self.agent.reset_cancel()
        # self.busy：busy；此处设为 真值 True。
        # self.stopping：stopping；此处设为 假值 False。
        # self.quit_requested：quitrequested；此处设为 假值 False。
        self.busy, self.stopping, self.quit_requested = True, False, False
        # 更新 self.turns_started：self.turns_started += 1；在原有值上应用本次变化。
        self.turns_started += 1
        # self.turn_t0：轮次t0；此处设为 读取当前时间戳：time。
        self.turn_t0 = time.time()
        # 更新 self.renderer.stream_chars，写入 0。
        self.renderer.stream_chars = 0

        # work：后台任务；封装终端会话界面中的这一处理环节。
        def work() -> None:
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # message：消息文本或消息对象；此处设为 text。
                message: str | None = text
                # attached：attached；此处设为 images 或 空列表。
                attached = images or []
                # 循环条件：message；退出由条件变化、break 或返回控制。
                while message:
                    # 分支条件：调用 self.send（message, attached） 得到的结果 不成立。
                    if not self.send(message, attached):
                        # 结束当前循环，转到循环后面的处理。
                        break
                    # 更新 attached，采用 空列表。
                    attached = []
                    # 进入受管理区域：self.queue_lock；退出时由上下文管理器收尾。
                    with self.queue_lock:
                        # leftovers：leftovers；此处设为 调用 self.agent.take_inbox 得到的结果。
                        leftovers = self.agent.take_inbox()   # sent after the model's last step: the next message
                        # 分支条件：leftovers。
                        if leftovers:
                            # self.queued.clear：清空已有状态，为下一阶段准备。
                            self.queued.clear()
                    # 更新 message，采用 按 leftovers 选择两个候选值之一。
                    message = "\n\n".join(leftovers) if leftovers else None
                    # 分支条件：message。
                    if message:
                        # self.renderer.user：执行用户，传入 message。
                        self.renderer.user(message)
            finally:
                # 进入受管理区域：self.queue_lock；退出时由上下文管理器收尾。
                with self.queue_lock:
                    # self.return_pending：执行return待处理，传入 。
                    self.return_pending()
                    # self.stopping：stopping；此处设为 假值 False。
                    self.stopping = False
                    # self.renderer.close_line：执行关闭行，传入 。
                    self.renderer.close_line()
                    # self.busy：busy；此处设为 假值 False。
                    self.busy = False
                # self.refresh：刷新展示或缓存。
                self.refresh()

        # self.worker：工作进程；此处设为 调用 threading.Thread 得到的结果。
        self.worker = threading.Thread(target=work, name="freehand-turn", daemon=True)
        # self.worker.start：启动后台操作。
        self.worker.start()

    # return_pending：return待处理；封装终端会话界面中的这一处理环节。
    def return_pending(self) -> None:
        """A failed or stopped turn must leave no invisible messages for the next request."""
        # 进入受管理区域：self.queue_lock；退出时由上下文管理器收尾。
        with self.queue_lock:
            # pending：尚待处理的内容；此处设为 调用 self.agent.take_inbox 得到的结果。
            pending = self.agent.take_inbox()
            # queued：已排队；此处设为 构造列表（self.queued）。
            queued = list(self.queued)
            # self.queued.clear：清空已有状态，为下一阶段准备。
            self.queued.clear()
            # restored：restored；此处设为 空列表。
            restored = []
            # 遍历 pending；逐项处理以保留条目之间的对应关系。
            # 循环变量 message：消息文本或消息对象。
            for message in pending:
                # index：索引或索引表；此处设为 调用 next（遍历并筛选后生成 i, 空值 None） 得到的结果。
                # 推导式变量 i：从 enumerate(queued) 逐项取得；仅在本推导式中使用。
                # 推导式变量 text：从 enumerate(queued) 逐项取得；仅在本推导式中使用。
                index = next((i for i, text in enumerate(queued) if self.sent_as.get(text, text) == message), None)
                # restored.append：追加到集合，留给后续步骤处理。
                restored.append(queued.pop(index) if index is not None else message)
            # self.sent_as.clear：清空已有状态，为下一阶段准备。
            self.sent_as.clear()
            # 分支条件：restored。
            if restored:
                # self.renderer.info：执行信息，传入 调用 Text（由 'Not sent: ' + ' / '.join((t.splitlines()[0][…） 得到的结果。
                # 推导式变量 t：从 restored 逐项取得；仅在本推导式中使用。
                self.renderer.info(Text("Not sent: " + " / ".join(t.splitlines()[0][:60] for t in restored)
                                        + " · back in the input", style="dim"))
                # 分支条件：self.prompt 不是同一对象 空值 None 且 self.prompt.app.is_running。
                if self.prompt is not None and self.prompt.app.is_running:
                    # self.prompt.give_back：执行giveback，传入 拼接片段：'\n\n'（restored）。
                    self.prompt.give_back("\n\n".join(restored))
                else:
                    # A picker has closed read(); its next read resets the buffer from prefill.
                    # self.prefill：prefill；此处设为 拼接片段：'\n\n'（包含 2 项的列表）。
                    self.prefill = "\n\n".join([*restored, *([self.prefill] if self.prefill else [])])

    # search_history：检索历史；封装终端会话界面中的这一处理环节。
    def search_history(self) -> None:
        """Ctrl-R: what was sent, newest first, filtered by typing; the pick goes in the input, else what was there."""
        assert self.prompt is not None
        # left：左侧内容或剩余量；此处设为 self.prompt.left。
        left = self.prompt.left
        # sent：已经发送的次数或序号；此处设为 构造列表（调用 dict.fromkeys（调用 reversed（list(self.prompt.b…）。
        sent = list(dict.fromkeys(reversed(list(self.prompt.buffer.history.get_strings()))))
        # 分支条件：sent 不成立。
        if not sent:
            # self.prompt.flash：执行flash，传入 文本 'Nothing sent yet', 1.5。
            self.prompt.flash("Nothing sent yet", 1.5)
            # self.prefill：prefill；此处设为 left。
            self.prefill = left
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # rows：行记录或屏幕行数；此处设为 遍历并筛选后生成 (t.splitlines()[0][:200], f'+{len(t.splitlines(…。
        # 推导式变量 t：从 sent 逐项取得；仅在本推导式中使用。
        rows = [(t.splitlines()[0][:200], f"+{len(t.splitlines()) - 1} lines" if "\n" in t else "") for t in sent]
        # pick：当前选择的候选项；此处设为 调用 self.select（文本 'Search what you sent', rows） 得到的结果。
        pick = self.select("Search what you sent", rows, subtitle="Type to filter · Enter puts it in the input")
        # 分支条件：pick 不是同一对象 空值 None 且 移除首尾指定字符：left 且 left 不等于 sent 中 pick 对应的部分。
        if pick is not None and left.strip() and left != sent[pick]:
            # self.prompt.buffer.history.append_string：执行追加字符串，传入 left。
            self.prompt.buffer.history.append_string(left)        # replaced, not lost: ↑ brings it back
        # 更新 self.prefill，采用 按 pick 不是同一对象 空值 None 选择两个候选值之一。
        self.prefill = sent[pick] if pick is not None else left

    # take_back：取出back；封装终端会话界面中的这一处理环节。
    def take_back(self) -> str | None:
        """↑ while the model works: the last queued message back into the input, if the model has not read it."""
        # 进入受管理区域：self.queue_lock；退出时由上下文管理器收尾。
        with self.queue_lock:
            # 分支条件：self.queued 不成立 或 调用 self.agent.unqueue（self.sent_as.get(self.queued[-1], self.queued[-…） 得到的结果
            # 不成立。
            if not self.queued or not self.agent.unqueue(self.sent_as.get(self.queued[-1], self.queued[-1])):
                # 将 空值 None 返回给调用方；本函数到此结束。
                return None
            # self.refresh：刷新展示或缓存。
            self.refresh()
            # 将 调用 self.queued.pop 得到的结果 返回给调用方；本函数到此结束。
            return self.queued.pop()

    # notify：通知；封装终端会话界面中的这一处理环节。
    # 参数 elapsed：已经过去的时间。
    # 参数 status：操作状态。
    def notify(self, elapsed: float, status: str) -> None:
        """After a turn longer than 30 s: the terminal bell, or a macOS notification with "notify": "system"."""
        # mode：当前处理模式；此处设为 转换成文本（从 session.load_settings() 读取键 文本 'notify'，缺失时用 …）。
        mode = str(session.load_settings().get("notify", "bell"))
        # 分支条件：elapsed 小于 30 或 mode 等于 文本 'off'。
        if elapsed < 30 or mode == "off":
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # 分支条件：mode 等于 文本 'system' 且 sys.platform 等于 文本 'darwin'。
        if mode == "system" and sys.platform == "darwin":
            # message：消息文本或消息对象；此处设为 按 status 属于 包含 2 项的元组 选择两个候选值之一。
            message = "Turn finished" if status in ("replied", "done") else f"Turn ended: {status}"
            # subprocess.run：执行运行，传入 包含 3 项的列表。
            subprocess.run(["osascript", "-e", f'display notification "{message}" with title "Freehand"'],
                           capture_output=True, timeout=5)
        else:
            # sys.stdout.write：把内容写到目标流。
            sys.stdout.write("\a")
            # sys.stdout.flush：把缓冲内容提交到目标。
            sys.stdout.flush()

    # refresh：刷新；封装终端会话界面中的这一处理环节。
    def refresh(self) -> None:
        # app：终端或网页应用实例；此处设为 调用 getattr（self.prompt, 文本 'app'） 得到的结果。
        app = getattr(self.prompt, "app", None)
        # 分支条件：app 不是同一对象 空值 None 且 app.is_running。
        if app is not None and app.is_running:
            # app.invalidate：请求界面在下一个绘制周期重画。
            app.invalidate()
        # tui.redraw_questions：执行重绘questions，传入 。
        tui.redraw_questions()                    # a picker open over the log draws it too, as it grows

    # send：发送；封装终端会话界面中的这一处理环节。
    # 参数 text：当前文本。
    # 参数 images：随消息携带的图片。
    def send(self, text: str, images: list[tuple[str, bytes]] | None = None) -> bool:
        """Run one turn (in the working thread). Returns False when the turn was interrupted or failed."""
        # self.agent.sync：执行sync，传入 。
        self.agent.sync()                    # turns run meanwhile by another Freehand on this session come first
        # asked：用户请求；此处设为 text。
        # at：当前处理位置或索引；此处设为 计算长度（self.agent.items）。
        # sent：已经发送的次数或序号；此处设为 读取当前时间戳：time。
        asked, at, sent = text, len(self.agent.items), time.time()

        # record：record；封装终端会话界面中的这一处理环节。
        # 参数 commit：Git 提交标识。
        def record(commit: str | None) -> None:
            # 进入受管理区域：self.snap_lock；退出时由上下文管理器收尾。
            with self.snap_lock:
                # self.save_messages：执行保存消息，传入 由 self.messages() + [{'items': at, 'commit': commit, 'text': as……。
                self.save_messages(self.messages()
                                   + [{"items": at, "commit": commit, "text": asked[:4000], "time": sent}])
        # the snapshot of the files is taken while the model is first called: commands wait for it, the model does not
        # ready：是否已就绪；此处设为 调用 self.snaps.checkpoint_async（调用 tui.fit（asked.strip().splitlines() or [''] …。
        ready = self.snaps.checkpoint_async(tui.fit((asked.strip().splitlines() or [""])[0], 80), record,
                                            lock=self.snap_lock)
        # self._last_snap：上次快照；此处设为 ready。
        self._last_snap = ready
        # 更新 self.agent.tools_gate，写入 ready。
        self.agent.tools_gate = ready
        # parts：拆分后的内容片段；此处设为 空列表。
        parts = []
        # 遍历 images 或 空列表；逐项处理以保留条目之间的对应关系。
        # 循环变量 _：内部辅助操作。
        # 循环变量 data：本次读写的数据。
        for _, data in images or []:
            # export.store_image：执行store图片，传入 self.dir, data。
            export.store_image(self.dir, data)
            # parts.append：追加到集合，留给后续步骤处理。
            parts.append(image_part(data))
        # 分支条件：self.fresh。
        if self.fresh:
            # 更新 text，采用 由 session.context_block(self.cwd, project=self.trusted()) + text 计算得到的值。
            text = session.context_block(self.cwd, project=self.trusted()) + text
            # self.fresh：强制刷新；此处设为 假值 False。
            self.fresh = False
        # t0：计时起点；此处设为 读取当前时间戳：time。
        t0 = time.time()

        # stopped：stopped；封装终端会话界面中的这一处理环节。
        def stopped() -> None:
            # Run by submit() while it still holds the session lock: saved after that, this could replace the turn
            # another window had started meanwhile.
            # what the person read of a stopped reply is what the model goes on from, as in the browser
            # cut：截断或切分位置；此处设为 按 计算长度（self.agent.items） 等于 self._said_at 选择两个候选值之一。
            cut = self._said.strip() if len(self.agent.items) == self._said_at else ""
            # kept：保留下来的条目；此处设为 按 cut 选择两个候选值之一。
            kept = said_item(self.agent.provider.name, cut) if cut else None
            # 分支条件：kept。
            if kept:
                # self.agent.journal：追加事件日志，供历史回放与诊断使用。
                self.agent.journal("assistant", text=cut)
            # self.agent.interrupted：执行中断，传入 。
            self.agent.interrupted()
            # 分支条件：kept。
            if kept:
                # self.agent.items.append：追加到集合，留给后续步骤处理。
                self.agent.items.append(kept)
                # self.agent.save_transcript：把下一次模型要使用的历史持久化。
                self.agent.save_transcript()
                # self.agent.save_meta：保存计数和状态，供恢复会话读取。
                self.agent.save_meta()

        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # status：操作状态；此处设为 调用 self.agent.submit（text, 遍历并筛选后生成 p） 得到的结果。
            # summary：摘要或简要状态；此处设为 调用 self.agent.submit（text, 遍历并筛选后生成 p） 得到的结果。
            # 推导式变量 p：从 parts 逐项取得；仅在本推导式中使用。
            status, summary = self.agent.submit(text, [p for p in parts if p], clear_cancel=False, on_cancel=stopped)
        # 捕获 (Cancelled, KeyboardInterrupt)，在此执行对应的处理策略。
        except (Cancelled, KeyboardInterrupt):
            # 更新 self.agent.tools_gate，写入 空值 None。
            self.agent.tools_gate = None
            # self._said：已输出；此处设为 文本 ''。
            self._said = ""
            # self.wait_stage：执行等待阶段，传入 。
            self.wait_stage(cut=True)
            # self.renderer.interrupted：执行中断，传入 。
            self.renderer.interrupted()
            # self.return_pending：执行return待处理，传入 。
            self.return_pending()
            # 将 假值 False 返回给调用方；本函数到此结束。
            return False
        # 捕获 SessionBusy，在此执行对应的处理策略。
        # 异常变量 exc：保留本次失败原因，供此处理分支使用。
        except SessionBusy as exc:
            # ready.wait：等待操作结束或收到信号。
            ready.wait()
            # 更新 self.agent.tools_gate，写入 空值 None。
            self.agent.tools_gate = None
            # self.wait_stage：执行等待阶段，传入 。
            self.wait_stage(cut=True)
            # self.renderer.settle：执行settle，传入 。
            self.renderer.settle(finished=False)
            # self.renderer.close_turn：执行关闭轮次，传入 调用 Text（转换成文本（exc）） 得到的结果。
            self.renderer.close_turn(Text(str(exc), style="err"))
            # 将 假值 False 返回给调用方；本函数到此结束。
            return False
        # 捕获 Exception，在此执行对应的处理策略。
        # 异常变量 exc：保留本次失败原因，供此处理分支使用。
        except Exception as exc:  # noqa: BLE001
            # ready.wait：等待操作结束或收到信号。
            ready.wait()
            # 更新 self.agent.tools_gate，写入 空值 None。
            self.agent.tools_gate = None
            # self.wait_stage：执行等待阶段，传入 。
            self.wait_stage(cut=True)
            # self.renderer.settle：执行settle，传入 。
            self.renderer.settle(finished=False)
            # self.renderer.close_turn：执行关闭轮次，传入 调用 Text（按变量插值得到的文本） 得到的结果。
            self.renderer.close_turn(Text(f"error: {exc!r}", style="err"))
            # 将 假值 False 返回给调用方；本函数到此结束。
            return False
        # ready.wait：等待操作结束或收到信号。
        ready.wait()
        # 更新 self.agent.tools_gate，写入 空值 None。
        self.agent.tools_gate = None
        # self.finish_snapshot：执行收尾快照，传入 。
        self.finish_snapshot()
        # 分支条件：self.snaps.disabled 且 self.snap_warned 不成立。
        if self.snaps.disabled and not self.snap_warned:
            # self.renderer.notice：执行notice，传入 self.snaps.disabled, 文本 'warn'。
            self.renderer.notice(self.snaps.disabled, "warn")
            # self.snap_warned：快照warned；此处设为 真值 True。
            self.snap_warned = True
        # self.wait_stage：执行等待阶段，传入 。
        self.wait_stage()                                 # a context edit just before the end plays out first
        # self.renderer.settle：执行settle，传入 。
        self.renderer.settle()
        # self.renderer.close_line：执行关闭行，传入 。
        self.renderer.close_line()
        # elapsed：已经过去的时间；此处设为 由 time.time() - t0 计算得到的值。
        elapsed = time.time() - t0
        # hooks.run_event：执行运行事件，传入 文本 'post_turn', 按字段组织的字典。
        hooks.run_event("post_turn", {"session": self.dir.name, "cwd": str(self.cwd), "status": status,
                                      "elapsed_s": round(elapsed, 1)}, cwd=self.cwd, blocking=False)
        # 分支条件：status 等于 文本 'context_full'。
        if status == "context_full":
            # self.renderer.close_turn：执行关闭轮次，传入 调用 Text（按变量插值得到的文本） 得到的结果。
            self.renderer.close_turn(Text(f"The conversation no longer fits: {summary}. /context opens the transcript so "
                                          "you can cut it down (the model's own edits work the same way), /new starts a "
                                          "fresh session, /model can switch to a model with a larger window.", style="err"))
        # 分支条件：status 不属于 包含 2 项的元组。
        elif status not in ("replied", "done"):
            # self.renderer.close_turn：执行关闭轮次，传入 调用 Text（按变量插值得到的文本） 得到的结果。
            self.renderer.close_turn(Text(f"{status}: {summary}", style="err"))
        else:
            # self.renderer.close_turn：执行关闭轮次，传入 调用 Text.assemble（包含 2 项的元组, 包含 2 项的元组） 得到的结果。
            self.renderer.close_turn(Text.assemble(("✓ ", "ok"), (f"Worked for {tui.duration(elapsed)}", "dim")))
            # 分支条件：调用 getattr（self, 'titling'） 得到的结果 不成立 且 调用 session.auto_titles 得到的结果。
            if not getattr(self, "titling", False) and session.auto_titles():
                # self.titling：titling；此处设为 真值 True。
                self.titling = True                       # one try per session opened: a failed one is not repeated
                # threading.Thread(target=session.auto_title, args=(self.dir,),…：执行dir,),…，传入 。
                threading.Thread(target=session.auto_title, args=(self.dir,), name="freehand-title", daemon=True).start()
        # self.notify：执行通知，传入 elapsed, status。
        self.notify(elapsed, status)
        # window：窗口；此处设为 从 self.agent.cfg 读取键 文本 'context_window'，缺失时得到 None。
        window = self.agent.cfg.get("context_window")
        # 分支条件：window 且 self.agent.meta 中 'last_context_tokens' 对应的部分 不小于 由 0.85 * window 计算得到的值 且 status 不等于 文本 '…。
        if window and self.agent.meta["last_context_tokens"] >= 0.85 * window and status != "context_full":
            # self.renderer.notice：执行notice，传入 按变量插值得到的文本, 文本 'warn'。
            self.renderer.notice(f"The context is {100 * self.agent.meta['last_context_tokens'] / window:.0f}% full. "
                                 "The model sees this too and can trim its transcript; /context lets you do it.", "warn")
        # 将 status 属于 包含 2 项的元组 返回给调用方；本函数到此结束。
        return status in ("replied", "done")

    # ---- commands --------------------------------------------------------------------------------------------------- #
    # set_session_config：设置会话配置；封装终端会话界面中的这一处理环节。
    # 参数 key：查找键。
    # 参数 value：当前待处理的值。
    def set_session_config(self, key: str, value: Any) -> None:
        # 更新 self.agent.cfg[key]，写入 value。
        self.agent.cfg[key] = value
        # path：文件或资源路径；此处设为 由 self.dir / 'config.json' 计算得到的值。
        path = self.dir / "config.json"
        # cfg：运行配置；此处设为 解析 JSON 文本：json（读取 UTF-8 等指定编码的文本：path）。
        cfg = json.loads(path.read_text(encoding="utf-8"))
        # 更新 cfg[key]，写入 value。
        cfg[key] = value
        # session._atomic_write_json：执行原子写入写入JSON，传入 path, cfg。
        session._atomic_write_json(path, cfg)

    # set_config：设置配置；封装终端会话界面中的这一处理环节。
    # 参数 key：查找键。
    # 参数 value：当前待处理的值。
    def set_config(self, key: str, value: Any) -> None:
        # self.set_session_config：执行设置会话配置，传入 key, value。
        self.set_session_config(key, value)
        # session.save_session_setting：执行保存会话设置项，传入 self.agent.cfg, key, value。
        session.save_session_setting(self.agent.cfg, key, value)
        # 分支条件：key 属于 self.overrides。
        if key in self.overrides:                       # picked since --model/--effort: /new keeps the pick
            # 更新 self.overrides[key]，写入 value。
            self.overrides[key] = value

    # select：选择；封装终端会话界面中的这一处理环节。
    # 参数 title：界面标题。
    # 参数 rows：行记录或屏幕行数。
    # 参数 initial：initial。
    # 参数 subtitle：副标题。
    # 参数 filterable：filterable。
    # 参数 more：其余。
    def select(self, title: str, rows: list[tuple[str, str]], initial: int = 0, subtitle: str = "",
               filterable: bool = True, **more: Any) -> Any:
        # self.asking：asking；此处设为 title。
        self.asking = title
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # 将 调用 tui.select（title, rows） 得到的结果 返回给调用方；本函数到此结束。
            return tui.select(title, rows, style=self.style, subtitle=subtitle, initial=initial, filterable=filterable,
                              input=self.pt_input, output=self.pt_output, log=self.log, **more)
        finally:
            # 更新 self.asking，采用 空值 None。
            self.asking = None

    # secret：私密输入；封装终端会话界面中的这一处理环节。
    # 参数 title：界面标题。
    # 参数 subtitle：副标题。
    def secret(self, title: str, subtitle: str = "") -> str | None:
        """Something typed without being shown (an API key). It is returned to the caller and kept nowhere here."""
        # self.asking：asking；此处设为 title。
        self.asking = title
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # 将 调用 tui.secret（title） 得到的结果 返回给调用方；本函数到此结束。
            return tui.secret(title, style=self.style, subtitle=subtitle, input=self.pt_input, output=self.pt_output,
                              log=self.log)
        finally:
            # 更新 self.asking，采用 空值 None。
            self.asking = None

    # wait：等待；封装终端会话界面中的这一处理环节。
    # 参数 label：用于显示的简短标签。
    # 参数 work：后台任务。
    # 参数 tail：保留的尾部。
    def wait(self, label: str, work: Any, tail: Any = None) -> tuple[bool, Any]:
        """Run *work* (the network, a browser, a server starting) while the screen says what is being waited for;
        *tail* gives what a command has written so far, shown under it."""
        # self.asking：asking；此处设为 label。
        self.asking = label
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # 将 调用 tui.wait（label, work） 得到的结果 返回给调用方；本函数到此结束。
            return tui.wait(label, work, style=self.style, input=self.pt_input, output=self.pt_output, log=self.log,
                            tail=tail)
        finally:
            # 更新 self.asking，采用 空值 None。
            self.asking = None

    # ask：询问；封装终端会话界面中的这一处理环节。
    # 参数 title：界面标题。
    # 参数 subtitle：副标题。
    # 参数 default：未配置时采用的默认值。
    def ask(self, title: str, subtitle: str = "", default: str = "") -> str | None:
        # self.asking：asking；此处设为 title。
        self.asking = title
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # 将 调用 tui.ask（title） 得到的结果 返回给调用方；本函数到此结束。
            return tui.ask(title, style=self.style, subtitle=subtitle, default=default, input=self.pt_input,
                           output=self.pt_output, log=self.log)
        finally:
            # 更新 self.asking，采用 空值 None。
            self.asking = None

    # say：say；封装终端会话界面中的这一处理环节。
    # 参数 text：当前文本。
    # 参数 style_：样式。
    def say(self, text: str, style_: str = "") -> None:
        # self.renderer.info：执行信息，传入 调用 Text（调用 clean（text） 得到的结果） 得到的结果。
        self.renderer.info(Text(clean(text), style=style_))

    # ---- rewind (Esc Esc) ------------------------------------------------------------------------------------------ #
    # messages：消息；封装终端会话界面中的这一处理环节。
    def messages(self) -> list[dict[str, Any]]:
        """Each message that started a turn: where the transcript stood before it, and the files' checkpoint."""
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # 将 解析 JSON 文本：json（读取 UTF-8 等指定编码的文本：self.dir / 'messages.json'） 返回给调用方；本函数到此结束。
            return json.loads((self.dir / "messages.json").read_text(encoding="utf-8"))
        # 捕获 (FileNotFoundError, ValueError)，在此执行对应的处理策略。
        except (FileNotFoundError, ValueError):
            # 将 空列表 返回给调用方；本函数到此结束。
            return []

    # save_messages：保存消息；封装终端会话界面中的这一处理环节。
    # 参数 records：持久记录集合。
    def save_messages(self, records: list[dict[str, Any]]) -> None:
        # session._atomic_write_json：执行原子写入写入JSON，传入 由 self.dir / 'messages.json' 计算得到的值, records。
        session._atomic_write_json(self.dir / "messages.json", records)

    # cut_point：截取point；封装终端会话界面中的这一处理环节。
    # 参数 record：当前持久记录。
    # 参数 text：当前文本。
    # 参数 nth：序号。
    def cut_point(self, record: dict[str, Any] | None, text: str, nth: int) -> int | None:
        """Where the transcript goes back to: before the message's item (and any notes sent with it). None when the
        message is no longer in the transcript (a context edit took it out)."""
        # items：待处理条目列表；此处设为 self.agent.items。
        # snippet：摘录；此处设为 移除首尾指定字符：text 中 :200 对应的部分。
        items, snippet = self.agent.items, text.strip()[:200]
        # found：查询或匹配结果；此处设为 遍历并筛选后生成 i。
        # 推导式变量 i：从 enumerate(items) 逐项取得；仅在本推导式中使用。
        # 推导式变量 item：从 enumerate(items) 逐项取得；仅在本推导式中使用。
        found = [i for i, item in enumerate(items) if snippet and snippet in user_item_text(item)]
        # 分支条件：record 不是同一对象 空值 None。
        if record is not None:
            # at：当前处理位置或索引；此处设为 转换成整数（从 record 读取键 'items'，缺失时得到 None 或 0）。
            at = int(record.get("items") or 0)
            # 分支条件：调用 any（遍历并筛选后生成 at <= i <= at + 2） 得到的结果。
            # 推导式变量 i：从 found 逐项取得；仅在本推导式中使用。
            if any(at <= i <= at + 2 for i in found):
                # 将 at 返回给调用方；本函数到此结束。
                return at
        # 将 按 found 选择两个候选值之一 返回给调用方；本函数到此结束。
        return found[min(nth, len(found) - 1)] if found else None

    # rewind：rewind；封装终端会话界面中的这一处理环节。
    def rewind(self) -> None:
        """Esc Esc: rewind to before one of your messages, with the conversation, the files or
        both; the message goes back into the input."""
        # self._wait_snapshot：执行等待快照，传入 。
        self._wait_snapshot()
        # shown：最终展示内容；此处设为 遍历并筛选后生成 e。
        # 推导式变量 e：从 export.timeline(self.dir) 逐项取得；仅在本推导式中使用。
        shown = [e for e in export.timeline(self.dir) if e["kind"] == "user" and not e.get("queued")]
        # 分支条件：shown 不成立。
        if not shown:
            # self.say：执行say，传入 文本 'Nothing to rewind yet.', 文本 'dim'。
            self.say("Nothing to rewind yet.", "dim")
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # records：持久记录集合；此处设为 调用 self.messages 得到的结果。
        records = self.messages()
        # offset：偏移；此处设为 由 len(shown) - len(records) 计算得到的值。
        offset = len(shown) - len(records)                 # records line up with the newest messages
        # firsts：起始项；此处设为 遍历并筛选后生成 (e['text'].strip().splitlines() or [''])[0]。
        # 推导式变量 e：从 shown 逐项取得；仅在本推导式中使用。
        firsts = [(e["text"].strip().splitlines() or [""])[0] for e in shown]
        # rows：行记录或屏幕行数；此处设为 遍历并筛选后生成 (first, tui.ago(records[i - offset]['time']) if…。
        # 推导式变量 i：从 enumerate(firsts) 逐项取得；仅在本推导式中使用。
        # 推导式变量 first：从 enumerate(firsts) 逐项取得；仅在本推导式中使用。
        rows = [(first, tui.ago(records[i - offset]["time"]) if 0 <= i - offset < len(records) else "")
                for i, first in enumerate(firsts)]
        # pick：当前选择的候选项；此处设为 调用 self.select（文本 'Rewind', rows） 得到的结果。
        pick = self.select("Rewind", rows, initial=len(rows) - 1,
                           subtitle="Go back to before one of your messages: the conversation, the files, or both")
        # 分支条件：pick 是同一对象 空值 None。
        if pick is None:
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # record：当前持久记录；此处设为 按 0 不大于 由 pick - offset 计算得到的值，且 小于 计算长度（recor… 选择两个候选值之一。
        record = records[pick - offset] if 0 <= pick - offset < len(records) else None
        # text：当前文本；此处设为 shown 中 pick 对应的部分 中 文本 'text' 对应的部分。
        text = shown[pick]["text"]
        # cut：截断或切分位置；此处设为 调用 self.cut_point（record, text） 得到的结果。
        # 推导式变量 f：从 firsts[:pick] 逐项取得；仅在本推导式中使用。
        cut = self.cut_point(record, text, sum(1 for f in firsts[:pick] if f == firsts[pick]))
        # changes：待应用的变更；此处设为 空列表。
        changes: list[tuple[str, str]] = []
        # 分支条件：record 且 从 record 读取键 文本 'commit'，缺失时得到 None 且 self.snaps.disabled 不成立。
        if record and record.get("commit") and not self.snaps.disabled:
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # 更新 changes，采用 调用 self.snaps.changes_since（record 中 文本 'commit' 对应的部分） 得到的结果。
                changes = self.snaps.changes_since(record["commit"])
            # 捕获 SnapshotError，在此执行对应的处理策略。
            except SnapshotError:
                # 更新 changes，采用 空列表。
                changes = []
        # files：文件集合；此处设为 按变量插值得到的文本。
        files = f"{len(changes)} file{'s' * (len(changes) != 1)}"
        # options：选项集合；此处设为 按 changes 且 cut 不是同一对象 None 选择两个候选值之一。
        options = ([("Restore code and conversation", f"{files} and everything from this message on")]
                   if changes and cut is not None else [])
        # 更新 options：options += [('Restore conversation', 'keep the files as they …；在原有值上应用本次变化。
        options += [("Restore conversation", "keep the files as they are")] if cut is not None else []
        # 更新 options：options += [('Restore code', f'{files}; keep the conversation…；在原有值上应用本次变化。
        options += [("Restore code", f"{files}; keep the conversation")] if changes else []
        # 分支条件：options 不成立。
        if not options:
            # self.say：执行say，传入 文本 'Nothing to restore: the files have not…, 文本 'dim'。
            self.say("Nothing to restore: the files have not changed since, and a context edit took this message "
                     "out of the transcript.", "dim")
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # options.append：追加到集合，留给后续步骤处理。
        options.append(("Never mind", ""))
        # choice：选项；此处设为 调用 self.select（按变量插值得到的文本, options） 得到的结果。
        choice = self.select(f"Rewind to before “{tui.fit(firsts[pick], 50)}”", options, filterable=False)
        # 分支条件：choice 是同一对象 空值 None 或 options[choice] 中 0 对应的部分 等于 文本 'Never mind'。
        if choice is None or options[choice][0] == "Never mind":
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # what：处理内容；此处设为 options 中 choice 对应的部分 中 0 对应的部分。
        what = options[choice][0]
        # listing：列表结果；此处设为 由 ', '.join((p for _, p in changes[:20])) + (f' and {len(change… 计算得到的值。
        # 推导式变量 _：从 changes[:20] 逐项取得；仅在本推导式中使用。
        # 推导式变量 p：从 changes[:20] 逐项取得；仅在本推导式中使用。
        listing = ", ".join(p for _, p in changes[:20]) + (f" and {len(changes) - 20} more" if len(changes) > 20 else "")
        # 分支条件：文本 'code' 属于 what 且 record。
        if "code" in what and record:
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
                try:
                    # self.snaps.restore_to：执行恢复转为，传入 record 中 文本 'commit' 对应的部分。
                    self.snaps.restore_to(record["commit"])
                # 捕获 SnapshotConflict，在此执行对应的处理策略。
                # 异常变量 exc：保留本次失败原因，供此处理分支使用。
                except SnapshotConflict as exc:
                    # 分支条件：调用 self.overwrite_ok（exc） 得到的结果 不成立。
                    if not self.overwrite_ok(exc):
                        # 将 空值 返回给调用方；本函数到此结束。
                        return
                    # self.snaps.restore_to：执行恢复转为，传入 record 中 文本 'commit' 对应的部分。
                    self.snaps.restore_to(record["commit"], force=True)
            # 捕获 SnapshotError，在此执行对应的处理策略。
            # 异常变量 exc：保留本次失败原因，供此处理分支使用。
            except SnapshotError as exc:
                # self.say：执行say，传入 按变量插值得到的文本, 文本 'err'。
                self.say(f"The files could not be restored: {exc}", "err")
                # 将 空值 返回给调用方；本函数到此结束。
                return
        # 分支条件：文本 'conversation' 属于 what 且 cut 不是同一对象 空值 None。
        if "conversation" in what and cut is not None:
            # 更新 self.agent.items，写入 self.agent.items 中 :cut 对应的部分。
            self.agent.items = self.agent.items[:cut]
            # self.agent.save_transcript：把下一次模型要使用的历史持久化。
            self.agent.save_transcript()
            # self.agent.journal：追加事件日志，供历史回放与诊断使用。
            self.agent.journal("rewind", users=pick)
            # self.agent.save_meta：保存计数和状态，供恢复会话读取。
            self.agent.save_meta()
            # self.save_messages：执行保存消息，传入 records 中 :max(pick - offset, 0) 对应的部分。
            self.save_messages(records[:max(pick - offset, 0)])
            # self.fresh：强制刷新；此处设为 self.fresh 或 cut 等于 0。
            self.fresh = self.fresh or cut == 0
            # self.context_estimate：上下文估算；此处设为 空值 None。
            self.context_estimate = None
            # 分支条件：文本 'code' 不属于 what 且 changes。
            if "code" not in what and changes:
                # self.agent.notes.append：追加到集合，留给后续步骤处理。
                self.agent.notes.append("[harness] the user rewound the conversation to before one of their messages; "
                                        f"the files kept the changes made after it: {listing}.")
            # self.prefill：prefill；此处设为 text。
            self.prefill = text
            # self.redraw_conversation：执行重绘conversation，传入 。
            self.redraw_conversation()
        # 分支条件：文本 'code' 属于 what。
        elif "code" in what:
            # self.agent.notes.append：追加到集合，留给后续步骤处理。
            self.agent.notes.append(f"[harness] the user put the files back as they were before their message "
                                    f"“{firsts[pick][:80]}”: {listing}.")
        # self.say：执行say，传入 由 f'Rewound to before “{tui.fit(firsts[pick], 60)}”: ' + {'Rest……。
        self.say(f"Rewound to before “{tui.fit(firsts[pick], 60)}”: " + {
            "Restore code and conversation": f"the conversation and {files}",
            "Restore conversation": "the conversation; the files stay as they are",
            "Restore code": f"{files}; the conversation stays"}[what] + ".", "ok")

    # redraw_conversation：重绘conversation；封装终端会话界面中的这一处理环节。
    # 参数 every：每项。
    def redraw_conversation(self, every: bool = False) -> None:
        """After a rewind, the full screen shows the conversation as it now is (*every*: all of its steps)."""
        # 分支条件：self.logc 是同一对象 空值 None。
        if self.logc is None:
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # self.logc.clear：清空已有状态，为下一阶段准备。
        self.logc.clear()
        # r：当前记录或红色通道；此处设为 self.renderer。
        r = self.renderer
        # 更新 (r.printed, r.in_turn, r.in_reply, r.group, r.last_kind)，写入 包含 5 项的元组。
        r.printed, r.in_turn, r.in_reply, r.group, r.last_kind = False, False, False, None, None
        # self.c.print：输出到指定通道。
        self.c.print()
        # self.print_banner：执行无界面输出banner，传入 self.c。
        self.print_banner(self.c)
        # 更新 (r.printed, r.last_kind)，写入 包含 2 项的元组。
        r.printed, r.last_kind = True, "banner"
        # 分支条件：self.agent.items。
        if self.agent.items:
            # self.replay：执行replay，传入 。
            self.replay(resumed=False, every=every)

    # finish_snapshot：收尾快照；封装终端会话界面中的这一处理环节。
    def finish_snapshot(self) -> None:
        """The turn's end, as the browser records it: undo and rewind then take back only the turn's own edits."""
        # entries：记录列表；此处设为 按 self.snaps.disabled 选择两个候选值之一。
        entries = [] if self.snaps.disabled else self.snaps.entries()
        # 分支条件：entries 且 从 entries[-1] 读取键 'end'，缺失时得到 None 不成立。
        if entries and not entries[-1].get("end"):
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # self.snaps.finish：执行收尾，传入 entries 中 -1 对应的部分 中 文本 'commit' 对应的部分, 调用 self.snaps.diff（entri…。
                self.snaps.finish(entries[-1]["commit"], self.snaps.diff(entries[-1]["commit"], max_chars=0)["to"])
            # 捕获 SnapshotError，在此执行对应的处理策略。
            except SnapshotError:
                # 此分支不追加操作；是否继续或结束由外层流程决定。
                pass

    # overwrite_ok：overwriteok；封装终端会话界面中的这一处理环节。
    # 参数 exc：捕获的异常，供此分支诊断和分类。
    def overwrite_ok(self, exc: SnapshotConflict) -> bool:
        # self.say：执行say，传入 转换成文本（exc）, 文本 'warn'。
        self.say(str(exc), "warn")
        # No first: Enter by habit must not overwrite the person's own work
        # 将 调用 self.select（文本 'Overwrite those changes too?', 包含 2 项的列表） 得到的结果 等于 1 返回给调用方；本函数到此结束。
        return self.select("Overwrite those changes too?", [("No, keep my changes", "nothing is restored"),
                                                           ("Yes, overwrite them", "/undo right after puts them back")],
                           filterable=False) == 1

    # put_back：putback；封装终端会话界面中的这一处理环节。
    def put_back(self) -> bool:
        """After a forced rewind: offer the person's overwritten changes back. True when that was the undo."""
        # before：变更前的状态；此处设为 self.snaps.overwritten 或 包含 2 项的元组。
        # paths：待处理路径集合；此处设为 self.snaps.overwritten 或 包含 2 项的元组。
        before, paths = self.snaps.overwritten or ("", [])
        # 更新 self.snaps.overwritten，写入 空值 None。
        self.snaps.overwritten = None
        # listing：列表结果；此处设为 由 ', '.join(paths[:20]) + (f' and {len(paths) - 20} more' if le… 计算得到的值。
        listing = ", ".join(paths[:20]) + (f" and {len(paths) - 20} more" if len(paths) > 20 else "")
        # 分支条件：paths 不成立 或 调用 self.select（f'Put back your changes to {tui.fit(listing, 60…） 得到的结果 不等于 1。
        if not paths or self.select(f"Put back your changes to {tui.fit(listing, 60)} that the rewind replaced?",
                                    [("No, undo the last turn instead", ""), ("Yes, put them back", "")],
                                    filterable=False) != 1:
            # 将 假值 False 返回给调用方；本函数到此结束。
            return False
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # done：是否完成或已完成对象；此处设为 调用 self.snaps.restore_paths（before, paths） 得到的结果。
            done = self.snaps.restore_paths(before, paths)
        # 捕获 SnapshotError，在此执行对应的处理策略。
        # 异常变量 exc：保留本次失败原因，供此处理分支使用。
        except SnapshotError as exc:
            # self.say：执行say，传入 按变量插值得到的文本, 文本 'err'。
            self.say(f"The files could not be restored: {exc}", "err")
            # 将 真值 True 返回给调用方；本函数到此结束。
            return True
        # 分支条件：done。
        if done:
            # files：文件集合；此处设为 由 ', '.join((p for _, p in done[:20])) + (f' and {len(done) - 2… 计算得到的值。
            # 推导式变量 _：从 done[:20] 逐项取得；仅在本推导式中使用。
            # 推导式变量 p：从 done[:20] 逐项取得；仅在本推导式中使用。
            files = ", ".join(p for _, p in done[:20]) + (f" and {len(done) - 20} more" if len(done) > 20 else "")
            # self.agent.notes.append：追加到集合，留给后续步骤处理。
            self.agent.notes.append(f"[harness] the user put back their own changes to these files: {files}.")
        # self.say：执行say，传入 按变量插值得到的文本, 文本 'dim'。
        self.say(f"Put back {len(done)} file{'s' * (len(done) != 1)}.", "dim")
        # 将 真值 True 返回给调用方；本函数到此结束。
        return True

    # undo：undo；封装终端会话界面中的这一处理环节。
    def undo(self) -> None:
        # self._wait_snapshot：执行等待快照，传入 。
        self._wait_snapshot()
        # 分支条件：self.snaps.disabled。
        if self.snaps.disabled:
            # self.say：执行say，传入 self.snaps.disabled, 文本 'warn'。
            self.say(self.snaps.disabled, "warn")
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # 分支条件：self.snaps.overwritten 且 调用 self.put_back 得到的结果。
        if self.snaps.overwritten and self.put_back():
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # entries：记录列表；此处设为 调用 self.snaps.entries 得到的结果。
        entries = self.snaps.entries()
        # 分支条件：entries 不成立。
        if not entries:
            # self.say：执行say，传入 文本 'Nothing to undo in this session.', 文本 'dim'。
            self.say("Nothing to undo in this session.", "dim")
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # last：最后一项或上次状态；此处设为 entries 中 -1 对应的部分。
        last = entries[-1]
        # changes：待应用的变更；此处设为 调用 self.snaps.changes_since（last 中 文本 'commit' 对应的部分） 得到的结果。
        changes = self.snaps.changes_since(last["commit"])
        # 分支条件：changes 不成立。
        if not changes:
            # self.snaps._save：执行保存，传入 entries 中 :-1 对应的部分。
            self.snaps._save(entries[:-1])
            # self.say：执行say，传入 按变量插值得到的文本, 文本 'dim'。
            self.say(f"No file changes since before “{label_text(last)}”. /undo again to go further back.", "dim")
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # names：名称集合；此处设为 按字段组织的字典。
        names = {"A": "remove (added)", "M": "restore", "D": "restore (deleted)"}
        # listing：列表结果；此处设为 调用 Text（按变量插值得到的文本） 得到的结果。
        listing = Text(f"Restore the files to how they were before “{label_text(last)}”:")
        # 遍历 changes 中 :30 对应的部分；逐项处理以保留条目之间的对应关系。
        # 循环变量 status：操作状态。
        # 循环变量 path：文件或资源路径。
        for status, path in changes[:30]:
            # listing.append：追加到集合，留给后续步骤处理。
            listing.append(f"\n  {names.get(status, status):<18}", style="dim")
            # listing.append：追加到集合，留给后续步骤处理。
            listing.append(path)
        # 分支条件：计算长度（changes） 大于 30。
        if len(changes) > 30:
            # listing.append：追加到集合，留给后续步骤处理。
            listing.append(f"\n  … {len(changes) - 30} more", style="dim")
        # self.renderer.info：执行信息，传入 listing。
        self.renderer.info(listing)
        # No first: Enter by habit must not put files back
        # 分支条件：调用 self.select（文本 'Undo these changes?', 包含 2 项的列表） 得到的结果 不等于 1。
        if self.select("Undo these changes?", [("No, keep them", ""), ("Yes, restore these files", "")],
                       filterable=False) != 1:
            # self.say：执行say，传入 文本 'Kept.', 文本 'dim'。
            self.say("Kept.", "dim")
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # _：内部辅助操作；此处设为 调用 self.snaps.undo 得到的结果 或 包含 2 项的元组。
                # done：是否完成或已完成对象；此处设为 调用 self.snaps.undo 得到的结果 或 包含 2 项的元组。
                _, done = self.snaps.undo() or (None, [])
            # 捕获 SnapshotConflict，在此执行对应的处理策略。
            # 异常变量 exc：保留本次失败原因，供此处理分支使用。
            except SnapshotConflict as exc:
                # 分支条件：调用 self.overwrite_ok（exc） 得到的结果 不成立。
                if not self.overwrite_ok(exc):
                    # 将 空值 返回给调用方；本函数到此结束。
                    return
                # 更新 _, done，采用 调用 self.snaps.undo 得到的结果 或 包含 2 项的元组。
                _, done = self.snaps.undo(force=True) or (None, [])
        # 捕获 SnapshotError，在此执行对应的处理策略。
        # 异常变量 exc：保留本次失败原因，供此处理分支使用。
        except SnapshotError as exc:
            # self.say：执行say，传入 按变量插值得到的文本, 文本 'err'。
            self.say(f"The files could not be restored: {exc}", "err")
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # files：文件集合；此处设为 由 ', '.join((p for _, p in done[:20])) + (f' and {len(done) - 2… 计算得到的值。
        # 推导式变量 _：从 done[:20] 逐项取得；仅在本推导式中使用。
        # 推导式变量 p：从 done[:20] 逐项取得；仅在本推导式中使用。
        files = ", ".join(p for _, p in done[:20]) + (f" and {len(done) - 20} more" if len(done) > 20 else "")
        # self.agent.notes.append：追加到集合，留给后续步骤处理。
        self.agent.notes.append(f"[harness] the user undid the file changes made since their message "
                                f"“{last['label']}”; these files are back to their earlier state: {files}.")
        # 更新 files，采用 按变量插值得到的文本。
        files = f"{len(done)} file{'s' * (len(done) != 1)}"
        # self.say：执行say，传入 按变量插值得到的文本, 文本 'ok'。
        self.say(f"Undone: {files} restored. The model will be told with your next message.", "ok")

    # help：help；封装终端会话界面中的这一处理环节。
    def help(self) -> None:
        """The commands by what they are for, then the keys in as many columns as the width takes."""
        # build：构建；封装终端会话界面中的这一处理环节。
        def build() -> Any:
            # room：可用空间；此处设为 由 self.c.width - 4 计算得到的值。
            room = self.c.width - 4                      # beside the margin and the keys' own indent
            # table：查询表；此处设为 调用 Table.grid 得到的结果。
            table = Table.grid(padding=(0, 2))
            # table.add_column：执行加入column，传入 。
            table.add_column(no_wrap=True)
            # table.add_column：执行加入column，传入 。
            table.add_column(style="dim")
            # 遍历 同时取得序号和元素（COMMAND_GROUPS）；逐项处理以保留条目之间的对应关系。
            # 循环变量 n：数量或长度。
            # 循环变量 title：界面标题。
            # 循环变量 group：分组。
            for n, (title, group) in enumerate(COMMAND_GROUPS):
                # 分支条件：n。
                if n:
                    # table.add_row：执行加入行，传入 文本 '', 文本 ''。
                    table.add_row("", "")
                # table.add_row：执行加入行，传入 调用 Text（title） 得到的结果, 文本 ''。
                table.add_row(Text(title, style="title"), "")
                # 遍历 调用 group.items 得到的结果；逐项处理以保留条目之间的对应关系。
                # 循环变量 name：当前名称。
                # 循环变量 about：说明。
                for name, about in group.items():
                    # table.add_row：执行加入行，传入 调用 Text（由 ' ' + name 计算得到的值） 得到的结果, about。
                    table.add_row(Text("  " + name, style="accent"), about)
            # keys：键集合；此处设为 由 tui.SHORTCUTS + [('\\ enter', 'new line'), ('?', 'these keys'… 计算得到的值。
            keys = tui.SHORTCUTS + [("\\ enter", "new line"), ("?", "these keys")]
            # key_w：键w；此处设为 调用 max（遍历并筛选后生成 len(k)） 得到的结果。
            # what_w：处理内容w；此处设为 调用 max（遍历并筛选后生成 len(w)） 得到的结果。
            # 推导式变量 k：从 keys 逐项取得；仅在本推导式中使用。
            # 推导式变量 _：从 keys 逐项取得；仅在本推导式中使用。
            # 推导式变量 w：从 keys 逐项取得；仅在本推导式中使用。
            key_w, what_w = max(len(k) for k, _ in keys), max(len(w) for _, w in keys)
            # cols：终端列数；此处设为 调用 max（1, 调用 min（3, 由 (room + 2) // (key_w + what_w + …） 得到的结果。
            cols = max(1, min(3, (room + 2) // (key_w + what_w + 4)))
            # rows：行记录或屏幕行数；此处设为 -(-len(keys) // cols)。
            rows = -(-len(keys) // cols)
            # grid：网格；此处设为 调用 Table.grid 得到的结果。
            grid = Table.grid(padding=(0, 2))
            # 遍历 生成整数遍历范围（cols）；逐项处理以保留条目之间的对应关系。
            # 循环变量 _：内部辅助操作。
            for _ in range(cols):
                # grid.add_column：执行加入column，传入 。
                grid.add_column(style="accent", no_wrap=True, min_width=key_w)
                # grid.add_column：执行加入column，传入 。
                grid.add_column(style="dim", no_wrap=True, min_width=what_w)
            # 遍历 生成整数遍历范围（rows）；逐项处理以保留条目之间的对应关系。
            # 循环变量 r：当前记录或红色通道。
            for r in range(rows):                        # down the columns, as the footer's `?` lists them
                # cells：终端显示单元；此处设为 空列表。
                cells: list[str] = []
                # 遍历 生成整数遍历范围（cols）；逐项处理以保留条目之间的对应关系。
                # 循环变量 c：当前字符或组件。
                for c in range(cols):
                    # i：当前遍历位置；此处设为 由 c * rows + r 计算得到的值。
                    i = c * rows + r
                    # 更新 cells：cells += list(keys[i]) if i < len(keys) else ['', '']；在原有值上应用本次变化。
                    cells += list(keys[i]) if i < len(keys) else ["", ""]
                # grid.add_row：执行加入行，传入 *cells。
                grid.add_row(*cells)
            # 将 调用 Group（table, 调用 Text（文本 ''） 得到的结果） 得到的结果 返回给调用方；本函数到此结束。
            return Group(table, Text(""), Text("Keys", style="title"), Padding(grid, (0, 0, 0, 2)))
        # self.renderer.info：执行信息，传入 调用 Deferred（build） 得到的结果。
        self.renderer.info(Deferred(build))

    # credentials：credentials；封装终端会话界面中的这一处理环节。
    def credentials(self) -> list[str]:
        """Every credential Freehand could use, by name only: the sign-in, and keys saved or in the environment;
        the one this session signs with is marked."""
        # store：持久化存储对象；此处设为 调用 auth.Store 得到的结果。
        store = auth.Store()
        # acct：账户记录；此处设为 调用 store.active 得到的结果。
        acct = store.active()
        # found：查询或匹配结果；此处设为 空列表。
        found = []
        # chatgpt：chatgpt；此处设为 从 self.agent.meta 读取键 'auth'，缺失时得到 None 等于 文本 'chatgpt' 或 调用 plan_signs（self.…。
        chatgpt = self.agent.meta.get("auth") == "chatgpt" or plan_signs(self.agent.cfg)
        # env：子进程环境变量；此处设为 转换成文本（从 self.agent.cfg 读取键 'api_key_env'，缺失时得到 None 或…）。
        env = str(self.agent.cfg.get("api_key_env") or "")
        # 分支条件：acct 且 从 acct 读取键 文本 'refresh_token'，缺失时得到 None。
        if acct and acct.get("refresh_token"):
            # found.append：追加到集合，留给后续步骤处理。
            found.append(f"ChatGPT sign-in ({acct.get('email') or acct.get('subject')})"
                         + ("" if acct.get("plan_usage") else ", plan usage not enabled") + (" (in use)" * chatgpt))
        # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
        from freehand.runtime import copilot
        # 分支条件：调用 copilot.ready 得到的结果。
        if copilot.ready():
            # found.append：追加到集合，留给后续步骤处理。
            found.append("GitHub Copilot (official runtime)")
        # saved：已保存；此处设为 调用 store.api_keys 得到的结果。
        saved = store.api_keys()
        # 遍历 排序后生成新列表（由 {v[2] for v in cli.KEY_SERVICES.values()} | s…）；逐项处理以保留条目之间的对应关系。
        # 循环变量 name：当前名称。
        # 推导式变量 v：从 cli.KEY_SERVICES.values() 逐项取得；仅在本推导式中使用。
        for name in sorted({v[2] for v in cli.KEY_SERVICES.values()} | set(saved)):
            # used：已消耗的额度；此处设为 按 name 等于 env 且 chatgpt 不成立 选择两个候选值之一。
            used = " (in use)" if name == env and not chatgpt else ""
            # 分支条件：从 os.environ 读取键 name，缺失时得到 None。
            if os.environ.get(name):
                # found.append：追加到集合，留给后续步骤处理。
                found.append(f"{name} in the environment{used}")
            # 分支条件：name 属于 saved。
            elif name in saved:
                # found.append：追加到集合，留给后续步骤处理。
                found.append(f"{name} saved{used}")
        # 将 found 返回给调用方；本函数到此结束。
        return found

    # status：状态；封装终端会话界面中的这一处理环节。
    def status(self) -> None:
        # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
        from freehand import mcp
        # m：当前元数据或正则匹配结果；此处设为 self.agent.meta。
        # cfg：运行配置；此处设为 self.agent.cfg。
        m, cfg = self.agent.meta, self.agent.cfg
        # grid：网格；此处设为 调用 Table.grid 得到的结果。
        grid = Table.grid(padding=(0, 3))
        # grid.add_column：执行加入column，传入 。
        grid.add_column(style="dim", no_wrap=True)
        # grid.add_column：执行加入column，传入 。
        grid.add_column()
        # window：窗口；此处设为 从 cfg 读取键 文本 'context_window'，缺失时得到 None。
        window = cfg.get("context_window")
        # used：已消耗的额度；此处设为 m 中 文本 'last_context_tokens' 对应的部分。
        used = m["last_context_tokens"]
        # cached：缓存读取结果或命中计数，具体结构由右侧来源确定；此处设为 按 m 中 文本 'input_tokens' 对应的部分 选择两个候选值之一。
        cached = f" ({100 * m['cached_tokens'] / m['input_tokens']:.0f}% cached)" if m["input_tokens"] else ""
        # grid.add_row：执行加入行，传入 文本 'Model', 按变量插值得到的文本。
        grid.add_row("Model", f"{cfg['model']} · {cfg.get('reasoning_effort')} · {cfg.get('provider') or 'openai-responses'}")
        # grid.add_row：执行加入行，传入 文本 'Account', 调用 plan_text（self.agent） 得到的结果。
        grid.add_row("Account", plan_text(self.agent))
        # grid.add_row：执行加入行，传入 文本 'Credentials', 拼接片段：' · '（调用 self.credentials 得到的结果） 或 调用 Tex…。
        grid.add_row("Credentials", " · ".join(self.credentials()) or Text("none: /login", style="warn"))
        # grid.add_row：执行加入行，传入 文本 'Context', 由 f'{used:,} tokens' + (f' of {window:,} ({100 * u…。
        grid.add_row("Context", f"{used:,} tokens" + (f" of {window:,} ({100 * used / window:.0f}%)" if window else ""))
        # grid.add_row：执行加入行，传入 文本 'This session', 按变量插值得到的文本。
        grid.add_row("This session", f"model calls {m['model_calls']} · tool calls {m['tool_calls']} · context edits "
                                     f"{m['transcript_edits']}")
        # grid.add_row：执行加入行，传入 文本 'Tokens', 由 f"in {m['input_tokens']:,}{cached} · out {m['outp…。
        grid.add_row("Tokens", f"in {m['input_tokens']:,}{cached} · out {m['output_tokens']:,}" +
                     (f" · {cost_text(self.agent)}" if cost_text(self.agent) else ""))
        # servers：servers；此处设为 计算长度（调用 mcp.servers（调用 session.load_settings 得到的结果） …）。
        servers = len(mcp.servers(session.load_settings()))
        # skills：skills；此处设为 计算长度（调用 session.skills（self.cwd, cfg.get('project_in…）。
        skills = len(session.skills(self.cwd, cfg.get("project_instructions", True) is not False))
        # grid.add_row：执行加入行，传入 文本 'Extras', 按变量插值得到的文本。
        grid.add_row("Extras", f"{servers} MCP server{'s' * (servers != 1)} (/mcp) · "
                               f"{skills} skill{'s' * (skills != 1)} (/skills)")
        # grid.add_row：执行加入行，传入 文本 'Session', 调用 short_path（self.dir） 得到的结果。
        grid.add_row("Session", short_path(self.dir))
        # self.renderer.info：执行信息，传入 grid。
        self.renderer.info(grid)

    # command：命令；封装终端会话界面中的这一处理环节。
    # 参数 text：当前文本。
    def command(self, text: str) -> str | None:
        # cmd：待启动命令；此处设为 调用 text.partition（文本 ' '） 得到的结果。
        # _：内部辅助操作；此处设为 调用 text.partition（文本 ' '） 得到的结果。
        # arg：当前参数；此处设为 调用 text.partition（文本 ' '） 得到的结果。
        cmd, _, arg = text.partition(" ")
        # 更新 arg，采用 移除首尾指定字符：arg。
        arg = arg.strip()
        # 分支条件：cmd 等于 文本 '/quit'。
        if cmd == "/quit":
            # 将 文本 'quit' 返回给调用方；本函数到此结束。
            return "quit"
        # 分支条件：cmd 等于 文本 '/undo'。
        if cmd == "/undo":
            # self.undo：执行undo，传入 。
            self.undo()
        # 分支条件：cmd 等于 文本 '/help'。
        elif cmd == "/help":
            # self.help：执行help，传入 。
            self.help()
        # 分支条件：cmd 等于 文本 '/model'。
        elif cmd == "/model":
            # 分支条件：arg 不成立。
            if not arg:
                # models：模型列表；此处设为 调用 self.models 得到的结果。
                models = self.models()
                # current：当前有效对象；此处设为 转换成文本（self.agent.cfg 中 文本 'model' 对应的部分）。
                current = str(self.agent.cfg["model"])
                # 分支条件：models。
                if models:
                    # rows：行记录或屏幕行数；此处设为 遍历并筛选后生成 (m, 'current' if m == current else '')。
                    # 推导式变量 m：从 models 逐项取得；仅在本推导式中使用。
                    rows = [(m, "current" if m == current else "") for m in models]
                    # pick：当前选择的候选项；此处设为 调用 self.select（文本 'Model', rows） 得到的结果。
                    pick = self.select("Model", rows, initial=models.index(current) if current in models else 0,
                                       subtitle="Used for this session and new ones · type a name the list "
                                                "does not have to use it",
                                       typed=("Use “{}”", "a name the service did not list"))
                    # a typed name was asked for as it is: not asked about again
                    # 更新 arg，采用 按 调用 isinstance（pick, str） 得到的结果 选择两个候选值之一。
                    arg = pick if isinstance(pick, str) else models[pick] if pick is not None else ""
                    # 分支条件：调用 isinstance（pick, str） 得到的结果。
                    if isinstance(pick, str):
                        # self.model_cache.setdefault((self.agent.cfg.get('provider'), …：执行get('provider'), …，传入 pick。
                        self.model_cache.setdefault(
                            (self.agent.cfg.get("provider"), self.agent.cfg.get("api_base")), []).append(pick)
                else:
                    # self.say：执行say，传入 文本 '/model NAME switches to another model.', 文本 'dim'。
                    self.say("/model NAME switches to another model.", "dim")
            # 分支条件：arg 不等于 从 self.agent.cfg 读取键 文本 'model'，缺失时得到 None。
            elif arg != self.agent.cfg.get("model"):
                # a typo was taken as is, saved as the default for new sessions, and the next call failed
                # known：已经掌握的映射或集合；此处设为 调用 self.models 得到的结果。
                known = self.models()
                # 分支条件：known 且 arg 不属于 known。
                if known and arg not in known:
                    # close：关闭；此处设为 调用 difflib.get_close_matches（arg, known） 得到的结果。
                    close = difflib.get_close_matches(arg, known, n=3, cutoff=0.4)
                    # 更新 rows，采用 由 [(m, '') for m in close] + [(f'Use {arg} anyway', 'the servic… 计算得到的值。
                    # 推导式变量 m：从 close 逐项取得；仅在本推导式中使用。
                    rows = [(m, "") for m in close] + [(f"Use {arg} anyway", "the service did not list it"),
                                                       ("Keep " + str(self.agent.cfg["model"]), "")]
                    # 更新 pick，采用 调用 self.select（按变量插值得到的文本, rows） 得到的结果。
                    pick = self.select(f"{arg} is not a model this service lists", rows,
                                       subtitle="Did you mean one of these?" if close else "")
                    # 更新 arg，采用 按 pick 不是同一对象 None 且 pick 小于 len(close) 选择两个候选值之一。
                    arg = (close[pick] if pick is not None and pick < len(close)
                           else arg if pick == len(close) else "")
            # gw：当前网关的路由和认证设置；此处设为 从 self.agent.cfg 读取键 文本 'gateway'，缺失时得到 None。
            gw = self.agent.cfg.get("gateway")
            # route：路由；此处设为 按 arg 且 gw 选择两个候选值之一。
            route = session.gateway_route(arg, gw) if arg and gw else None
            # 分支条件：route 且 route 中 'provider' 对应的部分 不等于 self.agent.provider.name。
            if route and route["provider"] != self.agent.provider.name:
                # had_items：had条目；此处设为 转换成真假值（self.agent.items）。
                had_items = bool(self.agent.items)
                # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
                try:                                     # e.g. GPT -> Claude: the transcript changes format
                    # self.agent.switch_api：执行switchAPI，传入 arg。
                    self.agent.switch_api(arg, **route)
                # 捕获 ValueError，在此执行对应的处理策略。
                # 异常变量 exc：保留本次失败原因，供此处理分支使用。
                except ValueError as exc:
                    # self.say：执行say，传入 转换成文本（exc）, 文本 'err'。
                    self.say(str(exc), "err")
                    # 更新 arg，采用 文本 ''。
                    arg = ""
                else:
                    # 遍历 调用 route.items 得到的结果；逐项处理以保留条目之间的对应关系。
                    # 循环变量 k：遍历时的键或位置。
                    # 循环变量 v：遍历时对应的值。
                    for k, v in route.items():
                        # self.set_session_config：执行设置会话配置，传入 k, v。
                        self.set_session_config(k, v)
                    # 分支条件：had_items。
                    if had_items:
                        # self.say：执行say，传入 按变量插值得到的文本, 文本 'dim'。
                        self.say(f"Switched to the {providers.FORMAT_NAMES[route['provider']]} API; the transcript "
                                 "was converted and earlier reasoning left out.", "dim")
            # 分支条件：arg。
            if arg:
                # effort：推理强度；此处设为 从 self.agent.cfg 读取键 文本 'reasoning_effort'，缺失时得到 None。
                effort = self.agent.cfg.get("reasoning_effort")
                # self.set_config：执行设置配置，传入 文本 'model', arg。
                self.set_config("model", arg)
                # 遍历 调用 session.model_changes(self.agent.cfg, arg).items 得到的结果；逐项处理以保留条目之间的对应关系。
                # 循环变量 key：查找键。
                # 循环变量 value：当前待处理的值。
                for key, value in session.model_changes(self.agent.cfg, arg).items():
                    # self.set_session_config：执行设置会话配置，传入 key, value。
                    self.set_session_config(key, value)
                # 更新 self.renderer.server，写入 调用 urlparse_host（从 self.agent.cfg 读取键 文本 'api_base'，缺失时得到 None） …。
                self.renderer.server = urlparse_host(self.agent.cfg.get("api_base"))
                # self.set_session_config：执行设置会话配置，传入 文本 'context_window', self.agent.cfg 中 文本 'context_window' 对应的部分。
                self.set_session_config("context_window", self.agent.cfg["context_window"])
                # offered：当前服务或界面允许选择的候选值；此处设为 调用 session.model_efforts（self.agent.cfg） 得到的结果。
                offered = session.model_efforts(self.agent.cfg)
                # 分支条件：从 self.agent.cfg 读取键 'reasoning_effort'，缺失时得到 None 不等于 effort 且 offered。
                if self.agent.cfg.get("reasoning_effort") != effort and offered:
                    # self.say：执行say，传入 按变量插值得到的文本, 文本 'dim'。
                    self.say(f"Reasoning effort: {effort_label(effort, offered)} → "
                             f"{effort_label(self.agent.cfg.get('reasoning_effort'), offered)} "
                             f"({arg} takes {efforts_text(offered)})", "dim")
            # self.say：执行say，传入 按变量插值得到的文本。
            self.say(f"Model: {self.agent.cfg['model']}")
        # 分支条件：cmd 等于 文本 '/effort'。
        elif cmd == "/effort":
            # 更新 offered，采用 调用 session.model_efforts（self.agent.cfg） 得到的结果。
            offered = session.model_efforts(self.agent.cfg)
            # model：模型标识；此处设为 从 self.agent.cfg 读取键 文本 'model'，缺失时得到 None。
            model = self.agent.cfg.get("model")
            # 分支条件：offered 不成立。
            if not offered:
                # self.say：执行say，传入 按变量插值得到的文本, 文本 'dim'。
                self.say(f"The reasoning effort of {model} cannot be set.", "dim")
                # 将 空值 None 返回给调用方；本函数到此结束。
                return None
            # 分支条件：arg 等于 文本 'off' 或 （arg 等于 'on' 且 offered 等于 ['none', 'high']）。
            if arg == "off" or (arg == "on" and offered == ["none", "high"]):    # the names the picker shows
                # 更新 arg，采用 按 arg 等于 文本 'off' 选择两个候选值之一。
                arg = "none" if arg == "off" else "high"
            # 分支条件：arg 不成立。
            if not arg:
                # 更新 current，采用 转换成文本（从 self.agent.cfg 读取键 文本 'reasoning_effort'，缺失时得…）。
                current = str(self.agent.cfg.get("reasoning_effort"))
                # 更新 pick，采用 调用 self.select（文本 'Reasoning effort', 遍历并筛选后生成 (effort_label(e…） 得到的结果。
                # 推导式变量 e：从 offered 逐项取得；仅在本推导式中使用。
                pick = self.select("Reasoning effort", [(effort_label(e, offered), "current" if e == current else "")
                                                        for e in offered],
                                   initial=offered.index(current) if current in offered else 0, filterable=False)
                # 更新 arg，采用 按 pick 不是同一对象 空值 None 选择两个候选值之一。
                arg = offered[pick] if pick is not None else ""
            # 分支条件：arg 属于 offered。
            if arg in offered:
                # self.set_config：执行设置配置，传入 文本 'reasoning_effort', arg。
                self.set_config("reasoning_effort", arg)
            # 分支条件：arg。
            elif arg:
                # self.say：执行say，传入 按变量插值得到的文本, 文本 'err'。
                self.say(f"{model} takes the effort {efforts_text(offered)}", "err")
            # self.say：执行say，传入 按变量插值得到的文本。
            self.say(f"Reasoning effort: {effort_label(self.agent.cfg.get('reasoning_effort'), offered)}")
        # 分支条件：cmd 等于 文本 '/thinking'。
        elif cmd == "/thinking":
            # modes：modes；此处设为 Renderer.THINKING。
            modes = Renderer.THINKING
            # 分支条件：arg 不成立。
            if not arg:
                # about：说明；此处设为 按字段组织的字典。
                about = {"titles": "not in the conversation (the default; -p prints one line per step)",
                         "full": "each step's whole summary in the conversation", "off": "nothing anywhere"}
                # 更新 pick，采用 调用 self.select（文本 'Reasoning summaries', 遍历并筛选后生成 (m, about[m])） 得到的结果。
                # 推导式变量 m：从 modes 逐项取得；仅在本推导式中使用。
                pick = self.select("Reasoning summaries", [(m, about[m]) for m in modes],
                                   initial=modes.index(self.renderer.thinking), filterable=False)
                # 更新 arg，采用 按 pick 不是同一对象 空值 None 选择两个候选值之一。
                arg = modes[pick] if pick is not None else self.renderer.thinking
            # 分支条件：arg 不属于 modes。
            if arg not in modes:
                # self.say：执行say，传入 按变量插值得到的文本, 文本 'err'。
                self.say(f"use one of: {', '.join(modes)}", "err")
                # 更新 arg，采用 self.renderer.thinking。
                arg = self.renderer.thinking
            # 更新 self.renderer.thinking，写入 arg。
            self.renderer.thinking = arg
            # session.save_setting：执行保存设置项，传入 文本 'show_thinking', arg。
            session.save_setting("show_thinking", arg)
            # self.say：执行say，传入 按变量插值得到的文本。
            self.say(f"Reasoning summaries: {arg} (the full text is always kept in the transcript)")
        # 分支条件：cmd 等于 文本 '/theme'。
        elif cmd == "/theme":
            # names：名称集合；此处设为 构造列表（style.THEMES）。
            names = list(style.THEMES)
            # 更新 about，采用 按字段组织的字典。
            about = {"auto": "follow terminal appearance; /theme auto refreshes the background"}
            # 更新 current，采用 按 self.theme_setting 属于 names 选择两个候选值之一。
            current = self.theme_setting if self.theme_setting in names else "auto"
            # 分支条件：arg 不成立。
            if not arg:
                # 更新 pick，采用 调用 self.select（文本 'Theme', 遍历并筛选后生成 (n, ' · '.join((t for t in…） 得到的结果。
                # 推导式变量 t：从 ('current' if n == current else '', about.get(n, '')) 逐项取得；仅在本推导式中使用。
                # 推导式变量 n：从 names 逐项取得；仅在本推导式中使用。
                pick = self.select("Theme", [(n, " · ".join(t for t in ("current" if n == current else "",
                                                                         about.get(n, "")) if t))
                                             for n in names], initial=names.index(current), filterable=False)
                # 更新 arg，采用 按 pick 不是同一对象 空值 None 选择两个候选值之一。
                arg = names[pick] if pick is not None else ""
            # 分支条件：arg 属于 names。
            if arg in names:
                # self.theme_setting：主题设置项；此处设为 arg。
                self.theme_setting = arg
                # 分支条件：arg 属于 style.PALETTES。
                if arg in style.PALETTES:
                    # self.apply_theme：执行apply主题，传入 arg。
                    self.apply_theme(arg)
                # session.save_setting：执行保存设置项，传入 文本 'theme', arg。
                session.save_setting("theme", arg)
                # 分支条件：self.terminal_theme。
                if self.terminal_theme:
                    # self.terminal_theme.set_auto：执行设置auto，传入 arg 等于 文本 'auto'。
                    self.terminal_theme.set_auto(arg == "auto")
                    # 分支条件：arg 等于 文本 'auto'。
                    if arg == "auto":
                        # self.terminal_theme.refresh：刷新展示或缓存。
                        self.terminal_theme.refresh()
            # 分支条件：arg。
            elif arg:
                # self.say：执行say，传入 按变量插值得到的文本, 文本 'err'。
                self.say(f"/theme takes one of: {', '.join(names)}", "err")
            # shown：最终展示内容；此处设为 按 self.theme_setting 属于 names 选择两个候选值之一。
            shown = self.theme_setting if self.theme_setting in names else "auto"
            # self.say：执行say，传入 按变量插值得到的文本。
            self.say(f"Theme: {shown}")
        # 分支条件：cmd 等于 文本 '/vim'。
        elif cmd == "/vim":
            # on：响应；此处设为 按 arg 属于 包含 2 项的元组 选择两个候选值之一。
            on = (arg == "on") if arg in ("on", "off") else not (self.prompt is not None and self.prompt.vim)
            # 分支条件：self.prompt 不是同一对象 空值 None。
            if self.prompt is not None:
                # self.prompt.set_vim：执行设置vim，传入 on。
                self.prompt.set_vim(on)
            # session.save_setting：执行保存设置项，传入 文本 'editor_mode', 按 on 选择两个候选值之一。
            session.save_setting("editor_mode", "vim" if on else "emacs")
            # self.say：执行say，传入 按 on 选择两个候选值之一, 文本 'dim'。
            self.say("Vim keys in the input: Esc for normal mode (Esc there stops the model), i to type again. "
                     "/vim turns them off." if on else "The usual keys in the input again.", "dim")
        # 分支条件：cmd 等于 文本 '/mouse'。
        elif cmd == "/mouse":
            # 更新 on，采用 按 arg 属于 包含 2 项的元组 选择两个候选值之一。
            on = (arg == "on") if arg in ("on", "off") else not tui.mouse_capture[0]
            # 更新 tui.mouse_capture[0]，写入 on。
            tui.mouse_capture[0] = on
            # session.save_setting：执行保存设置项，传入 文本 'mouse', on。
            session.save_setting("mouse", on)
            # self.refresh：刷新展示或缓存。
            self.refresh()
            # self.say：执行say，传入 按 on 选择两个候选值之一, 文本 'dim'。
            self.say("Mouse on: the wheel scrolls the conversation and a drag copies (Option-drag selects as the "
                     "terminal does). /mouse turns it off." if on else
                     "Mouse off: select and copy as the terminal does; PgUp and PgDn scroll. /mouse turns it on.",
                     "dim")
        # 分支条件：cmd 等于 文本 '/fork'。
        elif cmd == "/fork":
            # self.fork：执行分支副本，传入 。
            self.fork()
        # 分支条件：cmd 等于 文本 '/status'。
        elif cmd == "/status":
            # self.status：执行状态，传入 。
            self.status()
        # 分支条件：cmd 等于 文本 '/context'。
        elif cmd == "/context":
            # editor：编辑器；此处设为 从 os.environ 读取键 文本 'VISUAL'，缺失时得到 None 或 从 os.environ 读取键 文本 'EDITOR'，缺失时得到 …。
            editor = os.environ.get("VISUAL") or os.environ.get("EDITOR") or "vi"
            # path：文件或资源路径；此处设为 由 self.dir / 'transcript.json' 计算得到的值。
            path = self.dir / "transcript.json"
            # before：变更前的状态；此处设为 按 检查路径是否存在：path 选择两个候选值之一。
            before = path.read_bytes() if path.exists() else b""
            # subprocess.call：执行调用，传入 由 shlex.split(editor) + [str(path)] 计算得到的值。
            subprocess.call(shlex.split(editor) + [str(path)])
            # 分支条件：self.log 不是同一对象 空值 None。
            if self.log is not None:              # the editor may have left the alternate screen
                # sys.stdout.write：把内容写到目标流。
                sys.stdout.write("\x1b[?1049h")
                # sys.stdout.flush：把缓冲内容提交到目标。
                sys.stdout.flush()
            # 分支条件：按 检查路径是否存在：path 选择两个候选值之一 等于 before。
            if (path.read_bytes() if path.exists() else b"") == before:
                # self.say：执行say，传入 文本 'The context is unchanged.', 文本 'dim'。
                self.say("The context is unchanged.", "dim")
            else:
                # self.say：执行say，传入 文本 'Your edits are sent with the next mess…, 文本 'dim'。
                self.say("Your edits are sent with the next message (an invalid edit is reported and ignored).", "dim")
        # 分支条件：cmd 等于 文本 '/skills'。
        elif cmd == "/skills":
            # found：查询或匹配结果；此处设为 调用 session.skills（self.cwd, 从 self.agent.cfg 读取键 'project_instruc…） 得到的结果。
            found = session.skills(self.cwd, self.agent.cfg.get("project_instructions", True) is not False)
            # grid：网格；此处设为 调用 Table.grid 得到的结果。
            grid = Table.grid(padding=(0, 2))
            # grid.add_column：执行加入column，传入 。
            grid.add_column(style="accent", no_wrap=True)
            # grid.add_column：执行加入column，传入 。
            grid.add_column(style="dim")
            # 遍历 found；逐项处理以保留条目之间的对应关系。
            # 循环变量 s：当前字符串或状态对象。
            for s in found:
                # grid.add_row：执行加入行，传入 s 中 文本 'name' 对应的部分, s 中 文本 'description' 对应的部分。
                grid.add_row(s["name"], s["description"])
            # self.renderer.info：执行信息，传入 按 found 选择两个候选值之一。
            self.renderer.info(grid if found else Text("No skills: `freehand skills` says where they go.", style="dim"))
        # 分支条件：cmd 等于 文本 '/new'。
        elif cmd == "/new":
            # self.open：执行打开，传入 调用 session.create（self.cwd） 得到的结果。
            self.open(session.create(self.cwd, interactive=True, overrides={**self.overrides, **self.permissions()}))
            # self.forget_inputs：执行forgetinputs，传入 。
            self.forget_inputs()
            # self.start_over：执行开始over，传入 。
            self.start_over()
            # self.say：执行say，传入 按变量插值得到的文本, 文本 'dim'。
            self.say(f"New session {self.dir.name}", "dim")
        # 分支条件：cmd 等于 文本 '/resume'。
        elif cmd == "/resume":
            # self.resume：执行resume，传入 。
            self.resume()
        # 分支条件：cmd 等于 文本 '/rename'。
        elif cmd == "/rename":
            # 分支条件：arg。
            if arg:
                # session.set_title：执行设置标题，传入 self.dir, arg。
                session.set_title(self.dir, arg)
                # self.say：执行say，传入 按变量插值得到的文本, 文本 'dim'。
                self.say(f"Renamed: {arg}", "dim")
            else:
                # self.say：执行say，传入 文本 'Usage: /rename <title>', 文本 'dim'。
                self.say("Usage: /rename <title>", "dim")
        # 分支条件：cmd 等于 文本 '/export'。
        elif cmd == "/export":
            # target：目标位置或对象；此处设为 按 arg 选择两个候选值之一。
            target = Path(arg).expanduser() if arg else self.cwd / f"freehand-{self.dir.name}.html"
            # 更新 text，采用 按 转成小写便于比较：target.suffix 属于 包含 2 项的元组 选择两个候选值之一。
            text = session.export_markdown(self.dir) if target.suffix.lower() in (".md", ".markdown") else export.export_html(self.dir)
            # target.write_text：将文本保存到磁盘。
            target.write_text(text, encoding="utf-8")
            # link：link；此处设为 调用 Text（文本 'Saved '） 得到的结果。
            link = Text("Saved ")
            # link.append：追加到集合，留给后续步骤处理。
            link.append(short_path(target), style=f"accent link file://{target.resolve()}")
            # self.renderer.info：执行信息，传入 link。
            self.renderer.info(link)
        # 分支条件：cmd 等于 文本 '/usage'。
        elif cmd == "/usage":
            # m：当前元数据或正则匹配结果；此处设为 self.agent.meta。
            m = self.agent.meta
            # cached：缓存读取结果或命中计数，具体结构由右侧来源确定；此处设为 按 m 中 文本 'input_tokens' 对应的部分 选择两个候选值之一。
            cached = f" ({100 * m['cached_tokens'] / m['input_tokens']:.0f}% cached)" if m["input_tokens"] else ""
            # cost：本次计算的费用；此处设为 按 调用 cost_text（self.agent） 得到的结果 选择两个候选值之一。
            cost = f" · {cost_text(self.agent)}" if cost_text(self.agent) else ""
            # calls：本次工具调用集合；此处设为 m 中 文本 'model_calls' 对应的部分。
            calls = m["model_calls"]
            # self.say：执行say，传入 按变量插值得到的文本。
            self.say(f"This session: {calls} model call{'s' * (calls != 1)} · in {m['input_tokens']:,}{cached} · "
                     f"out {m['output_tokens']:,}{cost}")
            # 分支条件：从 m 读取键 文本 'auth'，缺失时得到 None 等于 文本 'chatgpt'。
            if m.get("auth") == "chatgpt":           # the plan's limits are ChatGPT's to show
                # self.say：执行say，传入 按变量插值得到的文本, 文本 'dim'。
                self.say(f"Your ChatGPT plan's usage: {auth.USAGE_URL}", "dim")
        # 分支条件：cmd 等于 文本 '/login'。
        elif cmd == "/login":
            # self.login：执行登录，传入 。
            self.login()
        # 分支条件：cmd 等于 文本 '/logout'。
        elif cmd == "/logout":
            # self.logout：执行退出登录，传入 。
            self.logout()
        # 分支条件：cmd 等于 文本 '/mcp'。
        elif cmd == "/mcp":
            # self.mcp：执行mcp，传入 arg。
            self.mcp(arg)
        # 分支条件：cmd 等于 文本 '/diff'。
        elif cmd == "/diff":
            # self.diff：执行差异，传入 arg。
            self.diff(arg)
        # 分支条件：cmd 等于 文本 '/copy'。
        elif cmd == "/copy":
            # self.copy：执行复制，传入 arg。
            self.copy(arg)
        # 将 空值 None 返回给调用方；本函数到此结束。
        return None

    # permissions：permissions；封装终端会话界面中的这一处理环节。
    def permissions(self) -> dict[str, Any]:
        """The boundary this session runs in, for a session that takes its place (/new, a new sign-in)."""
        # 将 遍历并筛选后生成 self.agent.cfg.get(k) 返回给调用方；本函数到此结束。
        # 推导式变量 k：从 PERMISSION_KEYS 逐项取得；仅在本推导式中使用。
        return {k: self.agent.cfg.get(k) for k in PERMISSION_KEYS if k in self.agent.cfg}

    # ---- signing in and out ---------------------------------------------------------------------------------------- #
    # login：登录；封装终端会话界面中的这一处理环节。
    def login(self) -> bool:
        """The ways to give Freehand something to sign its requests with, as a list to pick from. Returns whether
        this session has it afterwards."""
        # missing：缺失项；此处设为 调用 session.credentials_problem（self.agent.cfg） 得到的结果 不是同一对象 空值 None。
        missing = session.credentials_problem(self.agent.cfg) is not None
        # rows：行记录或屏幕行数；此处设为 包含 5 项的列表。
        rows = [("Continue with ChatGPT", "your Plus or Pro plan; opens the browser"),
                ("Paste an OpenAI API key", "kept in auth.json, never shown"),
                ("Paste an Anthropic API key", "for Claude models; kept the same way"),
                ("Another service: OpenRouter, DeepSeek, Gemini…", "paste its API key; or a gateway or local server"),
                ("Continue with GitHub Copilot", "your Copilot subscription; requires the optional official SDK")]
        # pick：当前选择的候选项；此处设为 调用 self.select（按 missing 选择两个候选值之一, rows） 得到的结果。
        pick = self.select("Set up Freehand" if missing else "Sign in", rows, filterable=False,
                           subtitle=("Nothing to sign requests with yet. " if missing else "")
                           + "Pick how the model is reached; /login brings this list back.")
        # 分支条件：pick 等于 3。
        if pick == 3:
            # other：另一个；此处设为 遍历并筛选后生成 k。
            # 推导式变量 k：从 (*cli.KEY_SERVICES, *cli.GOOGLE_SERVICES) 逐项取得；仅在本推导式中使用。
            other = [k for k in (*cli.KEY_SERVICES, *cli.GOOGLE_SERVICES) if k not in ("openai", "anthropic")]
            # 更新 rows，采用 遍历并筛选后生成 ((cli.KEY_SERVICES.get(k) or cli.GOOGLE_SERVICE…。
            # 推导式变量 k：从 other 逐项取得；仅在本推导式中使用。
            rows = [((cli.KEY_SERVICES.get(k) or cli.GOOGLE_SERVICES[k])[0],
                     str(session.SERVICES.get(k, {}).get("model") or "")) for k in other]
            # rows.append：追加到集合，留给后续步骤处理。
            rows.append(("A gateway or a local server", "LiteLLM, Ollama, vLLM: how to set one up"))
            # got：已取得；此处设为 调用 self.select（文本 'Which service?', rows） 得到的结果。
            got = self.select("Which service?", rows, subtitle="Its API key (for Vertex AI, the project) is asked for "
                                                               "next; a key is kept in auth.json.")
            # 分支条件：got 是同一对象 空值 None。
            if got is None:
                # 将 missing 不成立 返回给调用方；本函数到此结束。
                return not missing
            # 分支条件：got 小于 计算长度（other）。
            if got < len(other):
                # 分支条件：other 中 got 对应的部分 属于 cli.GOOGLE_SERVICES。
                if other[got] in cli.GOOGLE_SERVICES:
                    # self.login_google：执行登录Google认证，传入 other 中 got 对应的部分。
                    self.login_google(other[got])
                else:
                    # self.login_key：执行登录键，传入 other 中 got 对应的部分。
                    self.login_key(other[got], default=True)
                # 将 调用 self.adopt_credentials 得到的结果 返回给调用方；本函数到此结束。
                return self.adopt_credentials()
            # self.say：执行say，传入 按变量插值得到的文本。
            self.say("A gateway (LiteLLM, OpenRouter) or a local server (Ollama, vLLM) is named in "
                     f"{short_path(session.settings_path())}: \"api_base\" and \"provider\", or \"gateway\" for one "
                     "that serves several model families. `freehand login --key-env NAME` saves its key.\n"
                     f"How to: docs/gateway.md · {GATEWAY_DOC}")
            # 将 missing 不成立 返回给调用方；本函数到此结束。
            return not missing
        # 分支条件：pick 等于 4。
        if pick == 4:
            # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
            import argparse
            from freehand.runtime import copilot
            # The question `freehand login copilot` asks, put before any device code is shown.
            # 分支条件：调用 self.select（文本 'Keep the GitHub sign-in in a file?', 包含 2 项…） 得到的结果 等于 0。
            if self.select("Keep the GitHub sign-in in a file?", [("Continue", "shows a GitHub device code next"),
                                                                 ("Cancel", "nothing is saved")],
                           filterable=False, subtitle=copilot.storage_notice()) == 0:
                # cli.login_copilot：执行登录copilot，传入 调用 argparse.Namespace 得到的结果。
                cli.login_copilot(argparse.Namespace(no_browser=False, default=True, allow_plaintext=True))
            else:
                # self.say：执行say，传入 文本 'Copilot sign-in cancelled; nothing was…, 文本 'dim'。
                self.say("Copilot sign-in cancelled; nothing was saved.", "dim")
        # 分支条件：pick 等于 0。
        elif pick == 0:
            # self.login_chatgpt：执行登录chatgpt，传入 。
            self.login_chatgpt()
        # 分支条件：pick 属于 包含 2 项的元组。
        elif pick in (1, 2):
            # self.login_key：执行登录键，传入 包含 2 项的元组 中 由 pick - 1 计算得到的值 对应的部分。
            self.login_key(("openai", "anthropic")[pick - 1])
        # ready：是否已就绪；此处设为 按 pick 不是同一对象 空值 None 选择两个候选值之一。
        ready = self.adopt_credentials() if pick is not None else not missing
        # 分支条件：missing 且 ready 不成立。
        if missing and not ready:
            # self.say：执行say，传入 文本 'Nothing to sign requests with yet: /lo…, 文本 'warn'。
            self.say("Nothing to sign requests with yet: /login brings the choices back.", "warn")
        # 将 ready 返回给调用方；本函数到此结束。
        return ready

    # login_chatgpt：登录chatgpt；封装终端会话界面中的这一处理环节。
    def login_chatgpt(self) -> None:
        # store：持久化存储对象；此处设为 调用 auth.Store 得到的结果。
        store = auth.Store()
        # hint：用户提示；此处设为 调用 cli.remote_sign_in 得到的结果。
        hint = cli.remote_sign_in()

        # notify：通知；封装终端会话界面中的这一处理环节。
        # 参数 text：当前文本。
        def notify(text: str) -> None:
            # words：单词集合；此处设为 调用 text.partition（文本 '\n'） 得到的结果。
            # _：内部辅助操作；此处设为 调用 text.partition（文本 '\n'） 得到的结果。
            # url：目标 URL；此处设为 调用 text.partition（文本 '\n'） 得到的结果。
            words, _, url = text.partition("\n")
            # self.say：执行say，传入 words。
            self.say(words)
            # The link as one line of its own with nothing before it: copied from the screen, it still opens.
            # self.c.print：输出到指定通道。
            self.c.print(Text(url, style="accent"), overflow="fold", crop=False)
            # 分支条件：url 且 self.prompt 不是同一对象 空值 None。
            if url and self.prompt is not None:
                # tui.copy_to_clipboard：执行复制转为剪贴板，传入 url, self.prompt.app.output。
                tui.copy_to_clipboard(url, self.prompt.app.output)
                # self.say：执行say，传入 文本 'The link is on the clipboard too.', 文本 'dim'。
                self.say("The link is on the clipboard too.", "dim")
            # 分支条件：hint。
            if hint:
                # self.say：执行say，传入 hint, 文本 'warn'。
                self.say(hint, "warn")

        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # done：是否完成或已完成对象；此处设为 调用 self.wait（文本 'Waiting for the sign-in in your browse…, 延后…） 得到的结果。
            # got：已取得；此处设为 调用 self.wait（文本 'Waiting for the sign-in in your browse…, 延后…） 得到的结果。
            # 回调参数 url：目标 URL；调用匿名函数时才传入。
            done, got = self.wait("Waiting for the sign-in in your browser",
                                  lambda: auth.login(store, notify=notify,
                                                     open_browser=(lambda url: None) if hint else None))
        # 捕获 auth.AuthError，在此执行对应的处理策略。
        # 异常变量 exc：保留本次失败原因，供此处理分支使用。
        except auth.AuthError as exc:
            # self.say：执行say，传入 按变量插值得到的文本, 文本 'err'。
            self.say(f"Sign-in failed: {exc}", "err")
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # 分支条件：done 不成立。
        if not done:
            # self.say：执行say，传入 文本 'Stopped waiting for the browser; nothi…, 文本 'dim'。
            self.say("Stopped waiting for the browser; nothing was changed.", "dim")
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # acct：账户记录；此处设为 got。
        # first：首项或首次处理标记；此处设为 got。
        acct, first = got
        # 分支条件：从 acct 读取键 文本 'plan_usage'，缺失时得到 None 不成立。
        if not acct.get("plan_usage"):
            # self.say：执行say，传入 文本 'Plan usage was not granted, so Freehan…, 文本 'warn'。
            self.say("Plan usage was not granted, so Freehand cannot use your ChatGPT plan with this sign-in. "
                     "/login again and allow it, or save an API key.", "warn")
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # self.say：执行say，传入 按变量插值得到的文本, 文本 'ok'。
        self.say(f"Signed in with ChatGPT as {acct.get('email') or acct.get('subject')}.", "ok")
        # 分支条件：first。
        if first:
            # self.say：执行say，传入 按变量插值得到的文本, 文本 'bold'。
            self.say("You're using your ChatGPT plan — Freehand's requests count toward your ChatGPT plan "
                     f"usage. Manage usage: {auth.USAGE_URL}", "bold")

    # ask_places：询问部署参数；封装终端会话界面中的这一处理环节。
    # 参数 service：服务。
    # 参数 label：用于显示的简短标签。
    def ask_places(self, service: str, label: str) -> dict[str, str] | None:
        """What the service's address leaves open (a region, a resource, a project); None when the person stops or
        gives one that cannot be, and then nothing is saved."""
        # hints：hints；此处设为 按字段组织的字典。
        hints = {"region": "Where its models are called, like us-east-1 or eu-west-1.",
                 "resource": "Your resource's name, as it appears in its endpoint address.",
                 "project": "Your Google Cloud project's ID, as `gcloud config get project` shows it."}
        # places：部署参数；此处设为 空字典。
        places: dict[str, str] = {}
        # 遍历 调用 session.service_places(service).items 得到的结果；逐项处理以保留条目之间的对应关系。
        # 循环变量 place：位置。
        # 循环变量 offered：当前服务或界面允许选择的候选值。
        for place, offered in session.service_places(service).items():
            # answer：回答；此处设为 调用 self.ask（按变量插值得到的文本, 从 hints 读取键 place，缺失时用 文本 ''） 得到的结果。
            answer = self.ask(f"{label} {place}", hints.get(place, ""), default=offered)
            # 分支条件：answer 是同一对象 空值 None。
            if answer is None:                                       # Esc: nothing asked for is saved
                # 将 空值 None 返回给调用方；本函数到此结束。
                return None
            # 更新 places[place]，写入 移除首尾指定字符：answer。
            places[place] = answer.strip()
            # problem：问题；此处设为 调用 session.place_problem（place, places 中 place 对应的部分） 得到的结果。
            problem = session.place_problem(place, places[place])
            # 分支条件：problem。
            if problem:
                # self.say：执行say，传入 按变量插值得到的文本, 文本 'dim'。
                self.say(f"{problem} Nothing was saved.", "dim")
                # 将 空值 None 返回给调用方；本函数到此结束。
                return None
        # 将 places 返回给调用方；本函数到此结束。
        return places

    # login_google：登录Google认证；封装终端会话界面中的这一处理环节。
    # 参数 service：服务。
    def login_google(self, service: str) -> None:
        """Point new sessions at a Vertex AI service: only its project is asked for, as requests are signed with the
        person's Google Cloud sign-in."""
        # label：用于显示的简短标签；此处设为 cli.GOOGLE_SERVICES 中 service 对应的部分。
        # provider：模型协议适配器；此处设为 cli.GOOGLE_SERVICES 中 service 对应的部分。
        label, provider = cli.GOOGLE_SERVICES[service]
        # problem：问题；此处设为 调用 auth.google_problem 得到的结果。
        problem = auth.google_problem()
        # 分支条件：problem 等于 auth.GOOGLE_INSTALL。
        if problem == auth.GOOGLE_INSTALL:
            # self.say：执行say，传入 problem, 文本 'dim'。
            self.say(problem, "dim")
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # places：部署参数；此处设为 调用 self.ask_places（service, label） 得到的结果。
        places = self.ask_places(service, label)
        # 分支条件：places 是同一对象 空值 None。
        if places is None:
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # dropped：被丢弃的内容或数量；此处设为 调用 session.set_default_provider（provider, 调用 session.service_settings（service…。
        dropped = session.set_default_provider(provider, session.service_settings(service, places))
        # gone：移除内容；此处设为 按 dropped 选择两个候选值之一。
        gone = f" (removed the previous provider's {', '.join(dropped)})" if dropped else ""
        # self.say：执行say，传入 按变量插值得到的文本, 文本 'ok'。
        self.say(f"New sessions use {label} in the project {places['project']}{gone}.", "ok")
        # 分支条件：problem。
        if problem:
            # self.say：执行say，传入 problem, 文本 'dim'。
            self.say(problem, "dim")

    # login_key：登录键；封装终端会话界面中的这一处理环节。
    # 参数 service：服务。
    # 参数 default：未配置时采用的默认值。
    def login_key(self, service: str, default: bool = False) -> None:
        """Ask for an API key without showing it and save it in auth.json: it goes from the masked field to the
        store and is never printed, logged or put in the input's history. *default*: the service was picked by
        name, so new sessions use it without a second question."""
        # label：用于显示的简短标签；此处设为 cli.KEY_SERVICES 中 service 对应的部分。
        # provider：模型协议适配器；此处设为 cli.KEY_SERVICES 中 service 对应的部分。
        # name：当前名称；此处设为 cli.KEY_SERVICES 中 service 对应的部分。
        label, provider, name = cli.KEY_SERVICES[service]
        # places：部署参数；此处设为 调用 self.ask_places（service, label） 得到的结果。
        places = self.ask_places(service, label)
        # 分支条件：places 是同一对象 空值 None。
        if places is None:
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # preset：预设；此处设为 从 session.SERVICES 读取键 service，缺失时得到 None 或 空字典。
        preset = session.SERVICES.get(service) or {}
        # model：模型标识；此处设为 空值 None。
        model = None
        # 分支条件：从 preset 读取键 文本 'deployment'，缺失时得到 None。
        if preset.get("deployment"):
            # 更新 model，采用 调用 self.ask（按变量插值得到的文本, 文本 'The name the model was given wh…） 得到的结果。
            model = self.ask(f"{label} deployment name", "The name the model was given when it was deployed.",
                             default=str(preset.get("model") or ""))
            # 分支条件：移除首尾指定字符：model or '' 不成立。
            if not (model or "").strip():
                # 将 空值 返回给调用方；本函数到此结束。
                return
            # 更新 model，采用 移除首尾指定字符：model。
            model = model.strip()
        # where：目标位置；此处设为 调用 short_path（auth.Store().path） 得到的结果。
        where = short_path(auth.Store().path)
        # key：查找键；此处设为 调用 self.secret（按变量插值得到的文本, 按变量插值得到的文本） 得到的结果。
        key = self.secret(f"{label} API key", f"Paste or type it; it is not shown. It is saved in {where}, which "
                                              "only your account can read.")
        # 分支条件：key 不成立。
        if not key:
            # self.say：执行say，传入 文本 'No key given; nothing was saved.', 文本 'dim'。
            self.say("No key given; nothing was saved.", "dim")
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # said：已输出；此处设为 调用 cli.save_key（label, provider） 得到的结果。
        # other_default：另一个默认；此处设为 调用 cli.save_key（label, provider） 得到的结果。
        said, other_default = cli.save_key(label, provider, name, key, default=default, service=service,
                                           places=places, model=model)
        # 删除 key，避免后续继续使用这些旧状态。
        del key
        # self.say：执行say，传入 按变量插值得到的文本, 文本 'ok'。
        self.say(f"{label} API key saved in {where}.", "ok")
        # 遍历 said 中 1: 对应的部分；逐项处理以保留条目之间的对应关系。
        # 循环变量 line：当前一行文本。
        for line in said[1:]:
            # self.say：执行say，传入 line, 文本 'dim'。
            self.say(line, "dim")
        # 分支条件：从 os.environ 读取键 name，缺失时得到 None。
        if os.environ.get(name):
            # self.say：执行say，传入 按变量插值得到的文本, 文本 'dim'。
            self.say(f"{name} is set in the environment and comes first; the saved key is used when it is not.", "dim")
        # 分支条件：other_default 且 调用 self.select（f'Use {label} for new sessions?', [('Yes', f'ne…） 得到的结果 等于 0。
        if other_default and self.select(f"Use {label} for new sessions?", [
                ("Yes", f"new sessions use {label} and its models"),
                ("No", f"keep the provider you have; `freehand --provider {provider}` uses this key")],
                filterable=False) == 0:
            # dropped：被丢弃的内容或数量；此处设为 调用 session.set_default_provider（转换成文本（provider）, 调用 session.service_settings（…。
            dropped = session.set_default_provider(str(provider), session.service_settings(service, places, model))
            # 更新 where，采用 调用 short_path（调用 session.settings_path 得到的结果） 得到的结果。
            where = short_path(session.settings_path())
            # gone：移除内容；此处设为 按 dropped 选择两个候选值之一。
            gone = f" (removed the previous provider's {', '.join(dropped)} from {where})" if dropped else ""
            # self.say：执行say，传入 按变量插值得到的文本, 文本 'dim'。
            self.say(f"New sessions use {label}{gone}.", "dim")

    # adopt_credentials：adoptcredentials；封装终端会话界面中的这一处理环节。
    def adopt_credentials(self) -> bool:
        """After a sign-in: can this session use it? One that has not said anything yet and was made for another
        provider gives way to a session for the provider new sessions now use, in the same folder."""
        # 分支条件：调用 session.credentials_problem（self.agent.cfg） 得到的结果 是同一对象 空值 None。
        if session.credentials_problem(self.agent.cfg) is None:
            # 将 真值 True 返回给调用方；本函数到此结束。
            return True
        # 分支条件：self.agent.items 或 self.busy。
        if self.agent.items or self.busy:
            # 将 假值 False 返回给调用方；本函数到此结束。
            return False
        # before：变更前的状态；此处设为 self.dir。
        before = self.dir
        # d：当前目录或记录；此处设为 调用 session.create（self.cwd） 得到的结果。
        d = session.create(self.cwd, interactive=True, overrides=self.permissions())
        # cfg：运行配置；此处设为 解析 JSON 文本：json（读取 UTF-8 等指定编码的文本：d / 'config.json'）。
        cfg = json.loads((d / "config.json").read_text(encoding="utf-8"))
        # usable：usable；此处设为 调用 session.credentials_problem（cfg） 得到的结果 是同一对象 空值 None。
        usable = session.credentials_problem(cfg) is None
        # discard：执行discard，传入 按 usable 选择两个候选值之一。
        discard(before if usable else d)
        # 分支条件：usable。
        if usable:
            # self.open：执行打开，传入 d。
            self.open(d)
            # self.say：执行say，传入 按变量插值得到的文本, 文本 'dim'。
            self.say(f"This session now uses {cfg.get('model')} ({cfg.get('provider')}).", "dim")
        # 将 usable 返回给调用方；本函数到此结束。
        return usable

    # logout：退出登录；封装终端会话界面中的这一处理环节。
    def logout(self) -> None:
        """Remove a credential: the one there is, or the one picked when there are several."""
        # store：持久化存储对象；此处设为 调用 auth.Store 得到的结果。
        store = auth.Store()
        # acct：账户记录；此处设为 调用 store.active 得到的结果。
        acct = store.active()
        # found：查询或匹配结果；此处设为 空列表。
        found: list[tuple[str, str, str]] = []            # (what to remove, label, detail)
        # 分支条件：acct 且 从 acct 读取键 文本 'refresh_token'，缺失时得到 None。
        if acct and acct.get("refresh_token"):
            # found.append：追加到集合，留给后续步骤处理。
            found.append(("chatgpt", "ChatGPT sign-in", str(acct.get("email") or "")))
        # 遍历 排序后生成新列表（调用 store.api_keys 得到的结果）；逐项处理以保留条目之间的对应关系。
        # 循环变量 name：当前名称。
        for name in sorted(store.api_keys()):
            # service：服务；此处设为 调用 next（遍历并筛选后生成 v[0], 空值 None） 得到的结果。
            # 推导式变量 v：从 cli.KEY_SERVICES.values() 逐项取得；仅在本推导式中使用。
            service = next((v[0] for v in cli.KEY_SERVICES.values() if v[2] == name), None)
            # found.append：追加到集合，留给后续步骤处理。
            found.append((name, f"{service} API key" if service else f"API key {name}", f"saved as {name}"))
        # 分支条件：found 不成立。
        if not found:
            # self.say：执行say，传入 由 'Nothing to remove: no ChatGPT sign-in and no saved API key.'……。
            self.say("Nothing to remove: no ChatGPT sign-in and no saved API key."
                     + (" A key in the environment is not Freehand's to remove." if self.credentials() else ""), "dim")
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # chosen：已选值；此处设为 found。
        chosen = found
        # 分支条件：计算长度（found） 大于 1。
        if len(found) > 1:
            # rows：行记录或屏幕行数；此处设为 遍历并筛选后生成 (label, detail)。
            # 推导式变量 _：从 found 逐项取得；仅在本推导式中使用。
            # 推导式变量 label：从 found 逐项取得；仅在本推导式中使用。
            # 推导式变量 detail：从 found 逐项取得；仅在本推导式中使用。
            rows = [(label, detail) for _, label, detail in found]
            # rows.append：追加到集合，留给后续步骤处理。
            rows.append(("All of them", "the sign-in and every saved key"))
            # pick：当前选择的候选项；此处设为 调用 self.select（文本 'Remove which credential?', rows） 得到的结果。
            pick = self.select("Remove which credential?", rows, filterable=False,
                               subtitle="It is removed from auth.json; a key in the environment is not touched.")
            # 分支条件：pick 是同一对象 空值 None。
            if pick is None:
                # 将 空值 返回给调用方；本函数到此结束。
                return
            # 更新 chosen，采用 按 pick 等于 计算长度（found） 选择两个候选值之一。
            chosen = found if pick == len(found) else [found[pick]]
        # 遍历 chosen；逐项处理以保留条目之间的对应关系。
        # 循环变量 what：处理内容。
        # 循环变量 label：用于显示的简短标签。
        # 循环变量 _：内部辅助操作。
        for what, label, _ in chosen:
            # 分支条件：what 等于 文本 'chatgpt'。
            if what == "chatgpt":
                # done：是否完成或已完成对象；此处设为 调用 self.wait（文本 'Revoking the ChatGPT sign-in', 延后调用的匿名函数） 得到的结果。
                # revoked：撤销状态；此处设为 调用 self.wait（文本 'Revoking the ChatGPT sign-in', 延后调用的匿名函数） 得到的结果。
                done, revoked = self.wait("Revoking the ChatGPT sign-in", lambda: auth.logout(store))
                # self.say：执行say，传入 按 done 且 revoked 选择两个候选值之一。
                self.say("Signed out of ChatGPT." if done and revoked else
                         "Signed out of ChatGPT here; revocation was not confirmed." if done else
                         "Still revoking the ChatGPT sign-in in the background.")
            else:
                # store.set_api_key：执行设置API键，传入 what, 空值 None。
                store.set_api_key(what, None)
                # self.say：执行say，传入 由 f'Removed the saved {label}.' + (f' {what} is still set in th……。
                self.say(f"Removed the saved {label}." + (f" {what} is still set in the environment and stays in use."
                                                           if os.environ.get(what) else ""))
        # 分支条件：调用 session.credentials_problem（self.agent.cfg） 得到的结果。
        if session.credentials_problem(self.agent.cfg):
            # self.say：执行say，传入 文本 'This session has nothing to sign reque…, 文本 'warn'。
            self.say("This session has nothing to sign requests with now: /login.", "warn")

    # ---- /mcp, /diff, /copy ---------------------------------------------------------------------------------------- #
    # mcp：mcp；封装终端会话界面中的这一处理环节。
    # 参数 arg：当前参数。
    def mcp(self, arg: str = "") -> None:
        """The person's MCP servers; one of them, asked for its tools. Looking only: the model reaches a server from
        bash, and servers are added and removed with `freehand mcp`."""
        # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
        from freehand import mcp
        # known：已经掌握的映射或集合；此处设为 调用 mcp.servers（调用 session.load_settings 得到的结果） 得到的结果。
        known = mcp.servers(session.load_settings())
        # 分支条件：known 不成立。
        if not known:
            # self.say：执行say，传入 文本 'No MCP servers. Add one from a shell: …, 文本 'dim'。
            self.say("No MCP servers. Add one from a shell: `freehand mcp add NAME -- COMMAND [ARGS...]` or "
                     "`freehand mcp add NAME --url URL`.", "dim")
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # names：名称集合；此处设为 构造列表（known）。
        names = list(known)
        # 分支条件：arg 且 arg 不属于 known。
        if arg and arg not in known:
            # self.say：执行say，传入 按变量插值得到的文本, 文本 'err'。
            self.say(f"No MCP server is called {arg!r}; there are: {', '.join(names)}.", "err")
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # 分支条件：arg 不成立。
        if not arg:
            # pick：当前选择的候选项；此处设为 调用 self.select（文本 'MCP servers', 遍历并筛选后生成 (n, mcp.describe(kno…） 得到的结果。
            # 推导式变量 n：从 names 逐项取得；仅在本推导式中使用。
            pick = self.select("MCP servers", [(n, mcp.describe(known[n])) for n in names],
                               subtitle="Enter asks a server for its tools. The model reaches them from bash "
                                        "(freehand mcp tools, freehand mcp call).")
            # 分支条件：pick 是同一对象 空值 None。
            if pick is None:
                # 将 空值 返回给调用方；本函数到此结束。
                return
            # 更新 arg，采用 names 中 pick 对应的部分。
            arg = names[pick]
        # spec：协议配置；此处设为 known 中 arg 对应的部分。
        spec = known[arg]

        # ask：询问；封装终端会话界面中的这一处理环节。
        def ask() -> list[dict[str, Any]]:
            # 进入受管理区域：调用 mcp.open_client（arg, spec） 得到的结果；退出时由上下文管理器收尾。
            # 区域变量 client：客户端实例或客户端标识。
            with mcp.open_client(arg, spec, timeout=MCP_TIMEOUT_S) as client:
                # 将 调用 client.tools 得到的结果 返回给调用方；本函数到此结束。
                return client.tools()
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # done：是否完成或已完成对象；此处设为 调用 self.wait（按变量插值得到的文本, ask） 得到的结果。
            # tools：模型可调用的工具描述；此处设为 调用 self.wait（按变量插值得到的文本, ask） 得到的结果。
            done, tools = self.wait(f"Asking {arg} for its tools", ask)
        # 捕获 mcp.McpError，在此执行对应的处理策略。
        # 异常变量 exc：保留本次失败原因，供此处理分支使用。
        except mcp.McpError as exc:
            # self.say：执行say，传入 按变量插值得到的文本, 文本 'err'。
            self.say(f"{arg}: {exc}", "err")
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # 分支条件：done 不成立。
        if not done:
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # head：保留的头部；此处设为 调用 Text（arg） 得到的结果。
        head = Text(arg, style="title")
        # head.append：追加到集合，留给后续步骤处理。
        head.append(f" · {mcp.describe(spec)} · {len(tools)} tool{'s' * (len(tools) != 1)}", style="dim")
        # grid：网格；此处设为 调用 Table.grid 得到的结果。
        grid = Table.grid(padding=(0, 2))
        # grid.add_column：执行加入column，传入 。
        grid.add_column(style="accent", no_wrap=True)
        # grid.add_column：执行加入column，传入 。
        grid.add_column(style="dim", no_wrap=True, overflow="ellipsis")
        # 遍历 tools；逐项处理以保留条目之间的对应关系。
        # 循环变量 tool：工具。
        for tool in tools:
            # grid.add_row：执行加入行，传入 转换成文本（tool 中 文本 'name' 对应的部分）, 按换行拆分文本：str(tool.get('description…。
            grid.add_row(str(tool["name"]), (str(tool.get("description") or "").strip().splitlines() or [""])[0])
        # self.renderer.info：执行信息，传入 按 tools 选择两个候选值之一。
        self.renderer.info(Group(head, grid) if tools else head)

    # diff：差异；封装终端会话界面中的这一处理环节。
    # 参数 arg：当前参数。
    def diff(self, arg: str = "") -> None:
        """What the files changed since the last message (/diff all: since the first one this session still has a
        checkpoint for): which files, by how much, and the diff itself; the first line says which range it is. It
        reads the checkpoints /undo goes back to and changes nothing."""
        # self._wait_snapshot：执行等待快照，传入 。
        self._wait_snapshot()
        # 分支条件：self.snaps.disabled。
        if self.snaps.disabled:
            # self.say：执行say，传入 替换匹配片段：self.snaps.disabled（文本 'undo is off', 文本 'there are no fi…。
            self.say(self.snaps.disabled.replace("undo is off", "there are no file checkpoints"), "warn")
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # entries：记录列表；此处设为 调用 self.snaps.entries 得到的结果。
        entries = self.snaps.entries()
        # 分支条件：entries 不成立。
        if not entries:
            # self.say：执行say，传入 文本 'Nothing to compare with yet: the files…, 文本 'dim'。
            self.say("Nothing to compare with yet: the files are recorded when you send a message.", "dim")
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # every：每项；此处设为 arg 等于 文本 'all' 或 调用 arg.startswith（文本 'all '） 得到的结果。
        every = arg == "all" or arg.startswith("all ")
        # path：文件或资源路径；此处设为 按 every 选择两个候选值之一。
        path = arg[3:].strip() if every else arg
        # base：基准路径或基准状态；此处设为 按 every 选择两个候选值之一。
        base = entries[0] if every else entries[-1]
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # 进入受管理区域：self.snap_lock；退出时由上下文管理器收尾。
            with self.snap_lock:
                # files：文件集合；此处设为 调用 file_changes（self.snaps, base 中 文本 'commit' 对应的部分） 得到的结果。
                # text：当前文本；此处设为 调用 file_changes（self.snaps, base 中 文本 'commit' 对应的部分） 得到的结果。
                files, text = file_changes(self.snaps, base["commit"], path)
        # 捕获 SnapshotError，在此执行对应的处理策略。
        # 异常变量 exc：保留本次失败原因，供此处理分支使用。
        except SnapshotError as exc:
            # self.say：执行say，传入 按变量插值得到的文本, 文本 'err'。
            self.say(f"Could not compare the files: {exc}", "err")
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # which：目标类型；此处设为 按 every 且 len(entries) 大于 1 选择两个候选值之一。
        which = "your first message" if every and len(entries) > 1 else "your last message"
        # since：上次进度更新或提醒的时间；此处设为 按变量插值得到的文本。
        since = f"since {which}, “{tui.fit(label_text(base), 50)}”"
        # 分支条件：every 不成立 且 计算长度（entries） 大于 1。
        if not every and len(entries) > 1:
            # 更新 since：since += ' (/diff all: the whole session)'；在原有值上应用本次变化。
            since += " (/diff all: the whole session)"
        # 分支条件：files 不成立。
        if not files:
            # self.say：执行say，传入 由 f'No file changes {since}' + (f' in {path}.' if path else '.')…。
            self.say(f"No file changes {since}" + (f" in {path}." if path else "."), "dim")
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # self.renderer.info：执行信息，传入 调用 Deferred（延后调用的匿名函数） 得到的结果。
        self.renderer.info(Deferred(lambda: diff_view(files, text, since, self.c.width - 4)))

    # replies：replies；封装终端会话界面中的这一处理环节。
    def replies(self) -> list[str]:
        """What the model said, a reply each, oldest first."""
        # out：逐步构建的输出；此处设为 空列表。
        out = []
        # 遍历 调用 export.timeline（self.dir） 得到的结果；逐项处理以保留条目之间的对应关系。
        # 循环变量 e：当前事件或异常。
        for e in export.timeline(self.dir):
            # said：已输出；此处设为 按 e 中 'kind' 对应的部分 等于 文本 'assistant' 选择两个候选值之一。
            said = e.get("text") if e["kind"] == "assistant" else e.get("summary") if e["kind"] == "finish" else ""
            # 分支条件：said 且 移除首尾指定字符：str(said)。
            if said and str(said).strip():
                # out.append：追加到集合，留给后续步骤处理。
                out.append(str(said))
        # 将 out 返回给调用方；本函数到此结束。
        return out

    # copy：复制；封装终端会话界面中的这一处理环节。
    # 参数 arg：当前参数。
    def copy(self, arg: str = "") -> None:
        """/copy: the model's last reply; /copy N: the Nth from the end; /copy code: a code block of the last reply
        (asked which, when it has several)."""
        # replies：replies；此处设为 调用 self.replies 得到的结果。
        replies = self.replies()
        # what：处理内容；此处设为 调用 arg.partition（文本 ' '） 得到的结果。
        # _：内部辅助操作；此处设为 调用 arg.partition（文本 ' '） 得到的结果。
        # rest：剩余待处理内容；此处设为 调用 arg.partition（文本 ' '） 得到的结果。
        what, _, rest = arg.partition(" ")
        # code：状态码、代码文本或错误代号；此处设为 what 等于 文本 'code'。
        code = what == "code"
        # nth：序号；此处设为 按 code 选择两个候选值之一。
        nth = rest if code else what
        # 分支条件：nth 且 调用 nth.isdigit 得到的结果 不成立。
        if nth and not nth.isdigit():
            # self.say：执行say，传入 文本 'Use /copy, /copy N (the Nth reply from…, 文本 'err'。
            self.say("Use /copy, /copy N (the Nth reply from the end) or /copy code.", "err")
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # n：数量或长度；此处设为 转换成整数（nth 或 1）。
        n = int(nth or 1)
        # 分支条件：replies 不成立。
        if not replies:
            # self.say：执行say，传入 文本 'No reply to copy yet.', 文本 'dim'。
            self.say("No reply to copy yet.", "dim")
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # 分支条件：1 不大于 n，且 不大于 计算长度（replies） 不成立。
        if not 1 <= n <= len(replies):
            # self.say：执行say，传入 按变量插值得到的文本, 文本 'dim'。
            self.say(f"There {'is' if len(replies) == 1 else 'are'} {len(replies)} "
                     f"repl{'y' if len(replies) == 1 else 'ies'} to copy from.", "dim")
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # text：当前文本；此处设为 replies 中 -n 对应的部分。
        # which：目标类型；此处设为 按 n 等于 1 选择两个候选值之一。
        text, which = replies[-n], "last reply" if n == 1 else f"reply {n} from the end"
        # 分支条件：code。
        if code:
            # blocks：内容块列表；此处设为 调用 code_blocks（text） 得到的结果。
            blocks = code_blocks(text)
            # 分支条件：blocks 不成立。
            if not blocks:
                # self.say：执行say，传入 按变量插值得到的文本, 文本 'dim'。
                self.say(f"No code block in the model's {which}.", "dim")
                # 将 空值 返回给调用方；本函数到此结束。
                return
            # pick：当前选择的候选项；此处设为 0。
            pick = 0
            # 分支条件：计算长度（blocks） 大于 1。
            if len(blocks) > 1:
                # rows：行记录或屏幕行数；此处设为 遍历并筛选后生成 (tui.fit((b.strip().splitlines() or [''])[0], 7…。
                # 推导式变量 lang：从 blocks 逐项取得；仅在本推导式中使用。
                # 推导式变量 b：从 blocks 逐项取得；仅在本推导式中使用。
                rows = [(tui.fit((b.strip().splitlines() or [""])[0], 70),
                         f"{lang or 'text'} · {b.count(chr(10)) + 1} lines") for lang, b in blocks]
                # 更新 pick，采用 调用 self.select（文本 'Copy which code block?', rows） 得到的结果。
                pick = self.select("Copy which code block?", rows, subtitle=f"From the model's {which}")
                # 分支条件：pick 是同一对象 空值 None。
                if pick is None:
                    # 将 空值 返回给调用方；本函数到此结束。
                    return
            # 更新 text, which，采用 包含 2 项的元组。
            text, which = blocks[pick][1], f"code block from the {which}"
        # tui.copy_to_clipboard：执行复制转为剪贴板，传入 text, 按 self.prompt 选择两个候选值之一。
        tui.copy_to_clipboard(text, self.prompt.app.output if self.prompt else self.pt_output)
        # self.say：执行say，传入 按变量插值得到的文本, 文本 'ok'。
        self.say(f"Copied the model's {which} ({len(text):,} characters).", "ok")

    # forget_inputs：forgetinputs；封装终端会话界面中的这一处理环节。
    def forget_inputs(self) -> None:
        # self.images.clear：清空已有状态，为下一阶段准备。
        self.images.clear()
        # self.image_paths.clear：清空已有状态，为下一阶段准备。
        self.image_paths.clear()
        # self.pastes.clear：清空已有状态，为下一阶段准备。
        self.pastes.clear()

    # start_over：开始over；封装终端会话界面中的这一处理环节。
    def start_over(self) -> None:
        """Another session on the screen (/new, /resume, /fork): the last one's conversation goes; this one's welcome
        and, when it has one, its conversation. Inline (no full screen) the terminal keeps what it printed, so a
        rule sets the new one apart."""
        # r：当前记录或红色通道；此处设为 self.renderer。
        r = self.renderer
        # r.close_line：执行关闭行，传入 。
        r.close_line()
        # r.end_group：执行结束分组，传入 。
        r.end_group()
        # 更新 r.in_turn, r.in_reply，写入 假值 False。
        r.in_turn = r.in_reply = False
        # 更新 r.last_output，写入 空值 None。
        r.last_output = None
        # self.context_estimate：上下文估算；此处设为 空值 None。
        self.context_estimate = None
        # 分支条件：self.logc 不是同一对象 空值 None。
        if self.logc is not None:
            # self.logc.clear：清空已有状态，为下一阶段准备。
            self.logc.clear()
            # 更新 (r.printed, r.last_kind)，写入 包含 2 项的元组。
            r.printed, r.last_kind = False, None
            # self.c.print：输出到指定通道。
            self.c.print()
        else:
            # self.c.print：输出到指定通道。
            self.c.print()
            # self.c.print：输出到指定通道。
            self.c.print(Text("─" * max(self.c.width - 1, 10), style="rule"))
        # self.print_banner：执行无界面输出banner，传入 self.c。
        self.print_banner(self.c)
        # 更新 (r.printed, r.last_kind)，写入 包含 2 项的元组。
        r.printed, r.last_kind = True, "banner"
        # 分支条件：self.resumed 且 self.agent.items。
        if self.resumed and self.agent.items:
            # self.replay：执行replay，传入 。
            self.replay()

    # fork：分支副本；封装终端会话界面中的这一处理环节。
    def fork(self) -> None:
        """/fork (/branch): this conversation, up to now, copied into a new session that goes on from here; this
        one stays as it is, to come back to with /resume. The files are not copied: both work on the folder."""
        # self._wait_snapshot：执行等待快照，传入 。
        self._wait_snapshot()
        # 分支条件：self.agent.items 不成立。
        if not self.agent.items:
            # self.say：执行say，传入 文本 'Nothing to fork yet: send a message fi…, 文本 'dim'。
            self.say("Nothing to fork yet: send a message first.", "dim")
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # before：变更前的状态；此处设为 self.dir.name。
        before = self.dir.name
        # d：当前目录或记录；此处设为 调用 session.fork（self.dir） 得到的结果。
        d = session.fork(self.dir, items=list(self.agent.items), messages=self.messages())
        # self.open：执行打开，传入 d。
        self.open(d)
        # self.forget_inputs：执行forgetinputs，传入 。
        self.forget_inputs()
        # self.start_over：执行开始over，传入 。
        self.start_over()
        # self.say：执行say，传入 按变量插值得到的文本, 文本 'dim'。
        self.say(f"Forked into {d.name}; the conversation goes on here. {before} is kept as it was: "
                 f"/resume or freehand --resume {before}.", "dim")

    # resume：resume；封装终端会话界面中的这一处理环节。
    def resume(self) -> None:
        """This folder's sessions to switch to; ctrl+a every folder's. ctrl+r renames the one marked, ctrl+d moves
        it to the trash (asked first)."""
        # everywhere：everywhere；此处设为 假值 False。
        everywhere = False
        # 循环条件：真值 True；退出由条件变化、break 或返回控制。
        while True:
            # found：查询或匹配结果；此处设为 遍历并筛选后生成 s。
            # 推导式变量 s：从 session.all_sessions() if everywhere else session.for_… 逐项取得；仅在本推导式中使用。
            found = [s for s in (session.all_sessions() if everywhere else session.for_cwd(self.cwd))
                     if s["path"] != self.dir]
            # 分支条件：found 不成立 且 everywhere 不成立 且 遍历并筛选后生成 s 不成立。
            # 推导式变量 s：从 session.all_sessions() 逐项取得；仅在本推导式中使用。
            if not found and not everywhere and not [s for s in session.all_sessions() if s["path"] != self.dir]:
                # self.say：执行say，传入 文本 'No earlier sessions.', 文本 'dim'。
                self.say("No earlier sessions.", "dim")
                # 将 空值 返回给调用方；本函数到此结束。
                return
            # keys：键集合；此处设为 由 ('ctrl+a this folder' if everywhere else 'ctrl+a every folder… 计算得到的值。
            keys = ("ctrl+a this folder" if everywhere else "ctrl+a every folder") + " · ctrl+r rename · ctrl+d delete"
            # pick：当前选择的候选项；此处设为 调用 self.select（由 'Resume a session' + (' · every folder' if ev…） 得到的结果。
            pick = self.select("Resume a session" + (" · every folder" if everywhere else ""),
                               session_rows(found, folders=everywhere),
                               subtitle="" if found else "None in this folder: ctrl+a shows every folder's.",
                               actions={"c-a": "all", "c-r": "rename", "c-d": "delete"}, keys=keys)
            # 分支条件：pick 是同一对象 空值 None。
            if pick is None:
                # 将 空值 返回给调用方；本函数到此结束。
                return
            # 分支条件：调用 isinstance（pick, tuple） 得到的结果。
            if isinstance(pick, tuple):
                # what：处理内容；此处设为 pick。
                # at：当前处理位置或索引；此处设为 pick。
                what, at = pick
                # 分支条件：what 等于 文本 'all'。
                if what == "all":
                    # 更新 everywhere，采用 everywhere 不成立。
                    everywhere = not everywhere
                # 分支条件：at 不是同一对象 空值 None 且 what 等于 文本 'rename'。
                elif at is not None and what == "rename":
                    # title：界面标题；此处设为 调用 self.ask（文本 'Rename the session'） 得到的结果。
                    title = self.ask("Rename the session", default=str(found[at].get("title") or ""))
                    # 分支条件：title。
                    if title:
                        # session.set_title：执行设置标题，传入 found 中 at 对应的部分 中 文本 'path' 对应的部分, title。
                        session.set_title(found[at]["path"], title)
                # 分支条件：at 不是同一对象 空值 None 且 what 等于 文本 'delete'。
                elif at is not None and what == "delete":
                    # 更新 title，采用 调用 tui.fit（转换成文本（found[at].get('title') 或 found[at]['path'…） 得到的结果。
                    title = tui.fit(str(found[at].get("title") or found[at]["path"].name), 50)
                    # trash：移入回收站；此处设为 调用 short_path（由 auth.home() / 'trash' 计算得到的值） 得到的结果。
                    trash = short_path(auth.home() / "trash")
                    # sure：sure；此处设为 调用 self.select（按变量插值得到的文本, 包含 2 项的列表） 得到的结果。
                    sure = self.select(f"Delete “{title}”?", [("No, keep it", ""), (
                        "Yes, delete it", f"moved to {trash}, from where it can come back")], filterable=False)
                    # 分支条件：sure 等于 1。
                    if sure == 1:
                        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
                        try:
                            # session.trash：执行移入回收站，传入 found 中 at 对应的部分 中 文本 'path' 对应的部分。
                            session.trash(found[at]["path"])
                        # 捕获 (OSError, RuntimeError)，在此执行对应的处理策略。
                        # 异常变量 exc：保留本次失败原因，供此处理分支使用。
                        except (OSError, RuntimeError) as exc:
                            # self.say：执行say，传入 按变量插值得到的文本, 文本 'err'。
                            self.say(f"Not deleted: {exc}", "err")
                # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                continue
            # chosen：已选值；此处设为 found 中 pick 对应的部分。
            chosen = found[pick]
            # self.open：执行打开，传入 chosen 中 文本 'path' 对应的部分。
            self.open(chosen["path"])
            # self.forget_inputs：执行forgetinputs，传入 。
            self.forget_inputs()
            # where：目标位置；此处设为 构造路径对象（转换成文本（chosen.get('cwd') 或 self.cwd））。
            where = Path(str(chosen.get("cwd") or self.cwd))
            # moved：moved；此处设为 where 不等于 self.cwd 且 调用 where.is_dir 得到的结果。
            moved = where != self.cwd and where.is_dir()
            # 分支条件：moved。
            if moved:                                        # its folder: commands and @ files are there
                # self.cwd：命令执行的工作目录；此处设为 where。
                self.cwd = where
                # 分支条件：self.prompt 不是同一对象 空值 None。
                if self.prompt is not None:
                    # 更新 self.prompt.files，写入 调用 inputs.FileIndex（where） 得到的结果。
                    self.prompt.files = inputs.FileIndex(where)
                    # history：历史；此处设为 self.prompt.buffer.history。
                    history = self.prompt.buffer.history
                    # 分支条件：调用 isinstance（history, inputs.ProjectHistory） 得到的结果。
                    if isinstance(history, inputs.ProjectHistory):
                        # 更新 history.cwd，写入 转换成文本（where）。
                        history.cwd = str(where)
            # self.start_over：执行开始over，传入 。
            self.start_over()
            # 分支条件：moved。
            if moved:
                # self.say：执行say，传入 按变量插值得到的文本, 文本 'dim'。
                self.say(f"This session works in {short_path(where)}: commands and @ files are from there now.",
                         "dim")
            # 将 空值 返回给调用方；本函数到此结束。
            return

    # models：模型；封装终端会话界面中的这一处理环节。
    def models(self) -> list[str]:
        """The models to pick from. A saved list is served as it is (Settings edits show at once, before the
        per-process cache); otherwise a gateway's list can take seconds: the screen says it is being fetched (and
        what is typed meanwhile does not end up in the picker's filter); it is fetched once per API."""
        # saved：已保存；此处设为 调用 connections.saved_models（self.agent.cfg） 得到的结果。
        saved = connections.saved_models(self.agent.cfg)
        # 分支条件：saved 不是同一对象 空值 None。
        if saved is not None:
            # 将 构造列表（saved） 返回给调用方；本函数到此结束。
            return list(saved)
        # key：查找键；此处设为 包含 2 项的元组。
        key = (self.agent.cfg.get("provider"), self.agent.cfg.get("api_base"))
        # 分支条件：从 self.model_cache 读取键 key，缺失时得到 None。
        if self.model_cache.get(key):
            # 将 self.model_cache 中 key 对应的部分 返回给调用方；本函数到此结束。
            return self.model_cache[key]
        # 分支条件：调用 models_key（self.agent.cfg） 得到的结果 属于 _models_seen。
        if models_key(self.agent.cfg) in _models_seen:           # fetched at the start, in the background
            # 更新 self.model_cache[key]，写入 调用 models_now（self.agent.cfg） 得到的结果。
            self.model_cache[key] = models_now(self.agent.cfg)
            # 将 构造列表（self.model_cache 中 key 对应的部分） 返回给调用方；本函数到此结束。
            return list(self.model_cache[key])
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # done：是否完成或已完成对象；此处设为 调用 self.wait（文本 'Listing the models', 延后调用的匿名函数） 得到的结果。
            # got：已取得；此处设为 调用 self.wait（文本 'Listing the models', 延后调用的匿名函数） 得到的结果。
            done, got = self.wait("Listing the models", lambda: list_models(self.agent.cfg))
        # 捕获 Exception，在此执行对应的处理策略。
        # 异常变量 exc：保留本次失败原因，供此处理分支使用。
        except Exception as exc:  # noqa: BLE001
            # _：内部辅助操作；此处设为 调用 connections.discovery_error（exc） 得到的结果。
            # message：消息文本或消息对象；此处设为 调用 connections.discovery_error（exc） 得到的结果。
            _, message = connections.discovery_error(exc)
            # self.say：执行say，传入 message, 文本 'err'。
            self.say(message, "err")
            # 将 空列表 返回给调用方；本函数到此结束。
            return []
        # 分支条件：done 不成立。
        if not done:
            # 将 空列表 返回给调用方；本函数到此结束。
            return []
        # 更新 self.model_cache[key]，写入 构造列表（got）。
        self.model_cache[key] = list(got)
        # 将 构造列表（got） 返回给调用方；本函数到此结束。
        return list(got)


# label_text：标签文本；封装终端会话界面中的这一处理环节。
# 参数 entry：当前记录。
def label_text(entry: dict[str, Any]) -> str:
    """A checkpoint's label (the start of the message it was taken for), with … where it was cut: labels written
    before they were cut that way stopped at 80 characters, mid-word."""
    # label：用于显示的简短标签；此处设为 转换成文本（从 entry 读取键 'label'，缺失时得到 None 或 文本 ''）。
    label = str(entry.get("label") or "")
    # 将 按 len(label) 不小于 80 且 label.endswith('…') 不成立 选择两个候选值之一 返回给调用方；本函数到此结束。
    return label + "…" if len(label) >= 80 and not label.endswith("…") else label


# urlparse_host：urlparse主机；封装终端会话界面中的这一处理环节。
# 参数 api_base：模型服务地址。
def urlparse_host(api_base: Any) -> str:
    # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
    from urllib.parse import urlparse
    # 将 urlparse(str(api_base or '')).netloc 或 文本 'the server' 返回给调用方；本函数到此结束。
    return urlparse(str(api_base or "")).netloc or "the server"


# A gateway's model list takes seconds to fetch, and a picker that waits for it feels broken: what was fetched is
# kept for the process (per service, not per key value) and shown at once, and fetched again behind it when old.
# MODELS_FRESH_S：模型强制刷新s常量，集中定义以保持各处使用一致；此处设为 600。
MODELS_FRESH_S = 600
# WARM：预热常量，集中定义以保持各处使用一致；此处设为 真值 True。
WARM = True                                          # off in tests: a fetch nobody asked for would reach fake servers
# _models_seen：模型seen；此处设为 空字典。
_models_seen: dict[tuple[str, ...], tuple[float, list[str]]] = {}
# _models_warming：模型warming；此处设为 构造去重集合。
_models_warming: set[tuple[str, ...]] = set()
# _models_lock：协调模型访问的互斥锁；此处设为 创建互斥锁以协调并发访问：threading。
_models_lock = threading.Lock()


# models_key：模型键；封装终端会话界面中的这一处理环节。
# 参数 cfg：运行配置。
def models_key(cfg: dict[str, Any]) -> tuple[str, ...]:
    # gw：当前网关的路由和认证设置；此处设为 从 cfg 读取键 文本 'gateway'，缺失时得到 None。
    gw = cfg.get("gateway")
    # 分支条件：gw。
    if gw:
        # 将 包含 4 项的元组 返回给调用方；本函数到此结束。
        return ("gateway", str(gw.get("api_base") or ""), str(gw.get("api_key_env") or ""),
                json.dumps(gw, sort_keys=True))
    # 将 包含 4 项的元组 返回给调用方；本函数到此结束。
    return (str(cfg.get("provider") or "openai-responses"), str(cfg.get("api_base") or ""),
            str(cfg.get("api_key_env") or ""), str(cfg.get("auth") or "auto"))


# models_scope：模型作用范围；封装终端会话界面中的这一处理环节。
# 参数 cfg：运行配置。
def models_scope(cfg: dict[str, Any]) -> str:
    """An opaque picker identity: connection edits invalidate lists without exposing connection details."""
    # identity：身份标识；此处设为 包含 2 项的元组。
    identity = (cfg.get("connection_id") or "current", models_key(cfg))
    # 将 把摘要转为可保存的十六进制文本：hashlib.sha256(json.dumps(identity).encode('utf-8')) 返回给调用方；本函数到此结束。
    return hashlib.sha256(json.dumps(identity).encode("utf-8")).hexdigest()


# list_models：列表模型；封装终端会话界面中的这一处理环节。
# 参数 cfg：运行配置。
def list_models(cfg: dict[str, Any]) -> list[str]:
    """The models a session with this config can switch to, fetched now (and kept for models_now). Raises
    LookupError (with what to do) without a key."""
    # got：已取得；此处设为 调用 _fetch_models（cfg） 得到的结果。
    got = _fetch_models(cfg)
    # 进入受管理区域：_models_lock；退出时由上下文管理器收尾。
    with _models_lock:
        # 更新 _models_seen[models_key(cfg)]，写入 包含 2 项的元组。
        _models_seen[models_key(cfg)] = (time.time(), list(got))
    # 将 got 返回给调用方；本函数到此结束。
    return got


# effort_label：推理强度标签；封装终端会话界面中的这一处理环节。
# 参数 effort：推理强度。
# 参数 offered：当前服务或界面允许选择的候选值。
def effort_label(effort: Any, offered: list[str]) -> str:
    """How a level is called: "none" is thinking off, and a model that only turns thinking on or off has on/off."""
    # 分支条件：effort 等于 文本 'none'。
    if effort == "none":
        # 将 文本 'off' 返回给调用方；本函数到此结束。
        return "off"
    # 将 按 offered 等于 ['none', 'high'] 且 effort 等于 'hig… 选择两个候选值之一 返回给调用方；本函数到此结束。
    return "on" if offered == ["none", "high"] and effort == "high" else str(effort)


# efforts_text：推理强度文本；封装终端会话界面中的这一处理环节。
# 参数 offered：当前服务或界面允许选择的候选值。
def efforts_text(offered: list[str]) -> str:
    # names：名称集合；此处设为 遍历并筛选后生成 effort_label(e, offered)。
    # 推导式变量 e：从 offered 逐项取得；仅在本推导式中使用。
    names = [effort_label(e, offered) for e in offered]
    # 将 按 计算长度（names） 等于 1 选择两个候选值之一 返回给调用方；本函数到此结束。
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} or {names[-1]}"


# models_reply：模型回复；封装终端会话界面中的这一处理环节。
# 参数 cfg：运行配置。
def models_reply(cfg: dict[str, Any]) -> dict[str, Any]:
    """A model list for the browser (the connection's saved list when it has one), with the reasoning efforts each
    listed model takes at this service."""
    # models：模型列表；此处设为 调用 offered_models（cfg） 得到的结果。
    models = offered_models(cfg)
    # 将 按字段组织的字典 返回给调用方；本函数到此结束。
    # 推导式变量 name：从 models 逐项取得；仅在本推导式中使用。
    return {"models": models, "current": cfg.get("model"), "models_scope": models_scope(cfg),
            "efforts": {name: session.model_efforts(cfg, name) for name in models if isinstance(name, str)}}


# models_now：模型当前时刻；封装终端会话界面中的这一处理环节。
# 参数 cfg：运行配置。
def models_now(cfg: dict[str, Any]) -> list[str]:
    """The list at once when it was fetched before (fetched again in the background when old), else fetched now."""
    # hit：命中；此处设为 从 _models_seen 读取键 调用 models_key（cfg） 得到的结果，缺失时得到 None。
    hit = _models_seen.get(models_key(cfg))
    # 分支条件：hit 是同一对象 空值 None。
    if hit is None:
        # 将 调用 list_models（cfg） 得到的结果 返回给调用方；本函数到此结束。
        return list_models(cfg)
    # warm_models：执行预热模型，传入 cfg。
    warm_models(cfg)
    # 将 构造列表（hit 中 1 对应的部分） 返回给调用方；本函数到此结束。
    return list(hit[1])


# offered_models：可选项模型；封装终端会话界面中的这一处理环节。
# 参数 cfg：运行配置。
def offered_models(cfg: dict[str, Any]) -> list[str]:
    """The models a picker offers: the connection's saved list when it has one, else discovery now."""
    # saved：已保存；此处设为 调用 connections.saved_models（cfg） 得到的结果。
    saved = connections.saved_models(cfg)
    # 将 按 saved 不是同一对象 空值 None 选择两个候选值之一 返回给调用方；本函数到此结束。
    return list(saved) if saved is not None else models_now(cfg)


# warm_models：预热模型；封装终端会话界面中的这一处理环节。
# 参数 cfg：运行配置。
def warm_models(cfg: dict[str, Any]) -> None:
    """Fetch the list in the background unless it is fresh or on its way, so a picker opens without waiting."""
    # key：查找键；此处设为 调用 models_key（cfg） 得到的结果。
    key = models_key(cfg)
    # 进入受管理区域：_models_lock；退出时由上下文管理器收尾。
    with _models_lock:
        # hit：命中；此处设为 从 _models_seen 读取键 key，缺失时得到 None。
        hit = _models_seen.get(key)
        # 分支条件：WARM 不成立 或 key 属于 _models_warming 或 （hit 且 time.time() - hit[0] 小于 MODELS_FRESH_S）。
        if not WARM or key in _models_warming or (hit and time.time() - hit[0] < MODELS_FRESH_S):
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # _models_warming.add：加入集合，利用集合避免重复。
        _models_warming.add(key)

    # fetch：获取；封装终端会话界面中的这一处理环节。
    def fetch() -> None:
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # list_models：执行列表模型，传入 cfg。
            list_models(cfg)
        # 捕获 Exception，在此执行对应的处理策略。
        except Exception:  # noqa: BLE001  (no key, no network: the picker says so when it is opened)
            # 此分支不追加操作；是否继续或结束由外层流程决定。
            pass
        finally:
            # 进入受管理区域：_models_lock；退出时由上下文管理器收尾。
            with _models_lock:
                # _models_warming.discard：执行discard，传入 key。
                _models_warming.discard(key)
    # threading.Thread(target=fetch, name='freehand-models', daemon…：执行Thread(target=fetch, name='freehand-models',
    # daemon…，传入 。
    threading.Thread(target=fetch, name="freehand-models", daemon=True).start()


# _fetch_models：获取模型；封装终端会话界面中的这一处理环节。
# 参数 cfg：运行配置。
def _fetch_models(cfg: dict[str, Any]) -> list[str]:
    # provider：模型协议适配器；此处设为 转换成文本（从 cfg 读取键 'provider'，缺失时得到 None 或 文本 'openai-re…）。
    provider = str(cfg.get("provider") or "openai-responses")
    # 分支条件：provider 等于 providers.COPILOT。
    if provider == providers.COPILOT:
        # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
        from freehand.runtime import copilot
        # result：处理结果；此处设为 调用 copilot.invoke（文本 'models'） 得到的结果。
        result = copilot.invoke("models")
        # copilot.remember：执行记录，传入 result 中 文本 'status' 对应的部分。
        copilot.remember(result["status"])
        # 将 遍历并筛选后生成 m['slug'] 返回给调用方；本函数到此结束。
        # 推导式变量 m：从 result['models'] 逐项取得；仅在本推导式中使用。
        return [m["slug"] for m in result["models"]]
    # gw：当前网关的路由和认证设置；此处设为 从 cfg 读取键 文本 'gateway'，缺失时得到 None。
    gw = cfg.get("gateway")
    # 分支条件：gw。
    if gw:                                           # every model the gateway serves, whichever API it takes
        # 将 遍历并筛选后生成 m['slug'] 返回给调用方；本函数到此结束。
        # 推导式变量 m：从 auth.list_models(providers.api_key(str(gw.get('api_key… 逐项取得；仅在本推导式中使用。
        return [m["slug"] for m in auth.list_models(providers.api_key(str(gw.get("api_key_env") or "")),
                                                    str(gw["api_base"]))]
    # 分支条件：从 cfg 读取键 文本 'auth'，缺失时得到 None 等于 文本 'google'。
    if cfg.get("auth") == "google":                  # Vertex AI lists no models for its Chat or Claude routes
        # 抛出 调用 connections.DiscoveryGuidance（调用 auth.google_problem 得到的结果 或 文本 'Vertex AI do…） 得到的结果，让上层按错误路径处理。
        raise connections.DiscoveryGuidance(auth.google_problem() or "Vertex AI does not list its models here; enter "
                                            "a model ID, like google/gemini-4-neon or claude-opus-5-5.")
    # official：official；此处设为 移除右侧指定字符：str(cfg.get('api_base') or '')（文本 '/'） 等于 providers.get(providers.RE…。
    official = str(cfg.get("api_base") or "").rstrip("/") == providers.get(providers.RESPONSES).api_base
    # 分支条件：provider 等于 文本 'openai-responses' 且 official 且 调用 plan_signs（cfg） 得到的结果。
    if provider == "openai-responses" and official and plan_signs(cfg):
        # Not shortened: the server rotates the refresh token before it answers, so a refresh cut off at 5 s leaves a
        # retired token behind and the next refresh signs the person out.
        # token：当前认证令牌或协议标记；此处设为 调用 auth.Store().access_token 得到的结果。
        token = auth.Store().access_token()
        # models：模型列表；此处设为 调用 session.refresh_models（token, cfg 中 文本 'api_base' 对应的部分） 得到的结果。
        models = session.refresh_models(token, cfg["api_base"], timeout=5)
        # 将 遍历并筛选后生成 m['slug'] 返回给调用方；本函数到此结束。
        # 推导式变量 m：从 models 逐项取得；仅在本推导式中使用。
        return [m["slug"] for m in models if m.get("visibility", "list") == "list" and m.get("slug")]
    # key：查找键；此处设为 按 从 cfg 读取键 'auth'，缺失时得到 None 等于 文本 'none' 选择两个候选值之一。
    key = None if cfg.get("auth") == "none" else providers.api_key(str(cfg.get("api_key_env") or ""))
    # 分支条件：provider 等于 文本 'anthropic'。
    if provider == "anthropic":
        # 分支条件：key 不成立。
        if not key:
            # 抛出 调用 connections.DiscoveryGuidance（按变量插值得到的文本） 得到的结果，让上层按错误路径处理。
            raise connections.DiscoveryGuidance("No Anthropic API key: `freehand login anthropic` saves one "
                                                f"(or set ${cfg.get('api_key_env')}).")
        # 将 遍历并筛选后生成 m['slug'] 返回给调用方；本函数到此结束。
        # 推导式变量 m：从 session.refresh_models(key, cfg['api_base'], provider,… 逐项取得；仅在本推导式中使用。
        return [m["slug"] for m in session.refresh_models(key, cfg["api_base"], provider, timeout=5)]
    # can_list：记录是否列表；此处设为 key 或 provider 等于 文本 'openai-chat' 或 从 cfg 读取键 'auth'，缺失时得到 None 等于 文本 'none'。
    can_list = key or provider == "openai-chat" or cfg.get("auth") == "none"
    # 将 按 can_list 选择两个候选值之一 返回给调用方；本函数到此结束。
    # 推导式变量 m：从 auth.list_models(key, cfg['api_base']) 逐项取得；仅在本推导式中使用。
    return [m["slug"] for m in auth.list_models(key, cfg["api_base"])] if can_list else []


# discard：discard；封装终端会话界面中的这一处理环节。
# 参数 d：当前目录或记录。
def discard(d: Path) -> None:
    """Remove a session that was never used, with its call trace."""
    # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
    import shutil

    from freehand.runtime import calltrace
    # shutil.rmtree：执行rmtree，传入 d。
    shutil.rmtree(d, ignore_errors=True)
    # shutil.rmtree：执行rmtree，传入 调用 calltrace.trace_dir（d） 得到的结果。
    shutil.rmtree(calltrace.trace_dir(d), ignore_errors=True)


# file_changes：文件变更；封装终端会话界面中的这一处理环节。
# 参数 snaps：snaps。
# 参数 commit：Git 提交标识。
# 参数 path：文件或资源路径。
def file_changes(snaps: Snapshots, commit: str, path: str = "") -> tuple[list[tuple[str, str, str, str]], str]:
    """The files that differ between the checkpoint *commit* and now, as (status, path, lines added, lines removed;
    "-" for a binary file), and the unified diff. *path* narrows both to a file or a folder."""
    # found：查询或匹配结果；此处设为 调用 snaps.diff（commit） 得到的结果。
    found = snaps.diff(commit, max_chars=10_000_000, path=path)
    # count：已处理数量；此处设为 延后调用的匿名函数。
    # 回调参数 f：当前文件句柄或回调；调用匿名函数时才传入。
    # 回调参数 key：查找键；调用匿名函数时才传入。
    count = lambda f, key: "-" if f["binary"] else str(f[key])
    # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
    # 推导式变量 f：从 found['files'] 逐项取得；仅在本推导式中使用。
    return [(f["status"], f["path"], count(f, "added"), count(f, "deleted")) for f in found["files"]], found["patch"]


# diff_view：差异view；封装终端会话界面中的这一处理环节。
# 参数 files：文件集合。
# 参数 text：当前文本。
# 参数 since：上次进度更新或提醒的时间。
# 参数 width：可用显示宽度。
def diff_view(files: list[tuple[str, str, str, str]], text: str, since: str, width: int) -> Any:
    """The answer to /diff: a line of totals, a row per file, then the diff with added and removed lines shaded."""
    # count：已处理数量；此处设为 延后调用的匿名函数。
    # 回调参数 xs：xs；调用匿名函数时才传入。
    # 推导式变量 x：从 xs 逐项取得；仅在本推导式中使用。
    count = lambda xs: sum(int(x) for x in xs if x.isdigit())                # noqa: E731
    # head：保留的头部；此处设为 调用 Text（按变量插值得到的文本） 得到的结果。
    head = Text(f"{len(files)} file{'s' * (len(files) != 1)} changed {since} · ", style="dim")
    # head.append：追加到集合，留给后续步骤处理。
    # 推导式变量 f：从 files 逐项取得；仅在本推导式中使用。
    head.append(f"+{count(f[2] for f in files)}", style="ok")
    # head.append：追加到集合，留给后续步骤处理。
    head.append(" ")
    # head.append：追加到集合，留给后续步骤处理。
    # 推导式变量 f：从 files 逐项取得；仅在本推导式中使用。
    head.append(f"−{count(f[3] for f in files)}", style="err")
    # grid：网格；此处设为 调用 Table.grid 得到的结果。
    grid = Table.grid(padding=(0, 2))
    # grid.add_column：执行加入column，传入 。
    grid.add_column(no_wrap=True)
    # grid.add_column：执行加入column，传入 。
    grid.add_column(no_wrap=True, overflow="ellipsis", max_width=max(width - 22, 20))
    # grid.add_column：执行加入column，传入 。
    grid.add_column(justify="right", style="ok", no_wrap=True)
    # grid.add_column：执行加入column，传入 。
    grid.add_column(justify="right", style="err", no_wrap=True)
    # marks：标记；此处设为 按字段组织的字典。
    marks = {"A": ("A", "ok"), "D": ("D", "err")}
    # 遍历 files；逐项处理以保留条目之间的对应关系。
    # 循环变量 status：操作状态。
    # 循环变量 name：当前名称。
    # 循环变量 added：新加入的内容。
    # 循环变量 removed：被移除的条目或数量。
    for status, name, added, removed in files:
        # mark：显示标记；此处设为 从 marks 读取键 status，缺失时用 包含 2 项的元组。
        # colour：颜色值；此处设为 从 marks 读取键 status，缺失时用 包含 2 项的元组。
        mark, colour = marks.get(status, (status, "warn"))
        # binary：二进制；此处设为 调用 added.isdigit 得到的结果 不成立。
        binary = not added.isdigit()
        # grid.add_row：执行加入行，传入 调用 Text（mark） 得到的结果, name, 按 binary 选择两个候选值之一, 按 binary 或 remove…。
        grid.add_row(Text(mark, style=colour), name, "binary" if binary else f"+{added}" if added != "0" else "",
                     "" if binary or removed == "0" else f"−{removed}")
    # body：请求、响应或文档正文；此处设为 调用 Text 得到的结果。
    body = Text()
    # shown：最终展示内容；此处设为 0。
    shown = 0
    # lines：文本行集合；此处设为 按换行拆分文本：text。
    lines = text.splitlines()
    # 遍历 lines；逐项处理以保留条目之间的对应关系。
    # 循环变量 line：当前一行文本。
    for line in lines:
        # 分支条件：调用 line.startswith（文本 'diff --git '） 得到的结果。
        if line.startswith("diff --git "):
            # body.append：追加到集合，留给后续步骤处理。
            body.append("\n" + line.split(" b/", 1)[-1] + "\n", style="diff.file")
            # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
            continue
        # 分支条件：调用 line.startswith（包含 8 项的元组） 得到的结果。
        if line.startswith(("index ", "--- ", "+++ ", "new file mode", "deleted file mode", "old mode", "new mode",
                            "similarity index")):
            # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
            continue
        # 更新 shown：shown += 1；在原有值上应用本次变化。
        shown += 1
        # 分支条件：shown 大于 DIFF_LINES。
        if shown > DIFF_LINES:
            # left：左侧内容或剩余量；此处设为 由 sum((1 for rest in lines if rest[:1] in '+- @')) - DIFF_LINES 计算得到的值。
            # 推导式变量 rest：从 lines 逐项取得；仅在本推导式中使用。
            left = sum(1 for rest in lines if rest[:1] in "+- @") - DIFF_LINES
            # body.append：追加到集合，留给后续步骤处理。
            body.append(f"… about {max(left, 1)} more lines · /diff PATH shows one file or folder\n", style="dim")
            # 结束当前循环，转到循环后面的处理。
            break
        # cut：截断或切分位置；此处设为 调用 tui.fit（调用 line.expandtabs（4） 得到的结果, 调用 max（width, 20） …） 得到的结果。
        cut = tui.fit(line.expandtabs(4), max(width, 20))
        # 分支条件：调用 line.startswith（文本 '@@'） 得到的结果。
        if line.startswith("@@"):
            # body.append：追加到集合，留给后续步骤处理。
            body.append(cut + "\n", style="diff.hunk")
        # 分支条件：调用 line.startswith（包含 2 项的元组） 得到的结果。
        elif line.startswith(("+", "-")):
            # kind：条目或事件类型；此处设为 按 line 中 0 对应的部分 等于 文本 '+' 选择两个候选值之一。
            kind = "diff.add" if line[0] == "+" else "diff.del"
            # row：当前行；此处设为 调用 Text（cut 中 0 对应的部分） 得到的结果。
            row = Text(cut[0], style=kind + ".sign")
            # row.append：追加到集合，留给后续步骤处理。
            row.append(cut[1:], style=kind)
            # row.pad_right：执行padright，传入 调用 max（由 width - row.cell_len 计算得到的值, 0） 得到的结果。
            row.pad_right(max(width - row.cell_len, 0))          # the shading runs to the edge, as one block
            # row.stylize：执行stylize，传入 kind, 计算长度（cut）。
            row.stylize(kind, len(cut))
            # body.append_text：执行追加文本，传入 row。
            body.append_text(row)
            # body.append：追加到集合，留给后续步骤处理。
            body.append("\n")
        else:
            # body.append：追加到集合，留给后续步骤处理。
            body.append(cut + "\n", style="dim" if line.startswith("\\") or line.startswith("Binary") else "")
    # body.right_crop：执行rightcrop，传入 1。
    body.right_crop(1)                                           # the last line's break, not its shading
    # 将 调用 Group（head, grid） 得到的结果 返回给调用方；本函数到此结束。
    return Group(head, grid, body)


# code_blocks：代码内容块；封装终端会话界面中的这一处理环节。
# 参数 text：当前文本。
def code_blocks(text: str) -> list[tuple[str, str]]:
    """The fenced code blocks of a reply, as (language, code)."""
    # 将 遍历并筛选后生成 (m.group(2).strip(), m.group(3).rstrip('\n')) 返回给调用方；本函数到此结束。
    # 推导式变量 m：从 re.finditer('^ {0,3}(```|~~~)[ \\t]*([^\\n`]*)\\n(.*?)… 逐项取得；仅在本推导式中使用。
    return [(m.group(2).strip(), m.group(3).rstrip("\n"))
            for m in re.finditer(r"^ {0,3}(```|~~~)[ \t]*([^\n`]*)\n(.*?)^ {0,3}\1[ \t]*$", text, re.M | re.S)]


# session_rows：会话行；封装终端会话界面中的这一处理环节。
# 参数 found：查询或匹配结果。
# 参数 folders：目录集合。
def session_rows(found: list[dict[str, Any]], folders: bool = False) -> list[tuple[str, str]]:
    # rows：行记录或屏幕行数；此处设为 空列表。
    rows = []
    # 遍历 found；逐项处理以保留条目之间的对应关系。
    # 循环变量 s：当前字符串或状态对象。
    for s in found:
        # m：当前元数据或正则匹配结果；此处设为 从 s 读取键 文本 'meta'，缺失时得到 None 或 空字典。
        m = s.get("meta") or {}
        # cost：本次计算的费用；此处设为 文本 ''。
        cost = ""
        # 分支条件：从 m 读取键 文本 'cost_known'，缺失时用 真值 True 且 转换成浮点数（m.get('cost_usd') or 0） 不小于 0.01。
        if m.get("cost_known", True) and float(m.get("cost_usd") or 0) >= 0.01:
            # 更新 cost，采用 按变量插值得到的文本。
            cost = f" · {'≈' if m.get('auth') == 'chatgpt' else ''}${float(m.get('cost_usd') or 0):.2f}"
        # calls：本次工具调用集合；此处设为 按变量插值得到的文本。
        calls = f"{s['turns']} call{'s' * (s['turns'] != 1)}"
        # title：界面标题；此处设为 s 中 文本 'title' 对应的部分 或 文本 '(no title)'。
        title = s["title"] or "(no title)"
        # 分支条件：folders。
        if folders:                                  # the folder first, and a title short enough to leave it room
            # where：目标位置；此处设为 调用 short_path（构造路径对象（转换成文本（s.get('cwd') or '?'））） 得到的结果。
            where = short_path(Path(str(s.get("cwd") or "?")))
            # 更新 where，采用 按 计算长度（where） 不大于 40 选择两个候选值之一。
            where = where if len(where) <= 40 else "…" + where[-39:]          # its end tells folders apart
            # rows.append：追加到集合，留给后续步骤处理。
            rows.append((tui.fit(title, 44), f"{where} · {tui.ago(s['updated'])} · {calls}{cost}"))
        else:
            # rows.append：追加到集合，留给后续步骤处理。
            rows.append((title, f"{tui.ago(s['updated'])} · {calls}{cost}"))
    # 将 rows 返回给调用方；本函数到此结束。
    return rows


# JsonEvents：集中管理JsonEvents相关状态与操作。
class JsonEvents:
    """`freehand -p --json`: one JSON object per line on stdout for what the agent does."""

    # STREAM：流式数据常量，集中定义以保持各处使用一致；此处设为 按字段组织的字典。
    STREAM = {"response.output_text.delta": "text", "response.reasoning_summary_text.delta": "reasoning"}

    # __init__：初始化对象状态；把跨方法共享的数据保存在实例字段中。
    # 参数 out：逐步构建的输出。
    def __init__(self, out: Any) -> None:
        # self.out：逐步构建的输出；此处设为 out。
        self.out = out

    # emit：把运行事件转换为当前显示模式需要的输出，避免展示逻辑进入 Agent。
    # 参数 obj：数据对象。
    def emit(self, obj: dict[str, Any]) -> None:
        # self.out.write：把内容写到目标流。
        self.out.write(json.dumps(obj, ensure_ascii=False) + "\n")
        # self.out.flush：把缓冲内容提交到目标。
        self.out.flush()

    # __call__：调用；封装终端会话界面中的这一处理环节。
    # 参数 kind：条目或事件类型。
    # 参数 data：本次读写的数据。
    def __call__(self, kind: str, data: dict[str, Any]) -> None:
        # 分支条件：kind 等于 文本 'stream'。
        if kind == "stream":
            # name：当前名称；此处设为 从 self.STREAM 读取键 data 中 文本 'event' 对应的部分，缺失时得到 None。
            name = self.STREAM.get(data["event"])
            # 分支条件：name。
            if name:
                # self.emit：执行发送事件，传入 按字段组织的字典。
                self.emit({"type": name, "delta": data["data"].get("delta", "")})
        # 分支条件：kind 等于 文本 'model_call'。
        elif kind == "model_call":
            # self.emit：执行发送事件，传入 按字段组织的字典。
            self.emit({"type": "model_call", "turn": data.get("turn")})
        # 分支条件：kind 等于 文本 'tool_start'。
        elif kind == "tool_start":
            # self.emit：执行发送事件，传入 按字段组织的字典。
            self.emit({"type": "tool_start", "name": data["name"], "args": data["args"]})
        # 分支条件：kind 等于 文本 'tool_end'。
        elif kind == "tool_end":
            # self.emit：执行发送事件，传入 按字段组织的字典。
            self.emit({"type": "tool_end", "name": data["name"], "result": str(data["result"])})
        # 分支条件：kind 等于 文本 'transcript_edit'。
        elif kind == "transcript_edit":
            # self.emit：执行发送事件，传入 按字段组织的字典。
            # 推导式变量 k：从 data.items() 逐项取得；仅在本推导式中使用。
            # 推导式变量 v：从 data.items() 逐项取得；仅在本推导式中使用。
            self.emit({"type": "context_edit", **{k: v for k, v in data.items()}})
        # 分支条件：kind 属于 包含 5 项的元组。
        elif kind in ("retry", "transport_fallback", "compaction_start", "compaction", "compaction_failed"):
            # self.emit：执行发送事件，传入 按字段组织的字典。
            self.emit({"type": kind, **data})

    # close_line：关闭行；封装终端会话界面中的这一处理环节。
    def close_line(self) -> None:
        # 此分支不追加操作；是否继续或结束由外层流程决定。
        pass

    # settle：settle；封装终端会话界面中的这一处理环节。
    # 参数 finished：finished。
    def settle(self, finished: bool = True) -> None:
        # 此分支不追加操作；是否继续或结束由外层流程决定。
        pass


# JSON_SCHEMA：JSONschema常量，集中定义以保持各处使用一致；此处设为 1。
JSON_SCHEMA = 1          # of the events `-p --json` prints; raised when an event changes its meaning or loses a field


# run_headless：复用运行时与渲染事件驱动无界面任务，并返回退出状态。
# 参数 session_dir：当前会话目录。
# 参数 console：终端输出对象。
# 参数 json_out：JSONout。
# 参数 message：消息文本或消息对象。
# 参数 overrides：本次调用覆盖默认配置的键值。
def run_headless(session_dir: Path, *, console: Console, json_out: Any = None, message: str | None = None,
                 overrides: dict[str, Any] | None = None) -> tuple[int, str]:
    """Run a session without the interface. A new one works on its task.md; with *message* an earlier one gets that
    as its next message (*overrides*: the model and effort for this run) and ends when the model replies."""
    # agent：当前 Agent 实例；此处设为 调用 Agent（session_dir） 得到的结果。
    agent = Agent(session_dir)
    # 更新 agent.log_to_stderr，写入 假值 False。
    agent.log_to_stderr = False
    # Agent.__init__ keeps DEFAULT_CONFIG["workdir"] ("/app") until start()/run() reads config.json.
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # saved_cfg：已保存cfg；此处设为 解析 JSON 文本：json（读取 UTF-8 等指定编码的文本：session_dir / 'config.json'）。
        saved_cfg = json.loads((session_dir / "config.json").read_text(encoding="utf-8"))
    # 捕获 (OSError, ValueError)，在此执行对应的处理策略。
    except (OSError, ValueError):
        # 更新 saved_cfg，采用 空字典。
        saved_cfg = {}
    # workdir：任务工作目录；此处设为 构造路径对象（按 isinstance(saved_cfg, dict) 选择两个候选值之一 或 调用 Pa…）。
    workdir = Path((saved_cfg.get("workdir") if isinstance(saved_cfg, dict) else None) or Path.cwd())
    # hooks.attach：执行挂接，传入 agent, session_dir, workdir。
    hooks.attach(agent, session_dir, workdir)
    # renderer：renderer；此处设为 按 json_out 不是同一对象 空值 None 选择两个候选值之一。
    renderer: Any = (JsonEvents(json_out) if json_out is not None else
                     Renderer(console, workdir=workdir,
                              theme=session.load_settings().get("theme")))
    # 更新 agent.observer，写入 renderer。
    agent.observer = renderer
    # 分支条件：json_out 不是同一对象 空值 None。
    if json_out is not None:
        # renderer.emit：执行发送事件，传入 按字段组织的字典。
        renderer.emit({"type": "session", "schema": JSON_SCHEMA, "id": session_dir.name, "path": str(session_dir),
                       "version": __version__, "resumed": message is not None})
    # tidied：tidied；此处设为 空列表。
    tidied: list[bool] = []

    # stopped：stopped；封装终端会话界面中的这一处理环节。
    def stopped() -> None:
        # For a message, submit() runs this while it holds the session lock, so the save cannot land in a turn
        # another process started on this session after the lock was let go.
        # tidied.append：追加到集合，留给后续步骤处理。
        tidied.append(True)
        # renderer.settle：执行settle，传入 。
        renderer.settle(finished=False)
        # renderer.close_line：执行关闭行，传入 。
        renderer.close_line()
        # agent.interrupted：执行中断，传入 。
        agent.interrupted()
        # agent.finish：执行收尾，传入 文本 'interrupted', 文本 'interrupted by the user'。
        agent.finish("interrupted", "interrupted by the user")

    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # 分支条件：message 是同一对象 空值 None。
        if message is None:
            # rc：子进程退出码；此处设为 调用 agent.run 得到的结果。
            rc = agent.run()
            # status：操作状态；此处设为 转换成文本（agent.meta 中 文本 'status' 对应的部分）。
            # summary：摘要或简要状态；此处设为 从 agent.meta 读取键 文本 'finish_summary'，缺失时得到 None。
            status, summary = str(agent.meta["status"]), agent.meta.get("finish_summary")
        else:
            # agent.start：启动后台操作。
            agent.start()
            # agent.cfg.update：合并新字段或新成员。
            agent.cfg.update(overrides or {})
            # problem：问题；此处设为 调用 session.credentials_problem（agent.cfg） 得到的结果。
            problem = session.credentials_problem(agent.cfg)
            # 分支条件：problem。
            if problem:
                # console.print：输出到指定通道。
                console.print(Text(problem))
                # 分支条件：json_out 不是同一对象 空值 None。
                if json_out is not None:
                    # renderer.emit：执行发送事件，传入 按字段组织的字典。
                    renderer.emit({"type": "result", "status": "error", "summary": problem,
                                   "session": str(session_dir)})
                # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
                return 2, ""
            # a slash command that is a message is sent as the text it stands for, as the terminal sends it
            # trusted：可信；此处设为 从 agent.cfg 读取键 文本 'project_instructions'，缺失时用 真值 True 不是同一对象 假值 False。
            trusted = agent.cfg.get("project_instructions", True) is not False
            # 更新 message，采用 调用 usercommands.expand（workdir, message） 得到的结果 或 message。
            message = usercommands.expand(workdir, message, project=trusted, taken=COMMANDS) or message
            # leaves the session idle, for the next message
            # 更新 status, summary，采用 调用 agent.submit（message） 得到的结果。
            status, summary = agent.submit(message, on_cancel=stopped)
            # 更新 rc，采用 按 status 属于 包含 2 项的元组 选择两个候选值之一。
            rc = 1 if status in ("error", "stopped_usage_limit") else 0
    # 捕获 KeyboardInterrupt，在此执行对应的处理策略。
    except KeyboardInterrupt:
        # 分支条件：tidied 不成立。
        if not tidied:
            # stopped：执行stopped，传入 。
            stopped()
        # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
        return 130, ""
    # renderer.settle：执行settle，传入 。
    renderer.settle()
    # renderer.close_line：执行关闭行，传入 。
    renderer.close_line()
    # meta：会话统计与状态元数据；此处设为 agent.meta。
    meta = agent.meta
    # 分支条件：json_out 不是同一对象 空值 None。
    if json_out is not None:
        # renderer.emit：执行发送事件，传入 按字段组织的字典。
        # 推导式变量 k：从 ('model_calls', 'tool_calls', 'input_tokens', 'cached_… 逐项取得；仅在本推导式中使用。
        renderer.emit({"type": "result", "status": status, "summary": summary,
                       "session": str(session_dir), "model": agent.cfg.get("model"),
                       "usage": {k: meta.get(k) for k in ("model_calls", "tool_calls", "input_tokens", "cached_tokens",
                                                          "cache_write_tokens", "output_tokens", "cost_usd")}})
        # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
        return rc, ""
    # renderer.gap：执行gap，传入 文本 'done'。
    renderer.gap("done")
    # one line, which the terminal wraps if it must: rich broke it before "session", leaving a " ·" at the end
    # console.print：输出到指定通道。
    console.print(Text(f"{status_text(agent)} · {status} · session {session_dir}", style="dim"), soft_wrap=True)
    # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
    return rc, str(summary or "")
