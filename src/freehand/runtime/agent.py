#!/usr/bin/env python3
# 中文导读｜Agent 核心循环：组织模型请求、bash 执行、可编辑历史、恢复、取消和费用计数。
# 主流程：run_turn 检查预算 → 接收历史编辑和待发消息 → call_model → provider.digest → 执行工具 → 保存 → 有工具则继续。
# 设计原因：transcript 是下一次请求的工作上下文，journal 是事件记录；last_good 让无效编辑可以回退。参数错误如 effort 校验失败不能靠删历史修复。
"""Freehand runtime: one ReAct loop; the model decides everything else, including what stays in its context.

A run lives in a session directory, $FREEHAND_SESSION (default /freehand). Only transcript edits are adopted at run
time:

  prompt.md         system prompt; loaded once at startup
  config.json       runtime settings; loaded once at startup (each key documented in the file)
  task.md           the task statement (first user message)
  transcript.json   the input items sent to the model, rewritten after every turn; an edited file replaces the in-memory
                    transcript before the next call (reverted, with the error shown, if the API rejects it)
  src/              this code when the runtime is copied into a container; edits are not reloaded
  log/              journal.jsonl (every call/tool/note), harness.log, outputs/ (full tool outputs), result.md

The call trace (every request as sent, every outcome, every context edit: calltrace.py) is kept outside this tree, in
calltrace.trace_dir(root), where the model does not look for the context it removed.
  .state/           meta.json (counters, hashes), transcript.last_good.json, last_error.txt

Standard library only, Python 3.9+: the runtime is copied into task containers that only have a system python3.
"""
# 延后求值类型注解：注解先作为字符串保存，避免导入时解析尚未定义的类型；也支持运行时的 Python 3.9 边界。
# 依赖在本区域集中引入；运行时模块优先使用标准库，便于复制到任务容器执行。
from __future__ import annotations

import base64
import contextlib
import errno
import getpass
import hashlib
import http.client
import json
import os
import random
import re
import shutil
import signal
import socket
import ssl
import subprocess
import sys
import threading
import time
import traceback
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Callable, Iterator

# 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
try:
    # fcntl 是 Python 的标准库内置模块，不属于任何第三方包，无需额外安装；依赖在本区域集中引入；运行时模块优先使用标准库，便于复制到任务容器执行。
    import fcntl
# 捕获 ImportError，在此执行对应的处理策略。
except ImportError:
    # fcntl：文件锁模块；不支持该模块的平台使用空值作为兼容标记；此处设为 空值 None。
    fcntl = None  # type: ignore[assignment]

# 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
try:                                   # imported as freehand.runtime.agent
    # 依赖在本区域集中引入；运行时模块优先使用标准库，便于复制到任务容器执行。
    from . import auth as _auth
    from . import providers as _providers
    from . import compaction as _compaction
    from . import progress as _progress
    from . import shellenv as _shellenv
    from . import calltrace as _trace
    from . import imagefiles as _images
# 捕获 ImportError，在此执行对应的处理策略。
except ImportError:                    # run as a script (container mode): its own directory holds the siblings
    # sys.path.insert：执行插入，传入 0, 转换成文本（Path(__file__).resolve().parent）。
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    # 依赖在本区域集中引入；运行时模块优先使用标准库，便于复制到任务容器执行。
    import auth as _auth  # noqa: E402
    import providers as _providers  # noqa: E402
    import compaction as _compaction  # noqa: E402
    import progress as _progress  # noqa: E402
    import shellenv as _shellenv  # noqa: E402
    import calltrace as _trace  # noqa: E402
    import imagefiles as _images  # noqa: E402
# Re-exported: the stream helpers live with the providers.
# StreamFailure：StreamFailure；此处设为 _providers.StreamFailure。
# StreamInterrupted：StreamInterrupted；此处设为 _providers.StreamInterrupted。
StreamFailure, StreamInterrupted = _providers.StreamFailure, _providers.StreamInterrupted
# iter_sse：itersse；此处设为 _providers.iter_sse。
# read_stream：读取流式数据；此处设为 _providers.read_stream。
iter_sse, read_stream = _providers.iter_sse, _providers.read_stream
# image_mime：图片媒体类型；此处设为 _providers.image_mime。
image_mime = _providers.image_mime

# VERSION：版本常量，集中定义以保持各处使用一致；此处设为 文本 '0.1.5'。
VERSION = "0.1.5"
# H：h常量，集中定义以保持各处使用一致；此处设为 构造路径对象（从 os.environ 读取键 文本 'FREEHAND_SESSION'，缺失时用 文本 …）。
H = Path(os.environ.get("FREEHAND_SESSION", "/freehand"))
# RUNTIME_DIR：runtime目录常量，集中定义以保持各处使用一致；此处设为 Path(__file__).resolve().parent。
RUNTIME_DIR = Path(__file__).resolve().parent
# RETRY_DELAY_S：重试delays常量，集中定义以保持各处使用一致；此处设为 0.2。
RETRY_DELAY_S = 0.2
# CONNECTION_RETRY_DELAY_S：连接重试delays常量，集中定义以保持各处使用一致；此处设为 5.0。
CONNECTION_RETRY_DELAY_S = 5.0
# NETWORK_ERRORS：networkerrors常量，集中定义以保持各处使用一致；此处设为 包含 5 项的元组。
NETWORK_ERRORS = (urllib.error.URLError, TimeoutError, ConnectionError, http.client.HTTPException, OSError)
# Error codes that retrying cannot fix (Sign in with ChatGPT errors-and-recovery, plus API quota exhaustion).
# NON_RETRYABLE_CODES：nonretryablecodes常量，集中定义以保持各处使用一致；此处设为 包含 18 项的集合。
NON_RETRYABLE_CODES = {
    "subscription_sharing_usage_limit_exceeded", "subscription_sharing_user_not_eligible",
    "subscription_sharing_unsupported_capability", "subscription_sharing_route_not_supported",
    "subscription_sharing_invalid_user", "chatpass_v2_scope_not_authorized",
    "chatpass_v2_invalid_authorization_context", "insufficient_quota",
    "quota_exceeded", "usage_limit_reached", "billing_hard_limit_reached", "invalid_api_key",
    "authentication_error", "permission_error", "invalid_request_error", "context_length_exceeded",
    "model_not_found", "content_policy_violation",
}
# USAGE_LIMIT_CODE：用量上限代码常量，集中定义以保持各处使用一致；此处设为 文本 'subscription_sharing_usage_limit_excee…。
USAGE_LIMIT_CODE = "subscription_sharing_usage_limit_exceeded"

# _per_million：permillion；封装Agent 核心循环中的这一处理环节。
# 参数 inp：输入 token 数。
# 参数 cached：缓存读取结果或命中计数，具体结构由右侧来源确定。
# 参数 write：写入。
# 参数 out：逐步构建的输出。
def _per_million(inp: float, cached: float, write: float, out: float) -> dict[str, float]:
    # 将 按字段组织的字典 返回给调用方；本函数到此结束。
    return {"input": inp / 1e6, "cached_input": cached / 1e6, "cache_write": write / 1e6, "output": out / 1e6}


# USD per token, the prices the model sees in its status line; unknown models show no cost rather than a wrong one.
# Official standard rates (developers.openai.com/api/docs/pricing, read 2026-10-11): input, cached input, cache write,
# output. A request with more than LONG_CONTEXT_ABOVE input tokens is billed entirely at its "long" rates.
# Benchmark runs pin flat gpt-6-astra rates instead (integrations/harbor.py). Prices change: pricing_per_token
# in a session's config.json overrides this table.
# LONG_CONTEXT_ABOVE：完整上下文above常量，集中定义以保持各处使用一致；此处设为 272000。
LONG_CONTEXT_ABOVE = 272_000
# PRICING：pricing常量，集中定义以保持各处使用一致；此处设为 按字段组织的字典。
PRICING: dict[str, dict[str, Any]] = {
    "gpt-6.2-astra": {**_per_million(8, 0.40, 10, 40), "long": _per_million(16, 0.80, 20, 60)},
    "gpt-6.2-sol": {**_per_million(2, 0.10, 2.50, 10), "long": _per_million(4, 0.20, 5, 15)},
    "gpt-6.1-sol": {**_per_million(2, 0.10, 2.50, 10), "long": _per_million(4, 0.20, 5, 15)},
    "gpt-6.1-terra": {**_per_million(1, 0.05, 1.25, 5), "long": _per_million(2, 0.10, 2.50, 7.50)},
    "gpt-6-astra": {**_per_million(10, 1, 12.50, 50), "long": _per_million(20, 2, 25, 75)},
    "gpt-6-sol": {**_per_million(2, 0.20, 2.50, 10), "long": _per_million(4, 0.40, 5, 15)},
    "gpt-6-luna": {**_per_million(0.10, 0.01, 0.125, 0.50), "long": _per_million(0.20, 0.02, 0.25, 0.75)},
    "gpt-5.6-sol": {**_per_million(4, 0.40, 5, 20), "long": _per_million(8, 0.80, 10, 30)},   # promotional price
    "gpt-5.6-terra": {**_per_million(2, 0.20, 2.50, 12), "long": _per_million(4, 0.40, 5, 18)},
    "gpt-5.6-luna": {**_per_million(0.20, 0.02, 0.25, 1.20), "long": _per_million(0.40, 0.04, 0.50, 1.80)},
    # Anthropic list prices (read 2026-10-06): input, cache read, 5-minute cache write, output.
    "claude-fable-5-2": _per_million(8, 0.20, 10, 40),
    "claude-fable-5-1": _per_million(10, 0.25, 12.50, 50),
    "claude-fable-5": _per_million(10, 1, 12.50, 50),
    "claude-opus-5-5": _per_million(4, 0.20, 5, 20),
    "claude-opus-5": _per_million(5, 0.50, 6.25, 25),
    "claude-opus-4-8": _per_million(5, 0.50, 6.25, 25),
    "claude-opus-4-7": _per_million(5, 0.50, 6.25, 25),
    "claude-opus-4-6": _per_million(5, 0.50, 6.25, 25),
    "claude-sonnet-4-6": _per_million(3, 0.30, 3.75, 15),
    "claude-sonnet-5-5": _per_million(2, 0.20, 2.50, 10),
    "claude-sonnet-5": _per_million(2, 0.20, 2.50, 10),
    "claude-haiku-5-5": {**_per_million(0.10, 0.01, 0.125, 0.50), "long": _per_million(0.50, 0.05, 0.625, 2.50),
                         "long_above": 100_000},
    "claude-haiku-4-5": _per_million(1, 0.10, 1.25, 5),
    "claude-sonnet-4-5": _per_million(3, 0.30, 3.75, 15),
    "claude-opus-4-5": _per_million(5, 0.50, 6.25, 25),
    # Google Gemini, DeepSeek, Moonshot/Kimi, Z.ai/GLM, MiniMax, xAI: input, cache read, cache write, output.
    "gemini-4-neon": _per_million(3.00, 0.15, 3.00, 15.00),
    "gemini-4-hydrogen": _per_million(1.50, 0.075, 1.50, 7.50),
    "gemini-4-carbon": _per_million(2.00, 0.10, 2.00, 10.00),
    "gemini-4-argon": _per_million(2.00, 0.10, 2.00, 10.00),
    "gemini-2.5-pro": {**_per_million(1.25, 0.125, 1.25, 10), "long": _per_million(2.50, 0.25, 2.50, 15),
                       "long_above": 200_000},
    "gemini-2.5-flash": _per_million(0.30, 0.03, 0.30, 2.50),
    "gemini-2.5-flash-lite": _per_million(0.10, 0.01, 0.10, 0.40),
    "deepseek-v4-pro": _per_million(0.66, 0.022, 0.66, 1.98),
    "deepseek-v4.1-flash": _per_million(0.15, 0.003, 0.15, 0.60),
    "deepseek-v4-flash": _per_million(0.15, 0.003, 0.15, 0.60),
    "deepseek-chat": _per_million(0.28, 0.028, 0.28, 0.42),
    "deepseek-reasoner": _per_million(0.28, 0.028, 0.28, 0.42),
    "kimi-k3.1-pro": _per_million(2.00, 0.20, 2.00, 10.00),
    "kimi-k3": _per_million(2.00, 0.20, 3.00, 10.00),
    "kimi-k2.7-code": _per_million(0.60, 0.10, 0.60, 3.50),
    "kimi-k2.6": _per_million(0.60, 0.10, 0.60, 3.00),
    "qwen3.8-max": _per_million(2.00, 0.25, 2.50, 6.00),
    "qwen3.8-flash": _per_million(0.15, 0.016, 0.20, 0.47),
    "glm-5.3": _per_million(1.40, 0.26, 1.40, 4.40),
    "glm-5": _per_million(1.00, 0.20, 1.00, 3.20),
    "glm-4.7": _per_million(0.60, 0.11, 0.60, 2.20),
    "minimax-m3": {**_per_million(0.30, 0.06, 0.30, 1.20), "long": _per_million(0.60, 0.12, 0.60, 2.40),
                   "long_above": 512_000},
    "minimax-m3.1-flash": _per_million(0.15, 0.015, 0.15, 0.60),
    "mistral-large-4": _per_million(0.70, 0.07, 0.70, 2.10),
    "gpt-oss-120b": _per_million(0.15, 0.075, 0.15, 0.60),
    "grok-4.7": {**_per_million(2.00, 0.50, 2.00, 6.00), "long": _per_million(4.00, 1.00, 4.00, 12.00),
                 "long_above": 200_000},
    "grok-4": _per_million(3.00, 0.75, 3.00, 15.00),
}


# cached_pricing：已缓存pricing；封装Agent 核心循环中的这一处理环节。
# 参数 model：模型标识。
def cached_pricing(model: str) -> dict[str, Any] | None:
    """Per-token pricing from models.json (populated by `freehand models --sync`), when not in PRICING."""
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # data：本次读写的数据；此处设为 解析 JSON 文本：json（读取 UTF-8 等指定编码的文本：_auth.home() / 'models.json'）。
        data = json.loads((_auth.home() / "models.json").read_text(encoding="utf-8"))
        # models：模型列表；此处设为 按 调用 isinstance（data, dict） 得到的结果 选择两个候选值之一。
        models = data.get("models") if isinstance(data, dict) else None
        # 分支条件：调用 isinstance（models, dict） 得到的结果 不成立。
        if not isinstance(models, dict):
            # 将 空值 None 返回给调用方；本函数到此结束。
            return None
        # bm：bm；此处设为 调用 base_model（model） 得到的结果。
        bm = base_model(model)
        # 遍历 包含 3 项的元组；逐项处理以保留条目之间的对应关系。
        # 循环变量 key：查找键。
        for key in (model, bm, bm.lower()):
            # entry：当前记录；此处设为 从 models 读取键 key，缺失时得到 None。
            entry = models.get(key)
            # 分支条件：调用 isinstance（entry, dict） 得到的结果 且 调用 isinstance（从 entry 读取键 'pricing'，缺失时得到 None, dict） 得到的结果。
            if isinstance(entry, dict) and isinstance(entry.get("pricing"), dict):
                # 将 entry 中 文本 'pricing' 对应的部分 返回给调用方；本函数到此结束。
                return entry["pricing"]
    # 捕获 (OSError, ValueError)，在此执行对应的处理策略。
    except (OSError, ValueError):
        # 此分支不追加操作；是否继续或结束由外层流程决定。
        pass
    # 将 空值 None 返回给调用方；本函数到此结束。
    return None


# base_model：基础模型；封装Agent 核心循环中的这一处理环节。
# 参数 model：模型标识。
def base_model(model: Any) -> str:
    """The model's own name without a gateway or provider prefix, for the built-in tables: gw-gpt-6-astra ->
    gpt-6-astra, deepseek/deepseek-reasoner -> deepseek-reasoner, my-gateway-claude-opus-5-5 -> claude-opus-5-5."""
    # name：当前名称；此处设为 按分隔符拆分文本：str(model or '')（文本 '@', 1） 中 0 对应的部分。
    name = str(model or "").split("@", 1)[0]
    # slug：规范化名称；此处设为 按分隔符拆分文本：name.rsplit('/', 1)[-1]（文本 ':', 1） 中 0 对应的部分。
    slug = name.rsplit("/", 1)[-1].split(":", 1)[0]
    # low：low；此处设为 转成小写便于比较：slug。
    low = slug.lower()
    # 分支条件：low 属于 PRICING。
    if low in PRICING:
        # 将 low 返回给调用方；本函数到此结束。
        return low
    # 遍历 包含 8 项的元组；逐项处理以保留条目之间的对应关系。
    # 循环变量 fam：fam。
    for fam in ("claude-", "gemini-", "deepseek-", "kimi-", "qwen", "glm-", "minimax-", "grok-"):
        # i：当前遍历位置；此处设为 调用 low.find（fam） 得到的结果。
        i = low.find(fam)
        # 分支条件：i 不小于 0。
        if i >= 0:
            # 将 low 中 i: 对应的部分 返回给调用方；本函数到此结束。
            return low[i:]
    # 将 调用 max（遍历并筛选后生成 k） 得到的结果 返回给调用方；本函数到此结束。
    # 推导式变量 k：从 PRICING 逐项取得；仅在本推导式中使用。
    return max((k for k in PRICING if low.endswith("-" + k)), key=len, default=slug)

# DEFAULT_CONFIG：默认配置常量，集中定义以保持各处使用一致；此处设为 按字段组织的字典。
DEFAULT_CONFIG: dict[str, Any] = {
    "model": "gpt-6-astra",
    "api_base": "https://api.openai.com/v1",
    "provider": "openai-responses",
    "api_key_env": "OPENAI_API_KEY",
    "auth": "auto",
    "stream": True,
    "prompt_cache_key": True,
    "reasoning_effort": "high",
    "reasoning_summary": None,
    "service_tier": None,
    "progress_updates": False,
    "max_output_tokens": None,
    "parallel_tool_calls": True,
    "keep_reasoning_items": True,
    "compaction": dict(_compaction.DEFAULTS),
    "workdir": "/app",
    "bash_timeout_s": 120,
    "cache_keepalive_s": 240,
    "cache_keepalive_max": None,
    "tool_output_max_chars": 40000,
    "image_max_bytes": 4000000,
    "status_line": True,
    "max_turns": 1000,
    "max_cost_usd": None,
    "pricing_per_token": None,
    "context_window": None,
    "shell_environment_policy": None,
    "send_reasoning": "auto",
    "request_extra": None,
    "accounts": None,
    "retry_budget_s": None,
    "request_max_retries": 4,
    "stream_max_retries": 5,
    "unbounded_connection_retries": True,
    "stream_idle_timeout_ms": 300000,
    "_doc": {
        "model": "logical model name sent to the API (the proxy at api_base maps it to deployments)",
        "api_base": "OpenAI-compatible Responses API base URL including the version; POST {api_base}/responses",
        "provider": "openai-responses | anthropic | openai-chat: the API, and the native format of transcript.json",
        "api_key_env": "environment variable holding the API key; unset = no key (e.g. behind a proxy)",
        "auth": "auto | chatgpt | api_key | google | none: auto uses the ChatGPT sign-in (`freehand login`) when there "
                "is one, otherwise the API key from api_key_env, otherwise no Authorization header; google sends an "
                "access token from the Google Cloud sign-in (Vertex AI)",
        "stream": "stream responses as server-sent events; always on with a ChatGPT sign-in, which requires it",
        "prompt_cache_key": "send the session ID as prompt_cache_key and as the session_id header, so the provider routes "
                            "every turn of the session to the same prompt cache",
        "reasoning_effort": "low | medium | high: reasoning effort of every model call",
        "reasoning_summary": "auto | concise | detailed: ask for reasoning summaries to show the person; null = none",
        "service_tier": "openai-responses: processing tier sent unchanged, e.g. priority; null = omit the field",
        "progress_updates": "progress instructions and bounded silence reminders; interactive sessions default to true",
        "max_output_tokens": "cap on output tokens per model call; null = no cap",
        "parallel_tool_calls": "whether the model may emit several tool calls in one turn (they run in order)",
        "keep_reasoning_items": "keep encrypted reasoning items in the transcript (continuity of reasoning across turns)",
        "workdir": "cwd of bash and the base for relative paths",
        "bash_timeout_s": "default seconds before a bash command is killed (bash may pass timeout_s per call)",
        "cache_keepalive_s": "anthropic: while a command runs, refresh the prompt cache this many seconds after the "
                             "last request began, so that a wait longer than the cache's five-minute lifetime does "
                             "not make the next call write the whole context again; null or 0 = never",
        "cache_keepalive_max": "most refreshes during one command; null = as many as cost less than writing the "
                               "context again at the model's prices",
        "tool_output_max_chars": "a tool result longer than this is truncated in the middle in the transcript; "
                                 "the full text is saved under log/outputs/",
        "image_max_bytes": "largest image file attached from the person's message (pasted, dropped or named)",
        "status_line": "append a one-line status (turn, context size, tokens, cost, elapsed) after every turn",
        "max_turns": "maximum loop iterations per run or user message; null = unlimited",
        "max_cost_usd": "the loop stops when the accumulated cost exceeds this; null = unlimited",
        "pricing_per_token": "USD per token used for the cost shown to you: input, cached_input, output and optionally "
                             "cache_write (default: the input rate); null = the built-in price of the model (a gateway "
                             "prefix such as gw- is ignored), or no cost shown when the model is unknown",
        "context_window": "the model's context window in tokens, shown to you in the status line; null = not shown",
        "shell_environment_policy": "Subprocess env filter: inherit (all|core|none), "
                                    "ignore_default_excludes, exclude, include_only, set",
        "send_reasoning": "openai-chat: auto | true | false: send earlier reasoning back where the model expects it",
        "request_extra": "openai-chat: extra request fields for the service, e.g. {\"reasoning\": {\"effort\": \"high\"}}",
        "retry_budget_s": "optional cap on accumulated retry waits per model call, excluding request time; "
                          "null = use retry counts and keep waiting for a lost network",
        "request_max_retries": "HTTP request retries (0-100, default 4)",
        "stream_max_retries": "stream reconnection retries per transport (0-100, default 5)",
        "unbounded_connection_retries": "keep waiting for failed remote connections until cancelled",
        "stream_idle_timeout_ms": "milliseconds without response data before reconnecting (default 300000)",
        "accounts": "gateway prefix -> one account behind it, e.g. {\"gw-\": \"team-a\"}: gw-gpt-6-astra is "
                    "requested as gw/gpt-6-astra@team-a (LiteLLM deployment names); null = the gateway picks",
    },
}

# tool_specs：工具协议定义；封装Agent 核心循环中的这一处理环节。
# 参数 user：用户。
def tool_specs(user: str = "root") -> list[dict[str, Any]]:
    """The one tool, bash. Its description names the account commands run as (root in most task containers)."""
    # specs：协议定义；此处设为 调用 _tool_specs（user） 得到的结果。
    specs = _tool_specs(user)
    # params：调用参数；此处设为 specs 中 0 对应的部分 中 文本 'parameters' 对应的部分。
    params = specs[0]["parameters"]
    # 更新 params['properties']['description']，写入 按字段组织的字典。
    params["properties"]["description"] = {
        "type": "string",
        "description": (
            "Required: a clear, concise description of what this command does, in active voice and in the "
            "person's language. Never use words like 'complex' or 'risk'; just describe what it does. "
            "Use plain words, not internal reasoning. Do not echo the command's text, flags or file paths: "
            "the person often reads this description without seeing the command. "
            "For simple commands (git, npm, standard CLI tools), keep it brief (about 5–10 English words, "
            "or similarly concise in the person's language): "
            "ls → 'List files in current directory'; git status → 'Show working tree status'; "
            "npm install → 'Install package dependencies'. "
            "For commands harder to parse at a glance (pipes, obscure flags, etc.), add enough context to "
            "clarify what they do: find . -name '*.tmp' -delete → 'Find and delete temporary files recursively'; "
            "git reset --hard origin/main → 'Discard all local changes and match remote main'; "
            "curl -s url | jq '.data[]' → 'Fetch JSON from URL and extract data array elements'."
        ),
    }
    # params['required'].append：追加到集合，留给后续步骤处理。
    params["required"].append("description")
    # 将 specs 返回给调用方；本函数到此结束。
    return specs


# _tool_specs：工具协议定义；封装Agent 核心循环中的这一处理环节。
# 参数 user：用户。
def _tool_specs(user: str) -> list[dict[str, Any]]:
    # 将 包含 1 项的列表 返回给调用方；本函数到此结束。
    return [
    {
        "type": "function",
        "name": "bash",
        "description": (
            f"Run a bash command (bash -lc) as {user} in the workdir from config.json. Returns combined stdout+stderr and the "
            "exit code; the process group is killed after timeout_s seconds (default from config.json). For a job that "
            "should keep running, start it detached and log to a file: nohup CMD > LOG 2>&1 &  then read LOG later."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "command": {"type": "string"},
                "timeout_s": {"type": "integer", "description": "seconds before the command is killed"},
            },
            "required": ["command"],
            "additionalProperties": False,
        },
    },
    ]


# TOOLS：工具常量，集中定义以保持各处使用一致；此处设为 调用 tool_specs（文本 'root'） 得到的结果。
TOOLS: list[dict[str, Any]] = tool_specs("root")


# ----------------------------------------------------------------------------------------------------------------- #
# now：当前时刻；封装Agent 核心循环中的这一处理环节。
def now() -> float:
    # 将 读取当前时间戳：time 返回给调用方；本函数到此结束。
    return time.time()


# sha：sha；封装Agent 核心循环中的这一处理环节。
# 参数 data：本次读写的数据。
def sha(data: bytes) -> str:
    # 将 把摘要转为可保存的十六进制文本：hashlib.sha256(data) 返回给调用方；本函数到此结束。
    return hashlib.sha256(data).hexdigest()


# read_json：读取JSON；封装Agent 核心循环中的这一处理环节。
# 参数 path：文件或资源路径。
# 参数 default：未配置时采用的默认值。
def read_json(path: Path, default: Any) -> Any:
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # 将 解析 JSON 文本：json（读取 UTF-8 等指定编码的文本：path） 返回给调用方；本函数到此结束。
        return json.loads(path.read_text(encoding="utf-8"))
    # 捕获 FileNotFoundError，在此执行对应的处理策略。
    except FileNotFoundError:
        # 将 default 返回给调用方；本函数到此结束。
        return default


# write_json：写入JSON；封装Agent 核心循环中的这一处理环节。
# 参数 path：文件或资源路径。
# 参数 data：本次读写的数据。
def write_json(path: Path, data: Any) -> bytes:
    # raw：尚未解析或规范化的原始输入；此处设为 把文本编码为字节：json.dumps(data, indent=1, ensure_ascii=False) + '\n'（文本 'utf-8'）。
    raw = (json.dumps(data, indent=1, ensure_ascii=False) + "\n").encode("utf-8")
    # tmp：临时文件先写：为了让单个 JSON 文件的更新尽量完整
    tmp = path.with_suffix(path.suffix + ".tmp")
    # tmp.write_bytes：将原始字节保存到磁盘。
    tmp.write_bytes(raw)
    # os.replace：执行替换，传入 tmp, path。
    os.replace(tmp, path)
    # 将 raw 返回给调用方；本函数到此结束。
    return raw


# src_hash：来源hash；封装Agent 核心循环中的这一处理环节。
# 参数 src：来源。
def src_hash(src: Path) -> str:
    # h：会话根目录或当前句柄；此处设为 计算内容指纹，用于比较内容是否变化：hashlib。
    h = hashlib.sha256()
    # 遍历 排序后生成新列表（调用 src.rglob（文本 '*'） 得到的结果）；逐项处理以保留条目之间的对应关系。
    # 循环变量 p：当前路径或处理对象。
    for p in sorted(src.rglob("*")):
        # 分支条件：检查是否为普通文件：p 且 文本 '__pycache__' 不属于 p.parts。
        if p.is_file() and "__pycache__" not in p.parts:
            # h.update：合并新字段或新成员。
            h.update(str(p.relative_to(src)).encode())
            # h.update：合并新字段或新成员。
            h.update(p.read_bytes())
    # 将 把摘要转为可保存的十六进制文本：h 返回给调用方；本函数到此结束。
    return h.hexdigest()


# image_part：图片片段；封装Agent 核心循环中的这一处理环节。
# 参数 data：本次读写的数据。
def image_part(data: bytes) -> dict[str, Any] | None:
    """An input_image part for *data*, or None when it is not a png/jpeg/gif/webp image."""
    # mime：内容的媒体类型；此处设为 调用 image_mime（data） 得到的结果。
    mime = image_mime(data)
    # 分支条件：mime 不成立。
    if not mime:
        # 将 空值 None 返回给调用方；本函数到此结束。
        return None
    # 将 按字段组织的字典 返回给调用方；本函数到此结束。
    return {"type": "input_image", "image_url": f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}",
            "detail": "auto"}


