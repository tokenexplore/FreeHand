# 中文导读｜命令行总入口：解析命令行参数，组织登录、会话选择、无界面任务和 web、acp、mcp 等子命令。
# 主流程：main 解析参数 → 合并覆盖配置 → 选择子命令 → 创建或恢复会话 → 进入对应界面。
# 设计原因：参数解析不承担模型决策；运行逻辑放在 Agent 和 Controller，使终端、网页和脚本可以共用。
"""Command line entry point: the interactive session, headless runs and the subcommands."""
# 延后求值类型注解：注解先作为字符串保存，避免导入时解析尚未定义的类型；也支持运行时的 Python 3.9 边界。
# 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
from __future__ import annotations

import argparse
import contextlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path
from typing import Any

from freehand import __version__, safepath
from freehand.runtime import agent as runtime
from freehand.runtime import auth, providers

# PROMPT：发给模型的提示词模板；中文学习说明放在字符串外；此处设为 由 Path(__file__).resolve().parent / 'prompt.md' 计算得到的值。
PROMPT = Path(__file__).resolve().parent / "prompt.md"
# DIST：dist常量，集中定义以保持各处使用一致；此处设为 文本 'freehand-ai'。
DIST = "freehand-ai"                 # the distribution name; the command and the package are called freehand
# SOURCE：来源常量，集中定义以保持各处使用一致；此处设为 文本 'git+https://github.com/microsoft/FreeH…。
SOURCE = "git+https://github.com/microsoft/FreeHand"     # where install.sh builds it from; not on PyPI yet
# CHECK_MODEL：检查模型常量，集中定义以保持各处使用一致；此处设为 文本 'gpt-6.1-sol'。
CHECK_MODEL = "gpt-6.1-sol"          # live checks use this model by default, not the benchmark model (gpt-6-astra)
# `freehand login <service>` saves an API key under the variable the provider reads it from.
# KEY_SERVICES：键services常量，集中定义以保持各处使用一致；此处设为 按字段组织的字典。
KEY_SERVICES = {
    "openai": ("OpenAI", providers.RESPONSES, "OPENAI_API_KEY"),
    "anthropic": ("Anthropic", providers.ANTHROPIC, "ANTHROPIC_API_KEY"),
    "openrouter": ("OpenRouter", providers.CHAT, "OPENROUTER_API_KEY"),
    "aimlapi": ("AI/ML API", providers.CHAT, "AIMLAPI_API_KEY"),
    "gemini": ("Google Gemini", providers.CHAT, "GEMINI_API_KEY"),
    "deepseek": ("DeepSeek", providers.CHAT, "DEEPSEEK_API_KEY"),
    "kimi": ("Moonshot Kimi", providers.CHAT, "MOONSHOT_API_KEY"),
    "kimi-cn": ("Moonshot Kimi (CN)", providers.CHAT, "MOONSHOT_API_KEY"),
    "qwen": ("Alibaba Qwen", providers.CHAT, "DASHSCOPE_API_KEY"),
    "qwen-cn": ("Alibaba Qwen (CN)", providers.CHAT, "DASHSCOPE_API_KEY"),
    "zai": ("Z.ai GLM", providers.CHAT, "ZAI_API_KEY"),
    "zhipu": ("Zhipu GLM (CN)", providers.CHAT, "ZHIPU_API_KEY"),
    "minimax": ("MiniMax", providers.CHAT, "MINIMAX_API_KEY"),
    "minimax-cn": ("MiniMax (CN)", providers.CHAT, "MINIMAX_API_KEY"),
    "xai": ("xAI", providers.CHAT, "XAI_API_KEY"),
    "groq": ("Groq", providers.CHAT, "GROQ_API_KEY"),
    "mistral": ("Mistral", providers.CHAT, "MISTRAL_API_KEY"),
    "bedrock": ("Amazon Bedrock", providers.ANTHROPIC, "AWS_BEARER_TOKEN_BEDROCK"),
    "bedrock-openai": ("Bedrock (OpenAI API)", providers.CHAT, "AWS_BEARER_TOKEN_BEDROCK"),
    "azure": ("Azure OpenAI", providers.RESPONSES, "AZURE_OPENAI_API_KEY"),
    "azure-claude": ("Azure Foundry Claude", providers.ANTHROPIC, "ANTHROPIC_FOUNDRY_API_KEY"),
}
# services that take the person's Google Cloud sign-in instead of a key: `login` only names the project
# GOOGLE_SERVICES：Google认证services常量，集中定义以保持各处使用一致；此处设为 按字段组织的字典。
GOOGLE_SERVICES = {"vertex": ("Google Vertex AI", providers.CHAT),
                   "vertex-claude": ("Vertex AI Claude", providers.ANTHROPIC)}
# UNTRUSTED_HEADLESS：untrustedheadless常量，集中定义以保持各处使用一致；此处设为 文本 'This folder is not trusted, so its AGE…。
UNTRUSTED_HEADLESS = ("This folder is not trusted, so its AGENTS.md and project skills are left out. To load them, "
                      "run `freehand` here once and trust the folder.")
# CHECK_TASK：检查任务常量，集中定义以保持各处使用一致；此处设为 文本 "This is a connectivity check of the Fr…。
CHECK_TASK = ("This is a connectivity check of the Freehand harness. Call the bash tool with command "
              "'echo freehand-check && cat check_token.txt' right now, then reply with its output.")


# reasoning_round_trip：推理roundtrip；封装命令行总入口中的这一处理环节。
# 参数 token：当前认证令牌或协议标记。
# 参数 model：模型标识。
# 参数 api_base：模型服务地址。
def reasoning_round_trip(token: str, model: str, api_base: str) -> tuple[bool, str]:
    """Two direct calls: one that needs some reasoning, then one that sends its encrypted reasoning back."""
    # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
    import urllib.request

    # call：调用；封装命令行总入口中的这一处理环节。
    # 参数 items：待处理条目列表。
    def call(items: list[dict[str, Any]]) -> dict[str, Any]:
        # body：请求、响应或文档正文；此处设为 按字段组织的字典。
        body = {"model": model, "instructions": "You are a careful assistant.", "store": False, "stream": True,
                "reasoning": {"effort": "high"}, "include": ["reasoning.encrypted_content"], "input": items}
        # req：当前请求；此处设为 调用 urllib.request.Request（按变量插值得到的文本） 得到的结果。
        req = urllib.request.Request(f"{api_base.rstrip('/')}/responses", data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}",
                                              "User-Agent": runtime.Agent.user_agent})
        # 进入受管理区域：调用 urllib.request.urlopen（req） 得到的结果；退出时由上下文管理器收尾。
        # 区域变量 resp：服务端响应对象。
        with urllib.request.urlopen(req, timeout=300) as resp:
            # 将 调用 runtime.read_stream（resp） 得到的结果 返回给调用方；本函数到此结束。
            return runtime.read_stream(resp)

    # user：用户；封装命令行总入口中的这一处理环节。
    # 参数 text：当前文本。
    def user(text: str) -> dict[str, Any]:
        # 将 按字段组织的字典 返回给调用方；本函数到此结束。
        return {"type": "message", "role": "user", "content": [{"type": "input_text", "text": text}]}

    # items：待处理条目列表；此处设为 包含 1 项的列表。
    items = [user("A train leaves at 09:47 and arrives at 14:12; a second leg takes 2h55m after a 38-minute wait. "
                  "At what time does the trip end? Answer with the time only.")]
    # first：首项或首次处理标记；此处设为 调用 call（items） 得到的结果。
    first = call(items)
    # kept：保留下来的条目；此处设为 遍历并筛选后生成 {k: it[k] for k in ('type', 'id', 'summary', 'e…。
    # 推导式变量 k：从 ('type', 'id', 'summary', 'encrypted_content') 逐项取得；仅在本推导式中使用。
    # 推导式变量 it：从 first.get('output', []) 逐项取得；仅在本推导式中使用。
    kept = [{k: it[k] for k in ("type", "id", "summary", "encrypted_content") if k in it}
            for it in first.get("output", []) if it.get("type") == "reasoning" and it.get("encrypted_content")]
    # 分支条件：kept 不成立。
    if not kept:
        # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
        return False, "no encrypted reasoning item was returned"
    # answer：回答；此处设为 遍历并筛选后生成 {'type': 'message', 'role': 'assistant', 'conte…。
    # 推导式变量 it：从 first['output'] 逐项取得；仅在本推导式中使用。
    answer = [{"type": "message", "role": "assistant", "content": it.get("content", [])}
              for it in first["output"] if it.get("type") == "message"]
    # second：第二次；此处设为 调用 call（由 items + kept + answer + [user('Add 1 hour 5 m…） 得到的结果。
    second = call(items + kept + answer + [user("Add 1 hour 5 minutes to that. Time only.")])
    # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
    return second.get("status") == "completed", f"{len(kept)} item(s) returned and accepted on the next request"


# plan_line：plan行；封装命令行总入口中的这一处理环节。
def plan_line() -> str:
    # 将 按变量插值得到的文本 返回给调用方；本函数到此结束。
    return f"Using ChatGPT plan · Manage usage: {auth.USAGE_URL}"


# read_secret：读取私密输入；封装命令行总入口中的这一处理环节。
# 参数 prompt：系统提示词或输入提示。
def read_secret(prompt: str) -> str:
    """A key typed without echo, or the first line of a pipe; never an argument, which the shell would record."""
    # 分支条件：调用 sys.stdin.isatty 得到的结果。
    if sys.stdin.isatty():
        # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
        import getpass
        # 将 移除首尾指定字符：getpass.getpass(prompt) 返回给调用方；本函数到此结束。
        return getpass.getpass(prompt).strip()
    # 将 移除首尾指定字符：sys.stdin.readline() 返回给调用方；本函数到此结束。
    return sys.stdin.readline().strip()


# key_target：键目标；封装命令行总入口中的这一处理环节。
# 参数 args：解析后的参数。
def key_target(args: argparse.Namespace) -> tuple[str, str | None, str] | None:
    """What `login`/`logout` act on when it is an API key: (label, provider or None, variable name)."""
    # 分支条件：args.key_env。
    if args.key_env:
        # 将 包含 3 项的元组 返回给调用方；本函数到此结束。
        return args.key_env, None, args.key_env
    # 将 从 KEY_SERVICES 读取键 args.service，缺失时得到 None 返回给调用方；本函数到此结束。
    return KEY_SERVICES.get(args.service)


# save_key：保存键；封装命令行总入口中的这一处理环节。
# 参数 label：用于显示的简短标签。
# 参数 provider：模型协议适配器。
# 参数 name：当前名称。
# 参数 key：查找键。
# 参数 default：未配置时采用的默认值。
# 参数 service：服务。
# 参数 places：部署参数。
# 参数 model：模型标识。
def save_key(label: str, provider: str | None, name: str, key: str, default: bool = False,
             service: str | None = None, places: dict[str, str] | None = None,
             model: str | None = None) -> tuple[list[str], bool]:
    """Save an API key under *name* in auth.json (nowhere else) and, when it is the only credential there is or
    *default* is set, make its provider (and service preset) the one new sessions use. Returns what to tell the
    person, and whether another provider/service is still the default."""
    # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
    from freehand import session
    # store：持久化存储对象；此处设为 调用 auth.Store 得到的结果。
    store = auth.Store()
    from freehand.runtime import copilot
    # others：其余条目；此处设为 调用 store.has_login 得到的结果 或 调用 copilot.ready 得到的结果 或 调用 any（遍历并筛选后生成 providers…。
    # 推导式变量 v：从 KEY_SERVICES.values() 逐项取得；仅在本推导式中使用。
    others = store.has_login() or copilot.ready() or any(providers.api_key(v[2]) for v in KEY_SERVICES.values())
    # store.set_api_key：执行设置API键，传入 name, key。
    store.set_api_key(name, key)
    # said：已输出；此处设为 包含 1 项的列表。
    said = [f"Saved in {store.path} (only your account can read it). It is used when "
            f"{name} is not set in the environment."]
    # 分支条件：provider 是同一对象 空值 None。
    if provider is None:
        # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
        return said + [f'Name it in the settings that use it: "api_key_env": "{name}".'], False
    # extra：附加；此处设为 调用 session.service_settings（service 或 文本 '', places） 得到的结果。
    extra = session.service_settings(service or "", places, model)
    # settings：用户设置；此处设为 调用 session.load_settings 得到的结果。
    settings = session.load_settings()
    # current：当前有效对象；此处设为 从 settings 读取键 文本 'provider'，缺失时得到 None 或 providers.RESPONSES。
    current = settings.get("provider") or providers.RESPONSES
    # same_service：same服务；此处设为 current 等于 provider 且 调用 all（遍历并筛选后生成 settings.get(k) == v） 得到的结果。
    # 推导式变量 k：从 extra.items() 逐项取得；仅在本推导式中使用。
    # 推导式变量 v：从 extra.items() 逐项取得；仅在本推导式中使用。
    same_service = current == provider and all(settings.get(k) == v for k, v in extra.items() if k != "model")
    # 分支条件：default 或 （same_service 不成立 且 others 不成立）。
    if default or (not same_service and not others):                # the only credential there is: use it
        # dropped：被丢弃的内容或数量；此处设为 调用 session.set_default_provider（provider, extra） 得到的结果。
        dropped = session.set_default_provider(provider, extra)
        # said.append：追加到集合，留给后续步骤处理。
        said.append(f"New sessions use {label}" + (f" (removed the previous provider's {', '.join(dropped)} from "
                                                   f"{session.settings_path()})." if dropped else "."))
        # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
        return said, False
    # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
    return said, not same_service


# read_line：读取行；封装命令行总入口中的这一处理环节。
# 参数 prompt：系统提示词或输入提示。
# 参数 offered：当前服务或界面允许选择的候选值。
def read_line(prompt: str, offered: str = "") -> str:
    """A line typed at a terminal, or *offered* when nothing is typed or nobody is there to type it."""
    # 分支条件：调用 sys.stdin.isatty 得到的结果 不成立。
    if not sys.stdin.isatty():
        # 将 offered 返回给调用方；本函数到此结束。
        return offered
    # print：输出到指定通道。
    print(f"{prompt} [{offered}]: " if offered else f"{prompt}: ", end="", flush=True)
    # 将 移除首尾指定字符：sys.stdin.readline() 或 offered 返回给调用方；本函数到此结束。
    return sys.stdin.readline().strip() or offered


# ask_places：询问部署参数；封装命令行总入口中的这一处理环节。
# 参数 args：解析后的参数。
# 参数 label：用于显示的简短标签。
def ask_places(args: argparse.Namespace, label: str) -> dict[str, str] | None:
    """The places the service's address leaves open, from the flags or typed at a terminal; None (said why) when one
    is missing or malformed."""
    # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
    from freehand import session
    # places：部署参数；此处设为 空字典。
    places: dict[str, str] = {}
    # 遍历 调用 ({} if args.key_env else session.service_places(args.service)… 得到的结果；逐项处理以保留条目之间的对应关系。
    # 循环变量 place：位置。
    # 循环变量 offered：当前服务或界面允许选择的候选值。
    for place, offered in ({} if args.key_env else session.service_places(args.service)).items():
        # 更新 places[place]，写入 调用 (getattr(args, place, None) or read_line(f'{label} {place}', …。
        places[place] = (getattr(args, place, None) or read_line(f"{label} {place}", offered)).strip()
        # problem：问题；此处设为 调用 session.place_problem（place, places 中 place 对应的部分） 得到的结果。
        problem = session.place_problem(place, places[place])
        # 分支条件：problem。
        if problem:
            # print：输出到指定通道。
            print(problem + (f" Pass --{place}." if not places[place] else ""), file=sys.stderr)
            # 将 空值 None 返回给调用方；本函数到此结束。
            return None
    # 将 places 返回给调用方；本函数到此结束。
    return places


# login_google：登录Google认证；封装命令行总入口中的这一处理环节。
# 参数 args：解析后的参数。
def login_google(args: argparse.Namespace) -> int:
    """Point new sessions at a Vertex AI service in the person's project. Nothing is saved but that: requests are
    signed with their Google Cloud sign-in, which Google's own tools keep."""
    # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
    from freehand import session
    # label：用于显示的简短标签；此处设为 GOOGLE_SERVICES 中 args.service 对应的部分。
    # provider：模型协议适配器；此处设为 GOOGLE_SERVICES 中 args.service 对应的部分。
    label, provider = GOOGLE_SERVICES[args.service]
    # problem：问题；此处设为 调用 auth.google_problem 得到的结果。
    problem = auth.google_problem()
    # 分支条件：problem 等于 auth.GOOGLE_INSTALL。
    if problem == auth.GOOGLE_INSTALL:
        # print：输出到指定通道。
        print(problem, file=sys.stderr)
        # 将 1 返回给调用方；本函数到此结束。
        return 1
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # places：部署参数；此处设为 调用 ask_places（args, label） 得到的结果。
        places = ask_places(args, label)
    # 捕获 KeyboardInterrupt，在此执行对应的处理策略。
    except KeyboardInterrupt:
        # print：输出到指定通道。
        print()
        # 将 1 返回给调用方；本函数到此结束。
        return 1
    # 分支条件：places 是同一对象 空值 None。
    if places is None:
        # 将 1 返回给调用方；本函数到此结束。
        return 1
    # dropped：被丢弃的内容或数量；此处设为 调用 session.set_default_provider（provider, 调用 session.service_settings（args.se…。
    dropped = session.set_default_provider(provider, session.service_settings(args.service, places))
    # print：输出到指定通道。
    print(f"New sessions use {label} in the project {places['project']}" + (
        f" (removed the previous provider's {', '.join(dropped)} from {session.settings_path()})." if dropped else "."))
    # 分支条件：problem。
    if problem:
        # print：输出到指定通道。
        print(problem, file=sys.stderr)
    # 将 0 返回给调用方；本函数到此结束。
    return 0