# REQUIRED_ARGS：必需参数常量，集中定义以保持各处使用一致；此处设为 按字段组织的字典。
REQUIRED_ARGS = {"bash": ("command",)}
# NO_RESULT：no结果常量，集中定义以保持各处使用一致；此处设为 文本 '[harness] this tool call has no result…。
NO_RESULT = "[harness] this tool call has no result: the agent process stopped before it returned"
# The APIs' answers to a tool call without a result (Messages, Responses, Chat Completions).
# UNPAIRED：未配对常量，集中定义以保持各处使用一致；此处设为 调用 re.compile（文本 '`tool_use` ids were found without `too…, re…） 得到的结果。
UNPAIRED = re.compile(r"`tool_use` ids were found without `tool_result` blocks|No tool output found for function call|"
                      r"must be followed by tool messages responding to each|number of function response parts|"
                      r"not the same number of function calls and responses", re.I)


# invalid_arguments：无效调用参数；封装Agent 核心循环中的这一处理环节。
# 参数 name：当前名称。
# 参数 args：解析后的参数。
def invalid_arguments(name: str | None, args: Any) -> str | None:
    """Why a tool call cannot run as given, or None. Streamed tool inputs can arrive truncated or mistyped."""
    # 分支条件：调用 isinstance（args, dict） 得到的结果 不成立。
    if not isinstance(args, dict):
        # 将 按变量插值得到的文本 返回给调用方；本函数到此结束。
        return f"{name}: arguments must be a JSON object; nothing was run"
    # missing：缺失项；此处设为 遍历并筛选后生成 k。
    # 推导式变量 k：从 REQUIRED_ARGS.get(str(name), ()) 逐项取得；仅在本推导式中使用。
    missing = [k for k in REQUIRED_ARGS.get(str(name), ()) if not isinstance(args.get(k), str)]
    # 分支条件：missing。
    if missing:
        # 将 按变量插值得到的文本 返回给调用方；本函数到此结束。
        return f"{name}: missing or invalid argument(s) {', '.join(missing)}; nothing was run. Received: {json.dumps(args)[:500]}"
    # t：当前文本片段或时间值；此处设为 按 name 等于 文本 'bash' 选择两个候选值之一。
    t = args.get("timeout_s") if name == "bash" else None
    # 分支条件：t 不是同一对象 空值 None 且 isinstance(t, (int, float)) 或 （isinstance(t, str) and t.strip().isdigit()） 不成立。
    if t is not None and not (isinstance(t, (int, float)) or (isinstance(t, str) and t.strip().isdigit())):
        # 将 文本 'bash: timeout_s must be a number of se… 返回给调用方；本函数到此结束。
        return "bash: timeout_s must be a number of seconds; nothing was run"
    # 将 空值 None 返回给调用方；本函数到此结束。
    return None


# IMAGE_TOKENS_EST：图片token估算常量，集中定义以保持各处使用一致；此处设为 1500。
IMAGE_TOKENS_EST = 1500                # a rough per-image figure for the display's estimate (not billed, not sent)


# text_size(value) 会递归遍历传入的整份数据（通常是编辑前或编辑后的历史），返回两个数：
# 1. 去掉图片数据后，JSON 序列化结果的字符数 
# 2. 图片数量内部的 strip() 遇到类型为 "input_image"、"image" 或 "image_url" 的字典时，会把它替换成只保留 type 的小字典，并把图片计数一。其他内容（包括普通文本和文本里的图片说明）都会保留。
# 所以它不会挑出“当轮文本”来返回；它是在估算历史文本大小时排除庞大的图片数据，再单独统计图片数量。
def text_size(value: Any) -> tuple[int, int]:
    """(JSON characters without image data, number of images) of transcript items. An image is hundreds of KB of
    base64 but only a thousand or two tokens, so a context estimate scaled by bytes must leave images out."""
    # images：随消息携带的图片；此处设为 0。
    images = 0

    # 例如：{"type": "image_url", "image_url": "http://abc.img"} 会被替换成：{"type": "image_url"} 同时图片计数加一。链接因此不计入文本字符数，后续估算会按“剩余文本大小 + 图片数量”来算。
    def strip(v: Any) -> Any:
        # 声明 images 使用外层已有绑定，赋值将更新共享状态。
        nonlocal images
        if isinstance(v, dict):
            # 分支条件：从 v 读取键 文本 'type'，缺失时得到 None 属于 包含 3 项的元组。
            if v.get("type") in ("input_image", "image", "image_url"):
                # 更新 images：images += 1；在原有值上应用本次变化。
                images += 1
                # 将 按字段组织的字典 返回给调用方；本函数到此结束。
                return {"type": v.get("type")}
            # 将 遍历并筛选后生成 strip(x) 返回给调用方；本函数到此结束。
            # 推导式变量 k：从 v.items() 逐项取得；仅在本推导式中使用。
            # 推导式变量 x：从 v.items() 逐项取得；仅在本推导式中使用。
            return {k: strip(x) for k, x in v.items()}
        # 分支条件：调用 isinstance（v, list） 得到的结果。
        if isinstance(v, list):
            # 将 遍历并筛选后生成 strip(x) 返回给调用方；本函数到此结束。
            # 推导式变量 x：从 v 逐项取得；仅在本推导式中使用。
            return [strip(x) for x in v]
        # 将 v 返回给调用方；本函数到此结束。
        return v

    # 将 包含 2 项的元组 返回给调用方；本函数到此结束。json.dumps(对象)：把 Python 对象编码成 JSON 字符串
    return len(json.dumps(strip(value), ensure_ascii=False)), images


# estimate_tokens：估算token；封装Agent 核心循环中的这一处理环节。
# 短时间内可能会叠加，但不会一直累积。如果下一次模型请求还没发生，历史又被编辑了一次，t0 会采用上一次的 context_est，所以前一次估算的误差可能带到这次估算里。代码注释也提到了“两次编辑发生在下一次请求之前”的情况。
# 下一次模型请求返回后，程序会用返回的上下文用量（若可用）或请求输入量更新 last_context_tokens，并把 context_est 清空。后续估算就从这个新基准开始。因此这是临时的近似误差，主要影响编辑后显示的上下文估算；它不是计费数字，也不会无限累积。
def estimate_tokens(t0: int, before: list[Any], after: list[Any]) -> tuple[int | None, int, int]:
    """The context after an edit, from the context before it (*t0* tokens): text scaled by its size, images counted.
    Returns (estimate, images before, images after)."""
    # b：变更前剔除图片后的字节数
    # bi：变更前图片数
    # a：变更后剔除图片后的字节数
    # ai：变更后图片数
    (b, bi), (a, ai) = text_size(before), text_size(after)
    if not t0 or not b:
        # bi和ai是会话前后图片数量，None是估算的token数量
        return None, bi, ai
    # t0 是编辑前整份上下文的 token 数估计，其中包括图片的估算成本。a 和 b 则不是 token 数，而是编辑后、编辑前历史的文本字符数（text_size() 已经把图片数据剔除）。
    text = max(t0 - bi * IMAGE_TOKENS_EST, 0)
    # 所以不能直接用 a 当作后续 token 数：它的单位是字符，不是 token。这里用 a / b 粗略估算文本长度变化比例
    # 过程是：1. 从编辑前总 token 数 t0 中减去旧图片的估算成本，得到编辑前文本 token 数 text。2. 用 a / b 按文本字符数的变化比例，估算编辑后的文本 token 数。3. 再加上新历史中图片数量 ai 对应的估算成本。
    # 例如文本字符数减半，就把文本 token 估算值也约减半。这里是给界面和上下文管理用的粗略估算；真实请求用量之后可以校准它。
    return round(text * a / b + ai * IMAGE_TOKENS_EST), bi, ai


# IMAGE_TYPES：图片types常量，集中定义以保持各处使用一致；此处设为 包含 3 项的元组。
IMAGE_TYPES = ("input_image", "image", "image_url")     # Responses, Messages, Chat Completions
# TEXT_TYPES：文本types常量，集中定义以保持各处使用一致；此处设为 包含 4 项的元组。
TEXT_TYPES = (None, "text", "input_text", "output_text")
# VIEW_LABEL_CHARS：view标签字符常量，集中定义以保持各处使用一致；此处设为 400。
VIEW_LABEL_CHARS = 400                 # text a model may add beside the images it views ("[screenshot of ...]")


# image_payload：图片载荷；封装Agent 核心循环中的这一处理环节。
# 参数 part：当前内容片段。
def image_payload(part: dict[str, Any]) -> str:
    """An image part's data (a data: URL, base64, or a URL), whichever of the three formats it is in."""
    # 分支条件：从 part 读取键 文本 'type'，缺失时得到 None 等于 文本 'image'。
    if part.get("type") == "image":
        # src：来源；此处设为 从 part 读取键 文本 'source'，缺失时得到 None 或 空字典。
        src = part.get("source") or {}
        # 将 转换成文本（从 src 读取键 'data'，缺失时得到 None 或 从 src 读取键 'url'，缺…） 返回给调用方；本函数到此结束。
        return str(src.get("data") or src.get("url") or "")
    # url：目标 URL；此处设为 从 part 读取键 文本 'image_url'，缺失时得到 None。
    url = part.get("image_url")
    # 将 转换成文本（按 isinstance(url, dict) 选择两个候选值之一 或 文本 ''） 返回给调用方；本函数到此结束。
    return str((url.get("url") if isinstance(url, dict) else url) or "")


# image_size：图片大小；封装Agent 核心循环中的这一处理环节。
# 参数 payload：传输或事件载荷。
def image_size(payload: str) -> dict[str, int]:
    """{"kb": size, "w": width, "h": height} of a base64 image (width and height when the header gives them)."""
    # b64：b64；此处设为 按 调用 payload.startswith（文本 'data:'） 得到的结果 选择两个候选值之一。
    b64 = payload.split("base64,", 1)[1] if payload.startswith("data:") else payload
    # out：逐步构建的输出；此处设为 按字段组织的字典。
    out = {"kb": len(b64) * 3 // 4 // 1024}
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # head：保留的头部；此处设为 调用 base64.b64decode（由 b64[:87384] + '=' * (-len(b64[:87384]) % 4) 计…） 得到的结果。
        head = base64.b64decode(b64[:87_384] + "=" * (-len(b64[:87_384]) % 4))
    # 捕获 ValueError，在此执行对应的处理策略。
    except ValueError:
        # 将 out 返回给调用方；本函数到此结束。
        return out
    # 分支条件：head 中 :8 对应的部分 等于 b'\x89PNG\r\n\x1a\n' 且 计算长度（head） 不小于 24。
    if head[:8] == b"\x89PNG\r\n\x1a\n" and len(head) >= 24:
        # 更新 (out['w'], out['h'])，写入 包含 2 项的元组。
        out["w"], out["h"] = int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")
    # 分支条件：head 中 :6 对应的部分 属于 包含 2 项的元组。
    elif head[:6] in (b"GIF87a", b"GIF89a"):
        # 更新 (out['w'], out['h'])，写入 包含 2 项的元组。
        out["w"], out["h"] = int.from_bytes(head[6:8], "little"), int.from_bytes(head[8:10], "little")
    # 分支条件：head 中 :3 对应的部分 等于 b'\xff\xd8\xff'。
    elif head[:3] == b"\xff\xd8\xff":
        # i：当前遍历位置；此处设为 2。
        i = 2
        # 循环条件：由 i + 9 计算得到的值 小于 计算长度（head） 且 head 中 i 对应的部分 等于 255；退出由条件变化、break 或返回控制。
        while i + 9 < len(head) and head[i] == 0xFF:
            # marker：标记；此处设为 head 中 由 i + 1 计算得到的值 对应的部分。
            # length：长度；此处设为 调用 int.from_bytes（head 中 i + 2:i + 4 对应的部分, 文本 'big'） 得到的结果。
            marker, length = head[i + 1], int.from_bytes(head[i + 2:i + 4], "big")
            # 分支条件：192 不大于 marker，且 不大于 207 且 marker 不属于 包含 3 项的元组。
            if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
                # 更新 (out['h'], out['w'])，写入 包含 2 项的元组。
                out["h"], out["w"] = int.from_bytes(head[i + 5:i + 7], "big"), int.from_bytes(head[i + 7:i + 9], "big")
                # 结束当前循环，转到循环后面的处理。
                break
            # 更新 i：i += 2 + length；在原有值上应用本次变化。
            i += 2 + length
    # 将 out 返回给调用方；本函数到此结束。
    return out


# _edit_tokens：编辑token；封装Agent 核心循环中的这一处理环节。
# 参数 value：当前待处理的值。
# 参数 out：逐步构建的输出。
def _edit_tokens(value: Any, out: list[tuple[str, str]]) -> None:
    """A transcript flattened for comparing two versions of it: ("t", text), ("i", image data), ("u", a user
    message's own fields) and ("o", anything else's own fields). A string content and a list of one text block are
    the same text, so turning one into the other is not a change."""
    # 分支条件：调用 isinstance（value, str） 得到的结果。
    if isinstance(value, str):
        # out.append：追加到集合，留给后续步骤处理。
        out.append(("t", value))
    # 分支条件：调用 isinstance（value, list） 得到的结果。
    elif isinstance(value, list):
        # 遍历 value；逐项处理以保留条目之间的对应关系。
        # 循环变量 v：遍历时对应的值。
        for v in value:
            # _edit_tokens：执行编辑token，传入 v, out。
            _edit_tokens(v, out)
    # 分支条件：调用 isinstance（value, dict） 得到的结果。
    elif isinstance(value, dict):
        # 分支条件：从 value 读取键 文本 'type'，缺失时得到 None 属于 IMAGE_TYPES。
        if value.get("type") in IMAGE_TYPES:
            # out.append：追加到集合，留给后续步骤处理。
            out.append(("i", image_payload(value)))
        # 分支条件：从 value 读取键 'type'，缺失时得到 None 属于 TEXT_TYPES 且 调用 isinstance（从 value 读取键 'text'，缺失时得到 None, str） 得到的…。
        elif value.get("type") in TEXT_TYPES and isinstance(value.get("text"), str) and "content" not in value:
            # out.append：追加到集合，留给后续步骤处理。
            out.append(("t", value["text"]))
        else:
            # own：自身；此处设为 遍历并筛选后生成 v。
            # 推导式变量 k：从 value.items() 逐项取得；仅在本推导式中使用。
            # 推导式变量 v：从 value.items() 逐项取得；仅在本推导式中使用。
            own = {k: v for k, v in value.items() if k != "content"}
            # out.append：追加到集合，留给后续步骤处理。
            out.append(("u" if own.get("role") == "user" and own.get("type") in (None, "message") else "o",
                        json.dumps(own, sort_keys=True, ensure_ascii=False)))
            # _edit_tokens：执行编辑token，传入 从 value 读取键 文本 'content'，缺失时得到 None, out。
            _edit_tokens(value.get("content"), out)
    # 分支条件：value 不是同一对象 空值 None。
    elif value is not None:
        # out.append：追加到集合，留给后续步骤处理。
        out.append(("o", json.dumps(value)))


# 用来判断：这次历史编辑是不是主要新增了图片，让模型在下一次请求中看到它们。
# 它会比较编辑前后的内容。若旧内容仍完整保留，只新增了图片（旁边可以有短文字说明），就返回这些新图片的大小等信息；调用处把结果写进日志和界面事件，方便显示“模型看到了图片”。
# 如果没有新增图片，或同时删改、重排了其他历史内容，它就返回 None，不把这次编辑描述成“看图”。而在“两轮之间”编辑时，调用方也跳过这个判断，因为图片要等下一轮请求才会发给模型。
def viewed_images(before: list[Any], after: list[Any]) -> list[dict[str, int]] | None:
    """When an edit only puts images into the transcript, the way the prompt tells the model to view one, the new
    images' sizes; None when it changed anything else. Short labels beside the images, a user message holding them,
    and images taken out at the same time (swapping a screenshot for a newer one) still count as viewing."""
    # a：第一个操作数或当前对象；此处设为 空列表。
    a: list[tuple[str, str]] = []
    # b：第二个操作数或当前对象；此处设为 空列表。
    b: list[tuple[str, str]] = []
    # _edit_tokens：执行编辑token，传入 before, a。
    _edit_tokens(before, a)
    # _edit_tokens：执行编辑token，传入 after, b。
    _edit_tokens(after, b)
    # had：had；此处设为 遍历并筛选后生成 d。
    # 推导式变量 k：从 a 逐项取得；仅在本推导式中使用。
    # 推导式变量 d：从 a 逐项取得；仅在本推导式中使用。
    had = {d for k, d in a if k == "i"}
    # added：新加入的内容；此处设为 遍历并筛选后生成 d。
    # 推导式变量 k：从 b 逐项取得；仅在本推导式中使用。
    # 推导式变量 d：从 b 逐项取得；仅在本推导式中使用。
    added = [d for k, d in b if k == "i" and d not in had]
    # 分支条件：added 不成立。
    if not added:
        # 将 空值 None 返回给调用方；本函数到此结束。
        return None
    # 更新 a, b，采用 包含 2 项的元组。
    # 推导式变量 t：从 a 逐项取得；仅在本推导式中使用。
    # 推导式变量 t：从 b 逐项取得；仅在本推导式中使用。
    a, b = [t for t in a if t[0] != "i"], [t for t in b if t[0] != "i"]
    # i：当前遍历位置；此处设为 0。
    # label：用于显示的简短标签；此处设为 0。
    i, label = 0, 0
    # 遍历 b；逐项处理以保留条目之间的对应关系。
    # 循环变量 t：当前文本片段或时间值。
    for t in b:
        # 分支条件：i 小于 计算长度（a） 且 t 等于 a 中 i 对应的部分。
        if i < len(a) and t == a[i]:
            # 更新 i：i += 1；在原有值上应用本次变化。
            i += 1
        # 分支条件：t 中 0 对应的部分 等于 文本 't'。
        elif t[0] == "t":
            # 更新 label：label += len(t[1])；在原有值上应用本次变化。
            label += len(t[1])
        # 分支条件：t 中 0 对应的部分 不等于 文本 'u'。
        elif t[0] != "u":
            # 将 空值 None 返回给调用方；本函数到此结束。
            return None
    # 分支条件：i 小于 计算长度（a） 或 label 大于 VIEW_LABEL_CHARS。
    if i < len(a) or label > VIEW_LABEL_CHARS:
        # 将 空值 None 返回给调用方；本函数到此结束。
        return None
    # 将 遍历并筛选后生成 image_size(d) 返回给调用方；本函数到此结束。
    # 推导式变量 d：从 added 逐项取得；仅在本推导式中使用。
    return [image_size(d) for d in added]


# strip_image_parts：剔除图片片段；封装Agent 核心循环中的这一处理环节。
# 参数 items：待处理条目列表。
def strip_image_parts(items: list[dict[str, Any]]) -> int:
    """Replace every input_image part in *items* with a short text stand-in. Returns how many were removed."""
    # removed：被移除的条目或数量；此处设为 0。
    removed = 0
    # 遍历 items；逐项处理以保留条目之间的对应关系。
    # 循环变量 it：当前条目或迭代器。
    for it in items:
        # content：消息或文件内容；此处设为 从 it 读取键 文本 'content'，缺失时得到 None。
        content = it.get("content")
        # 分支条件：调用 isinstance（content, list） 得到的结果 不成立。
        if not isinstance(content, list):
            # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
            continue
        # kept：保留下来的条目；此处设为 空列表。
        kept: list[dict[str, Any]] = []
        # 遍历 content；逐项处理以保留条目之间的对应关系。
        # 循环变量 part：当前内容片段。
        for part in content:
            # 分支条件：调用 isinstance（part, dict） 得到的结果 且 从 part 读取键 'type'，缺失时得到 None 等于 文本 'input_image'。
            if isinstance(part, dict) and part.get("type") == "input_image":
                # 更新 removed：removed += 1；在原有值上应用本次变化。
                removed += 1
                # kept.append：追加到集合，留给后续步骤处理。
                kept.append({"type": "input_text", "text": "[harness] an attached image was removed because the API "
                                                           "rejected it as invalid image data]"})
            else:
                # kept.append：追加到集合，留给后续步骤处理。
                kept.append(part)
        # 更新 it['content']，写入 kept。
        it["content"] = kept
    # 将 removed 返回给调用方；本函数到此结束。
    return removed


# strip_reasoning_items：剔除推理条目；封装Agent 核心循环中的这一处理环节。
# 参数 items：待处理条目列表。
def strip_reasoning_items(items: list[dict[str, Any]]) -> int:
    """Remove every reasoning item from *items* in place. Returns how many were removed."""
    # kept：保留下来的条目；此处设为 遍历并筛选后生成 it。
    # 推导式变量 it：从 items 逐项取得；仅在本推导式中使用。
    kept = [it for it in items if it.get("type") != "reasoning"]
    # removed：被移除的条目或数量；此处设为 由 len(items) - len(kept) 计算得到的值。
    removed = len(items) - len(kept)
    # 更新 items[:]，写入 kept。
    items[:] = kept
    # 将 removed 返回给调用方；本函数到此结束。
    return removed


# dev_message：dev消息；封装Agent 核心循环中的这一处理环节。
# 参数 text：当前文本。
def dev_message(text: str) -> dict[str, Any]:
    # 将 按字段组织的字典 返回给调用方；本函数到此结束。
    return {"type": "message", "role": "developer", "content": [{"type": "input_text", "text": text}]}


# user_message：用户消息；封装Agent 核心循环中的这一处理环节。
# 参数 parts：拆分后的内容片段。
def user_message(parts: list[dict[str, Any]]) -> dict[str, Any]:
    # 将 按字段组织的字典 返回给调用方；本函数到此结束。
    return {"type": "message", "role": "user", "content": parts}


# truncate_middle：截断中间；封装Agent 核心循环中的这一处理环节。
# 参数 text：当前文本。
# 参数 limit：本次操作上限。
# 参数 full_path：完整路径。
def truncate_middle(text: str, limit: int, full_path: str | None) -> str:
    # 分支条件：limit 不大于 0 或 计算长度（text） 不大于 limit。
    if limit <= 0 or len(text) <= limit:
        # 将 text 返回给调用方；本函数到此结束。
        return text
    # head：保留的头部；此处设为 由 limit // 2 计算得到的值。
    head = limit // 2
    # tail：保留的尾部；此处设为 由 limit - head 计算得到的值。
    tail = limit - head
    # removed：被移除的条目或数量；此处设为 由 len(text) - head - tail 计算得到的值。
    removed = len(text) - head - tail
    # where：目标位置；此处设为 按 full_path 选择两个候选值之一。
    where = f"; full output: {full_path}" if full_path else ""
    # 将 由 text[:head] + f'\n…[{removed} chars truncated{where}]…\n' + t… 计算得到的值 返回给调用方；本函数到此结束。
    return text[:head] + f"\n…[{removed} chars truncated{where}]…\n" + text[-tail:]


# ModelError：自定义异常类型：让调用方识别并单独处理ModelError这一类失败。
class ModelError(Exception):
    """An API call that failed for good. *status* 0: no answer at all (the connection, not the service)."""

    # __init__：初始化对象状态；把跨方法共享的数据保存在实例字段中。
    # 参数 status：操作状态。
    # 参数 body：请求、响应或文档正文。
    def __init__(self, status: int, body: str):
        # super().__init__：执行init，传入 按 status 选择两个候选值之一。
        super().__init__(f"HTTP {status}: {body[:2000]}" if status else body[:2000])
        # self.status：操作状态；此处设为 status。
        self.status = status
        # self.body：请求、响应或文档正文；此处设为 body。
        self.body = body
        # self.code：状态码、代码文本或错误代号；此处设为 调用 _auth.error_code（body） 得到的结果。
        self.code = _auth.error_code(body)
        # self.retried_s：retried，单位为秒；此处设为 0.0。
        self.retried_s = 0.0

    # rejects_transcript_edit：拒绝模型历史编辑；封装Agent 核心循环中的这一处理环节。
    def rejects_transcript_edit(self) -> bool:
        # 分支条件：self.status 等于 400。
        if self.status == 400:
            # 将 真值 True 返回给调用方；本函数到此结束。
            return True
        # 分支条件：self.status 等于 422。
        if self.status == 422:
            # Only content-schema diagnostics identify the edited history, not tool definitions or model settings.
            # message：消息文本或消息对象；此处设为 调用 error_detail（self.body） 得到的结果。
            message = error_detail(self.body)
            # 将 转换成真假值（搜索正则匹配：re（'\\b(?:messages|input)(?:\\[\\d+\\]|\…） 返回给调用方；本函数到此结束。
            return bool(re.search(r"\b(?:messages|input)(?:\[\d+\]|\.\d+)(?:\.content)?(?=\s|:|$)", message, re.I)
                        and re.search(r"\b(?:missing field|invalid type|unknown variant|unknown field)\b",
                                      message, re.I))
        # A gateway can accept the HTTP request and reject its tool history inside the stream.
        # 分支条件：self.status 不等于 200 或 self.code 不属于 包含 2 项的元组。
        if self.status != 200 or self.code not in ("validation_error", "invalid_request_error"):
            # 将 假值 False 返回给调用方；本函数到此结束。
            return False
        # 更新 message，采用 调用 error_detail（self.body） 得到的结果。
        message = error_detail(self.body)
        # 将 文本 'no tool call found for function call o… 属于 转成小写便于比较：message 或 转换成真假值（搜索正则匹配：UNPAIRED（messag…
        # 返回给调用方；本函数到此结束。
        return ("no tool call found for function call output" in message.lower()
                or bool(UNPAIRED.search(message)))


# image_input_error：图片输入错误；封装Agent 核心循环中的这一处理环节。
# 参数 body：请求、响应或文档正文。
def image_input_error(body: str) -> bool:
    """Some gateways report image validation as an HTTP 200 stream with an unknown error code."""
    # 将 转换成真假值（搜索正则匹配：re（文本 'input_image image_url normalizati…） 返回给调用方；本函数到此结束。
    return bool(re.search(r"input_image image_url normalization error|\binvalid_image(?:_[a-z]+)?\b|"
                          r"\binvalid image\b|\bimage data\b.*\b(?:invalid|valid image|decode)\b", body, re.I))


# _connection_problem：连接问题；封装Agent 核心循环中的这一处理环节。
# 参数 exc：捕获的异常，供此分支诊断和分类。
def _connection_problem(exc: BaseException | None) -> str:
    """What went wrong with a connection, in words rather than an exception's repr."""
    # 分支条件：调用 isinstance（exc, StreamInterrupted） 得到的结果。
    if isinstance(exc, StreamInterrupted):
        # 将 文本 'the connection was cut before the repl… 返回给调用方；本函数到此结束。
        return "the connection was cut before the reply was finished"
    # 分支条件：调用 isinstance（exc, _providers.StreamStalled） 得到的结果。
    if isinstance(exc, _providers.StreamStalled):
        # 将 按变量插值得到的文本 返回给调用方；本函数到此结束。
        return f"the service did not answer in time ({exc})"
    # 分支条件：调用 isinstance（exc, 包含 2 项的元组） 得到的结果。
    if isinstance(exc, (TimeoutError, socket.timeout)):
        # 将 文本 'the service did not answer in time' 返回给调用方；本函数到此结束。
        return "the service did not answer in time"
    # 分支条件：调用 isinstance（exc, urllib.error.URLError） 得到的结果。
    if isinstance(exc, urllib.error.URLError):
        # reason：状态或错误原因；此处设为 exc.reason。
        reason = exc.reason
        # 分支条件：调用 isinstance（reason, ConnectionRefusedError） 得到的结果。
        if isinstance(reason, ConnectionRefusedError):
            # 将 文本 'the connection was refused (is the ser… 返回给调用方；本函数到此结束。
            return "the connection was refused (is the service running at that address?)"
        # 分支条件：调用 isinstance（reason, socket.gaierror） 得到的结果。
        if isinstance(reason, socket.gaierror):
            # 将 文本 "the service's address could not be fou… 返回给调用方；本函数到此结束。
            return "the service's address could not be found (DNS); check the network or api_base"
        # 分支条件：调用 isinstance（reason, 包含 2 项的元组） 得到的结果。
        if isinstance(reason, (TimeoutError, socket.timeout)):
            # 将 文本 'the service did not answer in time' 返回给调用方；本函数到此结束。
            return "the service did not answer in time"
        # 将 按变量插值得到的文本 返回给调用方；本函数到此结束。
        return f"could not reach the service: {reason}"
    # 分支条件：调用 isinstance（exc, 包含 2 项的元组） 得到的结果。
    if isinstance(exc, (ConnectionError, http.client.HTTPException)):
        # 将 按 转换成文本（exc） 选择两个候选值之一 返回给调用方；本函数到此结束。
        return f"the connection failed ({type(exc).__name__}: {exc})" if str(exc) else "the connection failed"
    # 将 按 exc 选择两个候选值之一 返回给调用方；本函数到此结束。
    return str(exc) if exc else "no answer"


# LOCAL_REFUSED_TRIES：本地拒绝尝试次数常量，集中定义以保持各处使用一致；此处设为 3。
LOCAL_REFUSED_TRIES = 3          # attempts at an address on this machine that refuses, before the turn says so


# 判断：连接是否被拒绝，并且 api_base 是否指向本机地址（如 localhost 或 127.x.x.x）。用来识别“配置了本地模型服务，但那个地址上没有服务在监听”的情况。识别到后会限制重试，避免按普通网络故障一直等、一直重试
# 参数 exc：捕获的异常，供此分支诊断和分类。
# 参数 api_base：模型服务地址。
def refused_here(exc: BaseException, api_base: Any) -> bool:
    """A connection refused by an address on this machine (localhost, 127.x, ::1): nothing listens there."""
    # 依赖在本区域集中引入；运行时模块优先使用标准库，便于复制到任务容器执行。
    from urllib.parse import urlparse
    # reason：状态或错误原因；此处设为 按 调用 isinstance（exc, urllib.error.URLError） 得到… 选择两个候选值之一。
    reason = exc.reason if isinstance(exc, urllib.error.URLError) else exc
    # refused：拒绝；此处设为 调用 isinstance（reason, ConnectionRefusedError） 得到的结果 或 文本 'connection refused'…。
    refused = isinstance(reason, ConnectionRefusedError) or "connection refused" in str(exc).lower() \
        or "errno 61" in str(exc).lower() or "errno 111" in str(exc).lower()
    # host：目标主机名；此处设为 转成小写便于比较：urlparse(str(api_base or '')).hostname or ''。
    host = (urlparse(str(api_base or "")).hostname or "").lower()
    # 将 refused 且 （host 属于 ('localhost', '::1', '0.0.0.0') 或 调用 host.startswith（'127.'） 得到的结果） 返回给调用方；本函数到此结束。
    return refused and (host in ("localhost", "::1", "0.0.0.0") or host.startswith("127."))


# error_detail：错误详情；封装Agent 核心循环中的这一处理环节。
# 参数 body：请求、响应或文档正文。
def error_detail(body: str) -> str:
    """The message inside a service's error body: {"error": {"message"}} (OpenAI, Anthropic, most gateways), a list
    of those (Google), {"message"} or {"detail"}; an HTML page by its title; anything else as it came, cut short."""
    # text：当前文本；此处设为 移除首尾指定字符：body or ''。
    text = (body or "").strip()
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # data：本次读写的数据；此处设为 解析 JSON 文本：json（text）。
        data = json.loads(text)
    # 捕获 ValueError，在此执行对应的处理策略。
    except ValueError:
        # 更新 data，采用 空值 None。
        data = None
    # 分支条件：调用 isinstance（data, list） 得到的结果 且 data。
    if isinstance(data, list) and data:
        # 更新 data，采用 data 中 0 对应的部分。
        data = data[0]
    # 分支条件：调用 isinstance（data, dict） 得到的结果。
    if isinstance(data, dict):
        # inner：内部数据；此处设为 从 data 读取键 文本 'error'，缺失时用 data。
        inner = data.get("error", data)
        # 分支条件：调用 isinstance（inner, str） 得到的结果。
        if isinstance(inner, str):
            # 将 调用 _innermost（inner） 得到的结果 返回给调用方；本函数到此结束。
            return _innermost(inner)
        # 分支条件：调用 isinstance（inner, dict） 得到的结果。
        if isinstance(inner, dict):
            # 遍历 包含 3 项的元组；逐项处理以保留条目之间的对应关系。
            # 循环变量 key：查找键。
            for key in ("message", "detail", "error_description"):
                # 分支条件：调用 isinstance（从 inner 读取键 key，缺失时得到 None, str） 得到的结果 且 移除首尾指定字符：inner[key]。
                if isinstance(inner.get(key), str) and inner[key].strip():
                    # 将 调用 _innermost（inner 中 key 对应的部分） 得到的结果 返回给调用方；本函数到此结束。
                    return _innermost(inner[key])
        # 分支条件：调用 isinstance（从 data 读取键 文本 'detail'，缺失时得到 None, str） 得到的结果。
        if isinstance(data.get("detail"), str):
            # 将 调用 _innermost（data 中 文本 'detail' 对应的部分） 得到的结果 返回给调用方；本函数到此结束。
            return _innermost(data["detail"])
    # title：界面标题；此处设为 搜索正则匹配：re（文本 '<title>(.*?)</title>', text）。
    title = re.search(r"<title>(.*?)</title>", text, re.I | re.S)
    # 分支条件：title。
    if title:
        # 将 移除首尾指定字符：title.group(1) 中 :200 对应的部分 返回给调用方；本函数到此结束。
        return title.group(1).strip()[:200]
    # 更新 text，采用 移除首尾指定字符：re.sub('\\s+', ' ', re.sub('<[^>]+>', ' ', text))。
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text)).strip()
    # 将 text 中 :400 对应的部分 或 文本 'no details' 返回给调用方；本函数到此结束。
    return text[:400] or "no details"