# login_key：登录键；封装命令行总入口中的这一处理环节。
# 参数 args：解析后的参数。
# 参数 label：用于显示的简短标签。
# 参数 provider：模型协议适配器。
# 参数 name：当前名称。
def login_key(args: argparse.Namespace, label: str, provider: str | None, name: str) -> int:
    # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
    from freehand import session
    # preset：预设；此处设为 按 args.key_env 选择两个候选值之一。
    preset = {} if args.key_env else session.SERVICES.get(args.service) or {}
    # model：模型标识；此处设为 空值 None。
    model = None
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # places：部署参数；此处设为 调用 ask_places（args, label） 得到的结果。
        places = ask_places(args, label)
        # 分支条件：places 是同一对象 空值 None。
        if places is None:
            # 将 1 返回给调用方；本函数到此结束。
            return 1
        # 分支条件：从 preset 读取键 文本 'deployment'，缺失时得到 None。
        if preset.get("deployment"):
            # 更新 model，采用 调用 (args.deployment or read_line(f'{label} deployment name', str… 得到的结果。
            model = (args.deployment or read_line(f"{label} deployment name", str(preset.get("model") or ""))).strip()
    # 捕获 KeyboardInterrupt，在此执行对应的处理策略。
    except KeyboardInterrupt:
        # print：输出到指定通道。
        print()
        # 将 1 返回给调用方；本函数到此结束。
        return 1
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # key：查找键；此处设为 调用 read_secret（按变量插值得到的文本） 得到的结果。
        key = read_secret(f"{label} API key (not shown): ")
    # 捕获 (EOFError, KeyboardInterrupt)，在此执行对应的处理策略。
    except (EOFError, KeyboardInterrupt):
        # print：输出到指定通道。
        print()
        # 将 1 返回给调用方；本函数到此结束。
        return 1
    # 分支条件：key 不成立。
    if not key:
        # print：输出到指定通道。
        print("No key given; nothing was saved.", file=sys.stderr)
        # 将 1 返回给调用方；本函数到此结束。
        return 1
    # said：已输出；此处设为 调用 save_key（label, provider） 得到的结果。
    # other_default：另一个默认；此处设为 调用 save_key（label, provider） 得到的结果。
    said, other_default = save_key(label, provider, name, key, default=args.default, service=args.service,
                                   places=places, model=model)
    # print：输出到指定通道。
    print("\n".join(said))
    # 分支条件：other_default。
    if other_default:
        # extra：附加；此处设为 调用 session.service_settings（args.service 或 文本 '', places） 得到的结果。
        extra = session.service_settings(args.service or "", places, model)
        # flags：标志位；此处设为 由 f'--provider {provider}' + (f" --api-base {extra['api_base']}… 计算得到的值。
        flags = f"--provider {provider}" + (
            f" --api-base {extra['api_base']} --api-key-env {name}" if extra.get("api_base") else "") + (
            f" --model {extra['model']}" if preset.get("deployment") else "")
        # print：输出到指定通道。
        print(f"Use it with `freehand {flags}`, or make it the default: `freehand login {args.service} --default`.")
    # 将 0 返回给调用方；本函数到此结束。
    return 0


# remote_sign_in：远端sign内部；封装命令行总入口中的这一处理环节。
# 参数 port：监听或连接端口。
def remote_sign_in(port: int = auth.DEFAULT_PORT) -> str | None:
    """On a machine reached over SSH, or in a container, the browser that signs in is on another computer, and the
    sign-in ends at 127.0.0.1 on this one, which that browser cannot reach. What to do about it, or None here."""
    # 分支条件：从 os.environ 读取键 文本 'SSH_CONNECTION'，缺失时得到 None 或 从 os.environ 读取键 文本 'SSH_TTY'，缺失时得到 None。
    if os.environ.get("SSH_CONNECTION") or os.environ.get("SSH_TTY"):
        # 将 按变量插值得到的文本 返回给调用方；本函数到此结束。
        return (f"This is a remote machine: the sign-in ends at 127.0.0.1:{port} here. Forward that port from "
                f"your own computer first (ssh -L {port}:127.0.0.1:{port} <this host>), then open the link there.")
    # 分支条件：检查路径是否存在：Path('/.dockerenv') 或 检查路径是否存在：Path('/run/.containerenv')。
    if Path("/.dockerenv").exists() or Path("/run/.containerenv").exists():
        # 将 按变量插值得到的文本 返回给调用方；本函数到此结束。
        return (f"This is a container: the sign-in ends at 127.0.0.1:{port} inside it, which your browser cannot "
                "reach. Sign in on your own machine instead (see docs/container.md), or publish the port.")
    # 将 空值 None 返回给调用方；本函数到此结束。
    return None


# login_copilot：登录copilot；封装命令行总入口中的这一处理环节。
# 参数 args：解析后的参数。
def login_copilot(args: argparse.Namespace) -> int:
    # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
    from freehand.runtime import copilot
    # 分支条件：调用 getattr（args, 文本 'allow_plaintext'） 得到的结果 不成立。
    if not getattr(args, "allow_plaintext", False):
        # Asked before the device code, so that an authorization on GitHub is never thrown away by a later "no".
        # print：输出到指定通道。
        print(copilot.storage_notice())
        # 分支条件：调用 sys.stdin.isatty 得到的结果 不成立。
        if not sys.stdin.isatty():
            # print：输出到指定通道。
            print("Copilot sign-in needs your agreement to that: pass --allow-plaintext, or use a supported "
                  "environment token; see docs/copilot.md.", file=sys.stderr)
            # 将 1 返回给调用方；本函数到此结束。
            return 1
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # agreed：agreed；此处设为 转成小写便于比较：input('Keep the sign-in in that file? [y/N] ').strip() 属于 包含 2 项的元组。
            agreed = input("Keep the sign-in in that file? [y/N] ").strip().lower() in ("y", "yes")
        # 捕获 EOFError，在此执行对应的处理策略。
        except EOFError:
            # 更新 agreed，采用 假值 False。
            agreed = False
        # 分支条件：agreed 不成立。
        if not agreed:
            # print：输出到指定通道。
            print("Nothing was saved.")
            # 将 1 返回给调用方；本函数到此结束。
            return 1

    # notify：通知；封装命令行总入口中的这一处理环节。
    # 参数 message：消息文本或消息对象。
    def notify(message: dict) -> None:
        # data：本次读写的数据；此处设为 从 message 读取键 文本 'login'，缺失时得到 None。
        data = message.get("login")
        # 分支条件：data。
        if data:
            # print：输出到指定通道。
            print(f"Open {data['url']} and enter code {data['code']}.", flush=True)
            # 分支条件：args.no_browser 不成立。
            if not args.no_browser:
                # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
                import webbrowser
                # webbrowser.open：执行打开，传入 data 中 文本 'url' 对应的部分。
                webbrowser.open(data["url"])
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # print：输出到指定通道。
        print("Starting the official Copilot runtime (first use may download it).", flush=True)
        # result：处理结果；此处设为 调用 copilot.invoke（文本 'login'） 得到的结果。
        result = copilot.invoke("login", notify=notify, timeout=600, data={"allow_plaintext": True})
        # 分支条件：从 result 读取键 文本 'authenticated'，缺失时得到 None 不成立。
        if not result.get("authenticated"):
            # print：输出到指定通道。
            print("GitHub Copilot sign-in was not completed.", file=sys.stderr)
            # 将 1 返回给调用方；本函数到此结束。
            return 1
    # 捕获 copilot.CopilotError，在此执行对应的处理策略。
    # 异常变量 exc：保留本次失败原因，供此处理分支使用。
    except copilot.CopilotError as exc:
        # print：输出到指定通道。
        print(f"Copilot sign-in failed: {exc}", file=sys.stderr)
        # 将 1 返回给调用方；本函数到此结束。
        return 1
    # print：输出到指定通道。
    print(f"Signed in with GitHub Copilot as {result.get('login') or 'your GitHub account'}.")
    # print：输出到指定通道。
    print("Requests use your Copilot subscription and are subject to its usage limits and billing.")
    # 分支条件：args.default。
    if args.default:
        # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
        from freehand import session
        # session.set_default_provider：执行设置默认协议适配器，传入 providers.COPILOT。
        session.set_default_provider(providers.COPILOT)
    else:
        # print：输出到指定通道。
        print("Use `freehand --provider copilot`, or sign in with --default for new sessions.")
    # 将 0 返回给调用方；本函数到此结束。
    return 0


# cmd_login：命令入口登录；封装命令行总入口中的这一处理环节。
# 参数 args：解析后的参数。
def cmd_login(args: argparse.Namespace) -> int:
    # 分支条件：args.service 等于 文本 'copilot' 且 args.key_env 不成立。
    if args.service == "copilot" and not args.key_env:
        # 将 调用 login_copilot（args） 得到的结果 返回给调用方；本函数到此结束。
        return login_copilot(args)
    # 分支条件：args.service 属于 GOOGLE_SERVICES 且 args.key_env 不成立。
    if args.service in GOOGLE_SERVICES and not args.key_env:
        # 将 调用 login_google（args） 得到的结果 返回给调用方；本函数到此结束。
        return login_google(args)
    # target：目标位置或对象；此处设为 调用 key_target（args） 得到的结果。
    target = key_target(args)
    # 分支条件：target。
    if target:
        # 将 调用 login_key（args, *target） 得到的结果 返回给调用方；本函数到此结束。
        return login_key(args, *target)
    # store：持久化存储对象；此处设为 调用 auth.Store 得到的结果。
    store = auth.Store()
    # hint：用户提示；此处设为 调用 remote_sign_in（args.port） 得到的结果。
    hint = remote_sign_in(args.port)
    # 分支条件：hint。
    if hint:
        # print：输出到指定通道。
        print(hint, file=sys.stderr)
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # acct：账户记录；此处设为 调用 auth.login（store） 得到的结果。
        # first：首项或首次处理标记；此处设为 调用 auth.login（store） 得到的结果。
        # 回调参数 url：目标 URL；调用匿名函数时才传入。
        acct, first = auth.login(store, new_account=args.new_account, port=args.port,
                                 open_browser=(lambda url: None) if args.no_browser or hint else None)
    # 捕获 auth.AuthError，在此执行对应的处理策略。
    # 异常变量 exc：保留本次失败原因，供此处理分支使用。
    except auth.AuthError as exc:
        # print：输出到指定通道。
        print(f"Sign-in failed: {exc}", file=sys.stderr)
        # 将 1 返回给调用方；本函数到此结束。
        return 1
    # print：输出到指定通道。
    print(f"Signed in with ChatGPT as {acct.get('email') or acct['subject']}.")
    # 分支条件：从 acct 读取键 文本 'plan_usage'，缺失时得到 None 不成立。
    if not acct.get("plan_usage"):
        # print：输出到指定通道。
        print("Plan usage was not granted, so Freehand cannot use your ChatGPT plan with this sign-in. Run "
              "`freehand login` again and allow it, or use your own API key (`freehand login openai`).")
        # 将 1 返回给调用方；本函数到此结束。
        return 1
    # 分支条件：first。
    if first:
        # print：输出到指定通道。
        print("\nYou're using your ChatGPT plan\n"
              "Freehand's requests count toward your ChatGPT plan usage. You can cap Freehand's weekly share or check "
              f"your usage at {auth.USAGE_URL}\n")
    # print：输出到指定通道。
    print(plan_line())
    # 分支条件：args.default。
    if args.default:
        # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
        from freehand import session
        # session.set_default_provider：执行设置默认协议适配器，传入 providers.RESPONSES。
        session.set_default_provider(providers.RESPONSES)
    # 将 0 返回给调用方；本函数到此结束。
    return 0


# cmd_logout：命令入口退出登录；封装命令行总入口中的这一处理环节。
# 参数 args：解析后的参数。
def cmd_logout(args: argparse.Namespace) -> int:
    # 分支条件：args.service 等于 文本 'copilot' 且 args.key_env 不成立。
    if args.service == "copilot" and not args.key_env:
        # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
        from freehand.runtime import copilot
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # result：处理结果；此处设为 调用 copilot.invoke（文本 'logout'） 得到的结果。
            result = copilot.invoke("logout")
        # 捕获 copilot.CopilotError，在此执行对应的处理策略。
        # 异常变量 exc：保留本次失败原因，供此处理分支使用。
        except copilot.CopilotError as exc:
            # print：输出到指定通道。
            print(f"Copilot sign-out failed: {exc}", file=sys.stderr)
            # 将 1 返回给调用方；本函数到此结束。
            return 1
        # print：输出到指定通道。
        print("Removed the active Copilot-managed sign-in. Credentials are managed by the official SDK runtime.")
        # 分支条件：从 result 读取键 文本 'authenticated'，缺失时得到 None。
        if result.get("authenticated"):
            # print：输出到指定通道。
            print("Another credential source remains active; check COPILOT_GITHUB_TOKEN, GH_TOKEN and gh auth.")
        # print：输出到指定通道。
        print("To revoke authorization, use GitHub Settings > Applications > Authorized OAuth Apps.")
        # 将 0 返回给调用方；本函数到此结束。
        return 0
    # store：持久化存储对象；此处设为 调用 auth.Store 得到的结果。
    store = auth.Store()
    # target：目标位置或对象；此处设为 调用 key_target（args） 得到的结果。
    target = key_target(args)
    # 分支条件：target。
    if target:
        # print：输出到指定通道。
        print(f"Removed the saved {target[0]} API key." if store.set_api_key(target[2], None)
              else f"No {target[0]} API key is saved.")
        # 将 0 返回给调用方；本函数到此结束。
        return 0
    # 分支条件：调用 store.active 得到的结果 不成立 或 从 store.active() 读取键 'refresh_token'，缺失时得到 None 不成立。
    if not store.active() or not store.active().get("refresh_token"):
        # print：输出到指定通道。
        print("Not signed in.")
        # 将 0 返回给调用方；本函数到此结束。
        return 0
    # 分支条件：调用 auth.logout（store） 得到的结果。
    if auth.logout(store):
        # print：输出到指定通道。
        print("Signed out; the refresh token was revoked.")
    else:
        # print：输出到指定通道。
        print("Signed out locally, but revocation could not be confirmed. To be sure, disconnect Freehand in ChatGPT "
              "Settings > Security and login > Sign in with ChatGPT.")
    # 将 0 返回给调用方；本函数到此结束。
    return 0


# cmd_status：命令入口状态；封装命令行总入口中的这一处理环节。
# 参数 args：解析后的参数。
def cmd_status(args: argparse.Namespace) -> int:
    """Every credential Freehand could use, without showing any of them."""
    # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
    import os

    from freehand import session
    # store：持久化存储对象；此处设为 调用 auth.Store 得到的结果。
    store = auth.Store()
    # acct：账户记录；此处设为 调用 store.active 得到的结果。
    acct = store.active()
    # signed_in：signed内部；此处设为 转换成真假值（acct 且 从 acct 读取键 'refresh_token'，缺失时得到 None）。
    signed_in = bool(acct and acct.get("refresh_token"))
    # 分支条件：signed_in。
    if signed_in:
        # print：输出到指定通道。
        print(f"Signed in with ChatGPT as {acct.get('email') or acct['subject']}")
        # 分支条件：从 acct 读取键 文本 'plan_usage'，缺失时得到 None。
        if acct.get("plan_usage"):
            # print：输出到指定通道。
            print(plan_line())
        else:
            # print：输出到指定通道。
            print("Plan usage is not enabled for this sign-in; run `freehand login` again and allow it.")
        # left：左侧内容或剩余量；此处设为 由 float(acct.get('expires_at') or 0) - time.time() 计算得到的值。
        left = float(acct.get("expires_at") or 0) - time.time()
        # print：输出到指定通道。
        print(f"Access token: {'valid for %d min' % (left // 60) if left > 0 else 'expired'} (refreshed automatically)")
    else:
        # print：输出到指定通道。
        print("Not signed in with ChatGPT (`freehand login`).")
    # saved：已保存；此处设为 调用 store.api_keys 得到的结果。
    saved = store.api_keys()
    # names：名称集合；此处设为 排序后生成新列表（由 {v[2] for v in KEY_SERVICES.values()} | set(s…）。
    # 推导式变量 v：从 KEY_SERVICES.values() 逐项取得；仅在本推导式中使用。
    names = sorted({v[2] for v in KEY_SERVICES.values()} | set(saved))
    # found：查询或匹配结果；此处设为 遍历并筛选后生成 (n, 'environment' if os.environ.get(n) else 'sa…。
    # 推导式变量 n：从 names 逐项取得；仅在本推导式中使用。
    found = [(n, "environment" if os.environ.get(n) else "saved") for n in names if os.environ.get(n) or n in saved]
    # 遍历 found；逐项处理以保留条目之间的对应关系。
    # 循环变量 name：当前名称。
    # 循环变量 where：目标位置。
    for name, where in found:
        # print：输出到指定通道。
        print(f"API key {name}: {where}")
    # 分支条件：found 不成立。
    if not found:
        # print：输出到指定通道。
        print("No API keys (`freehand login openai`, `freehand login anthropic`, or the environment).")
    from freehand.runtime import copilot
    # copilot_ready：copilot就绪；此处设为 调用 copilot.ready 得到的结果。
    copilot_ready = copilot.ready()
    # 分支条件：copilot_ready。
    if copilot_ready:
        # print：输出到指定通道。
        print("GitHub Copilot: configured (official runtime verifies credentials when used).")
    # settings：用户设置；此处设为 调用 session.load_settings 得到的结果。
    settings = session.load_settings()
    # print：输出到指定通道。
    print(f"Provider of new sessions: {settings.get('provider') or providers.RESPONSES}"
          + (" (through the gateway in config.json)" if session.gateway() else ""))
    # print：输出到指定通道。
    print(f"Credentials: {store.path}")
    # 将 按 signed_in 或 found 或 copilot_ready 选择两个候选值之一 返回给调用方；本函数到此结束。
    return 0 if signed_in or found or copilot_ready else 1


# cmd_models：命令入口模型；封装命令行总入口中的这一处理环节。
# 参数 args：解析后的参数。
def cmd_models(args: argparse.Namespace) -> int:
    """The models of the provider new sessions use (or --provider), with whatever credential a session would."""
    # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
    from freehand import connections, session
    # 分支条件：调用 getattr（args, 文本 'sync'） 得到的结果。
    if getattr(args, "sync", False):
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # count：已处理数量；此处设为 调用 session.sync_catalog 得到的结果。
            count = session.sync_catalog(url=args.catalog_url or None)
        # 捕获 Exception，在此执行对应的处理策略。
        # 异常变量 exc：保留本次失败原因，供此处理分支使用。
        except Exception as exc:  # noqa: BLE001
            # print：输出到指定通道。
            print(f"Could not sync model catalog: {exc}", file=sys.stderr)
            # 将 1 返回给调用方；本函数到此结束。
            return 1
        # 分支条件：count。
        if count:
            # print：输出到指定通道。
            print(f"Synced {count} model entries into {auth.home() / 'models.json'}.")
        else:
            # print：输出到指定通道。
            print("Catalog sync is disabled (`model_catalog_url` is empty/null) or returned no entries.")
        # 将 0 返回给调用方；本函数到此结束。
        return 0
    # settings：用户设置；此处设为 调用 session.load_settings 得到的结果。
    # gw：当前网关的路由和认证设置；此处设为 按 args.provider 选择两个候选值之一。
    settings, gw = session.load_settings(), None if args.provider else session.gateway()
    # name：当前名称；此处设为 args.provider 或 从 settings 读取键 文本 'provider'，缺失时得到 None 或 providers.RESPONSES。
    name = args.provider or settings.get("provider") or providers.RESPONSES
    # 分支条件：name 等于 providers.COPILOT。
    if name == providers.COPILOT:
        # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
        from freehand.runtime import copilot
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # result：处理结果；此处设为 调用 copilot.invoke（文本 'models'） 得到的结果。
            result = copilot.invoke("models")
            # copilot.remember：执行记录，传入 result 中 文本 'status' 对应的部分。
            copilot.remember(result["status"])
        # 捕获 copilot.CopilotError，在此执行对应的处理策略。
        # 异常变量 exc：保留本次失败原因，供此处理分支使用。
        except copilot.CopilotError as exc:
            # print：输出到指定通道。
            print(f"Could not list Copilot models: {exc}", file=sys.stderr)
            # 将 1 返回给调用方；本函数到此结束。
            return 1
        # 遍历 result 中 文本 'models' 对应的部分；逐项处理以保留条目之间的对应关系。
        # 循环变量 model：模型标识。
        for model in result["models"]:
            # print：输出到指定通道。
            print(model["slug"])
        # 将 0 返回给调用方；本函数到此结束。
        return 0
    # prov：当前协议适配器；此处设为 从 providers 读取键 name，缺失时得到 None。
    prov = providers.get(name)
    # mine：本方内容；此处设为 从 settings 读取键 'provider'，缺失时得到 None 或 providers.RESPONSES 等于 name。
    mine = (settings.get("provider") or providers.RESPONSES) == name     # api_base and the key variable are its own
    # base：基准路径或基准状态；此处设为 转换成文本（从 gw or {} 读取键 'api_base'，缺失时得到 None 或 （mine 且 …）。
    base = str((gw or {}).get("api_base") or (mine and settings.get("api_base")) or prov.api_base)
    # env：子进程环境变量；此处设为 转换成文本（调用 providers.key_env（{'api_base': base, 'api_ke…）。
    env = str(providers.key_env({"api_base": base, "api_key_env": (gw or {}).get("api_key_env")
                                 or (mine and settings.get("api_key_env"))}, prov) or "")
    # 分支条件：base 不成立。
    if not base:
        # print：输出到指定通道。
        print('This provider has no address of its own: set "api_base" in config.json.', file=sys.stderr)
        # 将 1 返回给调用方；本函数到此结束。
        return 1
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # 分支条件：name 等于 providers.RESPONSES 且 gw 不成立 且 调用 auth.Store().has_login 得到的结果。
        if name == providers.RESPONSES and not gw and auth.Store().has_login():
            # Not shortened: the server rotates the refresh token before it answers, so a refresh cut off at 5 s
            # leaves a retired token behind and the next refresh signs the person out.
            # token：当前认证令牌或协议标记；此处设为 调用 auth.Store().access_token 得到的结果。
            token = auth.Store().access_token()
            # models：模型列表；此处设为 调用 auth.list_models（token, base） 得到的结果。
            models = auth.list_models(token, base)
            # session.refresh_models：执行刷新模型，传入 token, base。
            session.refresh_models(token, base, timeout=5)
        else:
            # key：查找键；此处设为 调用 providers.api_key（env） 得到的结果。
            key = providers.api_key(env)
            # 分支条件：key 不成立 且 移除右侧指定字符：base（'/'） 等于 移除右侧指定字符：prov.api_base（'/'）。
            if not key and base.rstrip("/") == prov.api_base.rstrip("/"):
                # print：输出到指定通道。
                print(session.credentials_problem({"provider": name}) or f"Set {env}.", file=sys.stderr)
                # 将 1 返回给调用方；本函数到此结束。
                return 1
            # 分支条件：name 等于 providers.ANTHROPIC。
            if name == providers.ANTHROPIC:
                # 更新 models，采用 遍历并筛选后生成 {'slug': m['slug'], 'name': m.get('display_name…。
                # 推导式变量 m：从 session.refresh_models(key, base, name, timeout=5) 逐项取得；仅在本推导式中使用。
                models = [{"slug": m["slug"], "name": m.get("display_name") or m["slug"]}
                          for m in session.refresh_models(key, base, name, timeout=5)]
            else:
                # 更新 models，采用 调用 auth.list_models（key, base） 得到的结果。
                models = auth.list_models(key, base)
    # 捕获 Exception，在此执行对应的处理策略。
    # 异常变量 exc：保留本次失败原因，供此处理分支使用。
    except Exception as exc:  # noqa: BLE001  (a sign-in problem, the network, a service without a model list)
        # _：内部辅助操作；此处设为 调用 connections.discovery_error（exc） 得到的结果。
        # message：消息文本或消息对象；此处设为 调用 connections.discovery_error（exc） 得到的结果。
        _, message = connections.discovery_error(exc)
        # print：输出到指定通道。
        print(message, file=sys.stderr)
        # 将 1 返回给调用方；本函数到此结束。
        return 1
    # 遍历 models；逐项处理以保留条目之间的对应关系。
    # 循环变量 m：当前元数据或正则匹配结果。
    for m in models:
        # print：输出到指定通道。
        print(m["slug"] if m["name"] == m["slug"] else f"{m['slug']}  ({m['name']})")
    # 将 0 返回给调用方；本函数到此结束。
    return 0


# _tool_outputs：工具outputs；封装命令行总入口中的这一处理环节。
# 参数 items：待处理条目列表。
# 参数 prov_name：协议名称。
def _tool_outputs(items: list[dict[str, Any]], prov_name: str) -> list[str]:
    # 分支条件：prov_name 等于 providers.RESPONSES。
    if prov_name == providers.RESPONSES:
        # 将 遍历并筛选后生成 str(i.get('output') or '') 返回给调用方；本函数到此结束。
        # 推导式变量 i：从 items 逐项取得；仅在本推导式中使用。
        return [str(i.get("output") or "") for i in items if i.get("type") == "function_call_output"]
    # 分支条件：prov_name 等于 providers.ANTHROPIC。
    if prov_name == providers.ANTHROPIC:
        # 将 遍历并筛选后生成 str(b.get('content') or '') 返回给调用方；本函数到此结束。
        # 推导式变量 i：从 items 逐项取得；仅在本推导式中使用。
        # 推导式变量 b：从 i['content'] 逐项取得；仅在本推导式中使用。
        return [str(b.get("content") or "") for i in items
                if i.get("role") == "user" and isinstance(i.get("content"), list)
                for b in i["content"] if isinstance(b, dict) and b.get("type") == "tool_result"]
    # 将 遍历并筛选后生成 str(i.get('content') or '') 返回给调用方；本函数到此结束。
    # 推导式变量 i：从 items 逐项取得；仅在本推导式中使用。
    return [str(i.get("content") or "") for i in items if i.get("role") == "tool"]


# cmd_check：命令入口检查；封装命令行总入口中的这一处理环节。
# 参数 args：解析后的参数。
def cmd_check(args: argparse.Namespace) -> int:
    """Live check of a provider or the ChatGPT sign-in: model list, then a tiny agent run that streams, calls bash,
    carries reasoning and harness status messages across requests, and finishes."""
    # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
    from freehand import session as sess
    # ok：是否成功；此处设为 真值 True。
    ok = True

    # report：报告；封装命令行总入口中的这一处理环节。
    # 参数 passed：通过状态。
    # 参数 text：当前文本。
    def report(passed: bool, text: str) -> None:
        # 声明 ok 使用外层已有绑定，赋值将更新共享状态。
        nonlocal ok
        # ok：是否成功；此处设为 ok 且 passed。
        ok = ok and passed
        # print：输出到指定通道。
        print(f"  {'✓' if passed else '✗'} {text}")

    # service：服务；此处设为 调用 getattr（args, 文本 'service'） 得到的结果 或 文本 ''。
    service = getattr(args, "service", None) or ""
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # preset：预设；此处设为 按字段组织的字典。
        preset = {**(sess.SERVICES.get(service) or {}), **sess.service_settings(service)}
    # 捕获 ValueError，在此执行对应的处理策略。
    # 异常变量 exc：保留本次失败原因，供此处理分支使用。
    except ValueError as exc:                               # an Azure resource: only the person can name it
        # 分支条件：调用 getattr（args, 文本 'api_base'） 得到的结果 不成立。
        if not getattr(args, "api_base", None):
            # print：输出到指定通道。
            print(f"{exc} Pass --api-base with the service's address.", file=sys.stderr)
            # 将 2 返回给调用方；本函数到此结束。
            return 2
        # 更新 preset，采用 遍历并筛选后生成 v。
        # 推导式变量 k：从 (sess.SERVICES.get(service) or {}).items() 逐项取得；仅在本推导式中使用。
        # 推导式变量 v：从 (sess.SERVICES.get(service) or {}).items() 逐项取得；仅在本推导式中使用。
        preset = {k: v for k, v in (sess.SERVICES.get(service) or {}).items() if k != "api_base"}
    # model_arg：模型arg；此处设为 调用 getattr（args, 文本 'model'） 得到的结果 或 调用 getattr（args, 文本 'session_model'） 得到的…。
    model_arg = getattr(args, "model", None) or getattr(args, "session_model", None)
    # overrides：本次调用覆盖默认配置的键值；此处设为 遍历并筛选后生成 v。
    # 推导式变量 k：从 (('provider', getattr(args, 'provider', None) or prese… 逐项取得；仅在本推导式中使用。
    # 推导式变量 v：从 (('provider', getattr(args, 'provider', None) or prese… 逐项取得；仅在本推导式中使用。
    overrides = {k: v for k, v in (
        ("provider", getattr(args, "provider", None) or preset.get("provider")),
        ("api_base", getattr(args, "api_base", None) or preset.get("api_base")),
        ("api_key_env", getattr(args, "api_key_env", None) or preset.get("api_key_env")),
        ("model", model_arg or preset.get("model")),
    ) if v}
    # cfg：运行配置；此处设为 调用 sess.new_config（调用 Path.cwd 得到的结果） 得到的结果。
    cfg = sess.new_config(Path.cwd(), interactive=False, overrides=overrides)
    # prov_name：协议名称；此处设为 转换成文本（从 cfg 读取键 'provider'，缺失时得到 None 或 providers.RES…）。
    prov_name = str(cfg.get("provider") or providers.RESPONSES)
    # store：持久化存储对象；此处设为 调用 auth.Store 得到的结果。
    store = auth.Store()
    # acct：账户记录；此处设为 调用 store.active 得到的结果。
    acct = store.active()
    # use_chatgpt：usechatgpt；此处设为 prov_name 等于 providers.RESPONSES 且 移除右侧指定字符：str(cfg.get('api_base') or '')（'/…。
    use_chatgpt = (prov_name == providers.RESPONSES
                   and str(cfg.get("api_base") or "").rstrip("/") == runtime.DEFAULT_CONFIG["api_base"].rstrip("/")
                   and bool(acct and acct.get("refresh_token")) and not overrides.get("api_key_env"))
    # 分支条件：use_chatgpt。
    if use_chatgpt:
        assert acct is not None
        # print：输出到指定通道。
        print(f"Freehand {__version__} check: Sign in with ChatGPT as {acct.get('email') or acct['subject']}")
        # print：输出到指定通道。
        print(f"  {plan_line()}")
        # print：输出到指定通道。
        print("  This sends a few small requests on your ChatGPT plan.")
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # token：当前认证令牌或协议标记；此处设为 调用 store.access_token 得到的结果。
            token = store.access_token()
            # models：模型列表；此处设为 调用 auth.list_models（token, runtime.DEFAULT_CONFIG 中 文本 'api_base' 对…） 得到的结果。
            models = auth.list_models(token, runtime.DEFAULT_CONFIG["api_base"])
        # 捕获 Exception，在此执行对应的处理策略。
        # 异常变量 exc：保留本次失败原因，供此处理分支使用。
        except Exception as exc:  # noqa: BLE001
            # report：执行报告，传入 假值 False, 按变量插值得到的文本。
            report(False, f"listing models failed: {exc}")
            # 将 1 返回给调用方；本函数到此结束。
            return 1
        # slugs：规范化名称；此处设为 遍历并筛选后生成 m['slug']。
        # 推导式变量 m：从 models 逐项取得；仅在本推导式中使用。
        slugs = [m["slug"] for m in models]
        # report：执行报告，传入 转换成真假值（slugs）, 按变量插值得到的文本。
        report(bool(slugs), f"{len(slugs)} models available: {', '.join(slugs[:12]) or 'none'}")
        # model：模型标识；此处设为 model_arg 或 按 CHECK_MODEL 属于 slugs 选择两个候选值之一。
        model = model_arg or (CHECK_MODEL if CHECK_MODEL in slugs else (slugs[0] if slugs else None))
        # 分支条件：model 不成立。
        if not model:
            # 将 1 返回给调用方；本函数到此结束。
            return 1
        # run_cfg：运行cfg；此处设为 按字段组织的字典。
        run_cfg: dict[str, Any] = {"model": model, "reasoning_effort": args.effort, "auth": "chatgpt", "max_turns": 6}
    else:
        # problem：问题；此处设为 调用 sess.credentials_problem（cfg） 得到的结果。
        problem = sess.credentials_problem(cfg)
        # 分支条件：problem。
        if problem:
            # print：输出到指定通道。
            print(problem, file=sys.stderr)
            # 将 1 返回给调用方；本函数到此结束。
            return 1
        # base：基准路径或基准状态；此处设为 转换成文本（从 cfg 读取键 'api_base'，缺失时得到 None 或 文本 ''）。
        base = str(cfg.get("api_base") or "")
        # env：子进程环境变量；此处设为 转换成文本（从 cfg 读取键 'api_key_env'，缺失时得到 None 或 文本 ''）。
        env = str(cfg.get("api_key_env") or "")
        # key：查找键；此处设为 调用 providers.api_key（env） 得到的结果。
        key = providers.api_key(env)
        # print：输出到指定通道。
        print(f"Freehand {__version__} check: {prov_name} at {base}")
        # 更新 slugs，采用 空列表。
        slugs = []
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # 分支条件：prov_name 等于 providers.COPILOT。
            if prov_name == providers.COPILOT:
                # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
                from freehand.runtime import copilot
                # result：处理结果；此处设为 调用 copilot.invoke（文本 'models'） 得到的结果。
                result = copilot.invoke("models")
                # copilot.remember：执行记录，传入 result 中 文本 'status' 对应的部分。
                copilot.remember(result["status"])
                # listed：已列出；此处设为 result 中 文本 'models' 对应的部分。
                listed = result["models"]
            else:
                # 更新 listed，采用 调用 sess.refresh_models（key 或 文本 '', base） 得到的结果。
                listed = sess.refresh_models(key or "", base, prov_name)
            # 更新 slugs，采用 遍历并筛选后生成 str(m.get('slug'))。
            # 推导式变量 m：从 listed 逐项取得；仅在本推导式中使用。
            slugs = [str(m.get("slug")) for m in listed if m.get("slug")]
            # report：执行报告，传入 转换成真假值（slugs）, 按变量插值得到的文本。
            report(bool(slugs), f"{len(slugs)} models listed (sample: {', '.join(slugs[:6]) or 'none'})")
        # 捕获 Exception，在此执行对应的处理策略。
        # 异常变量 exc：保留本次失败原因，供此处理分支使用。
        except Exception as exc:  # noqa: BLE001
            # print：输出到指定通道。
            print(f"  · model list skipped ({exc})")
        # 更新 model，采用 转换成文本（从 cfg 读取键 'model'，缺失时得到 None 或 按 slugs 选择两个候选值之一）。
        model = str(cfg.get("model") or (slugs[0] if slugs else ""))
        # 分支条件：model 不成立。
        if not model:
            # print：输出到指定通道。
            print("Pass --model MODEL (none configured and model list returned none).", file=sys.stderr)
            # 将 1 返回给调用方；本函数到此结束。
            return 1
        # 更新 run_cfg，采用 按字段组织的字典。
        run_cfg = {**cfg, "model": model, "reasoning_effort": args.effort, "max_turns": 6}

    # print：输出到指定通道。
    print(f"  model for the run: {model} (reasoning effort {args.effort})")
    # events：事件；此处设为 调用 Counter 得到的结果。
    events: Counter[str] = Counter()
    # 进入受管理区域：调用 tempfile.TemporaryDirectory 得到的结果；退出时由上下文管理器收尾。
    # 区域变量 td：临时目录。
    with tempfile.TemporaryDirectory(prefix="freehand-check-") as td:
        # sdir：sdir；此处设为 由 Path(td) / 'session' 计算得到的值。
        # work：后台任务；此处设为 由 Path(td) / 'work' 计算得到的值。
        sdir, work = Path(td) / "session", Path(td) / "work"
        # sdir.mkdir：创建所需目录。
        sdir.mkdir()
        # work.mkdir：创建所需目录。
        work.mkdir()
        # (work / 'check_token.txt').write_text：将文本保存到磁盘。
        (work / "check_token.txt").write_text("ok\n", encoding="utf-8")
        # shutil.copyfile：执行copyfile，传入 PROMPT, 由 sdir / 'prompt.md' 计算得到的值。
        shutil.copyfile(PROMPT, sdir / "prompt.md")
        # (sdir / 'task.md').write_text：将文本保存到磁盘。
        (sdir / "task.md").write_text(sess.context_block(work, project=False) + CHECK_TASK + "\n", encoding="utf-8")
        # (sdir / 'config.json').write_text：将文本保存到磁盘。
        (sdir / "config.json").write_text(json.dumps({**run_cfg, "workdir": str(work)}), encoding="utf-8")
        # agent：当前 Agent 实例；此处设为 调用 runtime.Agent（sdir） 得到的结果。
        agent = runtime.Agent(sdir)
        # 更新 agent.log_to_stderr，写入 假值 False。
        agent.log_to_stderr = False
        # 更新 agent.stream_listener，写入 延后调用的匿名函数。
        # 回调参数 kind：条目或事件类型；调用匿名函数时才传入。
        # 回调参数 data：本次读写的数据；调用匿名函数时才传入。
        agent.stream_listener = lambda kind, data: events.update([kind])
        # rc：子进程退出码；此处设为 调用 agent.run 得到的结果。
        rc = agent.run()
        # meta：会话统计与状态元数据；此处设为 解析 JSON 文本：json（读取 UTF-8 等指定编码的文本：sdir / '.state' / 'meta.json'）。
        meta = json.loads((sdir / ".state" / "meta.json").read_text(encoding="utf-8"))
        # items：待处理条目列表；此处设为 解析 JSON 文本：json（读取 UTF-8 等指定编码的文本：sdir / 'transcript.json'） 中 文本 'items' 对应的部分。
        items = json.loads((sdir / "transcript.json").read_text(encoding="utf-8"))["items"]

    # done：是否完成或已完成对象；此处设为 meta 中 文本 'status' 对应的部分 等于 文本 'done'。
    done = meta["status"] == "done"
    # report：执行报告，传入 done, 由 f"agent run: status {meta['status']} after {meta['model_…。
    report(done, f"agent run: status {meta['status']} after {meta['model_calls']} model calls"
           + ("" if done else f" — {str(meta.get('finish_summary'))[:600]}"))
    # report：执行报告，传入 events 中 'response.completed' 对应的部分 不小于 1 且 events 中 'response.o…。
    report(events["response.completed"] >= 1 and events["response.output_item.done"] >= 1,
           f"streaming: {events['response.completed']} completed responses, {sum(events.values())} events")
    # outputs：outputs；此处设为 调用 _tool_outputs（items, prov_name） 得到的结果。
    outputs = _tool_outputs(items, prov_name)
    # report：执行报告，传入 调用 any（遍历并筛选后生成 'freehand-check' in o） 得到的结果, 文本 'function tool …。
    # 推导式变量 o：从 outputs 逐项取得；仅在本推导式中使用。
    report(any("freehand-check" in o for o in outputs), "function tool call (bash) accepted and executed")
    # 分支条件：use_chatgpt。
    if use_chatgpt:
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # passed：通过状态；此处设为 调用 reasoning_round_trip（调用 store.access_token 得到的结果, model） 得到的结果。
            # detail：详细信息；此处设为 调用 reasoning_round_trip（调用 store.access_token 得到的结果, model） 得到的结果。
            passed, detail = reasoning_round_trip(store.access_token(), model, runtime.DEFAULT_CONFIG["api_base"])
        # 捕获 Exception，在此执行对应的处理策略。
        # 异常变量 exc：保留本次失败原因，供此处理分支使用。
        except Exception as exc:  # noqa: BLE001
            # 更新 passed, detail，采用 包含 2 项的元组。
            passed, detail = False, f"failed: {exc}"
        # report：执行报告，传入 passed, 按变量插值得到的文本。
        report(passed, f"encrypted reasoning round trip: {detail}")
        # developer：developer；此处设为 遍历并筛选后生成 i。
        # 推导式变量 i：从 items 逐项取得；仅在本推导式中使用。
        developer = [i for i in items if i.get("role") == "developer"]
        # report：执行报告，传入 转换成真假值（developer） 且 done 且 meta 中 'model_calls' 对应的部分 不小于 2, 按变量…。
        report(bool(developer) and done and meta["model_calls"] >= 2,
               f"developer-role status messages accepted ({len(developer)} in the transcript)")
    else:
        # report：执行报告，传入 done 且 meta 中 'model_calls' 对应的部分 不小于 2, 按变量插值得到的文本。
        report(done and meta["model_calls"] >= 2,
               f"multi-turn tool + status round trip accepted ({meta['model_calls']} model calls)")
    # print：输出到指定通道。
    print(f"  tokens: input {meta['input_tokens']:,} (cached {meta['cached_tokens']:,}), output {meta['output_tokens']:,}")
    # print：输出到指定通道。
    print("All checks passed." if ok and rc == 0 else "Some checks failed.")
    # 将 按 ok 且 rc 等于 0 选择两个候选值之一 返回给调用方；本函数到此结束。
    return 0 if ok and rc == 0 else 1