# _innermost：innermost；封装Agent 核心循环中的这一处理环节。
# 参数 message：消息文本或消息对象。
def _innermost(message: str) -> str:
    """A gateway (LiteLLM, say) puts the service's whole error body inside its own message: "litellm.APIError: …
    {"error": {"message": "You have exceeded your monthly quota"}} … model group failed". The service's message is
    the one that says what is wrong."""
    # start：起始位置或起始状态；此处设为 调用 message.find（文本 '{'） 得到的结果。
    start = message.find("{")
    # 分支条件：start 不小于 0。
    if start >= 0:
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # inner：内部数据；此处设为 调用 json.JSONDecoder().raw_decode（message 中 start: 对应的部分） 得到的结果。
            # _：内部辅助操作；此处设为 调用 json.JSONDecoder().raw_decode（message 中 start: 对应的部分） 得到的结果。
            inner, _ = json.JSONDecoder().raw_decode(message[start:])
        # 捕获 ValueError，在此执行对应的处理策略。
        except ValueError:
            # 更新 inner，采用 空值 None。
            inner = None
        # 分支条件：调用 isinstance（inner, 包含 2 项的元组） 得到的结果。
        if isinstance(inner, (dict, list)):
            # deeper：deeper；此处设为 调用 error_detail（序列化为 JSON 文本：json（inner）） 得到的结果。
            deeper = error_detail(json.dumps(inner))
            # 分支条件：deeper 不等于 文本 'no details' 且 调用 deeper.startswith（'{'） 得到的结果 不成立。
            if deeper != "no details" and not deeper.startswith("{"):
                # 将 deeper 返回给调用方；本函数到此结束。
                return deeper
    # 将 移除首尾指定字符：re.sub('\\s+', ' ', message) 中 :400 对应的部分 返回给调用方；本函数到此结束。
    return re.sub(r"\s+", " ", message).strip()[:400]


# retry_delay：重试delay；封装Agent 核心循环中的这一处理环节。
# 参数 attempt：尝试。
def retry_delay(attempt: int) -> float:
    # 将 由 RETRY_DELAY_S * 2 ** min(attempt, 32) * random.uniform(0.9, 1… 计算得到的值 返回给调用方；本函数到此结束。
    return RETRY_DELAY_S * 2 ** min(attempt, 32) * random.uniform(0.9, 1.1)


# connection_failure：连接失败；封装Agent 核心循环中的这一处理环节。
# 参数 exc：捕获的异常，供此分支诊断和分类。
def connection_failure(exc: BaseException) -> bool:
    # cause：异常原因；此处设为 调用 getattr（exc, 文本 'reason'） 得到的结果。
    cause = getattr(exc, "reason", exc)
    # 将 调用 isinstance（cause, 包含 2 项的元组） 得到的结果 或 调用 getattr（cause, 'errno'） 得到的结果 属于 包含 3 项的元组 返回给调用方；本函数到此结束。
    return isinstance(cause, (ConnectionError, socket.gaierror)) or getattr(cause, "errno", None) in (
        errno.ENETDOWN, errno.ENETUNREACH, errno.EHOSTUNREACH)


# network_error：network错误；封装Agent 核心循环中的这一处理环节。
# 来判断请求失败是不是网络类问题，例如连接失败、超时、URL 错误或 SSL 错误；是的话，_send_request() 会按可重试错误处理。
def network_error(exc: BaseException) -> bool:
    # 将 调用 connection_failure（exc） 得到的结果 或 调用 isinstance（exc, 包含 4 项的元组） 得到的结果 返回给调用方；本函数到此结束。
    return connection_failure(exc) or isinstance(exc, (
        urllib.error.URLError, TimeoutError, http.client.HTTPException, ssl.SSLError))


# Cancelled：自定义异常类型：让调用方识别并单独处理Cancelled这一类失败。
class Cancelled(Exception):
    """The person stopped the turn (Agent.cancel from another thread)."""


# SessionBusy：自定义异常类型：让调用方识别并单独处理SessionBusy这一类失败。
class SessionBusy(RuntimeError):
    """Another Freehand process is currently running a turn in this session directory."""


# ----------------------------------------------------------------------------------------------------------------- #
# plan_signs：plansigns；封装Agent 核心循环中的这一处理环节。
# 参数 cfg：运行配置。
def plan_signs(cfg: dict[str, Any]) -> bool:
    """Whether the ChatGPT sign-in signs this config's calls. Only OpenAI's own address gets it, and not when the
    config names a key of its own (`--api-key-env`): a gateway or a local server set as api_base must never be sent
    the person's ChatGPT token. auth "chatgpt" asks for it outright."""
    # 分支条件：转换成文本（cfg.get('provider') 或 _providers.RESPONSES） 不等于 _providers.RESPONSES。
    if str(cfg.get("provider") or _providers.RESPONSES) != _providers.RESPONSES:
        # 将 假值 False 返回给调用方；本函数到此结束。
        return False
    # mode：当前处理模式；此处设为 转换成文本（从 cfg 读取键 'auth'，缺失时得到 None 或 文本 'auto'）。
    mode = str(cfg.get("auth") or "auto")
    # 分支条件：mode 不等于 文本 'auto'。
    if mode != "auto":
        # 将 mode 等于 文本 'chatgpt' 返回给调用方；本函数到此结束。
        return mode == "chatgpt"
    # default：未配置时采用的默认值；此处设为 从 _providers 读取键 _providers.RESPONSES，缺失时得到 None。
    default = _providers.get(_providers.RESPONSES)
    # 分支条件：移除右侧指定字符：str(cfg.get('api_base') or default.api_base)（文本 '/'） 不等于 移除右侧指定字符：default.api_base（文本 '/'）。
    if str(cfg.get("api_base") or default.api_base).rstrip("/") != default.api_base.rstrip("/"):
        # 将 假值 False 返回给调用方；本函数到此结束。
        return False
    # env：子进程环境变量；此处设为 从 cfg 读取键 文本 'api_key_env'，缺失时得到 None。
    env = cfg.get("api_key_env")
    # 分支条件：env 且 env 不等于 default.api_key_env 且 调用 _providers.api_key（转换成文本（env）） 得到的结果。
    if env and env != default.api_key_env and _providers.api_key(str(env)):
        # 将 假值 False 返回给调用方；本函数到此结束。
        return False
    # 将 调用 _auth.Store().has_login 得到的结果 返回给调用方；本函数到此结束。
    return _auth.Store().has_login()