# ask_trust：在读取项目提供的指令与扩展前，处理用户对当前目录的信任选择。
# 参数 cwd：命令执行的工作目录。
def ask_trust(cwd: Path) -> bool | None:
    """The first time in a folder: whether the person trusts what is in it. None when they backed out."""
    # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
    from freehand import session, style, tui
    # palette：调色板；此处设为 style.PALETTES 中 调用 style.detect（从 session.load_settings() 读取键 'theme'，缺失时得到 …。
    palette = style.PALETTES[style.detect(session.load_settings().get("theme"))]
    # rows：行记录或屏幕行数；此处设为 包含 2 项的列表。
    rows = [("Yes, I trust this folder", "its AGENTS.md and project skills are loaded"),
            ("No", "its AGENTS.md and project skills are left out")]
    # pick：当前选择的候选项；此处设为 调用 tui.select（文本 'Do you trust the files in this folder?', ro…） 得到的结果。
    pick = tui.select("Do you trust the files in this folder?", rows, style=style.pt_style(palette), filterable=False,
                      subtitle=f"{session.project_key(cwd)}\n Either way, commands run with your permissions: Freehand "
                               "has no sandbox. Use a container for code you do not trust.")
    # 分支条件：pick 是同一对象 空值 None。
    if pick is None:
        # 将 空值 None 返回给调用方；本函数到此结束。
        return None
    # session.set_trust：执行设置信任，传入 cwd, pick 等于 0。
    session.set_trust(cwd, pick == 0)
    # 将 pick 等于 0 返回给调用方；本函数到此结束。
    return pick == 0


# run_print：准备无界面会话并运行任务；把最终状态交给 shell 或 JSON 消费者。
# 参数 task：任务。
# 参数 cwd：命令执行的工作目录。
# 参数 overrides：本次调用覆盖默认配置的键值。
# 参数 as_json：asJSON。
# 参数 cont：cont。
# 参数 resume：resume。
def run_print(task: str, cwd: Path, overrides: dict[str, Any], as_json: bool = False, *, cont: bool = False,
              resume: str | None = None) -> int:
    """Headless: one task, activity on stderr, the model's final reply on stdout. With *cont* or *resume* the
    task is the next message of an earlier session; `-` reads the task from standard input."""
    # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
    from rich.console import Console

    from freehand import session, ui, usercommands
    # 分支条件：移除首尾指定字符：task 等于 文本 '-'。
    if task.strip() == "-":
        # 更新 task，采用 调用 sys.stdin.read 得到的结果。
        task = sys.stdin.read()
    # 分支条件：移除首尾指定字符：task 不成立。
    if not task.strip():
        # print：输出到指定通道。
        print("No task: give it after -p, or use `-p -` and write it to standard input.", file=sys.stderr)
        # 将 2 返回给调用方；本函数到此结束。
        return 2
    # d：当前目录或记录；此处设为 空值 None。
    d: Path | None = None
    # 分支条件：resume。
    if resume:
        # 更新 d，采用 调用 session.find（resume） 得到的结果。
        d = session.find(resume)
        # 分支条件：d 是同一对象 空值 None。
        if d is None:
            # print：输出到指定通道。
            print(f"No single session matches {resume!r} (see `freehand sessions --all`).", file=sys.stderr)
            # 将 2 返回给调用方；本函数到此结束。
            return 2
    # 分支条件：cont 或 resume 不是同一对象 空值 None。
    elif cont or resume is not None:
        # found：查询或匹配结果；此处设为 调用 session.for_cwd（cwd） 得到的结果。
        found = session.for_cwd(cwd, interactive_only=False)
        # 分支条件：found。
        if found:
            # 更新 d，采用 found 中 0 对应的部分 中 文本 'path' 对应的部分。
            d = found[0]["path"]
        else:
            # print：输出到指定通道。
            print("No earlier session in this directory; starting a new one.", file=sys.stderr)
    # console：终端输出对象；此处设为 调用 Console 得到的结果。
    console = Console(stderr=True, highlight=False)
    # json_out：JSONout；此处设为 按 as_json 选择两个候选值之一。
    json_out = sys.stdout if as_json else None
    # 分支条件：d 不是同一对象 空值 None。
    if d is not None:
        # bound：边界；此处设为 遍历并筛选后生成 k。
        # 推导式变量 k：从 ('provider', 'api_base', 'api_key_env') 逐项取得；仅在本推导式中使用。
        bound = [k for k in ("provider", "api_base", "api_key_env") if k in overrides]
        # 分支条件：bound。
        if bound:                                    # a session keeps the API it was started with
            # flags：标志位；此处设为 拼接片段：', '（遍历并筛选后生成 '--' + k.replace('_', '-')）。
            # 推导式变量 k：从 bound 逐项取得；仅在本推导式中使用。
            flags = ", ".join("--" + k.replace("_", "-") for k in bound)
            # print：输出到指定通道。
            print(f"Ignored for a resumed session: {flags}.", file=sys.stderr)
        # rc：子进程退出码；此处设为 调用 ui.run_headless（d） 得到的结果。
        # summary：摘要或简要状态；此处设为 调用 ui.run_headless（d） 得到的结果。
        # 推导式变量 k：从 overrides.items() 逐项取得；仅在本推导式中使用。
        # 推导式变量 v：从 overrides.items() 逐项取得；仅在本推导式中使用。
        rc, summary = ui.run_headless(d, console=console, json_out=json_out, message=task.strip(),
                                      overrides={k: v for k, v in overrides.items() if k not in bound})
    else:
        # trusted：可信；此处设为 调用 session.trust（cwd） 得到的结果 是同一对象 真值 True。
        trusted = session.trust(cwd) is True
        # 分支条件：trusted 不成立 且 （调用 session.project_files（cwd） 得到的结果 或 session.skills(cwd) 不等于 session.skills(cwd, pr…。
        if not trusted and (session.project_files(cwd) or session.skills(cwd) != session.skills(cwd, project=False)):
            # Nobody is asked here, so without this line the project's instructions would just quietly be missing.
            # print：输出到指定通道。
            print(UNTRUSTED_HEADLESS, file=sys.stderr)
        # 更新 d，采用 调用 session.create（cwd） 得到的结果。
        d = session.create(cwd, interactive=False, overrides=overrides)
        # agent：当前 Agent 实例；此处设为 调用 runtime.Agent（d） 得到的结果。
        agent = runtime.Agent(d)
        # agent.load_config：执行加载配置，传入 。
        agent.load_config()
        # problem：问题；此处设为 调用 session.credentials_problem（agent.cfg） 得到的结果。
        problem = session.credentials_problem(agent.cfg)
        # 分支条件：problem。
        if problem:                                  # before any request: the service would only answer 401
            # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
            from freehand.runtime import calltrace
            # shutil.rmtree：执行rmtree，传入 d。
            shutil.rmtree(d, ignore_errors=True)
            # shutil.rmtree：执行rmtree，传入 调用 calltrace.trace_dir（d） 得到的结果。
            shutil.rmtree(calltrace.trace_dir(d), ignore_errors=True)
            # print：输出到指定通道。
            print(problem, file=sys.stderr)
            # 分支条件：as_json。
            if as_json:                              # a script reading the events still gets its result line
                # print：输出到指定通道。
                print(json.dumps({"type": "result", "status": "error", "summary": problem}), flush=True)
            # 将 2 返回给调用方；本函数到此结束。
            return 2
        # a slash command that is a message (yours, a trusted project's, a skill, /init, /review) is sent as the
        # text it stands for, as the terminal sends it
        # 更新 task，采用 调用 usercommands.expand（cwd, 移除首尾指定字符：task） 得到的结果 或 移除首尾指定字符：task。
        task = usercommands.expand(cwd, task.strip(), project=trusted, taken=ui.COMMANDS) or task.strip()
        # (d / 'task.md').write_text：将文本保存到磁盘。
        (d / "task.md").write_text(session.context_block(cwd, project=trusted)
                                   + task + "\n", encoding="utf-8")
        # 更新 rc, summary，采用 调用 ui.run_headless（d） 得到的结果。
        rc, summary = ui.run_headless(d, console=console, json_out=json_out)
    # 分支条件：summary。
    if summary:
        # the answer is what stdout is for: `x=$(freehand -p ...)` must not take an error for one
        # print：输出到指定通道。
        print(summary, file=sys.stdout if rc == 0 else sys.stderr)
    # 将 rc 返回给调用方；本函数到此结束。
    return rc


# VALUE_OPTIONS：valueoptions常量，集中定义以保持各处使用一致；此处设为 包含 7 项的集合。
VALUE_OPTIONS = {"-p", "--print", "--model", "--effort", "--provider", "--api-base", "--api-key-env"}


# first_message：合并命令行传入的首条文本和消息型命令，作为会话初始输入。
# 参数 argv：命令行参数列表。
# 参数 commands：命令集合。
def first_message(argv: list[str], commands: set[str]) -> tuple[list[str], str | None]:
    """`freehand "fix the failing test"`: a first word that is not a subcommand is treated as the session's first
    message. Returns the arguments without it, and the message."""
    # i：当前遍历位置；此处设为 0。
    i = 0
    # 循环条件：i 小于 计算长度（argv）；退出由条件变化、break 或返回控制。
    while i < len(argv):
        # arg：当前参数；此处设为 argv 中 i 对应的部分。
        arg = argv[i]
        # 分支条件：arg 等于 文本 '--'。
        if arg == "--":
            # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
            return argv, None
        # 分支条件：调用 arg.startswith（文本 '-'） 得到的结果。
        if arg.startswith("-"):
            # 更新 i：i += 2 if arg in VALUE_OPTIONS else 1；在原有值上应用本次变化。
            i += 2 if arg in VALUE_OPTIONS else 1
            # 分支条件：arg 等于 文本 '--resume' 且 i 小于 计算长度（argv） 且 调用 argv[i].startswith（'-'） 得到的结果 不成立 且 argv 中 i 对应的部分 不属于
            # …。
            if arg == "--resume" and i < len(argv) and not argv[i].startswith("-") and argv[i] not in commands:
                # 更新 i：i += 1；在原有值上应用本次变化。
                i += 1                                  # its optional session ID
            # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
            continue
        # 分支条件：arg 属于 commands。
        if arg in commands:
            # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
            return argv, None
        # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
        return argv[:i] + argv[i + 1:], arg
    # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
    return argv, None


# parse：解析；封装命令行总入口中的这一处理环节。
# 参数 parser：parser。
# 参数 argv：命令行参数列表。
def parse(parser: argparse.ArgumentParser, argv: list[str]) -> argparse.Namespace:
    """`mcp add NAME -- COMMAND ...`: before Python 3.12 argparse rejects what follows `--` once options came before
    it, so the server's command is taken off first and handed over as it is."""
    # cut：截断或切分位置；此处设为 按 文本 '--' 属于 argv 选择两个候选值之一。
    cut = argv.index("--") if "--" in argv else -1
    # 分支条件：cut 大于 0 且 文本 'mcp' 属于 argv 中 :cut 对应的部分。
    if cut > 0 and "mcp" in argv[:cut]:
        # args：解析后的参数；此处设为 调用 parser.parse_args（argv 中 :cut 对应的部分） 得到的结果。
        args = parser.parse_args(argv[:cut])
        # 分支条件：调用 getattr（args, 文本 'action'） 得到的结果 等于 文本 'add'。
        if getattr(args, "action", None) == "add":
            # 更新 args.argv，写入 argv 中 cut + 1: 对应的部分。
            args.argv = argv[cut + 1:]
            # 将 args 返回给调用方；本函数到此结束。
            return args
    # 将 调用 parser.parse_args（argv） 得到的结果 返回给调用方；本函数到此结束。
    return parser.parse_args(argv)


# pick_session：根据目录、会话前缀和最近会话选项定位要打开的磁盘会话。
# 参数 cwd：命令执行的工作目录。
# 参数 wanted：期望值。
# 参数 latest：latest。
def pick_session(cwd: Path, wanted: str | None, latest: bool) -> Path | None:
    # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
    from freehand import session
    # 分支条件：wanted。
    if wanted:
        # root：根目录或入口节点；此处设为 调用 session.sessions_dir 得到的结果。
        root = session.sessions_dir()
        # matches：匹配集合；此处设为 按 调用 root.is_dir 得到的结果 选择两个候选值之一。
        # 推导式变量 d：从 root.iterdir() 逐项取得；仅在本推导式中使用。
        matches = sorted(d for d in root.iterdir() if d.is_dir() and d.name.startswith(wanted)) if root.is_dir() else []
        # 分支条件：计算长度（matches） 不等于 1。
        if len(matches) != 1:
            # print：输出到指定通道。
            print(f"No single session matches {wanted!r}." if not matches else f"{wanted!r} is ambiguous.", file=sys.stderr)
            # 将 空值 None 返回给调用方；本函数到此结束。
            return None
        # 将 matches 中 0 对应的部分 返回给调用方；本函数到此结束。
        return matches[0]
    # found：查询或匹配结果；此处设为 调用 session.for_cwd（cwd） 得到的结果。
    found = session.for_cwd(cwd)
    # 分支条件：found 不成立。
    if not found:
        # print：输出到指定通道。
        print("No earlier session in this directory; starting a new one.", file=sys.stderr)
        # 将 空值 None 返回给调用方；本函数到此结束。
        return None
    # 分支条件：latest。
    if latest:
        # 将 found 中 0 对应的部分 中 文本 'path' 对应的部分 返回给调用方；本函数到此结束。
        return found[0]["path"]
    from freehand import style, tui, ui
    # palette：调色板；此处设为 style.PALETTES 中 调用 style.detect（从 session.load_settings() 读取键 'theme'，缺失时得到 …。
    palette = style.PALETTES[style.detect(session.load_settings().get("theme"))]
    # pick：当前选择的候选项；此处设为 调用 tui.select（文本 'Resume a session', 调用 ui.session_rows（found…） 得到的结果。
    pick = tui.select("Resume a session", ui.session_rows(found), style=style.pt_style(palette),
                      subtitle="Esc starts a new session")
    # 将 按 pick 不是同一对象 空值 None 选择两个候选值之一 返回给调用方；本函数到此结束。
    return found[pick]["path"] if pick is not None else None


# run_interactive：选择或恢复会话，再启动终端交互；把命令参数作为本次设置覆盖项。
# 参数 cwd：命令执行的工作目录。
# 参数 args：解析后的参数。
# 参数 overrides：本次调用覆盖默认配置的键值。
def run_interactive(cwd: Path, args: argparse.Namespace, overrides: dict[str, Any]) -> int:
    # 分支条件：调用 sys.stdin.isatty 得到的结果 不成立。
    if not sys.stdin.isatty():
        # print：输出到指定通道。
        print("The interactive session needs a terminal; use `freehand -p \"<task>\"` for scripts.", file=sys.stderr)
        # 将 2 返回给调用方；本函数到此结束。
        return 2
    # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
    from freehand import session, ui
    # d：当前目录或记录；此处设为 按 args.cont 或 args.resume 不是同一对象 None 选择两个候选值之一。
    d = pick_session(cwd, args.resume or None, args.cont) if (args.cont or args.resume is not None) else None
    # resumed：恢复状态；此处设为 d 不是同一对象 空值 None。
    resumed = d is not None
    # 分支条件：d 不是同一对象 空值 None 且 调用 getattr（args, 文本 'fork'） 得到的结果。
    if d is not None and getattr(args, "fork", False):   # --fork: go on in a copy; the session picked stays as it was
        # before：变更前的状态；此处设为 d.name。
        before = d.name
        # 更新 d，采用 调用 session.fork（d） 得到的结果。
        d = session.fork(d)
        # print：输出到指定通道。
        print(f"Forked {before} into {d.name}.", file=sys.stderr)
    # 分支条件：d 是同一对象 空值 None。
    if d is None:
        # 分支条件：调用 session.trust（cwd） 得到的结果 是同一对象 空值 None 且 调用 ask_trust（cwd） 得到的结果 是同一对象 空值 None。
        if session.trust(cwd) is None and ask_trust(cwd) is None:
            # 将 0 返回给调用方；本函数到此结束。
            return 0
        # 更新 d，采用 调用 session.create（cwd） 得到的结果。
        d = session.create(cwd, interactive=True, overrides=overrides)
    # app：终端或网页应用实例；此处设为 调用 ui.Interactive（d, cwd） 得到的结果。
    app = ui.Interactive(d, cwd, first=getattr(args, "first", None), overrides=overrides)
    # 分支条件：resumed。
    if resumed:
        # bound：边界；此处设为 遍历并筛选后生成 k。
        # 推导式变量 k：从 ('provider', 'api_base', 'api_key_env') 逐项取得；仅在本推导式中使用。
        bound = [k for k in ("provider", "api_base", "api_key_env") if k in overrides]
        # 分支条件：bound。
        if bound:                                    # the transcript is in the session's provider format
            # print：输出到指定通道。
            # 推导式变量 k：从 bound 逐项取得；仅在本推导式中使用。
            print(f"Ignored for a resumed session: {', '.join('--' + k.replace('_', '-') for k in bound)}.", file=sys.stderr)
        # 遍历 调用 overrides.items 得到的结果；逐项处理以保留条目之间的对应关系。
        # 循环变量 key：查找键。
        # 循环变量 value：当前待处理的值。
        for key, value in overrides.items():         # model and effort apply to it, without becoming defaults
            # 分支条件：key 不属于 bound。
            if key not in bound:
                # 更新 app.agent.cfg[key]，写入 value。
                app.agent.cfg[key] = value
    # 将 调用 app.run 得到的结果 返回给调用方；本函数到此结束。
    return app.run()


# cmd_sessions：命令入口会话；封装命令行总入口中的这一处理环节。
# 参数 args：解析后的参数。
def cmd_sessions(args: argparse.Namespace) -> int:
    # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
    from freehand import session
    # 分支条件：args.action 属于 包含 2 项的元组。
    if args.action in ("rm", "export"):
        # d：当前目录或记录；此处设为 按 args.id 选择两个候选值之一。
        d = session.find(args.id) if args.id else None
        # 分支条件：d 是同一对象 空值 None。
        if d is None:
            # print：输出到指定通道。
            print(f"No single session matches {args.id!r} (see `freehand sessions`).", file=sys.stderr)
            # 将 1 返回给调用方；本函数到此结束。
            return 1
        # 分支条件：args.action 等于 文本 'export'。
        if args.action == "export":
            # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
            from freehand import export
            # html：HTML；此处设为 args.html 或 转换成真假值（args.output 且 args.output.lower().endswith(('.h…）。
            html = args.html or bool(args.output and args.output.lower().endswith((".html", ".htm")))
            # text：当前文本；此处设为 按 html 选择两个候选值之一。
            text = export.export_html(d) if html else session.export_markdown(d)
            # 分支条件：args.output。
            if args.output:
                # Path(args.output).write_text：将文本保存到磁盘。
                Path(args.output).write_text(text, encoding="utf-8")
                # print：输出到指定通道。
                print(f"Exported to {args.output}")
            else:
                # print：输出到指定通道。
                print(text)
            # 将 0 返回给调用方；本函数到此结束。
            return 0
        # 分支条件：args.yes 不成立 且 调用 input(f"Delete session {d.name} ({session.info(d).get('title'… 得到的结果 不等于 文本 'y'。
        if not args.yes and input(f"Delete session {d.name} ({session.info(d).get('title') or 'untitled'})? [y/N] ").lower() != "y":
            # 将 1 返回给调用方；本函数到此结束。
            return 1
        # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
        from freehand.runtime import calltrace
        # safepath.remove：执行移除，传入 调用 session.sessions_dir 得到的结果, d。
        safepath.remove(session.sessions_dir(), d)
        # trace：跟踪；此处设为 调用 calltrace.trace_dir（d） 得到的结果。
        trace = calltrace.trace_dir(d)
        # 进入受管理区域：调用 contextlib.suppress（OSError） 得到的结果；退出时由上下文管理器收尾。
        with contextlib.suppress(OSError):
            # safepath.remove：执行移除，传入 trace.parent, trace。
            safepath.remove(trace.parent, trace)
        # print：输出到指定通道。
        print(f"Deleted {d.name}")
        # 将 0 返回给调用方；本函数到此结束。
        return 0
    # rows：行记录或屏幕行数；此处设为 调用 session.all_sessions 得到的结果。
    rows = session.all_sessions()
    # 分支条件：args.all 不成立。
    if not args.all:
        # 更新 rows，采用 遍历并筛选后生成 r。
        # 推导式变量 r：从 rows 逐项取得；仅在本推导式中使用。
        rows = [r for r in rows if r.get("cwd") == str(Path.cwd())]
    # 遍历 rows 中 :args.limit 对应的部分；逐项处理以保留条目之间的对应关系。
    # 循环变量 r：当前记录或红色通道。
    for r in rows[: args.limit]:
        # m：当前元数据或正则匹配结果；此处设为 从 r 读取键 文本 'meta'，缺失时得到 None 或 空字典。
        m = r.get("meta") or {}
        # when：发生时机；此处设为 调用 time.strftime（文本 '%Y-%m-%d %H:%M', 调用 time.localtime（r 中 'upd…） 得到的结果。
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(r["updated"]))
        # where：目标位置；此处设为 按 args.all 选择两个候选值之一。
        where = f"  {r.get('cwd')}" if args.all else ""
        # print：输出到指定通道。
        print(f"{r['id']}  {when}  {m.get('model_calls', 0):>4} calls  {m.get('input_tokens', 0) / 1e6:>6.2f}M in  "
              f"{(r.get('title') or '(untitled)')[:60]}{where}")
    # 分支条件：rows 不成立。
    if not rows:
        # print：输出到指定通道。
        print("No sessions here yet." if not args.all else "No sessions yet.")
    # 将 0 返回给调用方；本函数到此结束。
    return 0


# cmd_trace：命令入口跟踪；封装命令行总入口中的这一处理环节。
# 参数 args：解析后的参数。
def cmd_trace(args: argparse.Namespace) -> int:
    """What every model call of a session was sent and got back, from its log/trace (see runtime/calltrace.py)."""
    # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
    import json
    from freehand import session
    from freehand.runtime import calltrace
    # 分支条件：args.id。
    if args.id:
        # d：当前目录或记录；此处设为 调用 session.find（args.id） 得到的结果。
        d = session.find(args.id)
    else:
        # here：当前位置；此处设为 调用 session.for_cwd（调用 Path.cwd 得到的结果） 得到的结果。
        here = session.for_cwd(Path.cwd(), interactive_only=False)
        # 更新 d，采用 按 here 选择两个候选值之一。
        d = Path(here[0]["path"]) if here else None
    # 分支条件：d 是同一对象 空值 None。
    if d is None:
        # print：输出到指定通道。
        print(f"No single session matches {args.id!r} (see `freehand sessions`)." if args.id
              else "No session here yet (pass a session ID).", file=sys.stderr)
        # 将 1 返回给调用方；本函数到此结束。
        return 1
    # r：当前记录或红色通道；此处设为 调用 calltrace.Reader（调用 calltrace.trace_dir（d） 得到的结果） 得到的结果。
    r = calltrace.Reader(calltrace.trace_dir(d))
    # 分支条件：r.requests 不成立。
    if not r.requests:
        # print：输出到指定通道。
        print(f"{d.name} has no call trace: sessions record one from this version of Freehand on.", file=sys.stderr)
        # 将 1 返回给调用方；本函数到此结束。
        return 1
    # 分支条件：args.request 不是同一对象 空值 None。
    if args.request is not None:
        # 分支条件：args.request 不属于 r.requests。
        if args.request not in r.requests:
            # print：输出到指定通道。
            print(f"No request {args.request}; this session has 1 to {max(r.requests)}.", file=sys.stderr)
            # 将 1 返回给调用方；本函数到此结束。
            return 1
        # text：当前文本；此处设为 由 json.dumps(r.body(args.request), indent=1, ensure_ascii=False… 计算得到的值。
        text = json.dumps(r.body(args.request), indent=1, ensure_ascii=False) + "\n"
        # 分支条件：args.output。
        if args.output:
            # Path(args.output).write_text：将文本保存到磁盘。
            Path(args.output).write_text(text, encoding="utf-8")
            # print：输出到指定通道。
            print(f"Request {args.request} written to {args.output}"
                  + ("" if r.check(args.request) else " (it does NOT match the recorded hash)"))
        else:
            # sys.stdout.write：把内容写到目标流。
            sys.stdout.write(text)
        # 将 0 返回给调用方；本函数到此结束。
        return 0
    # 分支条件：args.verify。
    if args.verify:
        # bad：bad；此处设为 遍历并筛选后生成 n。
        # 推导式变量 n：从 r.requests 逐项取得；仅在本推导式中使用。
        bad = [n for n in r.requests if not r.check(n)]
        # print：输出到指定通道。
        print(f"{len(r.requests) - len(bad)} of {len(r.requests)} requests rebuild exactly as sent"
              + (f"; these do not: {', '.join(map(str, bad))}" if bad else ""))
        # 将 按 bad 选择两个候选值之一 返回给调用方；本函数到此结束。
        return 1 if bad else 0
    # edits：edits；此处设为 空字典。
    edits: dict[int, list[dict]] = {}
    # 遍历 r.edits；逐项处理以保留条目之间的对应关系。
    # 循环变量 ev：当前事件。
    for ev in r.edits:
        # edits.setdefault(ev['turn'], []).append：追加到集合，留给后续步骤处理。
        edits.setdefault(ev["turn"], []).append(ev)
    # size：当前大小；此处设为 由 sum((f.stat().st_size for f in calltrace.trace_dir(d).iterdir… 计算得到的值。
    # 推导式变量 f：从 calltrace.trace_dir(d).iterdir() 逐项取得；仅在本推导式中使用。
    size = sum(f.stat().st_size for f in calltrace.trace_dir(d).iterdir()) / 1e6
    # failed：failed；此处设为 调用 sum（遍历并筛选后生成 1） 得到的结果。
    # 推导式变量 rs：从 r.responses.values() 逐项取得；仅在本推导式中使用。
    # 推导式变量 x：从 rs 逐项取得；仅在本推导式中使用。
    failed = sum(1 for rs in r.responses.values() for x in rs if not x.get("ok"))
    # print：输出到指定通道。
    print(f"{d.name} · {len(r.requests)} requests ({failed} failed) · {sum(map(len, edits.values()))} context edits · "
          f"trace {size:.1f} MB")
    # print：输出到指定通道。
    print(f"{'#':>4}  {'turn':>4}  {'items':>5}  {'new':>4}  outcome")
    # 遍历 调用 r.requests.items 得到的结果；逐项处理以保留条目之间的对应关系。
    # 循环变量 n：数量或长度。
    # 循环变量 rec：记录。
    for n, rec in r.requests.items():
        # 遍历 调用 edits.pop（由 rec['turn'] - 1 计算得到的值, 空列表） 得到的结果；逐项处理以保留条目之间的对应关系。
        for ev in edits.pop(rec["turn"] - 1, []):      # an edit recorded in turn t is first sent with turn t + 1
            # print：输出到指定通道。
            print(f"      edit ({ev['when']}): {len(ev['removed'])} items removed, {len(ev['added'])} written, "
                  f"{len(ev['after'])} in the transcript after it")
        # outs：outs；此处设为 从 r.responses 读取键 n，缺失时得到 None 或 包含 1 项的列表。
        outs = r.responses.get(n) or [{}]
        # o：当前对象；此处设为 outs 中 -1 对应的部分。
        o = outs[-1]
        # u：当前用量或归一化进度；此处设为 从 o 读取键 文本 'usage'，缺失时得到 None 或 空字典。
        u = o.get("usage") or {}
        # what：处理内容；此处设为 按 从 o 读取键 文本 'ok'，缺失时得到 None 选择两个候选值之一。
        what = (f"ok · {u.get('input_tokens', 0):,} in, {u.get('output_tokens', 0):,} out" if o.get("ok")
                else f"failed: {o.get('status') or o.get('error_type') or 'no answer'}" if o else "no outcome (cut short)")
        # print：输出到指定通道。
        print(f"{n:>4}  {rec['turn']:>4}  {rec['items']:>5}  {len(rec['add']):>4}  {what}")
    # print：输出到指定通道。
    print("freehand trace ID --request N prints a request exactly as sent; --verify checks them all.")
    # 将 0 返回给调用方；本函数到此结束。
    return 0


# cmd_skills：命令入口skills；封装命令行总入口中的这一处理环节。
# 参数 args：解析后的参数。
def cmd_skills(args: argparse.Namespace) -> int:
    """The skills a session started here would be told about, and where they are looked for."""
    # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
    from freehand import session
    # cwd：命令执行的工作目录；此处设为 调用 Path.cwd 得到的结果。
    cwd = Path.cwd()
    # trusted：可信；此处设为 调用 session.trust（cwd） 得到的结果 是同一对象 真值 True。
    trusted = session.trust(cwd) is True
    # found：查询或匹配结果；此处设为 调用 session.skills（cwd） 得到的结果。
    found = session.skills(cwd, project=trusted)
    # 遍历 found；逐项处理以保留条目之间的对应关系。
    # 循环变量 s：当前字符串或状态对象。
    for s in found:
        # print：输出到指定通道。
        print(f"{s['name']}  {s['description'][:100]}\n    {s['path']}")
    # 分支条件：found 不成立。
    if not found:
        # print：输出到指定通道。
        print("No skills. A skill is a directory with a SKILL.md that opens with `name:` and `description:`, in:")
        # 遍历 调用 session.skill_dirs（cwd） 得到的结果；逐项处理以保留条目之间的对应关系。
        # 循环变量 d：当前目录或记录。
        for d in session.skill_dirs(cwd, project=trusted):
            # print：输出到指定通道。
            print(f"  {d}")
    # 分支条件：trusted 不成立。
    if not trusted:
        # print：输出到指定通道。
        print("This folder is not trusted, so its own skills are left out.")
    # 将 0 返回给调用方；本函数到此结束。
    return 0


# cmd_mcp：命令入口mcp；封装命令行总入口中的这一处理环节。
# 参数 args：解析后的参数。
def cmd_mcp(args: argparse.Namespace) -> int:
    """The person's MCP servers: list, add, remove; and what the model runs from bash: tools, call."""
    # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
    import re

    from freehand import mcp, session
    # settings：用户设置；此处设为 调用 session.read_settings 得到的结果。
    settings = session.read_settings()
    # raw：尚未解析或规范化的原始输入；此处设为 按 调用 isinstance（从 settings 读取键 'mcp_servers'，缺… 选择两个候选值之一。
    raw = settings.get("mcp_servers") if isinstance(settings.get("mcp_servers"), dict) else {}
    # known：已经掌握的映射或集合；此处设为 调用 mcp.servers（settings） 得到的结果。
    known = mcp.servers(settings)
    # action：操作；此处设为 args.action 或 文本 'list'。
    action = args.action or "list"
    # 分支条件：action 属于 包含 3 项的元组 且 从 os.environ 读取键 文本 'FREEHAND_SESSION'，缺失时得到 None。
    if action in ("list", "tools", "call") and os.environ.get("FREEHAND_SESSION"):
        # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
        from freehand import acp_mcp
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # 更新 known，采用 调用 acp_mcp.servers（settings, 构造路径对象（os.environ 中 'FREEHAND_SESSION…） 得到的结果。
            known = acp_mcp.servers(settings, Path(os.environ["FREEHAND_SESSION"]))
        # 捕获 mcp.McpError，在此执行对应的处理策略。
        # 异常变量 exc：保留本次失败原因，供此处理分支使用。
        except mcp.McpError as exc:
            # print：输出到指定通道。
            print(exc, file=sys.stderr)
            # 将 1 返回给调用方；本函数到此结束。
            return 1
    # 分支条件：action 等于 文本 'list'。
    if action == "list":
        # 遍历 调用 known.items 得到的结果；逐项处理以保留条目之间的对应关系。
        # 循环变量 name：当前名称。
        # 循环变量 spec：协议配置。
        for name, spec in known.items():
            # tag：节点标签；此处设为 按 从 spec 读取键 文本 'persistent'，缺失时得到 None 选择两个候选值之一。
            tag = " (persistent)" if spec.get("persistent") else ""
            # label：用于显示的简短标签；此处设为 按 文本 '_acp_socket' 属于 spec 选择两个候选值之一。
            label = "ACP session server" if "_acp_socket" in spec else mcp.describe(spec)
            # print：输出到指定通道。
            print(f"{name}  {label}{tag}")
        # 分支条件：known 不成立。
        if not known:
            # print：输出到指定通道。
            print("No MCP servers. Add one with `freehand mcp add NAME -- COMMAND [ARGS...]` or "
                  "`freehand mcp add NAME --url URL`.")
        # 将 0 返回给调用方；本函数到此结束。
        return 0
    # 分支条件：action 等于 文本 'add'。
    if action == "add":
        # pairs：配对；此处设为 空字典。
        pairs = {}
        # 遍历 包含 2 项的元组；逐项处理以保留条目之间的对应关系。
        # 循环变量 kind：条目或事件类型。
        # 循环变量 items：待处理条目列表。
        for kind, items in (("env", args.env), ("headers", args.header)):
            # bad：bad；此处设为 遍历并筛选后生成 i。
            # 推导式变量 i：从 items 逐项取得；仅在本推导式中使用。
            bad = [i for i in items if "=" not in i]
            # 分支条件：bad。
            if bad:
                # print：输出到指定通道。
                print(f"{bad[0]!r} is not NAME=VALUE.", file=sys.stderr)
                # 将 2 返回给调用方；本函数到此结束。
                return 2
            # 更新 pairs[kind]，写入 构造字典副本或新字典（遍历并筛选后生成 i.split('=', 1)）。
            # 推导式变量 i：从 items 逐项取得；仅在本推导式中使用。
            pairs[kind] = dict(i.split("=", 1) for i in items)
        # 分支条件：检查整个文本是否符合规则：re（文本 '[A-Za-z0-9][A-Za-z0-9_.-]*', args.server） 不成立。
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", args.server):
            # print：输出到指定通道。
            print("A server's name is letters, digits, `_`, `.` and `-`.", file=sys.stderr)
            # 将 2 返回给调用方；本函数到此结束。
            return 2
        # 分支条件：转换成真假值（args.url） 等于 转换成真假值（args.argv）。
        if bool(args.url) == bool(args.argv):
            # print：输出到指定通道。
            print("Give either --url URL or, after `--`, the command that starts the server.", file=sys.stderr)
            # 将 2 返回给调用方；本函数到此结束。
            return 2
        # 更新 spec，采用 按 args.url 选择两个候选值之一。
        spec = ({"url": args.url, **({"headers": pairs["headers"]} if pairs["headers"] else {})} if args.url else
                {"command": args.argv[0], "args": args.argv[1:], **({"env": pairs["env"]} if pairs["env"] else {}),
                 **({"persistent": True} if getattr(args, "persistent", False) else {})})
        # session.save_setting：执行保存设置项，传入 文本 'mcp_servers', 按字段组织的字典。
        session.save_setting("mcp_servers", {**raw, args.server: spec})
        # print：输出到指定通道。
        print(f"Added {args.server}: {mcp.describe(spec)}\nNew sessions are told about it; "
              f"`freehand mcp tools {args.server}` checks that it answers.")
        # 将 0 返回给调用方；本函数到此结束。
        return 0
    # 分支条件：action 等于 文本 'remove'。
    if action == "remove":
        # 分支条件：args.server 不属于 raw。
        if args.server not in raw:
            # print：输出到指定通道。
            print(f"No MCP server is called {args.server!r}.", file=sys.stderr)
            # 将 1 返回给调用方；本函数到此结束。
            return 1
        # session.save_setting：执行保存设置项，传入 文本 'mcp_servers', 遍历并筛选后生成 v。
        # 推导式变量 k：从 raw.items() 逐项取得；仅在本推导式中使用。
        # 推导式变量 v：从 raw.items() 逐项取得；仅在本推导式中使用。
        session.save_setting("mcp_servers", {k: v for k, v in raw.items() if k != args.server})
        # print：输出到指定通道。
        print(f"Removed {args.server}.")
        # 将 0 返回给调用方；本函数到此结束。
        return 0
    # 更新 spec，采用 从 known 读取键 args.server，缺失时得到 None。
    spec = known.get(args.server)
    # 分支条件：spec 是同一对象 空值 None。
    if spec is None:
        # print：输出到指定通道。
        print(f"No MCP server is called {args.server!r}" + (f"; there are: {', '.join(known)}." if known else
              "; none is set up (`freehand mcp add`)."), file=sys.stderr)
        # 将 2 返回给调用方；本函数到此结束。
        return 2
    # 分支条件：action 等于 文本 '_daemon'。
    if action == "_daemon":
        # 将 调用 mcp.serve_daemon（args.server, spec） 得到的结果 返回给调用方；本函数到此结束。
        return mcp.serve_daemon(args.server, spec)
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # 分支条件：action 等于 文本 'call'。
        if action == "call":
            # text：当前文本；此处设为 按 args.arguments 等于 文本 '-' 选择两个候选值之一。
            text = sys.stdin.read() if args.arguments == "-" else args.arguments
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # arguments：调用参数；此处设为 解析 JSON 文本：json（text 或 文本 '{}'）。
                arguments = json.loads(text or "{}")
            # 捕获 ValueError，在此执行对应的处理策略。
            # 异常变量 exc：保留本次失败原因，供此处理分支使用。
            except ValueError as exc:
                # print：输出到指定通道。
                print(f"The arguments are not valid JSON ({exc}).", file=sys.stderr)
                # 将 2 返回给调用方；本函数到此结束。
                return 2
            # 分支条件：调用 isinstance（arguments, dict） 得到的结果 不成立。
            if not isinstance(arguments, dict):
                # print：输出到指定通道。
                print("The arguments must be a JSON object, e.g. '{\"path\": \"README.md\"}'.", file=sys.stderr)
                # 将 2 返回给调用方；本函数到此结束。
                return 2
        # 进入受管理区域：调用 mcp.open_client（args.server, spec） 得到的结果；退出时由上下文管理器收尾。
        # 区域变量 client：客户端实例或客户端标识。
        with mcp.open_client(args.server, spec, timeout=args.timeout) as client:
            # 分支条件：action 等于 文本 'call'。
            if action == "call":
                # result：处理结果；此处设为 调用 client.call（args.tool, arguments） 得到的结果。
                result = client.call(args.tool, arguments)
                # print：输出到指定通道。
                print(mcp.result_text(result))
                # 将 按 从 result 读取键 文本 'isError'，缺失时得到 None 选择两个候选值之一 返回给调用方；本函数到此结束。
                return 1 if result.get("isError") else 0
            # tools：模型可调用的工具描述；此处设为 调用 client.tools 得到的结果。
            tools = client.tools()
            # 分支条件：args.json。
            if args.json:
                # print：输出到指定通道。
                print(json.dumps(tools, ensure_ascii=False, indent=1))
            # 分支条件：args.tool。
            elif args.tool:
                # tool：工具；此处设为 调用 next（遍历并筛选后生成 t, 空值 None） 得到的结果。
                # 推导式变量 t：从 tools 逐项取得；仅在本推导式中使用。
                tool = next((t for t in tools if t["name"] == args.tool), None)
                # 分支条件：tool 是同一对象 空值 None。
                if tool is None:
                    # print：输出到指定通道。
                    # 推导式变量 t：从 tools 逐项取得；仅在本推导式中使用。
                    print(f"{args.server} has no tool {args.tool!r}; it has: {', '.join(t['name'] for t in tools)}.",
                          file=sys.stderr)
                    # 将 1 返回给调用方；本函数到此结束。
                    return 1
                # print：输出到指定通道。
                print(f"{tool['name']}\n{str(tool.get('description') or '').strip()}\n\nInput schema:\n"
                      + json.dumps(tool.get("inputSchema") or {}, ensure_ascii=False, indent=1))
            else:
                # 遍历 tools；逐项处理以保留条目之间的对应关系。
                # 循环变量 t：当前文本片段或时间值。
                for t in tools:
                    # first：首项或首次处理标记；此处设为 按换行拆分文本：str(t.get('description') or '').strip() 或 包含 1 项的列表 中 0 对应的部分。
                    first = (str(t.get("description") or "").strip().splitlines() or [""])[0]
                    # print：输出到指定通道。
                    print(f"{t['name']}  {first[:160]}")
                # 分支条件：tools 不成立。
                if not tools:
                    # print：输出到指定通道。
                    print(f"{args.server} offers no tools.")
    # 捕获 mcp.McpError，在此执行对应的处理策略。
    # 异常变量 exc：保留本次失败原因，供此处理分支使用。
    except mcp.McpError as exc:
        # print：输出到指定通道。
        print(f"{args.server}: {exc}", file=sys.stderr)
        # 将 1 返回给调用方；本函数到此结束。
        return 1
    # 将 0 返回给调用方；本函数到此结束。
    return 0