# Agent：执行器：持有会话状态并驱动请求、工具和反馈循环。
class Agent:
    # Session metadata can retain an older version after an upgrade.
    # user_agent：用户agent；此处设为 按变量插值得到的文本。
    user_agent = f"freehand/{VERSION}"

    # __init__：初始化对象状态；把跨方法共享的数据保存在实例字段中。
    # 参数 root：根目录或入口节点。
    def __init__(self, root: Path = H) -> None:
        # self.h：当前会话根目录，配置、历史和日志都据此定位；此处设为 root。
        self.h = root

        # self.log_dir：会话日志目录；此处设为 由 root / 'log' 计算得到的值。
        self.log_dir = root / "log"

        # self.state_dir：会话内部状态目录，存放元数据与最后可用历史；此处设为 由 root / '.state' 计算得到的值。
        self.state_dir = root / ".state"

        # self.out_dir：完整工具输出的保存目录，模型收到的短输出可引用这里；此处设为 由 self.log_dir / 'outputs' 计算得到的值。
        self.out_dir = self.log_dir / "outputs"

        # 遍历 包含 3 项的元组；逐项处理以保留条目之间的对应关系。
        # 循环变量 d：当前目录或记录。
        for d in (self.log_dir, self.state_dir, self.out_dir):
            # d.mkdir：创建所需目录。
            d.mkdir(parents=True, exist_ok=True)
        
        # self.cfg：当前运行配置，包含服务商、模型、预算与工具设置；此处设为 构造字典副本或新字典（DEFAULT_CONFIG）。
        self.cfg: dict[str, Any] = dict(DEFAULT_CONFIG)

        # self.prompt：已替换占位符的系统提示词；此处设为 文本 ''。
        self.prompt: str = ""

        # self.items：当前服务商原生格式的模型历史，下一次请求以它为基础；此处设为 空列表。
        self.items: list[dict[str, Any]] = []

        # self.transcript_sha：最近保存的历史文件哈希，用于识别磁盘上的外部编辑；此处设为 文本 ''。
        self.transcript_sha: str = ""
        # self.saved_len：最近保存的历史条目数，编辑合并时用来找出新增尾部；此处设为 0。
        self.saved_len: int = 0             # number of items in the transcript.json we last wrote
        # self.saved_bytes：最近保存的历史文件字节数，供编辑与展示统计使用；此处设为 0。
        self.saved_bytes: int = 0           # its size

        # self.edited_pending：历史编辑是否还没有经过模型 API 接受确认；此处设为 假值 False。
        self.edited_pending: bool = False   # an edited transcript has not yet been accepted by the API
        # self.context_est：编辑历史后的临时上下文估算，等待真实请求用量校准；此处设为 空值 None。
        self.context_est: int | None = None # the estimated context after an edit, until a request reports usage
        # self.notes：等待写入模型上下文的框架说明队列；此处设为 空列表。
        self.notes: list[str] = []          # harness notes queued for the next turn
        # self.state_loaded：是否已加载过磁盘状态，避免重复初始化覆盖现有会话；此处设为 假值 False。
        self.state_loaded = False           # start() has read the session's transcript and metadata

        # self.meta：会话累计计数、费用、状态、版本与请求用量元数据；此处设为 按字段组织的字典。
        self.meta: dict[str, Any] = {
            # 会话轮次
            "turn": 0, 
            # 时间
            "t0": now(), 
            # 状态
            "status": "running", 
            "finish_summary": None, 
            "model_calls": 0,

            "input_tokens": 0, 
            "cached_tokens": 0, 
            "cache_write_tokens": 0, 
            "output_tokens": 0, 
            "reasoning_tokens": 0,

            "cost_usd": 0.0,
            "last_context_tokens": 0, 
            # 模型处理延时
            "model_latency_s": 0.0, 
            "throttle_waits": 0, 
            "throttle_wait_s": 0.0,

            "tool_calls": 0, 
            "bash_calls": 0, 
            "patches": 0, 
            "images": 0,
            "restarts": 0, 
            "crashes": 0, 

            "transcript_edits": 0, 
            "config_reloads": 0, 
            "prompt_reloads": 0,
            "src_hash": "", 
            "transcript_sha": "", 
            "version": VERSION, 
            "cost_known": True,
            "session_id": uuid.uuid4().hex, 
            "auth": None,
        }

        # self.stream_listener：模型增量事件的接收回调，供界面实时显示；此处设为 空值 None。
        self.stream_listener: Callable[[str, dict[str, Any]], Any] | None = None   # sees every streamed event

        # self._pending_summaries：尚待处理的推理摘要文本；此处设为 空列表。
        self._pending_summaries: list[str] = []

        # self._cancel：跨线程取消信号；耗时步骤会检查或响应它；此处设为 创建跨线程信号：threading。
        self._cancel = threading.Event()     # set by cancel() from another thread; checked at every step

        # self._cancel_lock：协调取消与进程、套接字登记的互斥锁，防止取消竞争；此处设为 创建互斥锁以协调并发访问：threading。
        self._cancel_lock = threading.Lock() # synchronizes cancel() with _proc / _abort registration

        # self._proc：当前 bash 子进程，取消时需要结束它的进程组；此处设为 空值 None。
        self._proc: subprocess.Popen | None = None    # the running bash command, so cancel() can kill it

        # self._resp：当前模型网络响应对象，取消时需要解除阻塞读取；此处设为 空值 None。
        self._resp: Any = None                         # the open model response, so cancel() can cut it

        # self._abort：当前网络连接的中断回调，在响应头尚未到达时也能取消；此处设为 空值 None。
        self._abort: Callable[[], None] | None = None  # cuts the active network socket even before headers arrive

        # self._steer：模型请求支持即时引导时使用的消息入口；此处设为 空值 None。
        self._steer: Any = None                        # while a steerable call runs: sends a message into it

        # self.tools_gate：文件快照完成前阻止工具执行的同步信号；此处设为 空值 None。
        self.tools_gate: Any = None                    # an Event set once the files' snapshot is taken (see ui)
        # self.steerable：当前交互入口是否支持运行中引导；此处设为 假值 False。
        self.steerable = False                         # set by an interface someone types into (see Responses)
        # self._ws_off：本会话是否已因不支持 WebSocket 而回退到 HTTP；此处设为 假值 False。
        self._ws_off = False                           # the service refused WebSocket mode: HTTP for the session

        # self._inbox：排队的用户文本与图片对，发送时必须保持对应；此处设为 空列表。
        self._inbox: list[tuple[str, list[dict[str, Any]]]] = []  # keep each message paired with its images
        # self._inbox_lock：保护排队消息列表的互斥锁；此处设为 创建互斥锁以协调并发访问：threading。
        self._inbox_lock = threading.Lock()
        # self.trace：位于模型工作上下文之外的请求跟踪写入器；此处设为 调用 _trace.Trace（调用 _trace.trace_dir（root） 得到的结果） 得到的结果。
        self.trace = _trace.Trace(_trace.trace_dir(root))   # what each call sent and got back; out of the model's view

        # self._req：当前请求在调用跟踪中的编号；此处设为 空值 None。
        self._req: int | None = None                    # the request being sent in this attempt (trace number)

        # self._summary：当前正在流式拼接的推理摘要；此处设为 文本 ''。
        self._summary = ""                              # the reasoning summary part being streamed

        # self._compacting：是否正在进行独立摘要调用；此处设为 假值 False。
        self._compacting = False
        # self._summary_request：当前摘要请求对象，供取消和结束清理访问；此处设为 空值 None。
        self._summary_request: Any = None
        # self.request_ends：最近请求结束时的消息计数，为 Claude 选择历史缓存断点；此处设为 空列表。
        self.request_ends: list[int] = []               # message counts of the last requests (Claude cache points)

        # self._last_wire：工具执行期间可保活的完整请求前缀，历史变化后不能直接复用；此处设为 空值 None。
        self._last_wire: dict[str, Any] | None = None  # exact cached prefix, only while running tools
        # self._cache_t0：最近一次可保活缓存请求的开始时间；此处设为 0.0。
        self._cache_t0 = 0.0
        # self._last_cache_tokens：上次缓存包含的 token 数，用于判断保活是否仍有收益；此处设为 0。
        self._last_cache_tokens = 0
        # self._keepalive_off：当前会话是否已停止缓存保活；此处设为 假值 False。
        self._keepalive_off = False

        # self.observer：接收运行时事件的显示层回调；此处设为 空值 None。
        self.observer: Callable[[str, dict[str, Any]], Any] | None = None   # a display: model calls, tools, edits, logs

        # self.pre_bash_hook：bash 执行前的人侧钩子；此处设为 空值 None。
        self.pre_bash_hook: Callable[[str], str | None] | None = None
        # self.post_bash_hook：bash 完成后的人侧钩子；此处设为 空值 None。
        self.post_bash_hook: Callable[[str, int, float], Any] | None = None

        # self.log_to_stderr：是否同时把运行日志写到标准错误；此处设为 真值 True。
        self.log_to_stderr = True

        # self.login_hint：当前界面提供的重新登录入口提示；此处设为 文本 '`freehand login`'。
        self.login_hint = "`freehand login`"          # how the person signs in again where they are (ui: /login)

        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # self.user：用户；此处设为 调用 getpass.getuser 得到的结果。
            self.user = getpass.getuser()
        # 捕获 Exception，在此执行对应的处理策略。
        except Exception:  # noqa: BLE001
            # 更新 self.user，采用 文本 'the current user'。
            self.user = "the current user"
            
        # self.provider：模型协议适配器；此处设为 从 _providers 读取键 空值 None，缺失时得到 None。
        self.provider: Any = _providers.get(None)

    # tools：工具；封装Agent 核心循环中的这一处理环节。
    @property
    def tools(self) -> list[dict[str, Any]]:
        # 将 调用 tool_specs（self.user） 得到的结果 返回给调用方；本函数到此结束。
        return tool_specs(self.user)

    # ---- files -------------------------------------------------------------------------------------------------- #
    # log：日志；封装Agent 核心循环中的这一处理环节。
    # 参数 msg：当前消息。
    def log(self, msg: str) -> None:
        # line：当前一行文本；此处设为 按变量插值得到的文本。
        line = f"{time.strftime('%H:%M:%S')} {msg}"
        # 进入受管理区域：调用 open（由 self.log_dir / 'harness.log' 计算得到的值, 文本 'a'） 得到的结果；退出时由上下文管理器收尾。
        # 区域变量 f：当前文件句柄或回调。
        with open(self.log_dir / "harness.log", "a", encoding="utf-8") as f:
            # f.write：把内容写到目标流。
            f.write(line + "\n")
        # 分支条件：self.log_to_stderr。
        if self.log_to_stderr:
            # print：输出到指定通道。
            print(line, file=sys.stderr, flush=True)
        # self.observe：向界面观察器发送事件。
        self.observe("log", message=msg)

    # observe：把事件发给界面观察器；显示层异常不应中断真实任务执行。
    # 参数 kind：条目或事件类型。
    # 参数 data：本次读写的数据。
    def observe(self, kind: str, **data: Any) -> None:
        # 分支条件：self.observer。
        if self.observer:
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # self.observer：执行观察器，传入 kind, data。
                self.observer(kind, data)
            # 捕获 Exception，在此执行对应的处理策略。
            except Exception:  # noqa: BLE001  (a display problem must never stop the agent)
                # 此分支不追加操作；是否继续或结束由外层流程决定。
                pass

    # ---- control from another thread (interactive UI) ------------------------------------------------------------ #
    # self.reset_cancel() 是把取消信号清掉，让这次新提交可以正常开始
    # 是“停止当前这轮操作”的信号，用户按 Esc 取消时，界面线程设置这个标识，并尝试打断正在等待的模型响应或终止正在运行的命令。执行中的代码会在 _check_cancel() 等位置检查标识；发现已取消，就抛出 Cancelled，让这一轮结束。因为标识会一直保留，所以新一轮开始时通常先由 reset_cancel() 清掉，避免旧的取消信号影响新提交。
    def reset_cancel(self) -> None:
        with self._cancel_lock:
            # self._cancel 是 Python 的 threading.Event，可以把它想成一个带“是/否”状态的小信号灯。- set()：亮灯，表示“已请求取消”。- is_set()：查看灯亮没亮。- clear()：熄灯，表示“没有取消请求”。threading.Event 的 set()、clear()、is_set() 等操作是线程安全的；重复调用 clear() 也没问题，效果仍然是“取消信号未设置”。在这段代码里，reset_cancel() 和 cancel() 都使用 self._cancel_lock，所以它们不会同时修改取消状态。threading.Event 自己就是线程安全的。它内部用同步机制保护状态，所以不同线程同时调用 set()、clear() 或 is_set()，不会把事件状态弄坏；重复调用 clear() 也安全。
            self._cancel.clear()

    # _set_abort：登记当前网络中断函数，并处理登记前用户就已取消的竞争情况。
    # 参数 fn：待调用函数。
    def _set_abort(self, fn: Callable[[], None] | None) -> None:
        # 进入受管理区域：self._cancel_lock；退出时由上下文管理器收尾。
        with self._cancel_lock:
            # self._abort：当前网络连接的中断回调，在响应头尚未到达时也能取消；此处设为 fn。
            self._abort = fn
            # cancelled：cancelled；此处设为 调用 self._cancel.is_set 得到的结果。
            cancelled = self._cancel.is_set()
        # 分支条件：fn 不是同一对象 空值 None 且 cancelled。
        if fn is not None and cancelled:
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # fn：执行回调，传入 。
                fn()
            # 捕获 Exception，在此执行对应的处理策略。
            except Exception:  # noqa: BLE001
                # 此分支不追加操作；是否继续或结束由外层流程决定。
                pass

    # cancel：从界面线程取消执行；同时终止命令和网络等待，避免只设置标记却一直阻塞。
    def cancel(self) -> None:
        """Stop the running turn: cut the model response, kill the running command; submit() raises Cancelled."""
        # cancel() 不只设置事件，还会在同一个锁内读取当前登记的子进程、网络响应和中断回调；这些对象可能正由另一段代码登记或更新。锁让“发出取消信号”和“登记/读取正在运行的对象”彼此协调，避免取消请求刚好落在交接过程中而漏掉中断对象。
        with self._cancel_lock:
            # self._cancel.set：发出信号或设置状态，通知其他等待方。
            self._cancel.set()
            # proc：正在运行的子进程；此处设为 self._proc。
            # resp：服务端响应对象；此处设为 self._resp。
            # abort：中断；此处设为 self._abort。
            proc, resp, abort = self._proc, self._resp, self._abort
        # 分支条件：proc 不是同一对象 空值 None。
        if proc is not None:
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # os.killpg：终止整个进程组，避免遗留子进程。
                os.killpg(proc.pid, signal.SIGKILL)
            # 捕获 (ProcessLookupError, PermissionError)，在此执行对应的处理策略。
            except (ProcessLookupError, PermissionError):
                # 此分支不追加操作；是否继续或结束由外层流程决定。
                pass
        # 分支条件：abort 不是同一对象 空值 None。
        if abort is not None:
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # abort：执行中断，传入 。
                abort()
            # 捕获 Exception，在此执行对应的处理策略。
            except Exception:  # noqa: BLE001
                # 此分支不追加操作；是否继续或结束由外层流程决定。
                pass
        # 分支条件：resp 不是同一对象 空值 None。
        elif resp is not None:
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # resp.fp.raw._sock.shutdown：执行关闭服务，传入 socket.SHUT_RDWR。
                resp.fp.raw._sock.shutdown(socket.SHUT_RDWR)   # unblocks a read that is waiting on the network
            # 捕获 Exception，在此执行对应的处理策略。
            except Exception:  # noqa: BLE001
                # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
                try:
                    # resp.close：关闭资源，释放连接或文件句柄。
                    resp.close()
                # 捕获 Exception，在此执行对应的处理策略。
                except Exception:  # noqa: BLE001
                    # 此分支不追加操作；是否继续或结束由外层流程决定。
                    pass

    # 检测【取消】标识，如果取消则抛出异常
    # _check_cancel：检查取消；封装Agent 核心循环中的这一处理环节。
    def _check_cancel(self) -> None:

        if self._cancel.is_set():
            # 抛出 调用 Cancelled 得到的结果，让上层按错误路径处理。
            raise Cancelled()

    # _sleep：sleep；封装Agent 核心循环中的这一处理环节。
    # 参数 seconds：秒数。
    def _sleep(self, seconds: float) -> None:
        # 分支条件：调用 self._cancel.wait（seconds） 得到的结果。
        if self._cancel.wait(seconds):
            # 抛出 调用 Cancelled 得到的结果，让上层按错误路径处理。
            raise Cancelled()

    # queue_message：在锁保护下排队用户文本与图片，确保两者保持配对。
    # 参数 text：当前文本。
    # 参数 images：随消息携带的图片。
    def queue_message(self, text: str, images: list[dict[str, Any]] | None = None) -> None:
        """Keep a whole message for the next call. Only text-only messages use the live steering transport."""
        # 进入受管理区域：self._inbox_lock；退出时由上下文管理器收尾。
        with self._inbox_lock:
            # self._inbox.append：追加到集合，留给后续步骤处理。
            self._inbox.append((text, list(images or [])))
            # Do not let a later text steer overtake an image waiting for the next call.
            # steer：steer；此处设为 按 调用 any（(parts for _, parts in self._inbox)） … 选择两个候选值之一。
            # 推导式变量 _：从 self._inbox 逐项取得；仅在本推导式中使用。
            # 推导式变量 parts：从 self._inbox 逐项取得；仅在本推导式中使用。
            steer = self._steer if not any(parts for _, parts in self._inbox) else None
        # 分支条件：steer 不是同一对象 空值 None。
        if steer is not None:
            # steer：执行steer，传入 text。
            steer(text)

    # steered：steered；封装Agent 核心循环中的这一处理环节。
    # 参数 texts：待合并文本集合。
    def steered(self, texts: list[str]) -> None:
        """Messages the running response took in mid-turn: out of the inbox, into the journal where they went in."""
        # 进入受管理区域：self._inbox_lock；退出时由上下文管理器收尾。
        with self._inbox_lock:
            # 遍历 texts；逐项处理以保留条目之间的对应关系。
            # 循环变量 text：当前文本。
            for text in texts:
                # 分支条件：包含 2 项的元组 属于 self._inbox。
                if (text, []) in self._inbox:
                    # self._inbox.remove：执行移除，传入 包含 2 项的元组。
                    self._inbox.remove((text, []))
        # 遍历 texts；逐项处理以保留条目之间的对应关系。
        for text in texts:
            # self.journal：追加事件日志，供历史回放与诊断使用。
            self.journal("user", text=text, queued=True, steered=True)
            # self.observe：向界面观察器发送事件。
            self.observe("delivered", text=text, steered=True)

    # unqueue：unqueue；封装Agent 核心循环中的这一处理环节。
    # 参数 text：当前文本。
    def unqueue(self, text: str) -> bool:
        """Take back the latest matching message, unless the live transport may already have it."""
        # 进入受管理区域：self._inbox_lock；退出时由上下文管理器收尾。
        with self._inbox_lock:
            # 遍历 生成整数遍历范围（由 len(self._inbox) - 1 计算得到的值, -1）；逐项处理以保留条目之间的对应关系。
            # 循环变量 i：当前遍历位置。
            for i in range(len(self._inbox) - 1, -1, -1):
                # queued：已排队；此处设为 self._inbox 中 i 对应的部分。
                # images：随消息携带的图片；此处设为 self._inbox 中 i 对应的部分。
                queued, images = self._inbox[i]
                # 分支条件：queued 等于 text。
                if queued == text:
                    # 分支条件：self._steer 不是同一对象 空值 None 且 images 不成立。
                    if self._steer is not None and not images:
                        # 将 假值 False 返回给调用方；本函数到此结束。
                        return False
                    # 删除 self._inbox[i]，避免后续继续使用这些旧状态。
                    del self._inbox[i]
                    # 将 真值 True 返回给调用方；本函数到此结束。
                    return True
            # 将 假值 False 返回给调用方；本函数到此结束。
            return False

    # take_pending：原子取走待发输入；消息在下一次模型请求准备阶段交付。
    # 参数 limit：本次操作上限。
    def take_pending(self, limit: int | None = None) -> list[tuple[str, list[dict[str, Any]]]]:
        """Take queued messages with their image parts, in delivery order."""
        # 进入受管理区域：self._inbox_lock；退出时由上下文管理器收尾。
        with self._inbox_lock:
            # limit 是 None 时，等同于 self._inbox[:]，也就是复制出队列中全部消息作为 taken
            taken = self._inbox[:limit]
            # 删除 self._inbox[:limit]，避免后续继续使用这些旧状态。
            del self._inbox[:limit]
            # 将 taken 返回给调用方；本函数到此结束。
            return taken

    # take_inbox：取出inbox；封装Agent 核心循环中的这一处理环节。
    def take_inbox(self) -> list[str]:
        """The terminal interface's text-only inbox."""
        # 将 遍历并筛选后生成 text 返回给调用方；本函数到此结束。
        # 推导式变量 text：从 self.take_pending() 逐项取得；仅在本推导式中使用。
        # 推导式变量 _：从 self.take_pending() 逐项取得；仅在本推导式中使用。
        return [text for text, _ in self.take_pending()]

    # _on_stream：响应流式数据；封装Agent 核心循环中的这一处理环节。
    # 参数 kind：条目或事件类型。
    # 参数 data：本次读写的数据。
    def _on_stream(self, kind: str, data: dict[str, Any]) -> None:
        # self._check_cancel：在继续昂贵操作前响应用户取消。
        self._check_cancel()
        # 分支条件：self._compacting。
        if self._compacting:
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # 分支条件：kind 等于 文本 'response.reasoning_summary_text.delta'。
        if kind == "response.reasoning_summary_text.delta":
            # 更新 self._summary：self._summary += str(data.get('delta') or '')；在原有值上应用本次变化。
            self._summary += str(data.get("delta") or "")
        # 分支条件：kind 等于 文本 'response.reasoning_summary_part.done' 且 self._summary。
        elif kind == "response.reasoning_summary_part.done" and self._summary:
            # self.trace.note：执行说明，传入 self._req, 文本 'summary'。
            self.trace.note(self._req, "summary", text=self._summary)
            # A failed attempt's thoughts must not reappear after reloading the conversation.
            # self._pending_summaries.append：追加到集合，留给后续步骤处理。
            self._pending_summaries.append(self._summary[:20000])
            # self._summary：当前正在流式拼接的推理摘要；此处设为 文本 ''。
            self._summary = ""
        # 分支条件：self.stream_listener。
        if self.stream_listener:
            # self.stream_listener：执行流式数据监听器，传入 kind, data。
            self.stream_listener(kind, data)
        # self.observe：向界面观察器发送事件。
        self.observe("stream", event=kind, data=data)

    # journal：追加结构化事件，供回放与导出使用；这不是发给模型的 transcript。
    # 参数 kind：条目或事件类型。
    # 参数 fields：附加字段字典。
    def journal(self, kind: str, **fields: Any) -> None:
        # rec：记录；此处设为 按字段组织的字典。
        rec = {"ts": round(now(), 3), "turn": self.meta["turn"], "kind": kind, **fields}
        # 进入受管理区域：调用 open（由 self.log_dir / 'journal.jsonl' 计算得到的值, 文本 'a'） 得到的结果；退出时由上下文管理器收尾。
        # 区域变量 f：当前文件句柄或回调。
        with open(self.log_dir / "journal.jsonl", "a", encoding="utf-8") as f:
            # f.write：把内容写到目标流。
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    # load_config：读取会话配置并验证可选设置；格式错误时保留此前可用状态。
    def load_config(self) -> None:
        # p：当前路径或处理对象；此处设为 由 self.h / 'config.json' 计算得到的值。
        p = self.h / "config.json"
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # raw：尚未解析或规范化的原始输入；此处设为 读取原始字节：p。
            raw = p.read_bytes()
        # 捕获 FileNotFoundError，在此执行对应的处理策略。
        except FileNotFoundError:
            # 更新 raw，采用 调用 write_json（p, DEFAULT_CONFIG） 得到的结果。
            raw = write_json(p, DEFAULT_CONFIG)
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # data：本次读写的数据；此处设为 解析 JSON 文本：json（把字节解码为文本：raw（文本 'utf-8'））。
            data = json.loads(raw.decode("utf-8"))
            # 分支条件：调用 isinstance（data, dict） 得到的结果 不成立。
            if not isinstance(data, dict):
                # 抛出 调用 ValueError（文本 'config.json must be a JSON object'） 得到的结果，让上层按错误路径处理。
                raise ValueError("config.json must be a JSON object")
            # _compaction.validate：执行校验，传入 从 data 读取键 文本 'compaction'，缺失时得到 None。
            _compaction.validate(data.get("compaction"))
            # 分支条件：文本 'progress_updates' 属于 data 且 调用 type（data['progress_updates']） 得到的结果 不是同一对象 bool。
            if "progress_updates" in data and type(data["progress_updates"]) is not bool:
                # 抛出 调用 ValueError（文本 'progress_updates must be true or false'） 得到的结果，让上层按错误路径处理。
                raise ValueError("progress_updates must be true or false")
        # 捕获 Exception，在此执行对应的处理策略。
        # 异常变量 exc：保留本次失败原因，供此处理分支使用。
        except Exception as exc:  # noqa: BLE001
            # self.notes.append：追加到集合，留给后续步骤处理。
            self.notes.append(f"[harness] config.json is not valid JSON ({exc}); the previous settings stay in effect.")
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # cfg：运行配置；此处设为 构造字典副本或新字典（DEFAULT_CONFIG）。
        cfg = dict(DEFAULT_CONFIG)
        # cfg.update：合并新字段或新成员。
        cfg.update(data)
        # 分支条件：从 data 读取键 文本 'api_key_env'，缺失时得到 None 不成立。
        if not data.get("api_key_env"):
            # Not DEFAULT_CONFIG's OPENAI_API_KEY for a config that names none: key_env() decides, by the address.
            # 更新 cfg['api_key_env']，写入 空值 None。
            cfg["api_key_env"] = None
        # self.cfg：当前运行配置，包含服务商、模型、预算与工具设置；此处设为 cfg。
        self.cfg = cfg

    # load_prompt：读取系统提示词模板并替换真实会话路径；占位符只在运行时展开。
    def load_prompt(self) -> None:
        # p：当前路径或处理对象；此处设为 由 self.h / 'prompt.md' 计算得到的值。
        p = self.h / "prompt.md"
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # raw：尚未解析或规范化的原始输入；此处设为 读取原始字节：p。
            raw = p.read_bytes()
        # 捕获 FileNotFoundError，在此执行对应的处理策略。
        except FileNotFoundError:
            # 更新 raw，采用 b'You are a coding agent.\n'。
            raw = b"You are a coding agent.\n"
            # p.write_bytes：将原始字节保存到磁盘。
            p.write_bytes(raw)
        # The prompt names the transcript by its real path, wherever this session lives, and an image in the words of
        # the API whose format transcript.json is in.
        # self.prompt：已替换占位符的系统提示词；此处设为 调用 raw.decode('utf-8').replace('{transcript_path}', str(self.h /…（文本
        # '{image_…。
        self.prompt = (raw.decode("utf-8").replace("{transcript_path}", str(self.h / "transcript.json"))
                       .replace("{image_part}", self.provider.image_part))
        # 分支条件：从 self.cfg 读取键 文本 'progress_updates'，缺失时得到 None 是同一对象 真值 True。
        if self.cfg.get("progress_updates") is True:
            # 更新 self.prompt：self.prompt += _progress.PROMPT；在原有值上应用本次变化。
            self.prompt += _progress.PROMPT

    # switch_api：切换协议并转换历史格式；旧模型的加密推理不能直接交给新模型校验。
    # 参数 model：模型标识。
    # 参数 provider：模型协议适配器。
    # 参数 settings：用户设置。
    def switch_api(self, model: str, provider: str, **settings: Any) -> None:
        """Interactive, between turns: move the session to another API (a /model pick of a model that another API
        serves, e.g. Claude after GPT through one gateway). transcript.json is converted to that API's format, earlier
        reasoning is left out (it only verifies for the model that wrote it), and the model is told."""
        # self.load_transcript_if_edited：接纳磁盘历史的有效编辑，保持下一次请求与文件一致。
        self.load_transcript_if_edited(when="between turns")
        # old：旧值或旧状态；此处设为 self.provider.name。
        old = self.provider.name
        # items：待处理条目列表；此处设为 调用 _providers.convert（调用 _images.capture（self） 得到的结果, old） 得到的结果。
        items = _providers.convert(_images.capture(self), old, provider)
        # 分支条件：items 是同一对象 空值 None。
        if items is None:
            # 抛出 调用 ValueError（按变量插值得到的文本） 得到的结果，让上层按错误路径处理。
            raise ValueError(f"a session cannot move from {old} to {provider}; start a new one with /new")
        # before：变更前的状态；此处设为 计算长度（self.items）。
        # previous：上一次的值；此处设为 从 self.cfg 读取键 文本 'model'，缺失时得到 None。
        before, previous = len(self.items), self.cfg.get("model")
        # self.items：当前服务商原生格式的模型历史，下一次请求以它为基础；此处设为 items。
        self.items = items
        # self.cfg.update：合并新字段或新成员。
        self.cfg.update(model=model, provider=provider, **settings)
        # 分支条件：调用 hasattr（self.provider, 文本 'close'） 得到的结果。
        if hasattr(self.provider, "close"):
            # self.provider.close：关闭资源，释放连接或文件句柄。
            self.provider.close()
        # self.provider：模型协议适配器；此处设为 从 _providers 读取键 provider，缺失时得到 None。
        self.provider = _providers.get(provider)
        # self.load_prompt：执行加载提示，传入 。
        self.load_prompt()                               # the image note names the new format
        # self.request_ends：最近请求结束时的消息计数，为 Claude 选择历史缓存断点；此处设为 空列表。
        self.request_ends = []
        # self._last_wire：工具执行期间可保活的完整请求前缀，历史变化后不能直接复用；此处设为 空值 None。
        # self._keepalive_off：当前会话是否已停止缓存保活；此处设为 假值 False。
        self._last_wire, self._keepalive_off = None, False
        # self.edited_pending：历史编辑是否还没有经过模型 API 接受确认；此处设为 假值 False。
        self.edited_pending = False
        # 分支条件：before。
        if before:
            # self.notes.append：追加到集合，留给后续步骤处理。
            self.notes.append(f"[harness] the person switched the model from {previous} to {model}. "
                              f"{self.h / 'transcript.json'} was converted to the "
                              f"{_providers.FORMAT_NAMES.get(provider, provider)} API format; earlier reasoning could "
                              f"not be carried over.")
            # self.journal：追加事件日志，供历史回放与诊断使用。
            self.journal("api_switch", model=model, before=old, after=provider, items_before=before,
                         items_after=len(items))
            # self.save_transcript：把下一次模型要使用的历史持久化。
            self.save_transcript()
            # self.save_meta：保存计数和状态，供恢复会话读取。
            self.save_meta()

    # append_note：追加说明；生产者模式
    # 参数 text：当前文本。
    def append_note(self, text: str) -> None:
        """A harness note to the model: a developer message, on Claude a mid-conversation system message where the
        model takes one (else user text), on Chat Completions user text."""
        # self.provider.add_note：执行加入说明，传入 self, text。
        self.provider.add_note(self, text)

    # flush_notes：会把暂存的框架说明一次性加入会话历史，供下一次模型请求看到，然后清空暂存队列（注意这里添加到会话，并不会统计进入当turn的token统计内，等发送到模型得到返回后使用返回值进行修正，所以这部分不用计算）
    def flush_notes(self) -> None:
        # 分支条件：self.notes。
        if self.notes:
            # self.append_note：把说明排入后续模型上下文。
            self.append_note("\n".join(self.notes))
            # self.notes：等待写入模型上下文的框架说明队列；此处设为 空列表。
            self.notes = []

    # repair_tool_pairs：补齐中断留下的工具调用结果，防止下一次请求因调用不配对被 API 拒绝。
    def repair_tool_pairs(self) -> int:
        """Give tool calls left without a result (a crash mid-turn) an error result, so the next request is valid."""
        # added：新加入的内容；此处设为 调用 self.provider.pair_calls（self.items, NO_RESULT） 得到的结果。
        added = self.provider.pair_calls(self.items, NO_RESULT)
        # 分支条件：added。
        if added:
            # self.notes.append：追加到集合，留给后续步骤处理。
            self.notes.append(f"[harness] {added} tool call(s) had no result because the agent process stopped "
                              "before they returned; each got an error result. Re-run them if still needed.")
            # self.journal：追加事件日志，供历史回放与诊断使用。
            self.journal("tool_result_repair", added=added)
            # self.save_transcript：把下一次模型要使用的历史持久化。
            self.save_transcript()
            # self.save_meta：保存计数和状态，供恢复会话读取。
            self.save_meta()
        # 将 added 返回给调用方；本函数到此结束。
        return added

    # ---- classifier refusals ------------------------------------------------------------------------------------- #
    # handle_refusal：处理refusal；封装Agent 核心循环中的这一处理环节。
    # 参数 resp：服务端响应对象。
    def handle_refusal(self, resp: dict[str, Any]) -> str | None:
        """A response that a safety classifier stopped ends the turn: none of it is
        kept in the transcript or run, and the request is not retried or sent to another model. Returns what the
        person is told, or None when the response is not a refusal."""
        # details：细节；此处设为 从 resp 读取键 文本 'refusal'，缺失时得到 None。
        details = resp.get("refusal")
        # output：输出内容；此处设为 从 resp 读取键 文本 'output'，缺失时得到 None。
        output = resp.get("output")
        # 分支条件：details 是同一对象 空值 None 且 调用 isinstance（output, list） 得到的结果。
        if details is None and isinstance(output, list):
            # 遍历 output；逐项处理以保留条目之间的对应关系。
            # 循环变量 item：当前条目。
            for item in output:
                # 分支条件：从 item 读取键 'type'，缺失时得到 None 等于 文本 'message' 且 调用 any（遍历并筛选后生成 part.get('type') == 'refusal'）
                # 得到的结果。
                # 推导式变量 part：从 item.get('content') or [] 逐项取得；仅在本推导式中使用。
                if item.get("type") == "message" and any(
                        part.get("type") == "refusal" for part in item.get("content") or []):
                    # 更新 details，采用 按字段组织的字典。
                    details = {"type": "refusal"}
                    # 结束当前循环，转到循环后面的处理。
                    break
        # 分支条件：details 是同一对象 空值 None。
        if details is None:
            # 将 空值 None 返回给调用方；本函数到此结束。
            return None
        # category：category；此处设为 按 调用 isinstance（details, dict） 得到的结果 选择两个候选值之一。
        category = details.get("category") if isinstance(details, dict) else None
        # self.journal：追加事件日志，供历史回放与诊断使用。
        self.journal("refusal", details=details, discarded_blocks=len(resp.get("output") or []))
        # self.trace.note：执行说明，传入 self._req, 文本 'refusal'。
        self.trace.note(self._req, "refusal", category=category, discarded_blocks=len(resp.get("output") or []))
        # self.log：执行日志，传入 按变量插值得到的文本。
        self.log(f"classifier refusal [{category or 'unknown'}] on {self.cfg['model']}: stopped")
        # 将 由 "the model's safety classifier declined this turn" + (f' ({ca… 计算得到的值 返回给调用方；本函数到此结束。
        return ("the model's safety classifier declined this turn" + (f" ({category})" if category else "")
                + "; nothing from that response was kept or run")

    # 保存下一次请求的工作历史，同时维护编辑检测信息和最后可用备份。
    # 参数 good：good。
    def save_transcript(self, good: bool = True) -> None:
        # 分支条件：调用 hasattr（self, 文本 'provider'） 得到的结果。
        if hasattr(self, "provider"):
            # self.items：当前服务商原生格式的模型历史，下一次请求以它为基础；此处设为 调用 _images.capture（self） 得到的结果。
            self.items = _images.capture(self)
        # 更新 self.meta['transcript_edit_pending']，写入 self.edited_pending。
        self.meta["transcript_edit_pending"] = self.edited_pending
        # self.items 写入会话历史文件
        raw = write_json(self.h / "transcript.json", {"items": self.items})
        # 会话历史字节
        self.saved_bytes = len(raw)
        # 
        self.transcript_sha = sha(raw)
        # 历史条目数
        self.saved_len = len(self.items)
        # 更新共享 self.meta['transcript_sha']
        self.meta["transcript_sha"] = self.transcript_sha
        # 当前轮保存正常，而且历史里没有尚未被模型 API 接受的编辑，才把它记为“last good”。
        # 如果用户编辑过历史，但模型 API 还没接受这份新历史，程序不会马上覆盖备份。这样后面若 API 拒绝这份编辑，仍能恢复到之前确认可用的版本。用户编辑后的 transcript.json 即使是合法 JSON，也可能不符合 API 要求，例如工具调用和结果不匹配。API 拒绝这份历史时，代码会从 transcript.last_good.json 恢复旧历史、记录“编辑被拒”的说明，然后再试。启动时若历史文件无法解析，它也会用这份备份恢复。
        if good and not self.edited_pending:
            # 更新最后一份已确认可用的会话历史备份
            shutil.copyfile(self.h / "transcript.json", self.state_dir / "transcript.last_good.json")

    # 加载编辑的会话历史
    # load_transcript_if_edited：用哈希发现历史编辑并接纳；保留保存后新产生的尾部，避免丢失本轮工具结果。
    # 这里的 saved_len 是上次写入 transcript.json 时，历史里有多少条目。
    # 它把内存历史分成两段：- self.items[:self.saved_len]：已经保存到文件里的部分。- self.items[self.saved_len:]，也就是 tail：文件保存后，本轮刚产生、还没写进文件的部分。如果用户在本轮运行期间编辑了 transcript.json，代码会用文件里的 items 替换已保存部分，再把 tail 接回去：self.items = items + tail
    # 直接加载文件会丢掉 tail，也就是可能丢掉当前轮已经产生的模型回复或工具结果。这个合并逻辑是为了保留它们。若是在两轮之间编辑，通常没有保存的本轮尾部，tail 就是空的。
    def load_transcript_if_edited(self, when: str = "before the call") -> None:
        """Adopt an edited transcript.json. Items appended since the file was written (this turn's model output and tool
        results, when the edit happened mid-turn through bash) are kept after the edited items."""
        # 当前会话历史路径
        p = self.h / "transcript.json"
        try:
            # raw：尚未解析或规范化的原始输入；此处设为 读取原始字节：p。
            raw = p.read_bytes()
        # 捕获 FileNotFoundError，在此执行对应的处理策略。
        except FileNotFoundError:
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # 会话历史和当前会话记录的一致
        if sha(raw) == self.transcript_sha:
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # tail：保留的尾部；此处设为 self.items 中 self.saved_len: 对应的部分。
        tail = self.items[self.saved_len:]
        try:
            # data：本次读写的数据；此处设为 解析 JSON 文本：json（把字节解码为文本：raw（文本 'utf-8'））。
            data = json.loads(raw.decode("utf-8"))
            # items：待处理条目列表；此处设为 按 调用 isinstance（data, dict） 得到的结果 选择两个候选值之一。
            items = data["items"] if isinstance(data, dict) else data
            # 分支条件：调用 isinstance（items, list） 得到的结果 不成立 或 调用 all（(isinstance(i, dict) for i in items)） 得到的结果 不成立。
            # 推导式变量 i：从 items 逐项取得；仅在本推导式中使用。
            if not isinstance(items, list) or not all(isinstance(i, dict) for i in items):
                # 抛出 调用 ValueError（文本 'expected {"items": [ {...}, ... ]}'） 得到的结果，让上层按错误路径处理。
                raise ValueError("expected {\"items\": [ {...}, ... ]}")
        # 捕获 Exception，在此执行对应的处理策略。
        except Exception as exc:  # noqa: BLE001
            # - 会话内容仍是内存中的旧 self.items，因为新文件解析失败，无法加载。
            self.notes.append(f"[harness] transcript.json was edited but could not be loaded ({exc}); the previous transcript is used.")
            # 被设成坏文件当前的哈希，只是记下“磁盘上现在这份文件的版本”，这样下次检查到同一份坏文件时，哈希相同，就不会重复尝试解析、反复追加同一条提示。如果文件后来被修好、内容哈希变了，程序仍会再次尝试加载。
            # 所以它没有把坏文件当成新的会话历史，也没有更新 meta.json；只是更新了检测文件变化用的基准。严格说，这个变量此时不再表示“当前已加载历史的哈希”，而表示“最近处理过的磁盘历史版本”。
            self.transcript_sha = sha(raw)
            return
        # before：变更前的状态；此处设为 self.saved_len。
        before = self.saved_len
        # old：旧值或旧状态；此处设为 self.items 中 :before 对应的部分。
        old = self.items[:before]
        # 在记录一次会话历史编辑事件，供后续排查和追踪
        self.trace.edit(self.meta["turn"], when, old, items)
        # 更新当前内存中的会话历史：tail 合并确实是在处理一个边缘并发场景，属于一种兜底策略。它选择“采用文件里改过的历史，同时保留正在进行的这一轮已经产生的内容”。
        # 因为这个项目把 transcript.json 设计成可编辑的会话上下文文件，不是只能由程序内部维护的历史数据库。提示词明确告诉模型：可以编辑它来删减、缩短或重排上下文，改动会用于下一次请求。
        self.items = items + tail
        # self.transcript_sha：最近保存的历史文件哈希，用于识别磁盘上的外部编辑
        self.transcript_sha = sha(raw)
        # self.edited_pending：历史编辑是否还没有经过模型 API 接受确认；此处设为 真值 True。
        self.edited_pending = True
        # 更新 self.meta['transcript_edits']：self.meta['transcript_edits'] += 1；在原有值上应用本次变化。
        self.meta["transcript_edits"] += 1
        # kept：保留下来的条目；此处设为 按 tail 选择两个候选值之一。
        kept = f"; the {len(tail)} items of the current turn were appended after them" if tail else ""
        # self.notes.append：追加到集合，留给后续步骤处理。
        self.notes.append(f"[harness] loaded your edited transcript.json ({before} -> {len(items)} items{kept}).")
        # tokens: the context before the edit (the last request's real input, or the previous edit's estimate when
        # two edits come before the next request), and an estimate of the edited context until the next request
        # t0：计时起点；此处设为 self.context_est 或 转换成整数（self.meta.get('last_context_tokens') 或 0）。
        t0 = self.context_est or int(self.meta.get("last_context_tokens") or 0)
        # t1：计时终点；此处设为 调用 estimate_tokens（t0, old） 得到的结果。
        # i0：i0；此处设为 调用 estimate_tokens（t0, old） 得到的结果。
        # i1：i1；此处设为 调用 estimate_tokens（t0, old） 得到的结果。token估算和图片数量
        t1, i0, i1 = estimate_tokens(t0, old, items) 
        # self.context_est：编辑历史后的临时上下文估算，等待真实请求用量校准；此处设为 t1。
        self.context_est = t1
        # the model viewing images (adding them, as the prompt says to) rather than editing what it has seen
        # viewed：viewed；此处设为 按 when 不等于 文本 'between turns' 选择两个候选值之一。
        viewed = viewed_images(old, items) if when != "between turns" else None
        # self.journal：追加事件日志，供历史回放与诊断使用。
        self.journal("transcript_edit", when=when, items_before=before, items_after=len(items), tail=len(tail),
                     bytes_before=self.saved_bytes, bytes_after=len(raw), tokens_before=t0 or None, tokens_after_est=t1,
                     images_before=i0, images_after=i1, viewed=viewed)
        # self.observe：向界面观察器发送事件。
        self.observe("transcript_edit", when=when, before=before, after=len(items), bytes_before=self.saved_bytes,
                     bytes_after=len(raw), tokens_before=t0 or None, tokens_after_est=t1, images_before=i0,
                     images_after=i1, viewed=viewed)

    # sync() 用来检查同一个会话是否被另一个 Freehand 进程更新，例如终端和浏览器同时打开同一会话时，确保当前进程接下来使用的历史记录是最新的。它会：1. 读取 meta.json 里的 transcript_sha，并与当前进程记住的哈希比较。2. 如果哈希不同，再检查磁盘上的 transcript.json 是否确实对应 meta.json 中的哈希。这样可以避免读到文件写入一半等不一致状态。3. 确认后调用 load_state() 重新加载会话状态，并清空 context_est，让后续请求重新估算上下文大小。4. 有状态更新时返回 True；没发现更新或文件校验失败时返回 False。它在开始新一轮处理前、会话锁内调用。用户直接编辑 transcript.json 的情况，则由旁边的 load_transcript_if_edited() 处理
    def sync(self) -> bool:
        """Between turns: take up what another Freehand process did with this session since this one last saved it
        (the terminal and the browser both open on it). That process saved its transcript and, with it, its hash in
        meta.json; a person's edit of transcript.json leaves meta.json as it was, and is taken up as an edit."""
        # disk：disk；此处设为 调用 read_json（由 self.state_dir / 'meta.json' 计算得到的值, 空值 None） 得到的结果。None 是默认值参数。
        disk = read_json(self.state_dir / "meta.json", None)
        # theirs：另一方内容；此处设为 按 调用 isinstance（disk, dict） 得到的结果 选择两个候选值之一。
        theirs = disk.get("transcript_sha") if isinstance(disk, dict) else None
        # 磁盘 meta.json 的哈希和当前进程内存里记住的哈希。这两个不同通常表示另一个 Freehand 进程保存过会话；它接着会核对 transcript.json 是否匹配磁盘 meta.json 的记录。
        if not theirs or theirs == self.transcript_sha:
            # 将 假值 False 返回给调用方；本函数到此结束。
            return False
        # transcript.json 和 meta.json 是同一会话的多个 Freehand 进程共用这两个文件，为避免乱套，写入前会先拿同一个会话锁；同一时刻只有一个进程能进入这段会话操作。另一个进程等锁释放后，调用 sync() 检查文件版本并重新加载，再继续操作。当前代码用锁避免两个进程同时写，但允许它们轮流操作同一会话，所以才需要 sync()
        # 存的东西不同：- transcript.json：会话内容，主要是模型对话历史（items）。恢复会话或发起下一次请求时会用到它；- meta.json：会话状态和统计信息，也记录 transcript_sha，即最近保存的 transcript.json 内容的哈希。之所以比较两者，是为了确认对话历史文件和元数据是同一次保存留下的一致状态。另一个 Freehand 进程保存会话时，会更新对话历史及其哈希。当前进程读到新的哈希后，再自己计算 transcript.json 的哈希；两者相同，才重新加载状态。如果只看 meta.json，可能会遇到历史文件还没写完、缺失或内容不匹配的情况。这个校验能避免在这种状态下加载它。
        try:
            # 这行是在校验磁盘上的 transcript.json 是否与 meta.json 记录的哈希一致：如果两者不同，就返回 False，不重新加载状态。也就是说，虽然 meta.json 看起来有更新，但对应的历史文件内容对不上，当前进程暂时不采纳这次更新。若文件不存在，也会被下面的 except FileNotFoundError 捕获并返回 False。
            if sha((self.h / "transcript.json").read_bytes()) != theirs:
                # 将 假值 False 返回给调用方；本函数到此结束。
                return False
        except FileNotFoundError:
            # 将 假值 False 返回给调用方；本函数到此结束。
            return False
        # self.load_state：让当前进程加载磁盘上的新状态 。sync() 会检查同一会话的历史是否被另一个 Freehand 进程保存更新；确认 meta.json 记录的哈希和 transcript.json 内容一致后，就重新加载会话状态。如果没发现这种更新，或者两边哈希对不上，它就不加载，返回 False。调用处紧接着会运行 load_transcript_if_edited()，单独检查 transcript.json 有没有变化
        self.load_state()
        # 加载新的上下文后要重置，以便重新调用模型时估算
        self.context_est = None
        # 将 真值 True 返回给调用方；本函数到此结束。
        return True

    # save_meta：保存meta；封装Agent 核心循环中的这一处理环节。
    def save_meta(self) -> None:
        # 更新 self.meta['elapsed_s']
        self.meta["elapsed_s"] = round(now() - self.meta["t0"], 1)
        # write_json：执行写入JSON，传入 由 self.state_dir / 'meta.json' 计算得到的值, self.meta。
        write_json(self.state_dir / "meta.json", self.meta)

    # load_state：恢复已保存历史与元数据，再与当前运行环境建立一致状态。
    def load_state(self) -> bool:
        """Resume after a restart. Returns True when a previous state existed."""
        # meta：会话统计与状态元数据
        meta = read_json(self.state_dir / "meta.json", None)
        # 分支条件：meta 不成立。
        if not meta:
            # 将 假值 False 返回给调用方；本函数到此结束。
            return False
        # self.meta.update：合并新字段或新成员。
        self.meta.update(meta)
        # self.edited_pending：历史编辑是否还没有经过模型 API 接受确认；此处设为 转换成真假值
        self.edited_pending = bool(self.meta.get("transcript_edit_pending"))
        # p：当前路径或处理对象；此处设为 由 self.h / 'transcript.json' 计算得到的值。
        p = self.h / "transcript.json"
        # 分支条件：检查路径是否存在：p。
        if p.exists():
            # raw：尚未解析或规范化的原始输入；此处设为 读取原始字节：p。
            raw = p.read_bytes()
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # self.items：当前服务商原生格式的模型历史，下一次请求以它为基础
                self.items = json.loads(raw.decode("utf-8"))["items"]
                # self.transcript_sha：最近保存的历史文件哈希，用于识别磁盘上的外部编辑
                self.transcript_sha = sha(raw)
            # 捕获 Exception，在此执行对应的处理策略。
            except Exception:  # noqa: BLE001
                # good：good；此处设为 由 self.state_dir / 'transcript.last_good.json' 计算得到的值。
                good = self.state_dir / "transcript.last_good.json"
                # 更新 self.items，采用 解析 JSON 文本：json（读取 UTF-8 等指定编码的文本：good） 中 文本 'items' 对应的部分。
                self.items = json.loads(good.read_text(encoding="utf-8"))["items"]
                # 更新 self.transcript_sha，采用 文本 ''。
                self.transcript_sha = ""
            # self.saved_len：最近保存的历史条目数，编辑合并时用来找出新增尾部；此处设为 计算长度（self.items）。
            self.saved_len = len(self.items)
        # 将 真值 True 返回给调用方
        return True

    # ---- model ------------------------------------------------------------------------------------------------------ #
    # credentials：credentials；封装Agent 核心循环中的这一处理环节。
    # 参数 force_refresh：强制刷新。
    def credentials(self, force_refresh: bool = False) -> tuple[str | None, str]:
        """The secret for the next call and which credential it is: "chatgpt", "google", "api_key" or "none"."""
        # 分支条件：self.provider.name 等于 _providers.COPILOT。
        if self.provider.name == _providers.COPILOT:
            # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
            return None, "copilot"
        # mode：当前处理模式；此处设为 转换成文本（从 self.cfg 读取键 'auth'，缺失时得到 None 或 文本 'auto'）。
        mode = str(self.cfg.get("auth") or "auto")
        # 分支条件：mode 等于 文本 'google'。
        if mode == "google":
            # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
            return _auth.google_token(force_refresh), "google"
        # 分支条件：调用 plan_signs（self.cfg） 得到的结果。
        if plan_signs(self.cfg):
            # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
            return _auth.Store().access_token(force_refresh), "chatgpt"
        # 分支条件：mode 属于 包含 2 项的元组。
        if mode in ("auto", "api_key"):
            # key：查找键；此处设为 调用 _providers.api_key（调用 _providers.key_env（self.cfg, self.provider） …） 得到的结果。
            key = _providers.api_key(_providers.key_env(self.cfg, self.provider))
            # 分支条件：key。
            if key:
                # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
                return key, "api_key"
        # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
        return None, "none"

    # _retry_limit：重试上限；封装Agent 核心循环中的这一处理环节。
    # 参数 key：查找键。
    def _retry_limit(self, key: str) -> int:
        # value：当前待处理的值；此处设为 从 self.cfg 读取键 key，缺失时得到 None。
        value = self.cfg.get(key)
        # default：未配置时采用的默认值；此处设为 DEFAULT_CONFIG 中 key 对应的部分。
        default = DEFAULT_CONFIG[key]
        # 将 调用 min（100, 调用 max（0, 转换成整数（default if value is None e…） 得到的结果 返回给调用方；本函数到此结束。
        return min(100, max(0, int(default if value is None else value)))

    # _backoff：在两次重试之间等待，并持续允许用户取消。
    # 参数 wait：等待。
    # 参数 reason：状态或错误原因。
    # 参数 attempt：尝试。
    # 参数 status：操作状态。
    # 参数 detail：详细信息。
    # 参数 layer：layer。
    # 参数 max_retries：最大重试。
    def _backoff(self, wait: float, reason: str, attempt: int, status: int | None = None, detail: str = "",
                 *, layer: str = "stream", max_retries: int | None = None) -> bool:
        # An explicitly configured legacy budget remains an additional cap on waits, not a request deadline.
        # 配置的等待处理时间
        budget = self.cfg.get("retry_budget_s")
        # 超过了处理等待时间
        if budget is not None and self._retry_waited + wait > float(budget):
            # 将 假值 False 返回给调用方；本函数到此结束。
            return False
        # 
        self.log(f"model call failed ({reason}); retrying in {wait:g}s ({layer} retry {attempt + 1})")
        # self.observe：向界面观察器发送事件。
        self.observe("retry", reason=reason, status=status, wait_s=wait, attempt=attempt + 1,
                     detail=detail[:2000], layer=layer, max_retries=max_retries,
                     retry_at=time.time() + wait, waiting_for_network=layer == "connection")
        # 等待
        self._sleep(wait)
        # 更新本轮 self._retry_waited，下一次模型调用会重置为 0。
        self._retry_waited += wait
        # 原因是 HTTP 429（限流）或 5xx（服务端错误），就累计等待次数和总等待秒数。
        # 会话累计统计：记录整个会话里因 429 或 5xx 等待了几次、总共等了多久，保存到 meta.json。
        # 这两个字段只有累加和保存，没有被其他逻辑读取；所以目前它们不控制重试，也看不出有界面在展示。现在更像是留在会话元数据里的统计记录
        if status == 429 or (status is not None and status >= 500):
            self.meta["throttle_waits"] += 1
            # 更新 self.meta['throttle_wait_s']：self.meta['throttle_wait_s'] += wait；在原有值上应用本次变化。
            self.meta["throttle_wait_s"] += wait
        return True

    # fallback_http：服务端不支持 WebSocket 时记住回退状态，避免每轮重复失败握手。
    # 参数 detail：详细信息。
    def fallback_http(self, detail: str) -> None:
        # self._ws_off：本会话是否已因不支持 WebSocket 而回退到 HTTP；此处设为 真值 True。
        self._ws_off = True
        # message：消息文本或消息对象；此处设为 文本 'Falling back from WebSockets to HTTPS …。
        message = "Falling back from WebSockets to HTTPS transport."
        # self.log：执行日志，传入 按变量插值得到的文本。
        self.log(f"{message} {detail}")
        # self.observe：向界面观察器发送事件。
        self.observe("transport_fallback", message=message, detail=detail[:2000])

    # _send_once：发起一次实际协议调用；跟踪本次请求，供诊断、计费和取消使用。
    # 参数 token：当前认证令牌或协议标记。
    # 参数 kind：条目或事件类型。
    def _send_once(self, token: str | None, kind: str) -> dict[str, Any]:
        # 
        t1 = now()
        # 
        # 
        self._req, self._summary = None, ""
        # self._pending_summaries：尚待处理的推理摘要文本；此处设为 空列表。
        self._pending_summaries = []
        # self._response_started：响应开始时间；此处设为 假值 False。
        self._response_started = False
        # self._last_transport：上次transport；此处设为 文本 'http'。
        self._last_transport = "http"

        try:
            # 向模型发起请求
            out = self.provider.send(self._summary_request or self, token, kind)
        # 捕获 BaseException，在此执行对应的处理策略。
        # 异常变量 exc：保留本次失败原因，供此处理分支使用。
        except BaseException as exc:
            # self._outcome：执行outcome，传入 假值 False。
            self._outcome(False, latency_s=round(now() - t1, 3), error_type=type(exc).__name__,
                          status=getattr(exc, "status", None), code=getattr(exc, "code", None),
                          error=str(getattr(exc, "body", None) or exc))
            raise
        # 调用模型成功响应
        # 响应延时
        out["_latency_s"] = now() - t1
        # self._outcome：执行outcome，传入 真值 True。
        # 推导式变量 k：从 ('incomplete_details', 'refusal', 'stop_reason') 逐项取得；仅在本推导式中使用。
        self._outcome(True, latency_s=round(out["_latency_s"], 3), status=out.get("status"),
                      output=out.get("output"), usage=out.get("usage"),
                      **{k: out[k] for k in ("incomplete_details", "refusal", "stop_reason") if out.get(k)})
        # 流式响应中收到 reasoning summary 时，代码会先把它们暂存在 self._pending_summaries。这段是在请求成功后，把暂存的内容逐条记入 journal，再清空暂存列表，避免它们残留到下一次请求或被重复记录。
        # 这些是日志事件，不是追加到 self.items 的对话消息
        for summary in self._pending_summaries:
            # self.journal：追加事件日志，供历史回放与诊断使用。
            self.journal("reasoning", text=summary)
        # 更新 self._pending_summaries，采用 空列表。
        self._pending_summaries = []
        # 将 out 返回给调用方；本函数到此结束。
        return out

    # 向模型发起请求
    # 参数 token：当前认证令牌或协议标记。
    # 参数 kind：类型。
    def _send_request(self, token: str | None, kind: str) -> dict[str, Any]:
        # 最大请求次数
        limit = self._retry_limit("request_max_retries")
        # 遍历 生成整数遍历范围（由 limit + 1 计算得到的值）；逐项处理以保留条目之间的对应关系。
        # 尝试=初次+重试
        for attempt in range(limit + 1):

            self._check_cancel()

            try:
                # 发送一次请求得到的结果 返回给调用方
                return self._send_once(token, kind)
            # 捕获 _providers.HTTPStatusError，在此执行对应的处理策略。
            # 异常变量 exc：保留本次失败原因，供此处理分支使用。
            except _providers.HTTPStatusError as exc:
                # err：错误信息；此处设为 调用 ModelError（exc.status, exc.body） 得到的结果。
                err = ModelError(exc.status, exc.body)
                # Some servers (Apple's `fm serve`) report an overflow as a 5xx; resending cannot make it fit.
                # 如果是 4xx、错误码属于不可重试类型、请求超出上下文窗口，或重试次数已用完，就不再重试，直接抛出错误。
                # 不可重试直接异常直接抛出
                if exc.status < 500 or err.code in NON_RETRYABLE_CODES or _compaction.overflow(err) or attempt == limit:
                    # 继续向上抛出当前异常，保留原始错误上下文。
                    raise
                # wait：等待重试时间间隔
                wait = exc.retry_after if exc.retry_after is not None else retry_delay(attempt)
                # 分支条件：调用 self._backoff（wait, 按变量插值得到的文本） 得到的结果 不成立。
                if not self._backoff(wait, f"HTTP {exc.status}", attempt, exc.status, error_detail(exc.body),
                                     layer="request", max_retries=limit):
                    # 抛出 调用 self._gave_up（err） 得到的结果，让上层按错误路径处理。
                    raise self._gave_up(err) from None
            # 捕获 NETWORK_ERRORS，在此执行对应的处理策略。
            # 网络错误
            except NETWORK_ERRORS as exc:

                self._check_cancel()
                # 断请求失败是不是网络类问题，例如连接失败、超时、URL 错误或 SSL 错误；是的话，_send_request() 会按可重试错误处理。否则直接抛出异常
                if not network_error(exc):
                    raise
                # 可重试异常
                # cause：异常原因
                cause = getattr(exc, "reason", exc)
                # ssl认证错误
                if isinstance(cause, ssl.SSLCertVerificationError):
                    # 抛出 调用 ModelError（0, 调用 _connection_problem（exc） 得到的结果） 得到的结果，让上层按错误路径处理。
                    raise ModelError(0, _connection_problem(exc)) from None
                # 请求还没开始返回内容时，网络失败可以在 _send_request() 里直接重试。若响应已经开始流式返回，之后又断网，应用可能已经收到部分内容；这时把它当成普通连接失败重试，可能重复请求或造成部分响应处理混乱。
                if self._response_started:
                    # 所以这里把它标成 StreamInterrupted，交给外层 call_model() 的专门恢复逻辑处理。它表示“响应流中途断了”，不代表整个流程一定不再重试。（当前方法仅处理网络原因重试）
                    raise StreamInterrupted(_connection_problem(exc)) from None
                # 判断：连接是否被拒绝，并且 api_base 是否指向本机地址（如 localhost 或 127.x.x.x）
                # 用来识别“配置了本地模型服务，但那个地址上没有服务在监听”的情况。识别到后会限制重试，避免按普通网络故障一直等、一直重试
                local = refused_here(exc, self.cfg.get("api_base"))
                # 表示如果是本机服务拒绝连接，最多尝试 LOCAL_REFUSED_TRIES 次（这里是 3 次），就提前停止；即使通用的 request_max_retries 设得更多，也不会继续重试。（一般本机不会有网络问题，所以出错无需过多的重试）
                if local and attempt >= LOCAL_REFUSED_TRIES - 1:
                    # 抛出 调用 self._gave_up（exc） 得到的结果，让上层按错误路径处理。
                    raise self._gave_up(exc, local=True) from None
                # 重试最多次数，由上游调用处继续处理
                if attempt == limit:
                    raise
                # 分支条件：调用 self._backoff（调用 retry_delay（attempt） 得到的结果, 调用 _connection_p…） 得到的结果 不成立。
                if not self._backoff(retry_delay(attempt), _connection_problem(exc), attempt,
                                     layer="request", max_retries=min(limit, 2) if local else limit):
                    # 抛出 调用 self._gave_up（exc） 得到的结果，让上层按错误路径处理。
                    raise self._gave_up(exc) from None
        # 抛出 调用 AssertionError（文本 'request retry loop exhausted'） 得到的结果，让上层按错误路径处理。
        raise AssertionError("request retry loop exhausted")

    # _gave_up：gaveup；封装Agent 核心循环中的这一处理环节。
    # 参数 last：最后一项或上次状态。
    # 参数 local：本地。
    def _gave_up(self, last: Exception | None, local: bool = False) -> ModelError:
        # waited：waited；此处设为 按变量插值得到的文本。
        waited = f"after retrying for {self._retry_waited:.0f}s"
        # 模型错误
        if isinstance(last, ModelError):
            # err：错误信息；此处设为 调用 ModelError（last.status, last.body） 得到的结果。
            err = ModelError(last.status, last.body)
        # 本机模型错误
        elif local:
            # 依赖在本区域集中引入；运行时模块优先使用标准库，便于复制到任务容器执行。
            from urllib.parse import urlparse
            # where：目标位置；此处设为 调用 urlparse（转换成文本（self.cfg.get('api_base') 或 ''）） 得到的结果。
            where = urlparse(str(self.cfg.get("api_base") or ""))
            # 更新 err，采用 调用 ModelError（0, 按变量插值得到的文本） 得到的结果。
            err = ModelError(0, f"nothing is listening at {where.netloc or where.path} (the connection was refused). "
                                "That address is on this machine: start the server there (a gateway such as LiteLLM, "
                                "or Ollama), or point api_base at the right port. Not retried for longer, because "
                                "waiting does not start a server")
        else:# 其他错误
            # 更新 err，采用 调用 ModelError（0, 调用 _connection_problem（last） 得到的结果） 得到的结果。
            err = ModelError(0, _connection_problem(last))

        err.retried_s = self._retry_waited
        # self.log：执行日志，传入 按变量插值得到的文本。
        self.log(f"model call failed {waited}: {err}")

        return err

    # failure_text：失败文本；封装Agent 核心循环中的这一处理环节。
    # 参数 exc：捕获的异常，供此分支诊断和分类。
    def failure_text(self, exc: ModelError) -> str:
        """A failed model call in words the person can act on: who answered, what it means, the service's own
        message, and what to do; the raw body stays in the call trace."""
        # 依赖在本区域集中引入；运行时模块优先使用标准库，便于复制到任务容器执行。
        from urllib.parse import urlparse
        # host：目标主机名；此处设为 urlparse(str(self.cfg.get('api_base') or '')).hostname 或 文本 'the service'。
        host = urlparse(str(self.cfg.get("api_base") or "")).hostname or "the service"
        # detail：详细信息；此处设为 按 exc.status 选择两个候选值之一。
        detail = error_detail(exc.body) if exc.status else exc.body
        # a sentence ends with a full stop, unless it ends with a link, which the stop would break when clicked
        # 更新 detail，采用 按 调用 detail.endswith（('.', '!', '?')） 得到的结果 或 … 选择两个候选值之一。
        detail = detail if detail.endswith((".", "!", "?")) or re.search(r"https?://\S+$", detail) else detail + "."
        # chatgpt：chatgpt；此处设为 从 self.meta 读取键 文本 'auth'，缺失时得到 None 等于 文本 'chatgpt'。
        chatgpt = self.meta.get("auth") == "chatgpt"
        # env：子进程环境变量；此处设为 调用 _providers.key_env（self.cfg, self.provider） 得到的结果。
        env = _providers.key_env(self.cfg, self.provider)
        # retried：retried；此处设为 按 exc.retried_s 选择两个候选值之一。
        retried = f", still after retrying for {exc.retried_s:.0f}s" if exc.retried_s else ""
        # status：操作状态；此处设为 exc.status。
        status = exc.status
        # 分支条件：status 等于 0。
        if status == 0:
            # 将 按变量插值得到的文本 返回给调用方；本函数到此结束。
            return f"No answer from {host}{retried}: {detail}"
        # 分支条件：status 等于 401 且 self.provider.name 等于 _providers.COPILOT。
        if status == 401 and self.provider.name == _providers.COPILOT:
            # 将 文本 'GitHub Copilot sign-in was not accepte… 返回给调用方；本函数到此结束。
            return "GitHub Copilot sign-in was not accepted. Run `freehand login copilot` to sign in again."
        # 分支条件：status 等于 401。
        if status == 401:
            # 分支条件：chatgpt 不成立 且 env 不成立。
            if not chatgpt and not env:
                # nothing was sent to refuse: the provider's own key stays with the provider's own address
                # 将 按变量插值得到的文本 返回给调用方；本函数到此结束。
                return (f"{host} asked for an API key and none was sent (HTTP 401): {detail} Name the variable that "
                        'holds the key for this address with --api-key-env (or "api_key_env" in config.json).')
            # fix：fix；此处设为 按 chatgpt 选择两个候选值之一。
            fix = (f"Run {self.login_hint} to sign in again." if chatgpt else
                   f"Check the key in ${env}, or save a new one with {self.login_hint}.")
            # 将 按变量插值得到的文本 返回给调用方；本函数到此结束。
            return f"{host} did not accept the {'ChatGPT sign-in' if chatgpt else 'API key'} (HTTP 401): {detail} {fix}"
        # 分支条件：status 等于 402 或 exc.code 等于 文本 'insufficient_quota'。
        if status == 402 or exc.code == "insufficient_quota":
            # 将 按变量插值得到的文本 返回给调用方；本函数到此结束。
            return f"{host} says the account has no credit or quota left (HTTP {status}): {detail}"
        # 分支条件：status 等于 403。
        if status == 403:
            # 将 按变量插值得到的文本 返回给调用方；本函数到此结束。
            return f"{host} refused the request (HTTP 403): {detail}"
        # 分支条件：status 等于 404。
        if status == 404:
            # 将 按变量插值得到的文本 返回给调用方；本函数到此结束。
            return (f"{host} does not know the model {self.cfg.get('model')!s} or the address (HTTP 404): {detail} "
                    "Pick another model with /model, or check api_base.")
        # 分支条件：status 等于 413。
        if status == 413:
            # 将 按变量插值得到的文本 返回给调用方；本函数到此结束。
            return f"The request is too large for {host} (HTTP 413): {detail}"
        # 分支条件：status 等于 429。
        if status == 429:
            # 将 按变量插值得到的文本 返回给调用方；本函数到此结束。
            return f"{host} is limiting requests from this account (HTTP 429){retried}: {detail}"
        # 分支条件：status 不小于 500。
        if status >= 500:
            # 将 按变量插值得到的文本 返回给调用方；本函数到此结束。
            return f"{host} is failing (HTTP {status}){retried}: {detail}"
        # 分支条件：status 等于 200。
        if status == 200:
            # 将 按变量插值得到的文本 返回给调用方；本函数到此结束。
            return f"{host} sent a reply that could not be read{retried}: {detail}"
        # 将 按变量插值得到的文本 返回给调用方；本函数到此结束。
        return f"{host} answered HTTP {status}: {detail}"

    # call_model：选择认证与服务商并发起请求；将网络重试与工具执行分开处理。
    def call_model(self) -> dict[str, Any]:
        # force_refresh：强制刷新；此处设为 假值 False。
        # refreshed：refreshed；此处设为 假值 False。
        force_refresh = refreshed = False
        # unreadable：unreadable；此处设为 0。
        # retries：重试；此处设为 0。
        # connection_retries：连接重试；此处设为 0。
        unreadable = retries = connection_retries = 0
        # limit：本次操作上限；此处设为 调用 self._retry_limit（文本 'stream_max_retries'） 得到的结果。
        limit = self._retry_limit("stream_max_retries")
        # 设置包含重试的等待时间
        self._retry_waited = 0.0
        # last：最后一项或上次状态；此处设为 空值 None。
        last: Exception | None = None
        # 
        while True:
            # 再次检查是否取消
            self._check_cancel()
            # retry_after：重试之后；此处设为 空值 None。
            # status：操作状态；此处设为 空值 None。
            # detail：详细信息；此处设为 文本 ''。
            retry_after, status, detail = None, None, ""
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # token：当前认证令牌或协议标记；此处设为 调用 self.credentials（force_refresh） 得到的结果。
                # kind：条目或事件类型；此处设为 调用 self.credentials（force_refresh） 得到的结果。
                token, kind = self.credentials(force_refresh)
            # 捕获 _auth.NeedLogin，在此执行对应的处理策略。
            except _auth.NeedLogin:
                # 继续向上抛出当前异常，保留原始错误上下文。
                raise
            # 捕获 _auth.AuthError，在此执行对应的处理策略。
            # 异常变量 exc：保留本次失败原因，供此处理分支使用。
            except _auth.AuthError as exc:
                # self._check_cancel：在继续昂贵操作前响应用户取消。
                self._check_cancel()
                # 分支条件：retries 不小于 limit 或 调用 self._backoff（retry_delay(retries), f'sign-in refresh: {exc}'） 得到的结果
                # 不成立。
                if retries >= limit or not self._backoff(retry_delay(retries), f"sign-in refresh: {exc}", retries,
                                                         max_retries=limit):
                    # 抛出 调用 self._gave_up（exc） 得到的结果，让上层按错误路径处理。
                    raise self._gave_up(exc) from None
                # 更新 retries：retries += 1；在原有值上应用本次变化。
                retries += 1
                # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                continue
            # 更新 force_refresh，采用 假值 False。
            force_refresh = False
            # 更新 self.meta['auth']，写入 kind。
            self.meta["auth"] = kind

            try:
                # 发送请求得到的结果 返回给调用方；本函数到此结束。
                return self._send_request(token, kind)
            # 捕获 json.JSONDecodeError，在此执行对应的处理策略。
            # 异常变量 exc：保留本次失败原因，供此处理分支使用。
            except json.JSONDecodeError as exc:

                self._check_cancel()
                # 更新 unreadable：unreadable += 1；在原有值上应用本次变化。
                unreadable += 1
                # 更新 last，采用 调用 ModelError（200, 按变量插值得到的文本） 得到的结果。
                last = ModelError(200, f"the API returned a response that could not be parsed ({exc})")
                # 分支条件：unreadable 大于 1。
                if unreadable > 1:
                    # 抛出 last，让上层按错误路径处理。
                    raise last from None
                # reason：状态或错误原因；此处设为 文本 'the response could not be read'。
                reason, status = "the response could not be read", 200
            # 捕获 _providers.HTTPStatusError，在此执行对应的处理策略。
            # 异常变量 exc：保留本次失败原因，供此处理分支使用。
            except _providers.HTTPStatusError as exc:

                self._check_cancel()
                # 更新 last，采用 调用 ModelError（exc.status, exc.body） 得到的结果。
                last = ModelError(exc.status, exc.body)
                # 分支条件：exc.status 等于 401 且 kind 属于 包含 2 项的元组 且 refreshed 不成立。
                if exc.status == 401 and kind in ("chatgpt", "google") and not refreshed:
                    # 更新 refreshed, force_refresh，采用 真值 True。
                    refreshed = force_refresh = True

                    continue
                # 分支条件：last.code 属于 NON_RETRYABLE_CODES。
                if last.code in NON_RETRYABLE_CODES:
                    # 抛出 last，让上层按错误路径处理。
                    raise last from None
                # HTTP 5xx has already used its request retries. Only server advice permits another batch.
                # rate_limit：rate上限；此处设为 last.code 属于 包含 2 项的元组。
                rate_limit = last.code in ("rate_limit_exceeded", "rate_limit_error")
                # 分支条件：exc.status 属于 (408, 409) 或 （exc.status == 429 且 rate_limit） 或 （（exc.status == 429 or exc.status
                # >= …。
                if not (exc.status in (408, 409) or (exc.status == 429 and rate_limit)
                        or (exc.status == 429 or exc.status >= 500) and exc.retry_after is not None):
                    # 抛出 调用 self._gave_up（last） 得到的结果，让上层按错误路径处理。
                    raise self._gave_up(last) from None
                # 更新 retry_after, status，采用 包含 2 项的元组。
                retry_after, status = exc.retry_after, exc.status
                # reason：状态或错误原因；此处设为 按变量插值得到的文本。
                reason, detail = f"HTTP {status}", error_detail(exc.body)
            # 捕获 StreamFailure，在此执行对应的处理策略。
            # 异常变量 exc：保留本次失败原因，供此处理分支使用。
            except StreamFailure as exc:
                # self._check_cancel：在继续昂贵操作前响应用户取消。
                self._check_cancel()
                # 更新 last，采用 调用 ModelError（按 exc.code 等于 USAGE_LIMIT_CODE 选择两个候选值之一, exc.b…） 得到的结果。
                last = ModelError(429 if exc.code == USAGE_LIMIT_CODE else 200, exc.body)
                # 分支条件：exc.code 属于 NON_RETRYABLE_CODES 或 调用 image_input_error（exc.body） 得到的结果 或 调用
                # _compaction.overflow（la…。
                if (exc.code in NON_RETRYABLE_CODES or image_input_error(exc.body) or _compaction.overflow(last)
                        or (self.edited_pending and last.rejects_transcript_edit())):
                    # 抛出 last，让上层按错误路径处理。
                    raise last from None
                # 更新 retry_after，采用 exc.retry_after。
                retry_after = exc.retry_after
                # 分支条件：exc.code 属于 包含 2 项的元组 且 retry_after 是同一对象 空值 None。
                if exc.code in ("server_overloaded", "policy_capacity_unavailable") and retry_after is None:
                    # 抛出 last，让上层按错误路径处理。
                    raise last from None
                # reason：状态或错误原因；此处设为 按变量插值得到的文本。
                status, reason, detail = last.status, f"the stream failed ({exc.code})", error_detail(exc.body)
            # 捕获 StreamInterrupted，在此执行对应的处理策略。
            # 异常变量 exc：保留本次失败原因，供此处理分支使用。
            except StreamInterrupted as exc:
                # self._check_cancel：在继续昂贵操作前响应用户取消。
                self._check_cancel()
                # reason：状态或错误原因；此处设为 调用 _connection_problem（exc） 得到的结果。
                last, reason = exc, _connection_problem(exc)
                # 更新 detail，采用 转换成文本（exc）。
                detail = str(exc)
            # 捕获 Cancelled，在此执行对应的处理策略。
            except Cancelled:
                # 继续向上抛出当前异常，保留原始错误上下文。
                raise
            # 捕获 NETWORK_ERRORS，在此执行对应的处理策略。
            # 异常变量 exc：保留本次失败原因，供此处理分支使用。
            except NETWORK_ERRORS as exc:
                # self._check_cancel：在继续昂贵操作前响应用户取消。
                self._check_cancel()
                # reason：状态或错误原因；此处设为 调用 _connection_problem（exc） 得到的结果。
                last, reason = exc, _connection_problem(exc)
                # 分支条件：调用 refused_here（exc, 从 self.cfg 读取键 文本 'api_base'，缺失时得到 None） 得到的结果。
                if refused_here(exc, self.cfg.get("api_base")):
                    # 抛出 调用 self._gave_up（exc） 得到的结果，让上层按错误路径处理。
                    raise self._gave_up(exc, local=True) from None
                # 分支条件：调用 network_error（exc） 得到的结果 不成立。
                if not network_error(exc):
                    # 继续向上抛出当前异常，保留原始错误上下文。
                    raise
                # Timeouts have a bounded stream budget; a lost network can recover without a new user turn.
                # 分支条件：调用 connection_failure（exc） 得到的结果 且 从 self.cfg 读取键 文本 'unbounded_connection_retries'，缺失时用 真值
                # True。
                if connection_failure(exc) and self.cfg.get("unbounded_connection_retries", True):
                    # wait：等待；此处设为 调用 min（由 CONNECTION_RETRY_DELAY_S * 2 ** min(connectio…） 得到的结果。
                    wait = min(CONNECTION_RETRY_DELAY_S * 2 ** min(connection_retries, 4), 60.0)
                    # 分支条件：调用 self._backoff（wait, reason） 得到的结果 不成立。
                    if not self._backoff(wait, reason, connection_retries, detail=reason, layer="connection"):
                        # 结束当前循环，转到循环后面的处理。
                        break
                    # 更新 connection_retries：connection_retries += 1；在原有值上应用本次变化。
                    connection_retries += 1
                    # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                    continue
            # 捕获 Exception，在此执行对应的处理策略。
            except Exception:

                self._check_cancel()
                # 继续向上抛出当前异常，保留原始错误上下文。
                raise

            self._check_cancel()
            # 达到或者超过重试次数
            if retries >= limit:
                # 分支条件：调用 getattr（self, '_last_transport'） 得到的结果 等于 文本 'websocket' 且 调用 getattr（self, '_ws_off'） 得到的结果
                # 不成立。
                if getattr(self, "_last_transport", None) == "websocket" and not getattr(self, "_ws_off", False):
                    # 分支条件：retry_after 不是同一对象 空值 None。
                    if retry_after is not None:
                        # 分支条件：调用 self._backoff（retry_after, reason） 得到的结果 不成立。
                        if not self._backoff(retry_after, reason, retries, status, detail, max_retries=limit):
                            # 结束当前循环，转到循环后面的处理。
                            break
                    # self.fallback_http：执行备用HTTP，传入 detail 或 reason。
                    self.fallback_http(detail or reason)
                    # 更新 retries，采用 0。
                    retries = 0
                    # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                    continue
                # 结束当前循环，转到循环后面的处理。
                break
            # wait：等待；此处设为 按 retry_after 不是同一对象 空值 None 选择两个候选值之一。
            wait = retry_after if retry_after is not None else retry_delay(retries)
            # 分支条件：调用 self._backoff（wait, reason） 得到的结果 不成立。
            if not self._backoff(wait, reason, retries, status, detail, max_retries=limit):
                # 结束当前循环，转到循环后面的处理。
                break
            # 更新 retries：retries += 1；在原有值上应用本次变化。
            retries += 1
        # 抛出 调用 self._gave_up（last） 得到的结果，让上层按错误路径处理。
        raise self._gave_up(last)

    # sending：sending；封装Agent 核心循环中的这一处理环节。
    # 参数 body：请求、响应或文档正文。
    # 参数 key：查找键。
    # 参数 cache_points：缓存断点。
    def sending(self, body: dict[str, Any], key: str, cache_points: list[int] | None = None) -> None:
        """Called by the provider with the request exactly as it is about to go out; `key` names its item list, and
        `cache_points` the items sent with a prompt-cache breakpoint on their last block (Claude)."""
        # self._req：当前请求在调用跟踪中的编号；此处设为 调用 self.trace.request（body, key） 得到的结果。
        self._req = self.trace.request(body, key, self.meta["turn"], cache_points)

    # _outcome() 把一次模型请求的结果写入调用跟踪（trace）：成功时记录延迟、状态、用量和输出；失败时记录异常类型、状态码和错误信息。如果当前没有对应的请求编号 self._req，它就什么也不做。它负责记录诊断信息，不负责重试，也不修改对话历史
    # 参数 ok：是否成功。
    # 参数 fields：附加字段字典。
    def _outcome(self, ok: bool, **fields: Any) -> None:
        # 分支条件：self._req 不是同一对象 空值 None。
        if self._req is not None:
            # self.trace.response：执行响应，传入 self._req, ok。
            self.trace.response(self._req, ok, **fields)

    # _rates：rates；封装Agent 核心循环中的这一处理环节。
    # 参数 inp：输入 token 数。
    def _rates(self, inp: int) -> dict[str, Any]:
        # model：模型标识；此处设为 转换成文本（从 self.cfg 读取键 文本 'model'，缺失时得到 None）。
        model = str(self.cfg.get("model"))
        # pr：拉取请求；此处设为 从 self.cfg 读取键 文本 'pricing_per_token'，缺失时得到 None 或 从 PRICING 读取键 调用 base_mode…。
        pr = self.cfg.get("pricing_per_token") or PRICING.get(base_model(model)) or cached_pricing(model) or {}
        # 将 按 从 pr 读取键 'long'，缺失时得到 None 且 inp 大于 int(pr.g… 选择两个候选值之一 返回给调用方；本函数到此结束。
        return pr["long"] if pr.get("long") and inp > int(pr.get("long_above") or LONG_CONTEXT_ABOVE) else pr

    # account：把本次请求用量计入会话；区分缓存读写与普通输入以计算费用。
    # 参数 resp：服务端响应对象。
    # 参数 keepalive：保活。
    def account(self, resp: dict[str, Any], *, keepalive: bool = False) -> None:
        # u：当前用量或归一化进度；此处设为 从 resp 读取键 文本 'usage'，缺失时得到 None 或 空字典。
        u = resp.get("usage") or {}
        # inp：输入 token 数；此处设为 转换成整数（从 u 读取键 'input_tokens'，缺失时得到 None 或 0）。
        inp = int(u.get("input_tokens") or 0)
        # cached：缓存读取结果或命中计数，具体结构由右侧来源确定；此处设为 转换成整数（从 u.get('input_tokens_details') or {} 读取键 'cach…）。
        cached = int(((u.get("input_tokens_details") or {}).get("cached_tokens")) or 0)
        # written：缓存写入量或已写入数量；此处设为 转换成整数（从 u.get('input_tokens_details') or {} 读取键 'cach…）。
        written = int(((u.get("input_tokens_details") or {}).get("cache_write_tokens")) or 0)
        # out：逐步构建的输出；此处设为 转换成整数（从 u 读取键 'output_tokens'，缺失时得到 None 或 0）。
        out = int(u.get("output_tokens") or 0)
        # reasoning：推理；此处设为 转换成整数（从 u.get('output_tokens_details') or {} 读取键 'rea…）。
        reasoning = int(((u.get("output_tokens_details") or {}).get("reasoning_tokens")) or 0)
        # priced：priced；此处设为 转换成文本（从 self.cfg 读取键 文本 'model'，缺失时得到 None）。
        priced = str(self.cfg.get("model"))
        # rate：rate；此处设为 调用 self._rates（inp） 得到的结果。
        rate = self._rates(inp)
        # m：当前元数据或正则匹配结果；此处设为 self.meta。
        m = self.meta
        # reported_cost：reported费用；此处设为 从 u 读取键 文本 'cost_usd'，缺失时得到 None。
        reported_cost = u.get("cost_usd")
        # 分支条件：rate。
        if rate:
            # plain：纯文本；此处设为 调用 max（由 inp - cached - written 计算得到的值, 0） 得到的结果。
            plain = max(inp - cached - written, 0)          # input tokens neither read from nor written to the cache
            # cost：本次计算的费用；此处设为 由 plain * float(rate.get('input', 0)) + cached * float(rate.get… 计算得到的值。
            cost = (plain * float(rate.get("input", 0)) + cached * float(rate.get("cached_input", 0))
                    + written * float(rate.get("cache_write", rate.get("input", 0))) + out * float(rate.get("output", 0)))
            # has_cost：记录是否费用；此处设为 真值 True。
            has_cost = True
        # 分支条件：调用 isinstance（reported_cost, 包含 2 项的元组） 得到的结果。
        elif isinstance(reported_cost, (int, float)):
            # 更新 cost，采用 转换成浮点数（reported_cost）。
            cost = float(reported_cost)
            # 更新 has_cost，采用 真值 True。
            has_cost = True
        else:
            # 更新 cost，采用 0.0。
            cost = 0.0
            # 更新 has_cost，采用 假值 False。
            has_cost = False
            # 更新 m['cost_known']，写入 假值 False。
            m["cost_known"] = False
        # 更新 m['input_tokens']：m['input_tokens'] += inp；在原有值上应用本次变化。
        m["input_tokens"] += inp
        # 更新 m['cached_tokens']：m['cached_tokens'] += cached；在原有值上应用本次变化。
        m["cached_tokens"] += cached
        # 更新 m['cache_write_tokens']，写入 由 m.get('cache_write_tokens', 0) + written 计算得到的值。
        m["cache_write_tokens"] = m.get("cache_write_tokens", 0) + written
        # 更新 m['output_tokens']：m['output_tokens'] += out；在原有值上应用本次变化。
        m["output_tokens"] += out
        # 更新 m['reasoning_tokens']：m['reasoning_tokens'] += reasoning；在原有值上应用本次变化。
        m["reasoning_tokens"] += reasoning
        # 更新 m['cost_usd']，写入 调用 round（由 m['cost_usd'] + cost 计算得到的值, 6） 得到的结果。
        m["cost_usd"] = round(m["cost_usd"] + cost, 6)
        # 分支条件：keepalive。
        if keepalive:
            # Even a partial rewrite can cost more than many reads. Don't pay for another one.
            # hit：命中；此处设为 cached 不小于 self._last_cache_tokens 且 written 不成立 且 out 不成立。
            hit = cached >= self._last_cache_tokens and not written and not out
            # 分支条件：hit 不成立。
            if not hit:
                # self._last_wire：工具执行期间可保活的完整请求前缀，历史变化后不能直接复用；此处设为 空值 None。
                self._last_wire = None
            # 更新 m['cache_keepalives']，写入 由 m.get('cache_keepalives', 0) + 1 计算得到的值。
            m["cache_keepalives"] = m.get("cache_keepalives", 0) + 1
            # 更新 m['cache_keepalive_cost_usd']，写入 调用 round（由 m.get('cache_keepalive_cost_usd', 0.0) + cost…） 得到的结果。
            m["cache_keepalive_cost_usd"] = round(m.get("cache_keepalive_cost_usd", 0.0) + cost, 6)
            # self.journal：追加事件日志，供历史回放与诊断使用。
            self.journal("cache_keepalive", ok=True, hit=hit, input_tokens=inp, cached_tokens=cached,
                         cache_write_tokens=written, output_tokens=out, cost_usd=round(cost, 6) if has_cost else None)
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # 更新 m['model_calls']：m['model_calls'] += 1；在原有值上应用本次变化。
        m["model_calls"] += 1
        # context：上下文；此处设为 按 从 self.cfg 读取键 'provider'，缺失时得到 None 等于 _pro… 选择两个候选值之一。
        context = resp.get("_provider_context_tokens") if self.cfg.get("provider") == _providers.COPILOT else None
        # 更新 m['last_context_tokens']，写入 按 type(context) 是同一对象 int 且 context 大于 0 选择两个候选值之一。
        m["last_context_tokens"] = context if type(context) is int and context > 0 else inp
        # self.context_est：编辑历史后的临时上下文估算，等待真实请求用量校准；此处设为 空值 None。
        self.context_est = None
        # 更新 m['model_latency_s']，写入 调用 round（由 m['model_latency_s'] + float(resp.get('_laten…） 得到的结果。
        m["model_latency_s"] = round(m["model_latency_s"] + float(resp.get("_latency_s") or 0), 1)
        # self.journal：追加事件日志，供历史回放与诊断使用。
        self.journal("model_call", request=self._req, model=resp.get("model"), request_model=priced,
                     **({"purpose": "compaction"} if self._compacting else {}),
                     status=resp.get("status"), input_tokens=inp, cached_tokens=cached,
                     cache_write_tokens=written,
                     output_tokens=out, reasoning_tokens=reasoning, cost_usd=round(cost, 6) if has_cost else None,
                     latency_s=round(float(resp.get("_latency_s") or 0), 1), incomplete=resp.get("incomplete_details"))

    # compaction_event：上下文压缩事件；封装Agent 核心循环中的这一处理环节。
    # 参数 kind：条目或事件类型。
    # 参数 fields：附加字段字典。
    def compaction_event(self, kind: str, **fields: Any) -> None:
        # self.journal：追加事件日志，供历史回放与诊断使用。
        self.journal(kind, **fields)
        # self.observe：向界面观察器发送事件。
        self.observe(kind, **fields)

    # 
    # compact_context：按已有配置尝试摘要压缩；保留近期消息，并把摘要调用计入费用。
    # 参数 force：是否强制尝试此操作。
    def compact_context(self, *, force: bool = False) -> bool:
        # opts：本次操作选项；此处设为 调用 _compaction.settings（self.cfg） 得到的结果。
        opts = _compaction.settings(self.cfg)
        # before：变更前的状态；此处设为 调用 _compaction.context_tokens（self） 得到的结果。
        before = _compaction.context_tokens(self)
        # Off, compaction is still a last resort at the window's edge: a turn that overflows is lost anyway, and a
        # model that keeps its own context short never gets there. The person's start point is for opting in.
        # limit：本次操作上限；此处设为 调用 _compaction.threshold（self.cfg, 按 opts 中 'enabled' 对应的部分 选择两个候选值之一） 得到的结果。
        limit = _compaction.threshold(self.cfg, opts if opts["enabled"] else {**opts, "threshold_tokens": None})
        # 分支条件：force 不成立 且 （limit 是同一对象 None 或 before 不大于 limit）。
        if not force and (limit is None or before <= limit):
            # 将 假值 False 返回给调用方；本函数到此结束。
            return False
        # prepared：准备好的输入与切分信息；此处设为 调用 _compaction.prepare（self.items, opts 中 文本 'keep_recent_tokens' 对应的部分） 得到的结果。
        prepared = _compaction.prepare(self.items, opts["keep_recent_tokens"])
        # 分支条件：prepared 是同一对象 空值 None。
        if prepared is None:
            # 将 假值 False 返回给调用方；本函数到此结束。
            return False
        # self._check_cancel：在继续昂贵操作前响应用户取消。
        self._check_cancel()
        # original：操作前保留的原始对象；此处设为 self.items。
        # original_cfg：操作前的配置引用；此处设为 self.cfg。
        original, original_cfg = self.items, self.cfg
        # last_context：上一次已知的上下文大小；此处设为 self.meta 中 文本 'last_context_tokens' 对应的部分。
        # context_est：历史编辑后的上下文估算，等待真实请求用量校准；此处设为 self.context_est。
        last_context, context_est = self.meta["last_context_tokens"], self.context_est
        # original_sha：操作前历史文件的内容哈希；此处设为 self.transcript_sha。
        original_sha = self.transcript_sha
        # reason：状态或错误原因；此处设为 按 force 选择两个候选值之一。
        reason = "overflow" if force else "threshold" if opts["enabled"] else "fallback"
        # self.observe：向界面观察器发送事件。
        self.observe("compaction_start", tokens_before=before, reason=reason)
        # summary：摘要或简要状态；此处设为 文本 ''。
        summary = ""
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # self._compacting：是否正在进行独立摘要调用；此处设为 真值 True。
            self._compacting = True
            # request：请求数据；此处设为 调用 _compaction.SummaryRequest（self） 得到的结果。
            # self._summary_request：当前摘要请求对象，供取消和结束清理访问；此处设为 调用 _compaction.SummaryRequest（self） 得到的结果。
            request = self._summary_request = _compaction.SummaryRequest(self)
            # parts：拆分后的内容片段；此处设为 空列表。
            parts = []
            # tasks：待处理的任务列表；此处设为 包含 1 项的列表。
            tasks = [(prepared["history"], prepared["previous"], False)]
            # 分支条件：prepared 中 文本 'prefix' 对应的部分。
            if prepared["prefix"]:
                # tasks.append：追加到集合，留给后续步骤处理。
                tasks.append((prepared["prefix"], "", True))
            # 遍历 tasks；逐项处理以保留条目之间的对应关系。
            # 循环变量 messages：消息列表。
            # 循环变量 previous：上一次的值。
            # 循环变量 split：是否在同一用户任务内部切分。
            for messages, previous, split in tasks:
                # 分支条件：messages 不成立 且 previous 不成立。
                if not messages and not previous:
                    # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                    continue
                # content：消息或文件内容；此处设为 调用 _compaction.prompt（messages, self.provider） 得到的结果。
                content = _compaction.prompt(messages, self.provider, previous, split)
                # 更新 request.items，写入 包含 1 项的列表。
                request.items = [self.provider.user([{"type": "input_text", "text": content}])]
                # cap：本次允许的最大输出 token 数；此处设为 转换成整数（从 original_cfg 读取键 'max_output_tokens'，缺失时得到 No…）。
                cap = int(original_cfg.get("max_output_tokens") or 16384)
                # window：窗口；此处设为 从 original_cfg 读取键 文本 'context_window'，缺失时得到 None。
                window = original_cfg.get("context_window")
                # 分支条件：window。
                if window:
                    # 更新 cap，采用 调用 min（cap, 由 int(window) - _compaction.estimate(reque…） 得到的结果。
                    cap = min(cap, int(window) - _compaction.estimate(request.items)
                              - _compaction.estimate(request.prompt) - 1024)
                # 分支条件：cap 小于 256。
                if cap < 256:
                    # 抛出 调用 ValueError（文本 'not enough context space to generate a…） 得到的结果，让上层按错误路径处理。
                    raise ValueError("not enough context space to generate a summary")
                # extra：附加；此处设为 构造字典副本或新字典（从 original_cfg 读取键 'request_extra'，缺失时得到 None 或…）。
                extra = dict(original_cfg.get("request_extra") or {})
                # 遍历 包含 12 项的元组；逐项处理以保留条目之间的对应关系。
                # 循环变量 key：查找键。
                for key in ("tools", "tool_choice", "parallel_tool_calls", "messages", "input", "system",
                            "instructions", "max_tokens", "max_completion_tokens", "max_output_tokens",
                            "response_format", "text"):
                    # extra.pop：取出并移除已处理的成员。
                    extra.pop(key, None)
                # 更新 request.cfg，写入 按字段组织的字典。
                request.cfg = {**original_cfg, "max_output_tokens": cap, "mid_turn_steering": "off",
                               "parallel_tool_calls": True, "request_extra": extra}
                # resp：服务端响应对象；此处设为 调用 self.call_model 得到的结果。
                resp = self.call_model()
                # self.account：累计请求用量与费用，供预算检查和界面展示。
                self.account(resp)
                # self.context_est：编辑历史后的临时上下文估算，等待真实请求用量校准；此处设为 context_est。
                self.meta["last_context_tokens"], self.context_est = last_context, context_est
                # _：内部辅助操作；此处设为 调用 self.provider.digest（resp, 假值 False） 得到的结果。
                # calls：本次工具调用集合；此处设为 调用 self.provider.digest（resp, 假值 False） 得到的结果。
                # reply：模型回复或服务响应；此处设为 调用 self.provider.digest（resp, 假值 False） 得到的结果。
                _, calls, reply = self.provider.digest(resp, False)
                # 分支条件：从 resp 读取键 'status'，缺失时得到 None 不等于 文本 'completed' 或 calls 或 移除首尾指定字符：reply 不成立 或 从 resp 读取键 文本
                # 'ref…。
                # 推导式变量 item：从 resp.get('output') or [] 逐项取得；仅在本推导式中使用。
                # 推导式变量 p：从 item.get('content') or [] 逐项取得；仅在本推导式中使用。
                if (resp.get("status") != "completed" or calls or not reply.strip()
                        or resp.get("refusal") or resp.get("stop_reason") == "refusal"
                        or any(p.get("type") == "refusal" for item in resp.get("output") or []
                               if isinstance(item, dict) for p in item.get("content") or []
                               if isinstance(p, dict))):
                    # 抛出 调用 ValueError（文本 'the summary was empty, incomplete, ref…） 得到的结果，让上层按错误路径处理。
                    raise ValueError("the summary was empty, incomplete, refused, or contained tool calls")
                # parts.append：追加到集合，留给后续步骤处理。
                parts.append(("## Current Task (Early Messages)\n" if split else "") + reply.strip())
            # 更新 summary，采用 拼接片段：'\n\n'（parts）。
            summary = "\n\n".join(parts)
        # 捕获 Cancelled，在此执行对应的处理策略。
        except Cancelled:
            # 继续向上抛出当前异常，保留原始错误上下文。
            raise
        # 捕获 (ModelError, _auth.NeedLogin, ValueError, OSError)，在此执行对应的处理策略。
        # 异常变量 exc：保留本次失败原因，供此处理分支使用。
        except (ModelError, _auth.NeedLogin, ValueError, OSError) as exc:
            # Keep the error out of model context; the person's original history remains authoritative.
            # error：捕获的错误或错误数据；此处设为 按 调用 isinstance（exc, ModelError） 得到的结果 选择两个候选值之一。
            error = self.failure_text(exc) if isinstance(exc, ModelError) else str(exc)
            # self.compaction_event：执行上下文压缩事件，传入 文本 'compaction_failed'。
            self.compaction_event("compaction_failed", error=error)
            # 将 假值 False 返回给调用方；本函数到此结束。
            return False
        finally:
            # 更新 self._compacting，采用 假值 False。
            self._compacting = False
            # 更新 self._summary_request，采用 空值 None。
            self._summary_request = None
            # 更新 self.context_est，采用 包含 2 项的元组。
            self.meta["last_context_tokens"], self.context_est = last_context, context_est
            # self.save_meta：保存计数和状态，供恢复会话读取。
            self.save_meta()
        # self._check_cancel：在继续昂贵操作前响应用户取消。
        self._check_cancel()
        # replacement：replacement；此处设为 包含 2 项的列表。
        replacement = [self.provider.user([{"type": "input_text", "text":
                                           _compaction.PREFIX + summary + _compaction.SUFFIX}]), *prepared["kept"]]
        # 分支条件：summary 不成立 或 调用 _compaction.estimate（replacement） 得到的结果 不小于 调用 _compaction.estimate（original） 得到的结果。
        if not summary or _compaction.estimate(replacement) >= _compaction.estimate(original):
            # self.compaction_event：执行上下文压缩事件，传入 文本 'compaction_failed'。
            self.compaction_event("compaction_failed", error="the summary would not reduce the context")
            # 将 假值 False 返回给调用方；本函数到此结束。
            return False
        # A concurrent transcript edit must win over the summary of the old version.
        # self.load_transcript_if_edited：接纳磁盘历史的有效编辑，保持下一次请求与文件一致。
        self.load_transcript_if_edited()
        # 分支条件：self.transcript_sha 不等于 original_sha。
        if self.transcript_sha != original_sha:
            # self.compaction_event：执行上下文压缩事件，传入 文本 'compaction_failed'。
            self.compaction_event("compaction_failed", error="the transcript changed while summarizing; kept the edit")
            # 将 假值 False 返回给调用方；本函数到此结束。
            return False
        # archive：archive；此处设为 由 self.out_dir / f"compaction-{self.meta['turn']:04d}-{uuid.uui… 计算得到的值。
        archive = self.out_dir / f"compaction-{self.meta['turn']:04d}-{uuid.uuid4().hex[:8]}.json"
        # write_json：执行写入JSON，传入 archive, 按字段组织的字典。
        write_json(archive, {"items": original})
        # self.trace.edit：执行编辑，传入 self.meta 中 文本 'turn' 对应的部分, 文本 'compaction', original, replacem…。
        self.trace.edit(self.meta["turn"], "compaction", original, replacement)
        # self.items：当前服务商原生格式的模型历史，下一次请求以它为基础；此处设为 replacement。
        self.items = replacement
        # self.request_ends：最近请求结束时的消息计数，为 Claude 选择历史缓存断点；此处设为 空列表。
        self.request_ends = []
        # self.meta.pop：取出并移除已处理的成员。
        self.meta.pop("compaction_usage", None)
        # 更新 self.context_est，采用 调用 _compaction.context_tokens（self） 得到的结果。
        self.context_est = _compaction.context_tokens(self)
        # self.edited_pending：历史编辑是否还没有经过模型 API 接受确认；此处设为 真值 True。
        self.edited_pending = True
        # self.save_transcript：把下一次模型要使用的历史持久化。
        self.save_transcript()
        # self.save_meta：保存计数和状态，供恢复会话读取。
        self.save_meta()
        # self.compaction_event：执行上下文压缩事件，传入 文本 'compaction'。
        self.compaction_event("compaction", tokens_before=before, estimated_tokens_after=self.context_est,
                              old_items=len(original), new_items=len(replacement), archive=str(archive),
                              reason=reason, fallback=not opts["enabled"])
        # 将 真值 True 返回给调用方；本函数到此结束。
        return True

    # ---- tools ------------------------------------------------------------------------------------------------------ #
    # out_path：out路径；封装Agent 核心循环中的这一处理环节。
    # 参数 k：遍历时的键或位置。
    def out_path(self, k: int) -> Path:
        # 将 由 self.out_dir / f"t{self.meta['turn']:03d}_c{k}.txt" 计算得到的值 返回给调用方；本函数到此结束。
        return self.out_dir / f"t{self.meta['turn']:03d}_c{k}.txt"

    # tool_bash：在工作目录执行模型请求的 shell 命令，收集退出码与受限输出，并保留完整输出文件。
    # 参数 args：解析后的参数。
    # 参数 k：遍历时的键或位置。
    def tool_bash(self, args: dict[str, Any], k: int) -> str:
        # gate：gate；此处设为 self.tools_gate。
        gate = self.tools_gate
        # 循环条件：gate 不是同一对象 空值 None 且 调用 gate.wait（0.2） 得到的结果 不成立；退出由条件变化、break 或返回控制。
        while gate is not None and not gate.wait(0.2):   # no command before the snapshot it could be undone to
            # self._check_cancel：在继续昂贵操作前响应用户取消。
            self._check_cancel()
        # cmd：待启动命令；此处设为 转换成文本（从 args 读取键 'command'，缺失时得到 None 或 文本 ''）。
        cmd = str(args.get("command") or "")
        # raw_timeout：原始超时；此处设为 按 从 args 读取键 'timeout_s'，缺失时得到 None 不是同一对象 空值 … 选择两个候选值之一。
        raw_timeout = args.get("timeout_s") if args.get("timeout_s") is not None else (
            self.cfg.get("bash_timeout_s") or 120)
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # timeout：允许等待的最长时间；此处设为 转换成整数（转换成浮点数（raw_timeout））。
            timeout = int(float(raw_timeout))
        # 捕获 (TypeError, ValueError)，在此执行对应的处理策略。
        except (TypeError, ValueError):
            # 将 按变量插值得到的文本 返回给调用方；本函数到此结束。
            return f"bash: timeout_s must be a number of seconds, got {json.dumps(raw_timeout)[:200]}; the command was not run"
        # 分支条件：timeout 小于 1 或 timeout 大于 86400。
        if timeout < 1 or timeout > 86400:
            # 将 按变量插值得到的文本 返回给调用方；本函数到此结束。
            return f"bash: timeout_s must be between 1 and 86400 seconds, got {timeout}; the command was not run"
        # cwd：命令执行的工作目录；此处设为 从 self.cfg 读取键 文本 'workdir'，缺失时得到 None 或 文本 '/app'。
        cwd = self.cfg.get("workdir") or "/app"
        # Path(cwd).mkdir：创建所需目录。
        Path(cwd).mkdir(parents=True, exist_ok=True)
        # outfile：outfile；此处设为 调用 self.out_path（k） 得到的结果。
        outfile = self.out_path(k)
        # env：子进程环境变量；此处设为 调用 _shellenv.filter_env（构造字典副本或新字典（os.environ）, 从 self.cfg 读取键 文本 'shel…） 得到的…。
        env = _shellenv.filter_env(dict(os.environ), self.cfg.get("shell_environment_policy"))
        # 更新 env['FREEHAND_SESSION']，写入 转换成文本（self.h）。
        env["FREEHAND_SESSION"] = str(self.h)
        # 分支条件：self.pre_bash_hook。
        if self.pre_bash_hook:
            # blocked：blocked；此处设为 调用 self.pre_bash_hook（cmd） 得到的结果。
            blocked = self.pre_bash_hook(cmd)
            # 分支条件：blocked。
            if blocked:
                # 将 按变量插值得到的文本 返回给调用方；本函数到此结束。
                return f"bash: blocked by hook: {blocked}"
        # t1：计时终点；此处设为 调用 now 得到的结果。
        t1 = now()
        # shell：shell；此处设为 调用 shutil.which（文本 'bash'） 得到的结果 或 调用 shutil.which（文本 'sh'） 得到的结果 或 文本 'bash'。
        shell = shutil.which("bash") or shutil.which("sh") or "bash"
        # 进入受管理区域：调用 open（outfile, 文本 'wb'） 得到的结果；退出时由上下文管理器收尾。
        # 区域变量 f：当前文件句柄或回调。
        with open(outfile, "wb") as f:
            # f.write：把内容写到目标流。
            f.write(f"$ {cmd}\n".encode())
            # f.flush：把缓冲内容提交到目标。
            f.flush()
            # argv：命令行参数列表；此处设为 包含 3 项的列表。
            argv = [shell, "-lc", cmd]
            # p：当前路径或处理对象；此处设为 启动可监控的子进程：subprocess（argv）。
            p = subprocess.Popen(argv, cwd=cwd, stdout=f, stderr=subprocess.STDOUT,
                                 stdin=subprocess.DEVNULL, start_new_session=True, env=env)
            # 进入受管理区域：self._cancel_lock；退出时由上下文管理器收尾。
            with self._cancel_lock:
                # self._proc：当前 bash 子进程，取消时需要结束它的进程组；此处设为 p。
                self._proc = p
                # cancelled：cancelled；此处设为 调用 self._cancel.is_set 得到的结果。
                cancelled = self._cancel.is_set()
            # 分支条件：cancelled。
            if cancelled:
                # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
                try:
                    # os.killpg：终止整个进程组，避免遗留子进程。
                    os.killpg(p.pid, signal.SIGKILL)
                # 捕获 (ProcessLookupError, PermissionError)，在此执行对应的处理策略。
                except (ProcessLookupError, PermissionError):
                    # 此分支不追加操作；是否继续或结束由外层流程决定。
                    pass
            # killed：killed；此处设为 假值 False。
            killed = False
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # rc：子进程退出码；此处设为 调用 self._wait_command（p, timeout） 得到的结果。
                rc = self._wait_command(p, timeout)
            # 捕获 KeyboardInterrupt，在此执行对应的处理策略。
            except KeyboardInterrupt:          # the person interrupted: the command's own session never sees Ctrl-C
                # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
                try:
                    # os.killpg：终止整个进程组，避免遗留子进程。
                    os.killpg(p.pid, signal.SIGKILL)
                # 捕获 ProcessLookupError，在此执行对应的处理策略。
                except ProcessLookupError:
                    # 此分支不追加操作；是否继续或结束由外层流程决定。
                    pass
                # p.wait：等待操作结束或收到信号。
                p.wait()
                # 继续向上抛出当前异常，保留原始错误上下文。
                raise
            # 捕获 subprocess.TimeoutExpired，在此执行对应的处理策略。
            except subprocess.TimeoutExpired:
                # 更新 killed，采用 真值 True。
                killed = True
                # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
                try:
                    # os.killpg：终止整个进程组，避免遗留子进程。
                    os.killpg(p.pid, signal.SIGKILL)
                # 捕获 ProcessLookupError，在此执行对应的处理策略。
                except ProcessLookupError:
                    # 此分支不追加操作；是否继续或结束由外层流程决定。
                    pass
                # 更新 rc，采用 调用 p.wait 得到的结果。
                rc = p.wait()
            finally:
                # 进入受管理区域：self._cancel_lock；退出时由上下文管理器收尾。
                with self._cancel_lock:
                    # 更新 self._proc，采用 空值 None。
                    self._proc = None
        # self._check_cancel：在继续昂贵操作前响应用户取消。
        self._check_cancel()                   # cancel() killed it: the turn ends, the output is not shown to the model
        # dur：dur；此处设为 由 now() - t1 计算得到的值。
        dur = now() - t1
        # 分支条件：self.post_bash_hook。
        if self.post_bash_hook:
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # self.post_bash_hook：执行后置bashhook，传入 cmd, rc, dur。
                self.post_bash_hook(cmd, rc, dur)
            # 捕获 Exception，在此执行对应的处理策略。
            except Exception:  # noqa: BLE001
                # 此分支不追加操作；是否继续或结束由外层流程决定。
                pass
        # size：当前大小；此处设为 outfile.stat().st_size。
        size = outfile.stat().st_size
        # 进入受管理区域：调用 open（outfile, 文本 'rb'） 得到的结果；退出时由上下文管理器收尾。
        with open(outfile, "rb") as f:
            # 分支条件：size 不大于 4000000。
            if size <= 4_000_000:
                # raw：尚未解析或规范化的原始输入；此处设为 调用 f.read 得到的结果。
                raw = f.read()
            else:
                # 更新 raw，采用 由 f.read(2000000) + f'\n…[{size - 4000000} bytes omitted here; … 计算得到的值。
                raw = f.read(2_000_000) + f"\n…[{size - 4_000_000} bytes omitted here; full output: {outfile}]…\n".encode()
                # f.seek：执行seek，传入 由 size - 2000000 计算得到的值。
                f.seek(size - 2_000_000)
                # 更新 raw：raw += f.read()；在原有值上应用本次变化。
                raw += f.read()
        # text：当前文本；此处设为 把字节解码为文本：raw（文本 'utf-8'）。
        text = raw.decode("utf-8", errors="replace")
        # prefix：前缀；此处设为 按变量插值得到的文本。
        prefix = f"$ {cmd}\n"
        # 更新 text，采用 按 调用 text.startswith（prefix） 得到的结果 选择两个候选值之一。
        text = text[len(prefix):] if text.startswith(prefix) else text
        # 更新 self.meta['bash_calls']：self.meta['bash_calls'] += 1；在原有值上应用本次变化。
        self.meta["bash_calls"] += 1
        # self.journal：追加事件日志，供历史回放与诊断使用。
        self.journal("tool_result", tool="bash", exit_code=rc, killed=killed, duration_s=round(dur, 1), chars=len(text), output=str(outfile))
        # shown：最终展示内容；此处设为 调用 truncate_middle（text, 转换成整数（self.cfg.get('tool_output_max_chars…） 得到的结果。
        shown = truncate_middle(text, int(self.cfg.get("tool_output_max_chars") or 40000), str(outfile))
        # tail：保留的尾部；此处设为 按 killed 选择两个候选值之一。
        tail = f"[killed after {timeout}s timeout]" if killed else f"[exit {rc}, {dur:.1f}s]"
        # 将 由 (shown.rstrip('\n') + '\n' if shown.strip() else '') + tail 计算得到的值 返回给调用方；本函数到此结束。
        return (shown.rstrip("\n") + "\n" if shown.strip() else "") + tail

    # _wait_command：等待 bash 完成，同时处理输出、取消和必要的缓存保活。
    # 参数 p：当前路径或处理对象。
    # 参数 timeout：允许等待的最长时间。
    def _wait_command(self, p: subprocess.Popen, timeout: int) -> int:
        # deadline：本次等待的截止时间；此处设为 由 time.monotonic() + timeout 计算得到的值。
        deadline = time.monotonic() + timeout
        # interval：interval；此处设为 从 self.cfg 读取键 文本 'cache_keepalive_s'，缺失时得到 None。
        interval = self.cfg.get("cache_keepalive_s")
        # 分支条件：self._last_wire 不成立 或 调用 type（interval） 得到的结果 不属于 包含 2 项的元组 或 0 小于 interval，且 小于 300 不成立。
        if not self._last_wire or type(interval) not in (int, float) or not 0 < interval < 300:
            # 将 调用 p.wait 得到的结果 返回给调用方；本函数到此结束。
            return p.wait(timeout=timeout)
        # rates：rates；此处设为 调用 self._rates（self.meta 中 文本 'last_context_tokens' 对应的部分） 得到的结果。
        rates = self._rates(self.meta["last_context_tokens"])
        # read：读取；此处设为 转换成浮点数（从 rates 读取键 'cached_input'，缺失时得到 None 或 0）。
        read = float(rates.get("cached_input") or 0)
        # write：写入；此处设为 转换成浮点数（从 rates 读取键 'cache_write'，缺失时用 rates.get('input…）。
        write = float(rates.get("cache_write", rates.get("input")) or 0)
        # 分支条件：0 小于 read，且 小于 write 不成立。
        if not 0 < read < write:
            # 将 调用 p.wait 得到的结果 返回给调用方；本函数到此结束。
            return p.wait(timeout=timeout)
        # A refresh is only useful while its cost is less than the write it can save.
        # cap：本次允许的最大输出 token 数；此处设为 从 self.cfg 读取键 文本 'cache_keepalive_max'，缺失时得到 None。
        cap = self.cfg.get("cache_keepalive_max")
        # stop_at：停止位置；此处设为 由 self.meta['cost_usd'] + self._last_cache_tokens * (write - re… 计算得到的值。
        stop_at = self.meta["cost_usd"] + self._last_cache_tokens * (write - read)
        # budget：本次操作预算；此处设为 从 self.cfg 读取键 文本 'max_cost_usd'，缺失时得到 None。
        budget = self.cfg.get("max_cost_usd")
        # 遍历 生成整数遍历范围（按 调用 isinstance（cap, int） 得到的结果 选择两个候选值之一）；逐项处理以保留条目之间的对应关系。
        # 循环变量 _：内部辅助操作。
        for _ in range(cap if isinstance(cap, int) else 200):
            # due：due；此处设为 调用 max（0.0, 由 self._cache_t0 + interval - time.monoton…） 得到的结果。
            due = max(0.0, self._cache_t0 + interval - time.monotonic())
            # 分支条件：self._last_wire 不成立 或 due 不小于 由 deadline - time.monotonic() 计算得到的值。
            if not self._last_wire or due >= deadline - time.monotonic():
                # 结束当前循环，转到循环后面的处理。
                break
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # 将 调用 p.wait 得到的结果 返回给调用方；本函数到此结束。
                return p.wait(timeout=due)
            # 捕获 subprocess.TimeoutExpired，在此执行对应的处理策略。
            except subprocess.TimeoutExpired:
                # 此分支不追加操作；是否继续或结束由外层流程决定。
                pass
            # after：变更后的状态；此处设为 由 self.meta['cost_usd'] + self._last_cache_tokens * read 计算得到的值。
            after = self.meta["cost_usd"] + self._last_cache_tokens * read
            # 分支条件：after 不小于 stop_at 或 （budget 且 after 大于 float(budget)）。
            if after >= stop_at or (budget and after > float(budget)):
                # 结束当前循环，转到循环后面的处理。
                break
            # 分支条件：由 time.monotonic() - self._cache_t0 计算得到的值 不小于 300。
            if time.monotonic() - self._cache_t0 >= 300:  # already expired: refreshing would buy another write
                # 结束当前循环，转到循环后面的处理。
                break
            # 分支条件：调用 self._cancel.is_set 得到的结果 或 调用 p.poll 得到的结果 不是同一对象 空值 None 或 读取不受系统校时影响的计时值：time 不小于 deadline。
            if self._cancel.is_set() or p.poll() is not None or time.monotonic() >= deadline:
                # 结束当前循环，转到循环后面的处理。
                break
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # self._refresh_cache：执行刷新缓存，传入 p, deadline。
                self._refresh_cache(p, deadline)
            # 捕获 Exception，在此执行对应的处理策略。
            # 异常变量 exc：保留本次失败原因，供此处理分支使用。
            except Exception as exc:  # noqa: BLE001 -- even failure to start the worker must not abandon the process
                # self._last_wire：工具执行期间可保活的完整请求前缀，历史变化后不能直接复用；此处设为 空值 None。
                self._last_wire = None
                # self.log：执行日志，传入 按变量插值得到的文本。
                self.log(f"prompt cache keep-alive failed ({exc.__class__.__name__})")
        # 将 调用 p.wait 得到的结果 返回给调用方；本函数到此结束。
        return p.wait(timeout=max(0.0, deadline - time.monotonic()))

    # _refresh_cache：长工具执行期间按已有配置刷新缓存，避免无收益的重复缓存写入。
    # 参数 p：当前路径或处理对象。
    # 参数 deadline：本次等待的截止时间。
    def _refresh_cache(self, p: subprocess.Popen, deadline: float) -> None:
        # Only the command's owner updates the session. A stalled request must never delay killing the process.
        # wire：实际发送到服务商的请求结构；此处设为 self._last_wire。
        # refresh：刷新；此处设为 self.provider.keepalive。
        wire, refresh = self._last_wire, self.provider.keepalive
        # usage：用量；此处设为 空值 None。
        # status：操作状态；此处设为 空值 None。
        usage, status = None, None

        # send：按当前协议发送模型请求，并归一化响应与用量。
        def send() -> None:
            # 声明 usage, status 使用外层已有绑定，赋值将更新共享状态。
            nonlocal usage, status
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # token：当前认证令牌或协议标记；此处设为 调用 self.credentials 得到的结果。
                # _：内部辅助操作；此处设为 调用 self.credentials 得到的结果。
                token, _ = self.credentials()
                # 分支条件：token。
                if token:
                    # usage：用量；此处设为 调用 refresh（self, token） 得到的结果。
                    usage = refresh(self, token, wire, tracker)
            # 捕获 Exception，在此执行对应的处理策略。
            # 异常变量 exc：保留本次失败原因，供此处理分支使用。
            except Exception as exc:  # noqa: BLE001 -- don't log provider error bodies or fail the command
                # status：操作状态；此处设为 调用 getattr（exc, 文本 'status_code'） 得到的结果。
                status = getattr(exc, "status_code", None)

        # self._cache_t0：最近一次可保活缓存请求的开始时间；此处设为 读取不受系统校时影响的计时值：time。
        self._cache_t0 = time.monotonic()
        # 进入受管理区域：调用 _providers._SocketTracker（self） 得到的结果；退出时由上下文管理器收尾。
        # 区域变量 tracker：跟踪活动套接字或请求的对象，供取消操作使用。
        with _providers._SocketTracker(self) as tracker:
            # worker：工作进程；此处设为 调用 threading.Thread 得到的结果。
            worker = threading.Thread(target=send, daemon=True)
            # worker.start：启动后台操作。
            worker.start()
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # 循环条件：调用 worker.is_alive 得到的结果；退出由条件变化、break 或返回控制。
                while worker.is_alive():
                    # left：左侧内容或剩余量；此处设为 由 deadline - time.monotonic() 计算得到的值。
                    left = deadline - time.monotonic()
                    # 分支条件：left 不大于 0 或 调用 self._cancel.is_set 得到的结果 或 调用 p.poll 得到的结果 不是同一对象 空值 None。
                    if left <= 0 or self._cancel.is_set() or p.poll() is not None:
                        # self._last_wire：工具执行期间可保活的完整请求前缀，历史变化后不能直接复用；此处设为 空值 None。
                        self._last_wire = None
                        # 将 空值 返回给调用方；本函数到此结束。
                        return
                    # worker.join：等待工作线程或进程结束。
                    worker.join(min(left, 0.05))
            finally:
                # tracker.abort：执行中断，传入 。
                tracker.abort()
        # 分支条件：usage 是同一对象 空值 None。
        if usage is None:
            # 更新 self._last_wire，采用 空值 None。
            self._last_wire = None
            # self._keepalive_off：当前会话是否已停止缓存保活；此处设为 status 属于 包含 3 项的元组。
            self._keepalive_off = status in (400, 404, 422)
            # self.journal：追加事件日志，供历史回放与诊断使用。
            self.journal("cache_keepalive", ok=False, status=status)
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # self.account：累计请求用量与费用，供预算检查和界面展示。
        self.account({"usage": usage}, keepalive=True)

    # _session_lock：阻止多个进程同时推进同一会话，避免历史和费用统计互相覆盖。
    @contextlib.contextmanager
    def _session_lock(self) -> Iterator[None]:
        """Advisory lock per session directory so two processes (e.g. CLI and Web) cannot corrupt one session."""
        # 分支条件：fcntl 是同一对象 空值 None。
        if fcntl is None:
            # 逐项产出 空值，由调用方按需消费。只要函数体里出现 yield，这个函数就变成生成器函数（generator function），调用它不会立即执行函数体，而是返回一个生成器对象；yield 会暂停函数执行，把一个值交给调用方；调用方下次再迭代时才从暂停处继续。这里的 yield 后面没有表达式，等价于 yield None，即产出空值
            yield
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # self.state_dir.mkdir：创建所需目录。
        self.state_dir.mkdir(parents=True, exist_ok=True)
        # 进入受管理区域：调用 open（由 self.state_dir / 'session.lock' 计算得到的值, 文本 'a…） 得到的结果；退出时由上下文管理器收尾。
        # 区域变量 f：当前文件句柄或回调。
        with open(self.state_dir / "session.lock", "a+") as f:
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # fcntl.flock：执行flock，传入 f, 由 fcntl.LOCK_EX | fcntl.LOCK_NB 计算得到的值。LOCK_NB（非阻塞），加上它之后，如果无法立即获得锁，函数不会挂起等待，而是直接报错。
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            # 捕获 BlockingIOError，在此执行对应的处理策略。
            except BlockingIOError:
                # 抛出 调用 SessionBusy（按变量插值得到的文本） 得到的结果，让上层按错误路径处理。from None 的作用是：抑制异常的链式上下文（chained exception context），让最终抛出的 SessionBusy 看起来像是一个"干净"的、与原始异常无关的错误。
                raise SessionBusy(f"session {self.h.name} is already running in another Freehand process") from None
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # 逐项产出 空值，由调用方按需消费。
                yield
            finally:
                # fcntl.flock：执行flock，传入 f, fcntl.LOCK_UN。fcntl.LOCK_UN 是 flock 的解锁常量，用于主动释放之前通过 LOCK_EX 或 LOCK_SH 获取的锁
                fcntl.flock(f, fcntl.LOCK_UN)

    # ---- loop ----------------------------------------------------------------------------------------------------------- #
    # status_line：从累计统计生成模型可见状态行，便于下一轮理解当前预算与上下文。
    def status_line(self) -> str:
        # m：当前元数据或正则匹配结果；此处设为 self.meta。
        m = self.meta
        # cost：本次计算的费用；此处设为 按 从 m 读取键 文本 'cost_known'，缺失时用 真值 True 选择两个候选值之一。
        cost = f" | ${m['cost_usd']:.2f}" if m.get("cost_known", True) else ""
        # window：窗口；此处设为 按 从 self.cfg 读取键 文本 'context_window'，缺失时得到 None 选择两个候选值之一。
        window = f" / {int(self.cfg['context_window']):,}" if self.cfg.get("context_window") else ""
        # used：已消耗的额度；此处设为 m 中 文本 'last_context_tokens' 对应的部分。
        used = m["last_context_tokens"]
        # 分支条件：从 self.cfg 读取键 'provider'，缺失时得到 None 等于 _providers.COPILOT 且 self.context_est 不是同一对象 空值 None。
        if self.cfg.get("provider") == _providers.COPILOT and self.context_est is not None:
            # 更新 used，采用 self.context_est。
            used = self.context_est
        # 将 按变量插值得到的文本 返回给调用方；本函数到此结束。
        return (f"[harness] turn {m['turn']} | context {used:,}{window} tokens | total in {m['input_tokens']:,} "
                f"(cached {m['cached_tokens']:,}) out {m['output_tokens']:,}{cost} | "
                f"{(now() - m['t0']) / 60:.1f} min elapsed")

    # finish：保存任务结束状态与摘要，让恢复会话和外部调用方能读取结果。
    # 参数 status：操作状态。
    # 参数 summary：摘要或简要状态。
    def finish(self, status: str, summary: str) -> None:
        # 更新 self.meta['status']，写入 status。
        self.meta["status"] = status
        # 更新 self.meta['finish_summary']，写入 summary。
        self.meta["finish_summary"] = summary
        # (self.log_dir / 'result.md').write_text：将文本保存到磁盘。
        (self.log_dir / "result.md").write_text(f"# {status}\n\n{summary}\n", encoding="utf-8")
        # self.journal：追加事件日志，供历史回放与诊断使用。
        self.journal("finish", status=status, summary=summary[:2000])
        # self.save_transcript：把下一次模型要使用的历史持久化。
        self.save_transcript()
        # self.save_meta：保存计数和状态，供恢复会话读取。
        self.save_meta()
        # cost：本次计算的费用；此处设为 按 从 self.meta 读取键 文本 'cost_known'，缺失时用 真值 True 选择两个候选值之一。
        cost = f"${self.meta['cost_usd']:.2f}" if self.meta.get("cost_known", True) else "cost unknown"
        # self.log：执行日志，传入 按变量插值得到的文本。
        self.log(f"finished: {status} after {self.meta['turn']} turns, {cost}")

    # start：取得会话执行权并加载磁盘状态；恢复时补齐中断留下的工具配对。
    def start(self) -> bool:
        """Load state, config and prompt. Returns whether an earlier run of this session was resumed."""
        # resumed：恢复状态；此处设为 调用 self.load_state 得到的结果。
        resumed = self.load_state()
        # self.state_loaded：是否已加载过磁盘状态，避免重复初始化覆盖现有会话；此处设为 真值 True。
        self.state_loaded = True
        # self.load_config：执行加载配置，传入 。
        self.load_config()
        # previous：上一次的值；此处设为 调用 getattr（self, 文本 'provider'） 得到的结果。
        previous = getattr(self, "provider", None)
        # 分支条件：调用 hasattr（previous, 文本 'close'） 得到的结果。
        if hasattr(previous, "close"):
            # previous.close：关闭资源，释放连接或文件句柄。
            previous.close()
        # self.provider：模型协议适配器；此处设为 从 _providers 读取键 从 self.cfg 读取键 文本 'provider'，缺失时得到 None，缺失时得到 None。
        self.provider = _providers.get(self.cfg.get("provider"))
        # 分支条件：self.provider.name 等于 _providers.COPILOT。
        if self.provider.name == _providers.COPILOT:
            # self.provider.apply_window：执行apply窗口，传入 self。
            self.provider.apply_window(self)
        # self.load_prompt：执行加载提示，传入 。
        self.load_prompt()
        # 更新 self.meta['src_hash']，写入 调用 src_hash（RUNTIME_DIR） 得到的结果。
        self.meta["src_hash"] = src_hash(RUNTIME_DIR)   # the code running now is what is on disk
        # 分支条件：resumed。
        if resumed:
            # self.repair_tool_pairs：执行修复工具配对，传入 。
            self.repair_tool_pairs()
        # 将 resumed 返回给调用方；本函数到此结束。
        return resumed

    # run：运行；封装Agent 核心循环中的这一处理环节。
    def run(self) -> int:
        """Headless: work on task.md until the model replies without a tool call or a stop condition is reached."""
        # 进入受管理区域：调用 self._session_lock 得到的结果；退出时由上下文管理器收尾。
        with self._session_lock():
            # resumed：恢复状态；此处设为 调用 self.start 得到的结果。
            resumed = self.start()
            # 分支条件：resumed 不成立。
            if not resumed:
                # tf：tf；此处设为 由 self.h / 'task.md' 计算得到的值。
                tf = self.h / "task.md"
                # task：任务；此处设为 按 检查路径是否存在：tf 选择两个候选值之一。
                task = tf.read_text(encoding="utf-8") if tf.exists() else "No task given."
                # self.items：当前服务商原生格式的模型历史，下一次请求以它为基础；此处设为 包含 1 项的列表。
                self.items = [self.provider.user([{"type": "input_text", "text": task}])]
                # self.save_transcript：把下一次模型要使用的历史持久化。
                self.save_transcript()
                # self.log：执行日志，传入 按变量插值得到的文本。
                self.log(f"start: model={self.cfg['model']} effort={self.cfg['reasoning_effort']} "
                         f"api={self.cfg['api_base']}")
            else:
                # self.log：执行日志，传入 按变量插值得到的文本。
                self.log(f"resumed at turn {self.meta['turn']} ({len(self.items)} items)")
            # status：操作状态；此处设为 调用 self.run_turn 得到的结果。
            # summary：摘要或简要状态；此处设为 调用 self.run_turn 得到的结果。
            status, summary = self.run_turn(interactive=False)
            # self.finish：执行收尾，传入 status, summary。
            self.finish(status, summary)
            # 将 按 status 属于 包含 2 项的元组 选择两个候选值之一 返回给调用方；本函数到此结束。
            return 1 if status in ("error", "stopped_usage_limit") else 0

    # add_user_context：加入用户上下文；封装Agent 核心循环中的这一处理环节。
    # 参数 text：当前文本。
    def add_user_context(self, text: str) -> None:
        """Interactive, between turns: something the person shares without asking for a turn (e.g. `!command`).
        Raises SessionBusy while another Freehand process runs a turn of this session."""
        # Unlocked, this save could land inside another process's turn and replace what that turn had written.
        # 进入受管理区域：调用 self._session_lock 得到的结果；退出时由上下文管理器收尾。
        with self._session_lock():
            # self.sync：执行sync，传入 。
            self.sync()
            # self.load_transcript_if_edited：接纳磁盘历史的有效编辑，保持下一次请求与文件一致。
            self.load_transcript_if_edited(when="between turns")
            # self.items.append：追加到集合，留给后续步骤处理。
            self.items.append(self.provider.user([{"type": "input_text", "text": text}]))
            # self.journal：追加事件日志，供历史回放与诊断使用。
            self.journal("user", text=text, context_only=True)
            # self.save_transcript：把下一次模型要使用的历史持久化。
            self.save_transcript()

    # submit：追加一次用户输入并运行到本次提交结束；取消与状态落盘在统一边界处理。
    # 参数 text：当前文本。
    # 参数 images：随消息携带的图片。
    # 参数 clear_cancel：清空取消。
    # 参数 on_cancel：响应取消。
    def submit(self, text: str, images: list[dict[str, Any]] | None = None, clear_cancel: bool = True,
               on_cancel: Callable[[], None] | None = None) -> tuple[str, str]:
        """Interactive: add the person's message (and any images) and run one turn. Returns (status, summary or reply
        text). A turn the person stops is tidied here (*on_cancel*, by default interrupted()) before Cancelled or
        KeyboardInterrupt goes on to the caller."""
        # 这里的 session lock 主要是会话文件的互斥锁：防止另一个 Freehand 进程同时修改同一会话的历史和状态。它不会锁住键盘，也不会暂停当前进程里的界面线程。
        with self._session_lock():
            # 大致是这样工作的：1. submit() 拿到会话锁，开始处理这一轮。2. 界面仍能接收按键。用户按 Esc 时，界面调用 agent.cancel()；它不需要拿 session lock，而是通过线程安全的取消事件通知正在运行的submit()。3. submit() 检查到取消事件后结束这一轮，随后释放会话锁。因此，锁防的是另一个进程同时操作会话文件；取消事件处理的是当前进程中，用户要求停止正在运行的操作。
            try:
                # sync() 会检查同一会话的历史是否被另一个 Freehand 进程保存更新；确认 meta.json 记录的哈希和 transcript.json 内容一致后，就重新加载会话状态。
                self.sync()                 # first, so that a stop before the turn began tidies the session as it is
                if clear_cancel:
                    # self.reset_cancel：执行重置取消，传入 。
                    self.reset_cancel()
                # clear() 清掉旧的取消信号后，用户仍可能马上再次按 Esc，把信号重新设为“已取消”。 _check_cancel() 会再调用 is_set()，确认这次提交开始前有没有新的取消请求。如果有，就抛出 Cancelled，停止这次操作。若取消发生在这次检查之后，执行过程也会在后续检查点或中断回调里响应它
                self._check_cancel()
                # self.load_transcript_if_edited：加载编辑的会话历史，保持下一次请求与文件一致。
                self.load_transcript_if_edited(when="between turns")    # e.g. edited by the person with /context
                # self.flush_notes：将排队说明合并到历史。
                self.flush_notes()
                # 添加本轮输入文本和本次的图片（之前统计的都是历史的信息，用来更新状态、前台估算显示等）
                self.items.append(self.provider.user([{"type": "input_text", "text": text}, *(images or [])]))
                # self.journal：追加事件日志，供历史回放与诊断使用。
                self.journal("user", text=text, images=len(images or []))
                # 更新 self.meta['status']，写入 文本 'running'。
                self.meta["status"] = "running"
                # 保存下一次请求的工作历史，同时维护编辑检测信息和最后可用备份。
                self.save_transcript()
                # status：操作状态；此处设为 调用 self.run_turn 得到的结果。
                # summary：摘要或简要状态；此处设为 调用 self.run_turn 得到的结果。
                status, summary = self.run_turn(interactive=True)
            # 捕获 (Cancelled, KeyboardInterrupt)，在此执行对应的处理策略。
            except (Cancelled, KeyboardInterrupt):
                # Saved while the lock is still held: once it is free another process may start a turn, and a save
                # from here after that would put this process's older transcript over that turn's.
                # on_cancel or self.interrupted：执行中断，传入 。
                (on_cancel or self.interrupted)()
                # 继续向上抛出当前异常，保留原始错误上下文。
                raise
            # 更新 self.meta['status']
            self.meta["status"] = "idle" if status in ("replied", "done") else status
            # 更新 self.meta['finish_summary']，写入 按 status 属于 包含 2 项的元组 选择两个候选值之一。
            self.meta["finish_summary"] = None if status in ("replied", "done") else summary
            # 
            if status == "error":
                # self.journal：追加事件日志，供历史回放与诊断使用。
                self.journal("turn_end", status=status, summary=summary)
            # self.save_meta：保存计数和状态，供恢复会话读取。
            self.save_meta()
            # 
            return status, summary

    # interrupted：记录当前提交被中断，并整理恢复所需状态。
    def interrupted(self) -> None:
        """The person stopped the turn. Close tool calls left without a result so the transcript stays valid.
        submit() calls this itself, under the session lock; call it only for a turn that did not go through it."""
        # 遍历 调用 self.provider.open_calls（self.items） 得到的结果；逐项处理以保留条目之间的对应关系。
        # 循环变量 call_id：关联工具请求与结果的唯一标识。
        for call_id in self.provider.open_calls(self.items):
            # self.items.append：追加到集合，留给后续步骤处理。
            self.items.append(self.provider.tool_result(call_id, "[interrupted by the user before this finished]"))
        # self.notes.append：追加到集合，留给后续步骤处理。
        self.notes.append("[harness] the user interrupted your previous turn.")
        # self.journal：追加事件日志，供历史回放与诊断使用。
        self.journal("interrupt")
        # 更新 self.meta['status']，写入 文本 'idle'。
        self.meta["status"] = "idle"
        # self._cancel.clear：清空已有状态，为下一阶段准备。
        self._cancel.clear()
        # self.save_transcript：把下一次模型要使用的历史持久化。
        self.save_transcript()
        # self.save_meta：保存计数和状态，供恢复会话读取。
        self.save_meta()

    # 记录起始轮次，检查轮数、费用与取消信号
    # 读取可能被编辑的历史，合并等待中的消息，再递增 turn。
    # 准备好上下文后，call_model() 请求模型
    # run_turn：运行一次用户提交的多轮工具循环；有工具调用就把结果送回模型，普通最终回复才结束。
    # 参数 interactive：交互式。
    def run_turn(self, interactive: bool = False) -> tuple[str, str]:
        # 单次会话包含多轮和模型的交互，现在单次会话的停止的判定基本都是这套标准
        # 1、模型明确表明处理完成
        # 2、达到了处理的最大限制
        """Call the model and run its tools until the turn ends; returns (status, summary). 
        A turn ends when the model replies without a tool call (summary = the reply; status "done" headless, "replied" interactive) or a stop
        condition is reached."""

        # Keep session-wide turn numbers while giving each run its own loop budget.
        # 记录当前的ture
        # start_turn：本次提交开始时的累计轮次，用于计算本次预算；此处设为 self.meta 中 文本 'turn' 对应的部分。
        start_turn = self.meta["turn"]

        # empty_replies：连续空回复次数，防止无进展请求无限继续；此处设为 0。
        empty_replies = 0

        # 按配置决定是否创建进度提醒计时器：启用时，progress 会跟踪模型多久没给用户可见的文字进度；关闭时设为 None，后续就跳过提醒逻辑。
        # 循环中如果模型连续多次只调用工具、没说可见进度，或沉默达到一定时间，progress.note() 会生成一条提醒，加入下一次请求，让模型简短告知用户进展。提醒次数有限；模型给出可见文字回复后，计时会重置。
        # 它是为了避免长任务期间模型一直调用工具、用户很久看不到进展。沉默达到一定次数或时长后，Freehand 会提醒模型给用户一句简短状态更新；最多提醒几次。
        progress = _progress.Reminder() if self.cfg.get("progress_updates") is True else None

        # 是否达到了阈值并进行了上下文压缩
        # overflow_compacted：本次循环是否已因窗口溢出尝试压缩，避免重复压缩重试；此处设为 假值 False。
        overflow_compacted = False

        while True:

            # m：当前元数据或正则匹配结果；此处设为 self.meta。
            m = self.meta

            # 是否超过最大轮次：如果没有配置那就是10的9次方
            # 分支条件：由 m['turn'] - start_turn 计算得到的值 不小于 转换成整数（self.cfg.get('max_turns') 或 10 ** 9）。
            if m["turn"] - start_turn >= int(self.cfg.get("max_turns") or 10**9):
                # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
                return "stopped_max_turns", f"max_turns={self.cfg.get('max_turns')} reached"

            # 是否达到了最大token用量
            # 分支条件：从 self.cfg 读取键 文本 'max_cost_usd'，缺失时得到 None 且 m 中 'cost_usd' 对应的部分 不小于
            # 转换成浮点数（self.cfg['max_cost_us…。
            if self.cfg.get("max_cost_usd") and m["cost_usd"] >= float(self.cfg["max_cost_usd"]):
                # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
                return "stopped_max_cost", f"max_cost_usd={self.cfg.get('max_cost_usd')} reached"

            # 检测用户是否主动取消，如果取消了则抛出异常，停止本次循环
            # self._check_cancel：在继续昂贵操作前响应用户取消。
            self._check_cancel()

            # 加载会话历史
            # run_turn() 每次循环开头还会检查：工具执行期间可能有人改了历史，下一次模型请求前需要接纳新编辑。工具执行后也有一次 when="mid-turn" 检查，用来合并编辑内容和本轮刚产生的模型回复、工具结果。
            self.load_transcript_if_edited()

            # _images.capture(self) 会检查 self.items 里的用户图片，把本地图片文件固定成会话内的图片快照，避免原文件之后被改动或删掉，导致旧历史里的图片含义变了。
            # 就是给本地图片存了一个会话内快照。历史里保存哈希引用，图片字节保存在 image-blobs/<哈希>；以后原文件变了，旧会话仍能取到当时那张图。
            frozen = _images.capture(self)

            # 这段是在判断 capture() 有没有把历史里的本地图片路径换成快照引用
            # frozen is not self.items：capture() 返回了一个新列表，说明至少有一处图片内容被替换了
            if frozen is not self.items:
                # 然后用新列表更新 self.items，并调用 save_transcript()，把快照引用写进 transcript.json
                self.items = frozen
                # self.save_transcript：把下一次模型要使用的历史持久化。
                self.save_transcript()
            # self.flush_notes：将排队说明合并到历史。
            self.flush_notes()


            # 这里处理的是本轮运行期间后来排队的输入，不是 submit() 刚加入的那条用户消息
            # submit() 已经把当前输入直接加进 self.items，然后才调用 run_turn()。但模型正在处理、或工具正在运行时，用户还可以继续发消息；这些消息先放在单独的 self._inbox 队列里。take_pending() 把队列里的消息和图片一起取出来，这段循环再把它们追加到 self.items，让接下来的模型请求能看到。
            # transcript 里确实可能同时有 base64 和哈希引用。目前代码采用的是按来源处理：内联 base64 已经自带图片内容，可以独立保留；本地路径依赖外部文件，所以要冻结成会话快照。这样能保证两种输入都可用，但没有把所有图片统一成一种存储形式。
            # 统一存成哈希引用也可以，优点是 transcript 更小、格式更一致；代价是每次遇到内联图片都要解码并写入 blob，读取时再展开，而且还要兼容不同服务商历史里的图片结构。代码看起来只给本地路径做了快照，这更像是范围较窄的实现选择，不是“所有图片都必须按两种形式存”的要求。
            # 
            for text, images in self.take_pending():
                # self.items.append：追加到集合，留给后续步骤处理。
                self.items.append(self.provider.user([{"type": "input_text", "text": text}, *images]))
                # self.journal：追加事件日志，供历史回放与诊断使用。
                self.journal("user", text=text, queued=True, images=len(images))
                self.observe("delivered", text=text, images=images)

            # 轮次+1
            m["turn"] += 1

            # 未压缩过则执行一遍 compact_context
            if not overflow_compacted:
                # compact_context() 在对话历史太长时做压缩：让模型把较早的对话总结成一段，再保留最近的对话，用“总结 + 最近内容”替换原历史，并把原历史归档。如果没达到压缩条件，或总结失败、压缩后没有变短，就不替换历史。
                self.compact_context()

            # 检车一次是否超过最大使用阈值（可能压缩也耗费token)
            # 分支条件：从 self.cfg 读取键 文本 'max_cost_usd'，缺失时得到 None 且 m 中 'cost_usd' 对应的部分 不小于
            # 转换成浮点数（self.cfg['max_cost_us…。
            if self.cfg.get("max_cost_usd") and m["cost_usd"] >= float(self.cfg["max_cost_usd"]):
                # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
                return "stopped_max_cost", f"max_cost_usd={self.cfg.get('max_cost_usd')} reached"

            
            # 分支条件：progress 不是同一对象 空值 None。
            if progress is not None:
                # note：补充说明；此处设为 调用 progress.note 得到的结果。
                note = progress.note()
                # 分支条件：note。
                if note:
                    # self.append_note：把说明排入后续模型上下文。
                    self.append_note(note)
                    # self.journal：追加事件日志，供历史回放与诊断使用。
                    self.journal("progress_reminder", count=progress.sent)
                    # self.save_transcript：把下一次模型要使用的历史持久化。
                    self.save_transcript()

            # 观察者事件发送，类似hook
            # self.observe：向界面观察器发送事件。
            self.observe("model_call", turn=m["turn"])

            # 
            # checkpoint：请求前的上下文指纹与用量校准快照；此处设为 按 调用 _compaction.settings（self.cfg） 得到的结果 中 文本… 选择两个候选值之一。
            checkpoint = _compaction.usage_checkpoint(self) if _compaction.settings(self.cfg)["enabled"] else None

            # 执行模型调用
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # resp：服务端响应对象；此处设为 调用 self.call_model 得到的结果。
                resp = self.call_model()
            # 捕获 ModelError，在此执行对应的处理策略。
            # 异常变量 exc：保留本次失败原因，供此处理分支使用。
            except ModelError as exc:
                # An effort validation error cannot be repaired by rewriting the conversation or dropping thinking.
                # 这里的 effort 通常指模型的推理强度设置，例如 reasoning_effort。如果当前模型或服务商不接受这个参数，问题在请求设置里，不在会话历史里。
                # 所以 FreeHand 遇到这类 HTTP 400 错误时，会直接报告错误，不尝试自动改写历史或删除 thinking 内容。可以检查当前模型、服务商是否支持配置的 effort 值。
                # 分支条件：exc.status 等于 400 且 搜索正则匹配：re（文本 '\\beffort\\b|\\breasoning_effort\\b', exc.b…）。
                if exc.status == 400 and re.search(r"\beffort\b|\breasoning_effort\b", exc.body, re.I): # re.I 是正则表达式的“忽略大小写”标志
                    # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
                    return "error", self.failure_text(exc)

                # 上下文满了
                # 分支条件：调用 _compaction.overflow（exc） 得到的结果。
                if _compaction.overflow(exc):
                    # 分支条件：overflow_compacted 不成立 且 调用 self.compact_context 得到的结果。
                    if not overflow_compacted and self.compact_context(force=True):
                        # 更新 overflow_compacted，采用 真值 True。
                        overflow_compacted = True
                        # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                        continue


                    # window：窗口；此处设为 按 从 self.cfg 读取键 文本 'context_window'，缺失时得到 None 选择两个候选值之一。
                    window = f" of {int(self.cfg['context_window']):,}" if self.cfg.get("context_window") else ""
                    # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
                    return "context_full", (f"the context no longer fits the model's window{window} tokens "
                                            f"(last request: {m['last_context_tokens']:,} tokens before this turn)")

                
                # last_good：最后一份已被 API 接受的历史备份路径；此处设为 由 self.state_dir / 'transcript.last_good.json' 计算得到的值。
                last_good = self.state_dir / "transcript.last_good.json"


                # 分支条件：self.edited_pending 且 调用 exc.rejects_transcript_edit 得到的结果 且 检查是否为普通文件：last_good。
                if self.edited_pending and exc.rejects_transcript_edit() and last_good.is_file():
                    # 更新 self.items，采用 解析 JSON 文本：json（读取 UTF-8 等指定编码的文本：last_good） 中 文本 'items' 对应的部分。
                    self.items = json.loads(last_good.read_text(encoding="utf-8"))["items"]
                    # reason：状态或错误原因；此处设为 按 exc.status 属于 包含 2 项的元组 选择两个候选值之一。
                    reason = f"HTTP {exc.status}" if exc.status in (400, 422) else "stream validation"
                    # self.append_note：把说明排入后续模型上下文。
                    self.append_note(f"[harness] the API rejected your edited transcript ({reason}); "
                                     f"the last accepted transcript was restored. Error: {exc.body[:1500]}")
                    # self.journal：追加事件日志，供历史回放与诊断使用。
                    self.journal("transcript_revert", error=exc.body[:1500])
                    # self.edited_pending：历史编辑是否还没有经过模型 API 接受确认；此处设为 假值 False。
                    self.edited_pending = False
                    # self.save_transcript：把下一次模型要使用的历史持久化。
                    self.save_transcript()
                    # self.save_meta：保存计数和状态，供恢复会话读取。
                    self.save_meta()
                    # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                    continue


                # 分支条件：exc.status 等于 400 且 搜索正则匹配：UNPAIRED（exc.body） 且 调用 self.repair_tool_pairs 得到的结果。
                if exc.status == 400 and UNPAIRED.search(exc.body) and self.repair_tool_pairs():
                    # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                    continue

                # image_rejected：图片rejected；此处设为 （exc.status 属于 (400, 422) 且
                # （re.search('\\b(?:image|vision|multimodal)\\b', e…。
                image_rejected = ((exc.status in (400, 422)
                                   and (re.search(r"\b(?:image|vision|multimodal)\b", exc.body, re.I)
                                        or image_input_error(exc.body)))
                                  or (exc.status == 200 and image_input_error(exc.body)))
                
                # 分支条件：image_rejected 且 调用 self.provider.strip_images（self.items） 得到的结果。
                if image_rejected and self.provider.strip_images(self.items):
                    # A rejected image part poisons every later request, including crash resumes: drop the attachments
                    # and keep going rather than losing the run.
                    # strip_images already leaves the existing rejection marker in place of each image.
                    # 分支条件：exc.status 属于 包含 2 项的元组。
                    if exc.status in (400, 422):
                        # self.append_note：把说明排入后续模型上下文。
                        self.append_note(f"[harness] the API rejected an attached image (HTTP {exc.status}), "
                                         "so every image attached so far was removed from your transcript. "
                                         "Inspect such files with bash before viewing them. Error: " + exc.body[:1000])
                    # self.journal：追加事件日志，供历史回放与诊断使用。
                    self.journal("image_strip", error=exc.body[:1000])
                    # self.save_transcript：把下一次模型要使用的历史持久化。
                    self.save_transcript()
                    # self.save_meta：保存计数和状态，供恢复会话读取。
                    self.save_meta()
                    # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                    continue
                # 分支条件：exc.status 等于 400 且 搜索正则匹配：re（文本 'reasoning|encrypted|thinking|signature…, ex…） 且 调用
                # self.provider.…。
                if (exc.status == 400 and re.search(r"reasoning|encrypted|thinking|signature|thought", exc.body, re.I)
                        and self.provider.strip_reasoning(self.items)):
                    # Encrypted reasoning only verifies for the model that produced it, e.g. after /model.
                    # self.append_note：把说明排入后续模型上下文。
                    self.append_note("[harness] the API rejected earlier reasoning items (HTTP 400), so "
                                     "they were removed from your transcript. Error: " + exc.body[:1000])
                    # self.journal：追加事件日志，供历史回放与诊断使用。
                    self.journal("reasoning_strip", error=exc.body[:1000])
                    # self.save_transcript：把下一次模型要使用的历史持久化。
                    self.save_transcript()
                    # self.save_meta：保存计数和状态，供恢复会话读取。
                    self.save_meta()
                    # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                    continue
                # 分支条件：exc.code 等于 USAGE_LIMIT_CODE。
                if exc.code == USAGE_LIMIT_CODE:
                    # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
                    return "stopped_usage_limit", ("Usage limit reached on your ChatGPT plan (or on Freehand's share "
                                                   f"of it). Manage usage: {_auth.USAGE_URL}")
                # 分支条件：exc.code 等于 文本 'context_length_exceeded' 或 搜索正则匹配：re（文本 "context (length|window)|maximum
                # contex…, e…。
                if exc.code == "context_length_exceeded" or re.search(
                        r"context (length|window)|maximum context|prompt is too long|input token count.*exceeds|"
                        r"exceeded the model's context size",
                        exc.body, re.I):
                    # 更新 window，采用 按 从 self.cfg 读取键 文本 'context_window'，缺失时得到 None 选择两个候选值之一。
                    window = f" of {int(self.cfg['context_window']):,}" if self.cfg.get("context_window") else ""
                    # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
                    return "context_full", (f"the context no longer fits the model's window{window} tokens "
                                            f"(last request: {m['last_context_tokens']:,} tokens before this turn)")
                # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
                return "error", self.failure_text(exc)
            # 捕获 _auth.NeedLogin，在此执行对应的处理策略。
            # 异常变量 exc：保留本次失败原因，供此处理分支使用。
            except _auth.NeedLogin as exc:
                # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
                return "error", f"{exc}"

            # 标识
            # self.edited_pending：历史编辑是否还没有经过模型 API 接受确认；此处设为 假值 False。
            self.edited_pending = False      # the API accepted what we sent

            
            # 分支条件：从 resp 读取键 文本 '_steered'，缺失时得到 None。
            if resp.get("_steered"):
                # self.steered：执行steered，传入 构造列表（resp 中 文本 '_steered' 对应的部分）。
                self.steered(list(resp["_steered"]))
            # self.account：累计请求用量与费用，供预算检查和界面展示。
            self.account(resp)
            # 更新 overflow_compacted，采用 假值 False。
            overflow_compacted = False
            # 分支条件：checkpoint 不是同一对象 空值 None。
            if checkpoint is not None:
                # 更新 self.meta['compaction_usage']，写入 按字段组织的字典。
                self.meta["compaction_usage"] = {**checkpoint, "tokens": m["last_context_tokens"]}
            # refused：拒绝；此处设为 调用 self.handle_refusal（resp） 得到的结果。
            refused = self.handle_refusal(resp)
            # 分支条件：refused。
            if refused:
                # self.save_transcript：把下一次模型要使用的历史持久化。
                self.save_transcript()
                # self.save_meta：保存计数和状态，供恢复会话读取。
                self.save_meta()
                # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
                return "stopped_refusal", refused
            # new_items：模型响应转换得到、需要加入历史的新条目；此处设为 调用 self.provider.digest（resp, 转换成真假值（从 self.cfg 读取键
            # 'keep_reasoning_ite…） 得到的…。
            # calls：本次工具调用集合；此处设为 调用 self.provider.digest（resp, 转换成真假值（从 self.cfg 读取键 'keep_reasoning_ite…） 得到的…。
            # reply：模型回复或服务响应；此处设为 调用 self.provider.digest（resp, 转换成真假值（从 self.cfg 读取键 'keep_reasoning_ite…） 得到的…。
            new_items, calls, reply = self.provider.digest(resp, bool(self.cfg.get("keep_reasoning_items", True)))
            # 分支条件：calls 不成立 且 移除首尾指定字符：reply 不成立 且 从 resp 读取键 'status'，缺失时得到 None 不等于 文本 'incomplete'。
            if not calls and not reply.strip() and resp.get("status") != "incomplete":
                # A completed API request can still contain no answer. Retry without adding empty assistant turns
                # or extra harness notes to the context; the trace and usage keep every attempt.
                # 更新 empty_replies：empty_replies += 1；在原有值上应用本次变化。
                empty_replies += 1
                # self.items.extend：批量合并到集合，保留原有顺序。
                # 推导式变量 item：从 new_items 逐项取得；仅在本推导式中使用。
                self.items.extend(item for item in new_items if item.get("role") == "user")
                # self.save_transcript：把下一次模型要使用的历史持久化。
                self.save_transcript()
                # self.save_meta：保存计数和状态，供恢复会话读取。
                self.save_meta()
                # 分支条件：empty_replies 不小于 3。
                if empty_replies >= 3:
                    # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
                    return "error", ("the model returned no assistant text or tool calls in 3 consecutive responses; "
                                     "no final answer was received")
                # self.log：执行日志，传入 按变量插值得到的文本。
                self.log(f"model returned no assistant text or tool calls; retrying in {RETRY_DELAY_S:g}s "
                         f"({empty_replies}/2)")
                # self.observe：向界面观察器发送事件。
                self.observe("retry", reason="the model sent an empty reply", status=None, wait_s=RETRY_DELAY_S,
                             attempt=empty_replies, max_retries=2, layer="empty")
                # self._sleep：执行sleep，传入 RETRY_DELAY_S。
                self._sleep(RETRY_DELAY_S)
                # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                continue
            # 更新 empty_replies，采用 0。
            empty_replies = 0
            # 分支条件：progress 不是同一对象 空值 None。
            if progress is not None:
                # progress.observe：向界面观察器发送事件。
                progress.observe(reply)
            # response_start：响应开始；此处设为 计算长度（self.items）。
            response_start = len(self.items)
            # self.items.extend：批量合并到集合，保留原有顺序。
            self.items.extend(new_items)
            # 分支条件：从 resp 读取键 文本 'status'，缺失时得到 None 等于 文本 'incomplete'。
            if resp.get("status") == "incomplete":
                # self.notes.append：追加到集合，留给后续步骤处理。
                self.notes.append(f"[harness] the model response was cut off: {json.dumps(resp.get('incomplete_details'))}")
            # 分支条件：reply。
            if reply:
                # self.journal：追加事件日志，供历史回放与诊断使用。
                self.journal("assistant", text=reply)
            # 分支条件：从 resp 读取键 文本 'input_transformations'，缺失时得到 None。
            if resp.get("input_transformations"):        # Anthropic: thinking blocks the API dropped (e.g. after edits)
                # self.journal：追加事件日志，供历史回放与诊断使用。
                self.journal("input_transformations", entries=resp["input_transformations"])
            # 遍历 同时取得序号和元素（calls, 1）；逐项处理以保留条目之间的对应关系。
            # 循环变量 k：遍历时的键或位置。
            # 循环变量 call：工具调用或协议调用。
            for k, call in enumerate(calls, 1):
                # self._check_cancel：在继续昂贵操作前响应用户取消。
                self._check_cancel()
                # name：当前名称；此处设为 从 call 读取键 文本 'name'，缺失时得到 None。
                name = call.get("name")
                # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
                try:
                    # args：解析后的参数；此处设为 解析 JSON 文本：json（从 call 读取键 'arguments'，缺失时得到 None 或 文本 '{}'）。
                    args = json.loads(call.get("arguments") or "{}")
                # 捕获 json.JSONDecodeError，在此执行对应的处理策略。
                # 异常变量 exc：保留本次失败原因，供此处理分支使用。
                except json.JSONDecodeError as exc:
                    # 更新 args, result，采用 包含 2 项的元组。
                    args, result = {}, f"{name}: arguments are not valid JSON ({exc})"
                else:
                    # result：处理结果；此处设为 从 call 读取键 文本 'invalid'，缺失时得到 None 或 调用 invalid_arguments（name, args） 得到的结果。
                    result = call.get("invalid") or invalid_arguments(name, args)
                # 更新 m['tool_calls']：m['tool_calls'] += 1；在原有值上应用本次变化。
                m["tool_calls"] += 1
                # self.journal：追加事件日志，供历史回放与诊断使用。
                self.journal("tool_call", tool=name, args=json.dumps(args, ensure_ascii=False))   # whole: replay and traces need it
                # output: where a bash command's output is being written, for a display to show it as it comes
                # self.observe：向界面观察器发送事件。
                self.observe("tool_start", name=name, args=args,
                             output=str(self.out_path(k)) if name == "bash" and result is None else None)
                # 分支条件：result 是同一对象 空值 None。
                if result is None:
                    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
                    try:
                        # 分支条件：name 等于 文本 'bash'。
                        if name == "bash":
                            # 更新 result，采用 调用 self.tool_bash（args, k） 得到的结果。
                            result = self.tool_bash(args, k)
                        else:
                            # 更新 result，采用 按变量插值得到的文本。
                            result = f"unknown tool {name}"
                    # 捕获 Cancelled，在此执行对应的处理策略。
                    except Cancelled:
                        # 继续向上抛出当前异常，保留原始错误上下文。
                        raise
                    # 捕获 Exception，在此执行对应的处理策略。
                    # 异常变量 exc：保留本次失败原因，供此处理分支使用。
                    except Exception as exc:  # noqa: BLE001  -- a tool error is the model's to see, not a crash
                        # 更新 result，采用 按变量插值得到的文本。
                        result = f"{name}: the tool call failed ({exc.__class__.__name__}: {exc})"
                        # self.journal：追加事件日志，供历史回放与诊断使用。
                        self.journal("tool_error", tool=name, error=result[:3000])
                # self.items.append：追加到集合，留给后续步骤处理。
                self.items.append(self.provider.tool_result(call.get("call_id"), result))
                # self.observe：向界面观察器发送事件。
                self.observe("tool_end", name=name, args=args, result=result)
            # The next disposable session imports the new tool output too. Keep this estimate out of billing.
            # 分支条件：calls 且 从 self.cfg 读取键 'provider'，缺失时得到 None 等于 _providers.COPILOT。
            if calls and self.cfg.get("provider") == _providers.COPILOT:
                # self.context_est：编辑历史后的临时上下文估算，等待真实请求用量校准；此处设为 由 m['last_context_tokens'] +
                # _compaction.estimate(self.items[re… 计算得到的值。
                self.context_est = m["last_context_tokens"] + _compaction.estimate(self.items[response_start:])
            # self.load_transcript_if_edited：接纳磁盘历史的有效编辑，保持下一次请求与文件一致。
            self.load_transcript_if_edited(when="mid-turn")   # edited through bash during this turn: keep the edit
            # self.flush_notes：将排队说明合并到历史。
            self.flush_notes()                                 # so transcript.json is exactly what the next call sends
            # 分支条件：从 self.cfg 读取键 文本 'status_line'，缺失时用 真值 True。
            if self.cfg.get("status_line", True):
                # self.append_note：把说明排入后续模型上下文。
                self.append_note(self.status_line())
            # self.save_transcript：把下一次模型要使用的历史持久化。
            self.save_transcript()
            # self.save_meta：保存计数和状态，供恢复会话读取。
            self.save_meta()
            # self.log：执行日志，传入 由 self.status_line()[10:] + f' | {len(calls)} tool calls | {len……。
            self.log(self.status_line()[10:] + f" | {len(calls)} tool calls | {len(self.items)} items")
            # A reply cut off by the output limit is not the model's decision to stop: it gets another call.
            # 分支条件：calls 不成立 且 从 resp 读取键 'status'，缺失时得到 None 不等于 文本 'incomplete'。
            if not calls and resp.get("status") != "incomplete":
                # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
                return ("replied" if interactive else "done"), reply