# cmd_acp：命令入口acp；封装命令行总入口中的这一处理环节。
# 参数 args：解析后的参数。
def cmd_acp(args: argparse.Namespace) -> int:
    # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
    from freehand import acp
    # overrides：本次调用覆盖默认配置的键值；此处设为 遍历并筛选后生成 v。
    # 推导式变量 k：从 (('model', args.session_model), ('reasoning_effort', a… 逐项取得；仅在本推导式中使用。
    # 推导式变量 v：从 (('model', args.session_model), ('reasoning_effort', a… 逐项取得；仅在本推导式中使用。
    overrides = {k: v for k, v in (("model", args.session_model), ("reasoning_effort", args.session_effort),
                                  ("provider", args.provider), ("api_base", args.api_base),
                                  ("api_key_env", args.api_key_env)) if v}
    # 将 调用 acp.run（overrides） 得到的结果 返回给调用方；本函数到此结束。
    return acp.run(overrides)


# cmd_web：命令入口web；封装命令行总入口中的这一处理环节。
# 参数 args：解析后的参数。
def cmd_web(args: argparse.Namespace) -> int:
    """The interface in a browser window (or, with --json, for the desktop app that starts this)."""
    # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
    from freehand import daemon, server
    # 分支条件：args.daemon。
    if args.daemon:
        # 将 调用 daemon.serve（调用 Path.cwd 得到的结果） 得到的结果 返回给调用方；本函数到此结束。
        return daemon.serve(Path.cwd())
    # 分支条件：args.background。
    if args.background:
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # print：输出到指定通道。
            print(json.dumps(daemon.ensure(Path.cwd())), flush=True)
        # 捕获 RuntimeError，在此执行对应的处理策略。
        # 异常变量 exc：保留本次失败原因，供此处理分支使用。
        except RuntimeError as exc:
            # print：输出到指定通道。
            print(str(exc), file=sys.stderr)
            # 将 1 返回给调用方；本函数到此结束。
            return 1
        # 将 0 返回给调用方；本函数到此结束。
        return 0
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # httpd：本机 HTTP 服务实例；此处设为 调用 server.make_server（调用 Path.cwd 得到的结果, args.port） 得到的结果。
        # hub：管理本机多个会话控制器的对象；此处设为 调用 server.make_server（调用 Path.cwd 得到的结果, args.port） 得到的结果。
        httpd, hub = server.make_server(Path.cwd(), args.port)
    # 捕获 OSError，在此执行对应的处理策略。
    # 异常变量 exc：保留本次失败原因，供此处理分支使用。
    except OSError as exc:
        # print：输出到指定通道。
        print(f"Could not listen on 127.0.0.1:{args.port} ({exc}).", file=sys.stderr)
        # 将 1 返回给调用方；本函数到此结束。
        return 1
    # url：目标 URL；此处设为 调用 server.address（httpd, hub） 得到的结果。
    url = server.address(httpd, hub)
    # 分支条件：args.json。
    if args.json:                                    # one line for the program that started us
        # print：输出到指定通道。
        print(json.dumps({"url": url, "version": __version__}), flush=True)
    else:
        # print：输出到指定通道。
        print(f"Freehand {__version__} is at {url}\n"
              "It answers this machine only, and only someone with this address. Ctrl-C stops it.", flush=True)
        # 分支条件：args.no_open 不成立。
        if not args.no_open:
            # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
            import webbrowser
            # webbrowser.open：执行打开，传入 url。
            webbrowser.open(url)
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # httpd.serve_forever：执行提供服务forever，传入 。
        httpd.serve_forever()
    # 捕获 KeyboardInterrupt，在此执行对应的处理策略。
    except KeyboardInterrupt:
        # 此分支不追加操作；是否继续或结束由外层流程决定。
        pass
    finally:
        # 遍历 构造列表（调用 hub.controllers.values 得到的结果）；逐项处理以保留条目之间的对应关系。
        # 循环变量 c：当前字符或组件。
        for c in list(hub.controllers.values()):     # stop what is running so every transcript is left closed
            # c.interrupt：执行interrupt，传入 。
            c.interrupt()
        # 遍历 构造列表（调用 hub.controllers.values 得到的结果）；逐项处理以保留条目之间的对应关系。
        for c in list(hub.controllers.values()):
            # 分支条件：c.worker。
            if c.worker:
                # c.worker.join：等待工作线程或进程结束。
                c.worker.join(15)
        # httpd.server_close：执行服务端关闭，传入 。
        httpd.server_close()
    # 将 0 返回给调用方；本函数到此结束。
    return 0


# _dir_bytes：目录字节；封装命令行总入口中的这一处理环节。
# 参数 path：文件或资源路径。
def _dir_bytes(path: Path) -> int:
    # total：累计总量；此处设为 0。
    total = 0
    # 分支条件：检查路径是否存在：path 不成立。
    if not path.exists():
        # 将 0 返回给调用方；本函数到此结束。
        return 0
    # 分支条件：检查是否为普通文件：path。
    if path.is_file():
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # 将 path.stat().st_size 返回给调用方；本函数到此结束。
            return path.stat().st_size
        # 捕获 OSError，在此执行对应的处理策略。
        except OSError:
            # 将 0 返回给调用方；本函数到此结束。
            return 0
    # 遍历 调用 os.walk（path） 得到的结果；逐项处理以保留条目之间的对应关系。
    # 循环变量 root：根目录或入口节点。
    # 循环变量 _：内部辅助操作。
    # 循环变量 files：文件集合。
    for root, _, files in os.walk(path):
        # 遍历 files；逐项处理以保留条目之间的对应关系。
        # 循环变量 name：当前名称。
        for name in files:
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # 更新 total：total += (Path(root) / name).stat().st_size；在原有值上应用本次变化。
                total += (Path(root) / name).stat().st_size
            # 捕获 OSError，在此执行对应的处理策略。
            except OSError:
                # 此分支不追加操作；是否继续或结束由外层流程决定。
                pass
    # 将 total 返回给调用方；本函数到此结束。
    return total


# _fmt_bytes：格式化字节；封装命令行总入口中的这一处理环节。
# 参数 n：数量或长度。
def _fmt_bytes(n: int) -> str:
    # 遍历 包含 4 项的元组；逐项处理以保留条目之间的对应关系。
    # 循环变量 unit：单位。
    for unit in ("B", "KB", "MB", "GB"):
        # 分支条件：n 小于 1024 或 unit 等于 文本 'GB'。
        if n < 1024 or unit == "GB":
            # 将 按 unit 不等于 文本 'B' 选择两个候选值之一 返回给调用方；本函数到此结束。
            return f"{n:.1f} {unit}" if unit != "B" else f"{n} B"
        # 更新 n：n /= 1024；在原有值上应用本次变化。
        n /= 1024  # type: ignore[assignment]
    # 将 按变量插值得到的文本 返回给调用方；本函数到此结束。
    return f"{n} B"


# _proxy_display：proxy显示；封装命令行总入口中的这一处理环节。
# 参数 value：当前待处理的值。
def _proxy_display(value: str) -> str:
    """Remove user information from a proxy URL before it is shown in a support diagnostic."""
    # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
    import re
    # scheme：协议方案；此处设为 从起始位置尝试正则匹配：re（文本 '[A-Za-z][A-Za-z0-9+.-]*://', value）。
    scheme = re.match(r"[A-Za-z][A-Za-z0-9+.-]*://", value)
    # start：起始位置或起始状态；此处设为 按 scheme 选择两个候选值之一。
    start = scheme.end() if scheme else 0
    # Up to the last "@", as urllib reads a proxy: a password may hold "#", "?", "/" or "@" without being encoded,
    # and such a setting works. Nothing is parsed, so a malformed value is shown rather than stopping the check.
    # at：当前处理位置或索引；此处设为 调用 value.rfind（文本 '@'） 得到的结果。
    at = value.rfind("@")
    # 将 按 at 不小于 start 选择两个候选值之一 返回给调用方；本函数到此结束。
    return f"{value[:start]}***{value[at:]}" if at >= start else value


# cmd_doctor：汇总安装、环境、认证与本机存储诊断，帮助定位启动或连接问题。
# 参数 args：解析后的参数。
def cmd_doctor(args: argparse.Namespace) -> int:
    """Offline environment and security self-check: zero API calls, zero cost."""
    # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
    import os as _os
    import stat

    from freehand import session
    # ok：是否成功；此处设为 真值 True。
    ok = True

    # row：行；封装命令行总入口中的这一处理环节。
    # 参数 passed：通过状态。
    # 参数 label：用于显示的简短标签。
    # 参数 detail：详细信息。
    def row(passed: bool | None, label: str, detail: str) -> None:
        # 声明 ok 使用外层已有绑定，赋值将更新共享状态。
        nonlocal ok
        # 分支条件：passed 是同一对象 假值 False。
        if passed is False:
            # ok：是否成功；此处设为 假值 False。
            ok = False
        # mark：显示标记；此处设为 按 passed 是同一对象 真值 True 选择两个候选值之一。
        mark = "✓" if passed is True else "!" if passed is None else "✗"
        # print：输出到指定通道。
        print(f"  {mark} {label:<16} {detail}")

    # print：输出到指定通道。
    print(f"Freehand {__version__} doctor ({sys.platform}, Python {sys.version.split()[0]})")
    # 1. Git (needed for /undo snapshots and @file indexing)
    # git_bin：Gitbin；此处设为 调用 shutil.which（文本 'git'） 得到的结果。
    git_bin = shutil.which("git")
    # 分支条件：git_bin。
    if git_bin:
        # ver：ver；此处设为 调用 subprocess.run([git_bin, '--version'], capture_output=True, t… 得到的结果。
        ver = subprocess.run([git_bin, "--version"], capture_output=True, text=True, timeout=5).stdout.strip()
        # row：执行行，传入 真值 True, 文本 'git', ver。
        row(True, "git", ver)
    else:
        # row：执行行，传入 空值 None, 文本 'git', 文本 'not found (/undo snapshots disabled)'。
        row(None, "git", "not found (/undo snapshots disabled)")
    # 2. Shell
    # shell_bin：shellbin；此处设为 调用 shutil.which（文本 'bash'） 得到的结果 或 调用 shutil.which（文本 'sh'） 得到的结果。
    shell_bin = shutil.which("bash") or shutil.which("sh")
    # row：执行行，传入 转换成真假值（shell_bin）, 文本 'shell', shell_bin 或 文本 'neither bash nor …。
    row(bool(shell_bin), "shell", shell_bin or "neither bash nor sh found on PATH")
    # 3. Credentials & private file permissions
    # cfg：运行配置；此处设为 调用 session.new_config（调用 Path.cwd 得到的结果） 得到的结果。
    cfg = session.new_config(Path.cwd(), interactive=True)
    # prob：prob；此处设为 调用 session.credentials_problem（cfg） 得到的结果。
    prob = session.credentials_problem(cfg)
    # row：执行行，传入 prob 是同一对象 空值 None, 文本 'credentials', 按 prob 是同一对象 空值 None 选择两个候…。
    row(prob is None, "credentials",
        "configured" if prob is None else "not configured — run `freehand login` or set an API key")
    # home：用户数据目录；此处设为 调用 auth.home 得到的结果。
    home = auth.home()
    # 遍历 包含 2 项的元组；逐项处理以保留条目之间的对应关系。
    # 循环变量 fname：fname。
    for fname in ("auth.json", "web.json"):
        # fp：fp；此处设为 由 home / fname 计算得到的值。
        fp = home / fname
        # 分支条件：检查路径是否存在：fp。
        if fp.exists():
            # mode：当前处理模式；此处设为 调用 stat.S_IMODE（fp.stat().st_mode） 得到的结果。
            mode = stat.S_IMODE(fp.stat().st_mode)
            # safe：安全范围；此处设为 由 mode & 63 计算得到的值 等于 0。
            safe = (mode & 0o077) == 0
            # row：执行行，传入 safe, fname, 由 f'mode {oct(mode)}' + ('' if safe else f' (too op…。
            row(safe, fname, f"mode {oct(mode)}" + ("" if safe else f" (too open; run `chmod 600 {fp}`)"))
    # 4. Proxy & tools
    # proxies：proxies；此处设为 遍历并筛选后生成 f'{k}={_proxy_display(_os.environ[k])}'。
    # 推导式变量 k：从 ('HTTPS_PROXY', 'HTTP_PROXY', 'ALL_PROXY', 'NO_PROXY') 逐项取得；仅在本推导式中使用。
    proxies = [f"{k}={_proxy_display(_os.environ[k])}" for k in ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY", "NO_PROXY")
               if _os.environ.get(k)]
    # row：执行行，传入 真值 True, 文本 'proxy', 按 proxies 选择两个候选值之一。
    row(True, "proxy", ", ".join(proxies) if proxies else "none")
    # editor：编辑器；此处设为 从 _os.environ 读取键 文本 'VISUAL'，缺失时得到 None 或 从 _os.environ 读取键 文本 'EDITOR'，缺失时得…。
    editor = _os.environ.get("VISUAL") or _os.environ.get("EDITOR") or "unset"
    # clip：截断；此处设为 按 sys.platform 等于 文本 'darwin' 选择两个候选值之一。
    clip = ("osascript" if sys.platform == "darwin" else shutil.which("wl-paste") or shutil.which("xclip") or "none")
    # row：执行行，传入 真值 True, 文本 'tools', 按变量插值得到的文本。
    row(True, "tools", f"editor={editor}, clipboard={clip}, node={'yes' if shutil.which('node') else 'no'}")
    # 5. Disk usage under ~/.freehand
    # sizes：sizes；此处设为 遍历并筛选后生成 _dir_bytes(home / name)。
    # 推导式变量 name：从 ('sessions', 'trace', 'snapshots', 'trash', 'web.log') 逐项取得；仅在本推导式中使用。
    sizes = {name: _dir_bytes(home / name) for name in ("sessions", "trace", "snapshots", "trash", "web.log")}
    # total：累计总量；此处设为 调用 sum（调用 sizes.values 得到的结果） 得到的结果。
    total = sum(sizes.values())
    # parts：拆分后的内容片段；此处设为 拼接片段：', '（遍历并筛选后生成 f'{k} {_fmt_bytes(v)}'）。
    # 推导式变量 k：从 sizes.items() 逐项取得；仅在本推导式中使用。
    # 推导式变量 v：从 sizes.items() 逐项取得；仅在本推导式中使用。
    parts = ", ".join(f"{k} {_fmt_bytes(v)}" for k, v in sizes.items() if v)
    # detail：详细信息；此处设为 按 parts 选择两个候选值之一。
    detail = f"{_fmt_bytes(total)} ({parts})" if parts else "0 B (empty)"
    # row：执行行，传入 按 total 大于 1000000000 选择两个候选值之一, 文本 'disk', 由 detail + (' — run …。
    row(None if total > 1_000_000_000 else True, "disk", detail + (" — run `freehand gc`" if total > 1e9 else ""))
    # 将 按 ok 选择两个候选值之一 返回给调用方；本函数到此结束。
    return 0 if ok else 1


# cmd_gc：按用户选择回收会话相关存储，处理前先计算范围与大小。
# 参数 args：解析后的参数。
def cmd_gc(args: argparse.Namespace) -> int:
    """Reclaim disk space under ~/.freehand (old trash, orphan traces, stale snapshots, rotated logs, old outputs)."""
    # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
    from freehand import session
    # home：用户数据目录；此处设为 调用 auth.home 得到的结果。
    home = auth.home()
    # cutoff：cutoff；此处设为 由 time.time() - max(0.0, float(args.days)) * 86400.0 计算得到的值。
    cutoff = time.time() - max(0.0, float(args.days)) * 86400.0
    # dry：dry；此处设为 转换成真假值（args.dry_run）。
    dry = bool(args.dry_run)
    # freed：释放量；此处设为 0。
    freed = 0
    # actions：操作；此处设为 空列表。
    actions: list[str] = []

    # remove：移除；封装命令行总入口中的这一处理环节。
    # 参数 path：文件或资源路径。
    # 参数 label：用于显示的简短标签。
    def remove(path: Path, label: str) -> None:
        """Remove *path*, which must be inside Freehand's home through real folders only: a link on the way (a
        session's log/ pointing elsewhere, say) is never followed, and a link itself is removed, not its target."""
        # 声明 freed 使用外层已有绑定，赋值将更新共享状态。
        nonlocal freed
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # safepath.check_within：执行检查范围内，传入 home, path。
            safepath.check_within(home, path)
        # 捕获 (safepath.OutsideRoot, OSError)，在此执行对应的处理策略。
        except (safepath.OutsideRoot, OSError):
            # actions.append：追加到集合，留给后续步骤处理。
            actions.append(f"  skipped {label}: it is reached through a link or is not under {home}")
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # size：当前大小；此处设为 按 调用 path.is_symlink 得到的结果 选择两个候选值之一。
        size = 0 if path.is_symlink() else _dir_bytes(path)
        # 更新 freed：freed += size；在原有值上应用本次变化。
        freed += size
        # actions.append：追加到集合，留给后续步骤处理。
        actions.append(f"  {'would remove' if dry else 'removed'} {label} ({_fmt_bytes(size)})")
        # 分支条件：dry 不成立。
        if not dry:
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # safepath.remove：执行移除，传入 home, path。
                safepath.remove(home, path)
            # 捕获 (safepath.OutsideRoot, OSError)，在此执行对应的处理策略。
            # 异常变量 exc：保留本次失败原因，供此处理分支使用。
            except (safepath.OutsideRoot, OSError) as exc:
                # actions.append：追加到集合，留给后续步骤处理。
                actions.append(f"  could not remove {label}: {exc}")

    # 1. Trash entries older than --days
    # trash：移入回收站；此处设为 由 home / 'trash' 计算得到的值。
    trash = home / "trash"
    # trashed_ids：trashedids；此处设为 构造去重集合。
    trashed_ids: set[str] = set()
    # 分支条件：调用 trash.is_dir 得到的结果。
    if trash.is_dir():
        # 遍历 排序后生成新列表（调用 trash.iterdir 得到的结果）；逐项处理以保留条目之间的对应关系。
        # 循环变量 entry：当前记录。
        for entry in sorted(trash.iterdir()):
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
                try:
                    # trashed_at：trashed位置；此处设为 (entry / session.TRASHED_AT).stat().st_mtime。
                    trashed_at = (entry / session.TRASHED_AT).stat().st_mtime
                # 捕获 (FileNotFoundError, NotADirectoryError)，在此执行对应的处理策略。
                except (FileNotFoundError, NotADirectoryError):
                    # 更新 trashed_at，采用 entry.stat().st_mtime。
                    trashed_at = entry.stat().st_mtime
                # 分支条件：trashed_at 小于 cutoff。
                if trashed_at < cutoff:
                    # remove：执行移除，传入 entry, 按变量插值得到的文本。
                    remove(entry, f"trash/{entry.name}")
                else:
                    # A session in the trash can still be moved back, so its trace stays with it. A name clash in
                    # the trash adds "-<unix time>" to the session's name.
                    # name：当前名称；此处设为 entry.name。
                    name = entry.name
                    # trashed_ids.add：加入集合，利用集合避免重复。
                    trashed_ids.add(name)
                    # head：保留的头部；此处设为 调用 name.rpartition（文本 '-'） 得到的结果。
                    # _：内部辅助操作；此处设为 调用 name.rpartition（文本 '-'） 得到的结果。
                    # tail：保留的尾部；此处设为 调用 name.rpartition（文本 '-'） 得到的结果。
                    head, _, tail = name.rpartition("-")
                    # 分支条件：head 且 调用 tail.isdigit 得到的结果 且 计算长度（tail） 等于 10。
                    if head and tail.isdigit() and len(tail) == 10:
                        # trashed_ids.add：加入集合，利用集合避免重复。
                        trashed_ids.add(head)
            # 捕获 OSError，在此执行对应的处理策略。
            except OSError:
                # 此分支不追加操作；是否继续或结束由外层流程决定。
                pass
    # 2. Orphaned traces (session deleted)
    # sess_dir：sess目录；此处设为 调用 session.sessions_dir 得到的结果。
    sess_dir = session.sessions_dir()
    # known_ids：已知ids；此处设为 按 调用 sess_dir.is_dir 得到的结果 选择两个候选值之一。
    # 推导式变量 d：从 sess_dir.iterdir() 逐项取得；仅在本推导式中使用。
    known_ids = {d.name for d in sess_dir.iterdir() if d.is_dir()} if sess_dir.is_dir() else set()
    # 更新 known_ids：known_ids |= trashed_ids；在原有值上应用本次变化。
    known_ids |= trashed_ids
    # trace_root：跟踪根目录；此处设为 由 home / 'trace' 计算得到的值。
    trace_root = home / "trace"
    # 分支条件：调用 trace_root.is_dir 得到的结果。
    if trace_root.is_dir():
        # 遍历 排序后生成新列表（调用 trace_root.iterdir 得到的结果）；逐项处理以保留条目之间的对应关系。
        for entry in sorted(trace_root.iterdir()):
            # 分支条件：调用 entry.is_dir 得到的结果 且 entry.name 不属于 known_ids。
            if entry.is_dir() and entry.name not in known_ids:
                # remove：执行移除，传入 entry, 按变量插值得到的文本。
                remove(entry, f"trace/{entry.name} (orphaned)")
    # 3. Large tool outputs in sessions older than --days
    # 分支条件：调用 sess_dir.is_dir 得到的结果。
    if sess_dir.is_dir():
        # 遍历 排序后生成新列表（调用 sess_dir.iterdir 得到的结果）；逐项处理以保留条目之间的对应关系。
        for entry in sorted(sess_dir.iterdir()):
            # out_dir：out目录；此处设为 由 entry / 'log' / 'outputs' 计算得到的值。
            out_dir = entry / "log" / "outputs"
            # 分支条件：调用 out_dir.is_dir 得到的结果 不成立。
            if not out_dir.is_dir():
                # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                continue
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # mtime：修改时间；此处设为 按 检查路径是否存在：entry / '.state' / 'meta.json' 选择两个候选值之一。
                mtime = (entry / ".state" / "meta.json").stat().st_mtime if (
                    entry / ".state" / "meta.json").exists() else entry.stat().st_mtime
            # 捕获 OSError，在此执行对应的处理策略。
            except OSError:
                # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                continue
            # 分支条件：mtime 小于 cutoff 且 调用 any（调用 out_dir.iterdir 得到的结果） 得到的结果。
            if mtime < cutoff and any(out_dir.iterdir()):
                # remove：执行移除，传入 out_dir, 按变量插值得到的文本。
                remove(out_dir, f"sessions/{entry.name}/log/outputs")
    # 4. Stale snapshot repos (workdir gone) + git gc --auto on active ones
    # snaps：snaps；此处设为 由 home / 'snapshots' 计算得到的值。
    snaps = home / "snapshots"
    # 分支条件：调用 snaps.is_dir 得到的结果 且 调用 snaps.is_symlink 得到的结果 不成立。
    if snaps.is_dir() and not snaps.is_symlink():
        # 遍历 排序后生成新列表（调用 snaps.iterdir 得到的结果）；逐项处理以保留条目之间的对应关系。
        # 循环变量 repo：repo。
        for repo in sorted(snaps.iterdir()):
            # 分支条件：调用 repo.is_symlink 得到的结果 或 调用 repo.is_dir 得到的结果 不成立。
            if repo.is_symlink() or not repo.is_dir():
                # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                continue                             # a snapshot repository is a real folder Freehand made
            # wf：wf；此处设为 由 repo / 'workdir' 计算得到的值。
            wf = repo / "workdir"
            # 分支条件：检查是否为普通文件：wf 且 调用 wf.is_symlink 得到的结果 不成立。
            if wf.is_file() and not wf.is_symlink():
                # target：目标位置或对象；此处设为 构造路径对象（移除首尾指定字符：wf.read_text(encoding='utf-8', errors=…）。
                target = Path(wf.read_text(encoding="utf-8", errors="replace").strip())
                # An unmounted drive looks like a deleted project, so the repo also has to be old.
                # 分支条件：检查路径是否存在：target 不成立 且 repo.stat().st_mtime 小于 cutoff。
                if not target.exists() and repo.stat().st_mtime < cutoff:
                    # remove：执行移除，传入 repo, 按变量插值得到的文本。
                    remove(repo, f"snapshots/{repo.name} (missing workdir)")
                    # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                    continue
            # 分支条件：dry 不成立 且 调用 shutil.which（文本 'git'） 得到的结果 且 检查路径是否存在：repo / 'HEAD'。
            if not dry and shutil.which("git") and (repo / "HEAD").exists():
                # subprocess.run：执行运行，传入 包含 5 项的列表。
                subprocess.run(["git", f"--git-dir={repo}", "gc", "--auto", "--quiet"],
                               capture_output=True, timeout=60)
    # 5. Rotated web.log.*
    # 遍历 排序后生成新列表（调用 home.glob（文本 'web.log.*'） 得到的结果）；逐项处理以保留条目之间的对应关系。
    # 循环变量 old_log：old日志。
    for old_log in sorted(home.glob("web.log.*")):
        # remove：执行移除，传入 old_log, old_log.name。
        remove(old_log, old_log.name)

    # 分支条件：actions。
    if actions:
        # print：输出到指定通道。
        print("\n".join(actions))
        # print：输出到指定通道。
        print(f"{'Would free' if dry else 'Freed'} {_fmt_bytes(freed)}.")
    else:
        # print：输出到指定通道。
        print(f"Nothing to clean (threshold: {args.days:g} days).")
    # 将 0 返回给调用方；本函数到此结束。
    return 0


# cmd_stats：命令入口统计；封装命令行总入口中的这一处理环节。
# 参数 args：解析后的参数。
def cmd_stats(args: argparse.Namespace) -> int:
    # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
    from freehand import stats
    # by：依据；此处设为 调用 stats.collect（args.days） 得到的结果。
    by = stats.collect(args.days)
    # print：输出到指定通道。
    print(f"Token use in the last {args.days:g} days (Freehand sessions; Codex and Claude Code from their local logs)")
    # 遍历 调用 stats.report（by, args.by_model） 得到的结果；逐项处理以保留条目之间的对应关系。
    # 循环变量 line：当前一行文本。
    for line in stats.report(by, args.by_model):
        # print：输出到指定通道。
        print(line)
    # 分支条件：by 不成立。
    if not by:
        # print：输出到指定通道。
        print("Nothing recorded in this period.")
    # 将 0 返回给调用方；本函数到此结束。
    return 0


# update_command：更新命令；封装命令行总入口中的这一处理环节。
# 参数 prefix：前缀。
# 参数 package_file：package文件。
def update_command(prefix: Path, package_file: Path) -> list[str] | None:
    """How to upgrade this installation, judged by what installed it; None for a source checkout."""
    # 分支条件：文本 'site-packages' 不属于 package_file.resolve().parts。
    if "site-packages" not in package_file.resolve().parts:
        # 将 空值 None 返回给调用方；本函数到此结束。
        return None
    # 分支条件：检查路径是否存在：prefix / 'uv-receipt.toml'。
    if (prefix / "uv-receipt.toml").exists():
        # 将 包含 4 项的列表 返回给调用方；本函数到此结束。
        return ["uv", "tool", "upgrade", DIST]
    # 分支条件：检查路径是否存在：prefix / 'pipx_metadata.json'。
    if (prefix / "pipx_metadata.json").exists():
        # 将 包含 3 项的列表 返回给调用方；本函数到此结束。
        return ["pipx", "upgrade", DIST]
    # pip keeps an installation from a Git URL whose version has not changed, which is most new commits
    # 将 包含 7 项的列表 返回给调用方；本函数到此结束。
    return [sys.executable, "-m", "pip", "install", "--upgrade", "--force-reinstall", SOURCE]


# cmd_update：命令入口更新；封装命令行总入口中的这一处理环节。
# 参数 args：解析后的参数。
def cmd_update(args: argparse.Namespace) -> int:
    # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
    import freehand
    # cmd：待启动命令；此处设为 调用 update_command（构造路径对象（sys.prefix）, 构造路径对象（freehand.__file__）） 得到的结果。
    cmd = update_command(Path(sys.prefix), Path(freehand.__file__))
    # 分支条件：cmd 是同一对象 空值 None。
    if cmd is None:
        # print：输出到指定通道。
        print(f"Freehand {__version__} runs from a source checkout at {Path(freehand.__file__).resolve().parents[2]}; "
              "update it with git pull.")
        # 将 0 返回给调用方；本函数到此结束。
        return 0
    # 分支条件：调用 shutil.which（cmd[0]） 得到的结果 不成立 且 调用 Path(cmd[0]).is_absolute 得到的结果 不成立。
    if not shutil.which(cmd[0]) and not Path(cmd[0]).is_absolute():
        # print：输出到指定通道。
        print(f"Freehand was installed with {cmd[0]}, which is not on PATH. Run: {' '.join(cmd)}", file=sys.stderr)
        # 将 1 返回给调用方；本函数到此结束。
        return 1
    # print：输出到指定通道。
    print(f"Freehand {__version__}: {' '.join(cmd)}")
    # 将 调用 subprocess.call（cmd） 得到的结果 返回给调用方；本函数到此结束。
    return subprocess.call(cmd)