# main：主入口；封装Agent 核心循环中的这一处理环节。
def main() -> int:
    # agent：当前 Agent 实例；此处设为 调用 Agent 得到的结果。
    agent = Agent()
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # 将 调用 agent.run 得到的结果 返回给调用方；本函数到此结束。
        return agent.run()
    # 捕获 SystemExit，在此执行对应的处理策略。
    except SystemExit:
        # 继续向上抛出当前异常，保留原始错误上下文。
        raise
    # 捕获 SessionBusy，在此执行对应的处理策略。
    # 异常变量 exc：保留本次失败原因，供此处理分支使用。
    except SessionBusy as exc:
        # Another process owns the session. Its files are current; this process loaded nothing to save.
        # agent.log：执行日志，传入 按变量插值得到的文本。
        agent.log(f"not started: {exc}")
        # 将 2 返回给调用方；本函数到此结束。
        return 2
    # 捕获 BaseException，在此执行对应的处理策略。
    except BaseException:  # noqa: BLE001
        # tb：tb；此处设为 调用 traceback.format_exc 得到的结果。
        tb = traceback.format_exc()
        # agent.log：执行日志，传入 由 'crash:\n' + tb 计算得到的值。
        agent.log("crash:\n" + tb)
        # 更新 agent.meta['status']，写入 文本 'error'。
        agent.meta["status"] = "error"
        # 更新 agent.meta['crashes']：agent.meta['crashes'] += 1；在原有值上应用本次变化。
        agent.meta["crashes"] += 1
        # 更新 agent.meta['finish_summary']，写入 文本 'harness process crashed; see .state/la…。
        agent.meta["finish_summary"] = "harness process crashed; see .state/last_error.txt"
        # 分支条件：agent.state_loaded。
        if agent.state_loaded:
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # agent.save_transcript：把下一次模型要使用的历史持久化。
                agent.save_transcript(good=False)
                # agent.save_meta：保存计数和状态，供恢复会话读取。
                agent.save_meta()
            # 捕获 Exception，在此执行对应的处理策略。
            except Exception:  # noqa: BLE001
                # 此分支不追加操作；是否继续或结束由外层流程决定。
                pass
        # (agent.state_dir / 'last_error.txt').write_text：将文本保存到磁盘。
        (agent.state_dir / "last_error.txt").write_text(tb, encoding="utf-8")
        # 将 1 返回给调用方；本函数到此结束。
        return 1


# 只在直接运行此文件时启动入口；作为模块导入时不会自动执行任务。
if __name__ == "__main__":
    # sys.exit：执行退出，传入 调用 main 得到的结果。
    sys.exit(main())