# main：解析 CLI 参数并分派入口；让登录、终端、网页和脚本模式共用一套设置规则。
# 参数 argv：命令行参数列表。
def main(argv: list[str] | None = None) -> int:
    # raw：尚未解析或规范化的原始输入；此处设为 按 argv 是同一对象 空值 None 选择两个候选值之一。
    raw = sys.argv[1:] if argv is None else list(argv)
    # 分支条件：sys.platform 等于 文本 'win32' 且 调用 any（(a in ('-h', '--help', '--version') for a in ra…） 得到的结果 不成立。
    # 推导式变量 a：从 raw 逐项取得；仅在本推导式中使用。
    if sys.platform == "win32" and not any(a in ("-h", "--help", "--version") for a in raw):
        # print：输出到指定通道。
        print(
            "Freehand does not run natively on Windows yet (it requires POSIX bash).\n"
            "Run Freehand inside WSL2 instead:\n"
            "  1. PowerShell: wsl --install\n"
            "  2. Inside WSL2: "
            "curl -LsSf https://raw.githubusercontent.com/microsoft/FreeHand/main/install.sh | sh",
            file=sys.stderr,
        )
        # 将 2 返回给调用方；本函数到此结束。
        return 2
    # parser：parser；此处设为 调用 argparse.ArgumentParser 得到的结果。
    parser = argparse.ArgumentParser(prog="freehand", description="An agent harness that leaves the decisions to the model. "
                                     "Run without a command for an interactive session in the current directory.")
    # parser.add_argument：执行加入argument，传入 文本 '--version'。
    parser.add_argument("--version", action="version", version=f"freehand {__version__}")
    # parser.add_argument：执行加入argument，传入 文本 '-p', 文本 '--print'。
    parser.add_argument("-p", "--print", dest="task", metavar="TASK", help="run TASK without the interactive UI; "
                        "activity goes to stderr, the final summary to stdout. `-p -` reads TASK from standard input")
    # parser.add_argument：执行加入argument，传入 文本 '--json'。
    parser.add_argument("--json", action="store_true", help="with -p: print one JSON event per line on stdout "
                        "(text, tool_start, tool_end, context_edit, ..., then result)")
    # parser.add_argument：执行加入argument，传入 文本 '-c', 文本 '--continue'。
    parser.add_argument("-c", "--continue", dest="cont", action="store_true",
                        help="continue the most recent session in this directory (with -p: TASK is its next message)")
    # parser.add_argument：执行加入argument，传入 文本 '--resume'。
    parser.add_argument("--resume", nargs="?", const="", metavar="SESSION",
                        help="resume a session by ID (prefix), or pick one from this directory")
    # parser.add_argument：执行加入argument，传入 文本 '--fork', 文本 '--fork-session'。
    parser.add_argument("--fork", "--fork-session", dest="fork", action="store_true",
                        help="with --resume or -c: go on in a copy of the session, leaving it as it was")
    # parser.add_argument：执行加入argument，传入 文本 '--model'。
    parser.add_argument("--model", dest="session_model", help="model for this session")
    # parser.add_argument：执行加入argument，传入 文本 '--effort'。
    parser.add_argument("--effort", dest="session_effort", choices=["none", "low", "medium", "high", "xhigh", "max"],
                        help="reasoning effort for this session, among those the model takes (none: thinking off)")
    # parser.add_argument：执行加入argument，传入 文本 '--provider'。
    parser.add_argument("--provider", choices=list(providers.PROVIDERS),
                        help="the model API: OpenAI Responses (default; ChatGPT sign-in or OPENAI_API_KEY), Anthropic "
                             "(ANTHROPIC_API_KEY), Copilot (official SDK), or OpenAI-compatible Chat Completions "
                             "(--api-base)")
    # parser.add_argument：执行加入argument，传入 文本 '--api-base'。
    parser.add_argument("--api-base", help="API base URL, e.g. https://openrouter.ai/api/v1 for --provider openai-chat")
    # parser.add_argument：执行加入argument，传入 文本 '--api-key-env'。
    parser.add_argument("--api-key-env", help="environment variable that holds the API key")
    # sub：sub；此处设为 调用 parser.add_subparsers 得到的结果。
    sub = parser.add_subparsers(dest="command")
    # p：当前路径或处理对象；此处设为 调用 sub.add_parser（文本 'login'） 得到的结果。
    p = sub.add_parser("login", help="Continue with ChatGPT (your ChatGPT plan), or save an API key: "
                                     "`login openai`, `login anthropic`, or sign in with `login copilot`")
    # p.add_argument：执行加入argument，传入 文本 'service'。
    p.add_argument("service", nargs="?", default="chatgpt", choices=["chatgpt", "copilot", *KEY_SERVICES,
                                                                     *GOOGLE_SERVICES],
                   help="chatgpt (the default) signs in through the browser; openai and anthropic ask for an API key; "
                        "vertex and vertex-claude use the Google Cloud sign-in")
    # p.add_argument：执行加入argument，传入 文本 '--key-env'。
    p.add_argument("--key-env", metavar="NAME", help="save a key under this variable's name instead, for a gateway "
                   'or another service that config.json names with "api_key_env"')
    # p.add_argument：执行加入argument，传入 文本 '--default'。
    p.add_argument("--default", action="store_true", help="make this the provider of new sessions")
    # p.add_argument：执行加入argument，传入 文本 '--region'。
    p.add_argument("--region", help="the region of a regional service (bedrock: default AWS_REGION or us-east-1)")
    # p.add_argument：执行加入argument，传入 文本 '--resource'。
    p.add_argument("--resource", help="the resource name in an Azure service's address (azure, azure-claude)")
    # p.add_argument：执行加入argument，传入 文本 '--deployment'。
    p.add_argument("--deployment", help="the deployment name an Azure service calls the model by")
    # p.add_argument：执行加入argument，传入 文本 '--project'。
    p.add_argument("--project", help="the Google Cloud project of a Vertex AI service (default GOOGLE_CLOUD_PROJECT)")
    # p.add_argument：执行加入argument，传入 文本 '--new-account'。
    p.add_argument("--new-account", action="store_true", help="register another ChatGPT account")
    # p.add_argument：执行加入argument，传入 文本 '--port'。
    p.add_argument("--port", type=int, default=auth.DEFAULT_PORT, help="local callback port (default 1455)")
    # p.add_argument：执行加入argument，传入 文本 '--no-browser'。
    p.add_argument("--no-browser", action="store_true", help="print the sign-in link instead of opening a browser")
    # p.add_argument：执行加入argument，传入 文本 '--allow-plaintext'。
    p.add_argument("--allow-plaintext", action="store_true", help="copilot: agree, without being asked, that the "
                   "GitHub sign-in is kept in a file under Freehand's home instead of the system keychain")
    # p.set_defaults：执行设置默认值，传入 。
    p.set_defaults(func=cmd_login)
    # 更新 p，采用 调用 sub.add_parser（文本 'logout'） 得到的结果。
    p = sub.add_parser("logout", help="revoke and remove the ChatGPT sign-in, or remove a saved API key")
    # p.add_argument：执行加入argument，传入 文本 'service'。
    p.add_argument("service", nargs="?", default="chatgpt", choices=["chatgpt", "copilot", *KEY_SERVICES])
    # p.add_argument：执行加入argument，传入 文本 '--key-env'。
    p.add_argument("--key-env", metavar="NAME", help="remove the key saved under this variable's name")
    # p.set_defaults：执行设置默认值，传入 。
    p.set_defaults(func=cmd_logout)
    # sub.add_parser('status', help='show the sign-in and which API…：执行加入parser('status', help='show the sign-in and
    # which API…，传入 。
    sub.add_parser("status", help="show the sign-in and which API keys are there").set_defaults(func=cmd_status)
    # 更新 p，采用 调用 sub.add_parser（文本 'models'） 得到的结果。
    p = sub.add_parser("models", help="list the models you can use, or sync pricing/context windows")
    # p.add_argument：执行加入argument，传入 文本 '--provider'。
    p.add_argument("--provider", choices=list(providers.PROVIDERS),
                   help="default: the provider of new sessions")
    # p.add_argument：执行加入argument，传入 文本 '--sync'。
    p.add_argument("--sync", action="store_true",
                   help="refresh models.json context windows and pricing from the model catalog (models.dev)")
    # p.add_argument：执行加入argument，传入 文本 '--catalog-url'。
    p.add_argument("--catalog-url", help="override the catalog JSON URL for --sync")
    # p.set_defaults：执行设置默认值，传入 。
    p.set_defaults(func=cmd_models)
    # 更新 p，采用 调用 sub.add_parser（文本 'sessions'） 得到的结果。
    p = sub.add_parser("sessions", help="list, export or delete sessions")
    # p.add_argument：执行加入argument，传入 文本 'action'。
    p.add_argument("action", nargs="?", choices=["list", "export", "rm"], default="list")
    # p.add_argument：执行加入argument，传入 文本 'id'。
    p.add_argument("id", nargs="?", help="session ID (a unique prefix is enough)")
    # p.add_argument：执行加入argument，传入 文本 '--all'。
    p.add_argument("--all", action="store_true", help="list sessions from every directory")
    # p.add_argument：执行加入argument，传入 文本 '--limit'。
    p.add_argument("--limit", type=int, default=30)
    # p.add_argument：执行加入argument，传入 文本 '-o', 文本 '--output'。
    p.add_argument("-o", "--output", help="export: write to this file instead of stdout (.html for a web page)")
    # p.add_argument：执行加入argument，传入 文本 '--html'。
    p.add_argument("--html", action="store_true", help="export: a self-contained web page instead of Markdown")
    # p.add_argument：执行加入argument，传入 文本 '-y', 文本 '--yes'。
    p.add_argument("-y", "--yes", action="store_true", help="rm: do not ask")
    # p.set_defaults：执行设置默认值，传入 。
    p.set_defaults(func=cmd_sessions)
    # 更新 p，采用 调用 sub.add_parser（文本 'trace'） 得到的结果。
    p = sub.add_parser("trace", help="what each model call of a session was sent and got back")
    # p.add_argument：执行加入argument，传入 文本 'id'。
    p.add_argument("id", nargs="?", help="session ID (a unique prefix; default: the latest session here)")
    # p.add_argument：执行加入argument，传入 文本 '--request'。
    p.add_argument("--request", type=int, help="print request N exactly as it was sent (JSON)")
    # p.add_argument：执行加入argument，传入 文本 '--verify'。
    p.add_argument("--verify", action="store_true", help="rebuild every request and check it against its hash")
    # p.add_argument：执行加入argument，传入 文本 '-o', 文本 '--output'。
    p.add_argument("-o", "--output", help="--request: write to this file instead of stdout")
    # p.set_defaults：执行设置默认值，传入 。
    p.set_defaults(func=cmd_trace)
    # sub.add_parser('skills', help='list the skills a session here…：执行加入parser('skills', help='list the skills a
    # session here…，传入 。
    sub.add_parser("skills", help="list the skills a session here is told about").set_defaults(func=cmd_skills)
    # 更新 p，采用 调用 sub.add_parser（文本 'mcp'） 得到的结果。
    p = sub.add_parser("mcp", help="MCP servers: list, add, remove; `tools` and `call` reach one from a command")
    # p.set_defaults：执行设置默认值，传入 。
    p.set_defaults(func=cmd_mcp)
    # m：当前元数据或正则匹配结果；此处设为 调用 p.add_subparsers 得到的结果。
    m = p.add_subparsers(dest="action")
    # m.add_parser：执行加入parser，传入 文本 'list'。
    m.add_parser("list", help="the servers in config.json")
    # a：第一个操作数或当前对象；此处设为 调用 m.add_parser（文本 'add'） 得到的结果。
    a = m.add_parser("add", help="add a server: `add NAME -- COMMAND [ARGS...]` or `add NAME --url URL`")
    # a.add_argument：执行加入argument，传入 文本 'server'。
    a.add_argument("server", metavar="NAME")
    # a.add_argument：执行加入argument，传入 文本 '--url'。
    a.add_argument("--url", help="a server reached over HTTP")
    # a.add_argument：执行加入argument，传入 文本 '--header'。
    a.add_argument("--header", action="append", default=[], metavar="NAME=VALUE",
                   help="a header for --url; ${VAR} is taken from the environment at each call")
    # a.add_argument：执行加入argument，传入 文本 '--env'。
    a.add_argument("--env", action="append", default=[], metavar="NAME=VALUE",
                   help="a variable for the server's process; ${VAR} is taken from the environment at each call")
    # a.add_argument：执行加入argument，传入 文本 '--persistent'。
    a.add_argument("--persistent", action="store_true",
                   help="keep a stdio server running in the background across calls (idle timeout 5 min)")
    # a.add_argument：执行加入argument，传入 文本 'argv'。
    a.add_argument("argv", nargs="*", metavar="COMMAND", help="after `--`: the command that starts the server")
    # m.add_parser('remove', help='remove a server').add_argument：执行加入argument，传入 文本 'server'。
    m.add_parser("remove", help="remove a server").add_argument("server", metavar="NAME")
    # d_mcp：dmcp；此处设为 调用 m.add_parser（文本 '_daemon'） 得到的结果。
    d_mcp = m.add_parser("_daemon", help=argparse.SUPPRESS)
    # d_mcp.add_argument：执行加入argument，传入 文本 'server'。
    d_mcp.add_argument("server", metavar="NAME")
    # t：当前文本片段或时间值；此处设为 调用 m.add_parser（文本 'tools'） 得到的结果。
    t = m.add_parser("tools", help="a server's tools; with a tool's name, its description and input schema")
    # t.add_argument：执行加入argument，传入 文本 'server'。
    t.add_argument("server", metavar="NAME")
    # t.add_argument：执行加入argument，传入 文本 'tool'。
    t.add_argument("tool", nargs="?")
    # t.add_argument：执行加入argument，传入 文本 '--json'。
    t.add_argument("--json", action="store_true", help="every tool with its schema, as JSON")
    # c：当前字符或组件；此处设为 调用 m.add_parser（文本 'call'） 得到的结果。
    c = m.add_parser("call",
                     help="call a tool: `call NAME TOOL '{\"key\": \"value\"}'` (`-` reads the JSON from stdin)")
    # c.add_argument：执行加入argument，传入 文本 'server'。
    c.add_argument("server", metavar="NAME")
    # c.add_argument：执行加入argument，传入 文本 'tool'。
    c.add_argument("tool")
    # c.add_argument：执行加入argument，传入 文本 'arguments'。
    c.add_argument("arguments", nargs="?", default="{}")
    # 遍历 包含 2 项的元组；逐项处理以保留条目之间的对应关系。
    # 循环变量 x：当前输入值或横坐标。
    for x in (t, c):
        # x.add_argument：执行加入argument，传入 文本 '--timeout'。
        x.add_argument("--timeout", type=float, default=120.0, help="seconds to wait for the server (default 120)")
    # sub.add_parser('acp', help='ACP v1 agent over stdio for edito…：执行加入parser('acp', help='ACP v1 agent over stdio
    # for edito…，传入 。
    sub.add_parser("acp", help="ACP v1 agent over stdio for editors and other clients").set_defaults(func=cmd_acp)
    # 更新 p，采用 调用 sub.add_parser（文本 'web'） 得到的结果。
    p = sub.add_parser("web", help="the interface in a browser window, served to this machine only")
    # p.add_argument：执行加入argument，传入 文本 '--port'。
    p.add_argument("--port", type=int, default=0, help="port on 127.0.0.1 (default: any free one)")
    # p.add_argument：执行加入argument，传入 文本 '--no-open'。
    p.add_argument("--no-open", action="store_true", help="print the address instead of opening a browser")
    # p.add_argument：执行加入argument，传入 文本 '--background'。
    p.add_argument("--background", action="store_true",
                   help="for the desktop app: use the server running in the background, or start one that outlives "
                        "the app, and print its address as one JSON line")
    # p.add_argument：执行加入argument，传入 文本 '--daemon'。
    p.add_argument("--daemon", action="store_true", help=argparse.SUPPRESS)   # the background server itself
    # p.add_argument：执行加入argument，传入 文本 '--json'。
    p.add_argument("--json", action="store_true", help="print the address as one JSON line and open nothing "
                   "(what the desktop app uses)")
    # p.set_defaults：执行设置默认值，传入 。
    p.set_defaults(func=cmd_web)
    # 更新 p，采用 调用 sub.add_parser（文本 'stats'） 得到的结果。
    p = sub.add_parser("stats", help="token use: Freehand, and Codex and Claude Code from their local logs")
    # p.add_argument：执行加入argument，传入 文本 '--days'。
    p.add_argument("--days", type=float, default=7, help="period in days (default 7)")
    # p.add_argument：执行加入argument，传入 文本 '--by-model'。
    p.add_argument("--by-model", action="store_true", help="one row per tool and model")
    # p.set_defaults：执行设置默认值，传入 。
    p.set_defaults(func=cmd_stats)
    # sub.add_parser('doctor', help='offline environment and securi…：执行加入parser('doctor', help='offline environment
    # and securi…，传入 。
    sub.add_parser("doctor", help="offline environment and security self-check (no API calls)").set_defaults(
        func=cmd_doctor)
    # 更新 p，采用 调用 sub.add_parser（文本 'gc'） 得到的结果。
    p = sub.add_parser("gc", help="reclaim disk space under ~/.freehand (old trash, orphan traces, snapshots)")
    # p.add_argument：执行加入argument，传入 文本 '--days'。
    p.add_argument("--days", type=float, default=30,
                   help="clean trash and outputs older than this many days (default 30)")
    # p.add_argument：执行加入argument，传入 文本 '--dry-run'。
    p.add_argument("--dry-run", action="store_true", help="show what would be removed without deleting anything")
    # p.set_defaults：执行设置默认值，传入 。
    p.set_defaults(func=cmd_gc)
    # sub.add_parser('update', help='upgrade Freehand with the tool…：执行加入parser('update', help='upgrade Freehand with
    # the tool…，传入 。
    sub.add_parser("update", help="upgrade Freehand with the tool that installed it (uv, pipx or pip)").set_defaults(
        func=cmd_update)
    # 更新 p，采用 调用 sub.add_parser（文本 'check'） 得到的结果。
    p = sub.add_parser("check", help="live check of a provider or sign-in with a tiny agent run")
    # p.add_argument：执行加入argument，传入 文本 'service'。
    p.add_argument("service", nargs="?", choices=[*KEY_SERVICES], help="service preset (e.g. gemini, deepseek)")
    # p.add_argument：执行加入argument，传入 文本 '--provider'。
    p.add_argument("--provider", default=argparse.SUPPRESS, choices=list(providers.PROVIDERS))
    # p.add_argument：执行加入argument，传入 文本 '--api-base'。
    p.add_argument("--api-base", default=argparse.SUPPRESS, help="API base URL")
    # p.add_argument：执行加入argument，传入 文本 '--api-key-env'。
    p.add_argument("--api-key-env", default=argparse.SUPPRESS, help="environment variable holding the API key")
    # p.add_argument：执行加入argument，传入 文本 '--model'。
    p.add_argument("--model", help=f"model slug (default: preset model, or {CHECK_MODEL} on ChatGPT)")
    # p.add_argument：执行加入argument，传入 文本 '--effort'。
    p.add_argument("--effort", default="low", choices=["low", "medium", "high"], help="reasoning effort (default low)")
    # p.set_defaults：执行设置默认值，传入 。
    p.set_defaults(func=cmd_check)
    # commands：命令集合；此处设为 构造去重集合（sub.choices）。
    commands = set(sub.choices)
    # rest：剩余待处理内容；此处设为 调用 first_message（按 argv 是同一对象 None 选择两个候选值之一, commands） 得到的结果。
    # first：首项或首次处理标记；此处设为 调用 first_message（按 argv 是同一对象 None 选择两个候选值之一, commands） 得到的结果。
    rest, first = first_message(sys.argv[1:] if argv is None else list(argv), commands)
    # args：解析后的参数；此处设为 调用 parse（parser, rest） 得到的结果。
    args = parse(parser, rest)
    # 更新 args.first，写入 first。
    args.first = first
    # 分支条件：first 不是同一对象 空值 None 且 args.task 不是同一对象 空值 None。
    if first is not None and args.task is not None:
        # parser.error：执行错误，传入 按变量插值得到的文本。
        parser.error(f"give the task once: after -p, or as {first!r} without -p")
    # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
    from freehand import session
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # 分支条件：args.command 不等于 文本 'web'。
        if args.command != "web":  # The browser's recovery panel must open even with a broken config.
            # session.read_settings：执行读取设置，传入 。
            session.read_settings()
    # 捕获 session.SettingsError，在此执行对应的处理策略。
    # 异常变量 exc：保留本次失败原因，供此处理分支使用。
    except session.SettingsError as exc:             # going on would mean the defaults, and writing over the file
        # print：输出到指定通道。
        print(exc, file=sys.stderr)
        # 将 2 返回给调用方；本函数到此结束。
        return 2
    # 分支条件：args.command。
    if args.command:
        # 将 转换成整数（调用 args.func（args） 得到的结果） 返回给调用方；本函数到此结束。
        return int(args.func(args))
    # cwd：命令执行的工作目录；此处设为 调用 Path.cwd 得到的结果。
    cwd = Path.cwd()
    # overrides：本次调用覆盖默认配置的键值；此处设为 遍历并筛选后生成 v。
    # 推导式变量 k：从 (('model', args.session_model), ('reasoning_effort', a… 逐项取得；仅在本推导式中使用。
    # 推导式变量 v：从 (('model', args.session_model), ('reasoning_effort', a… 逐项取得；仅在本推导式中使用。
    overrides = {k: v for k, v in (("model", args.session_model), ("reasoning_effort", args.session_effort),
                                    ("provider", args.provider), ("api_base", args.api_base),
                                    ("api_key_env", args.api_key_env)) if v}
    # 分支条件：args.provider 等于 文本 'openai-chat' 且 args.api_base 且 args.session_model 不成立。
    if args.provider == "openai-chat" and not (args.api_base and args.session_model):
        # print：输出到指定通道。
        print("--provider openai-chat needs --api-base and --model (for example --api-base https://openrouter.ai/api/v1 "
              "--model <model id> --api-key-env OPENROUTER_API_KEY).", file=sys.stderr)
        # 将 2 返回给调用方；本函数到此结束。
        return 2
    # 分支条件：args.session_effort 且 args.cont 或 args.resume is not None 不成立。
    if args.session_effort and not (args.cont or args.resume is not None):
        # probe：探测；此处设为 调用 session.new_config（cwd） 得到的结果。
        # 推导式变量 k：从 overrides.items() 逐项取得；仅在本推导式中使用。
        # 推导式变量 v：从 overrides.items() 逐项取得；仅在本推导式中使用。
        probe = session.new_config(cwd, interactive=False,
                                   overrides={k: v for k, v in overrides.items() if k != "reasoning_effort"})
        # offered：当前服务或界面允许选择的候选值；此处设为 调用 session.model_efforts（probe） 得到的结果。
        offered = session.model_efforts(probe)
        # 分支条件：args.session_effort 不属于 offered。
        if args.session_effort not in offered:
            # print：输出到指定通道。
            print(f"{probe.get('model')} takes the reasoning effort {', '.join(offered)}." if offered else
                  f"The reasoning effort of {probe.get('model')} cannot be set.", file=sys.stderr)
            # 将 2 返回给调用方；本函数到此结束。
            return 2
    # 分支条件：args.task 不是同一对象 空值 None。
    if args.task is not None:
        # 将 调用 run_print（args.task, cwd） 得到的结果 返回给调用方；本函数到此结束。
        return run_print(args.task, cwd, overrides, args.json, cont=args.cont, resume=args.resume)
    # 将 调用 run_interactive（cwd, args） 得到的结果 返回给调用方；本函数到此结束。
    return run_interactive(cwd, args, overrides)

# 只在直接运行此文件时启动入口；作为模块导入时不会自动执行任务。
if __name__ == "__main__":
    # sys.exit：执行退出，传入 调用 main 得到的结果。
    sys.exit(main())
