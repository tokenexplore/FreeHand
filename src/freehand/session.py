# 中文导读｜会话与用户配置：管理会话目录、设置、项目可信状态、模型目录和首条消息的环境信息。
# 主流程：读取用户配置 → 解析服务商与模型能力 → 创建或查找会话 → 写入运行文件 → 构造首条上下文。
# 设计原因：磁盘目录让任务能够恢复；配置使用锁和原子写避免并发覆盖。context_block 的返回值会直接进入模型输入，学习注释必须放在字符串外。
"""Sessions on disk, user settings, and the context the first message carries (environment, AGENTS.md).

A session is a runtime directory under $FREEHAND_HOME/sessions/<id>/ with the runtime's usual layout (prompt.md,
config.json, transcript.json, log/, .state/) plus session.json (cwd, created, mode).
"""
# 延后求值类型注解：注解先作为字符串保存，避免导入时解析尚未定义的类型；也支持运行时的 Python 3.9 边界。
# 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
from __future__ import annotations

import contextlib
import json
import os
import platform
import re
import subprocess
import time
import uuid
from pathlib import Path
from typing import Any, Iterator

# 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
try:
    # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
    import fcntl
# 捕获 ImportError，在此执行对应的处理策略。
except ImportError:
    # fcntl：文件锁模块；不支持该模块的平台使用空值作为兼容标记；此处设为 空值 None。
    fcntl = None  # type: ignore[assignment]

from freehand import modelmetadata
from freehand.runtime import auth, imagefiles, providers
from freehand.runtime.agent import DEFAULT_CONFIG, base_model

# PROMPT：发给模型的提示词模板；中文学习说明放在字符串外；此处设为 由 Path(__file__).resolve().parent / 'prompt.md' 计算得到的值。
PROMPT = Path(__file__).resolve().parent / "prompt.md"
# DEFAULT_MODEL：默认模型常量，集中定义以保持各处使用一致；此处设为 文本 'gpt-6.1-sol'。
DEFAULT_MODEL = "gpt-6.1-sol"
# DEFAULT_MODELS：默认模型常量，集中定义以保持各处使用一致；此处设为 按字段组织的字典。
DEFAULT_MODELS = {providers.RESPONSES: DEFAULT_MODEL, providers.ANTHROPIC: "claude-opus-5-5", providers.CHAT: None,
                  providers.COPILOT: "auto"}
# DEFAULT_CATALOG_URL：默认模型目录URL常量，集中定义以保持各处使用一致；此处设为 文本 'https://models.dev/api.json'。
DEFAULT_CATALOG_URL = "https://models.dev/api.json"
# TRASHED_AT：trashed位置常量，集中定义以保持各处使用一致；此处设为 文本 '.trashed-at'。
TRASHED_AT = ".trashed-at"
# Appended to the system prompt in web and desktop sessions only, the interfaces that render Markdown images; the
# terminal interface and headless runs keep prompt.md as the paper gives it.
# DISPLAY_NOTE：显示说明常量，集中定义以保持各处使用一致；此处设为 文本 '\n## Displaying images\n\nIn the web a…。
DISPLAY_NOTE = ("\n## Displaying images\n\n"
                "In the web and desktop interfaces, show a local image in your reply with "
                "`![description](path/to/image.png)`.\n"
                "Paths can be absolute or relative to the working directory. Images must be in the working directory, "
                "session directory,\n"
                "or system temporary directory. Adding an image to your transcript lets you inspect it; it does not "
                "display it in your\nreply.\n")
# Appended to the system prompt in interactive sessions only; headless runs use prompt.md unchanged.
# INTERACTIVE_NOTE：交互式说明常量，集中定义以保持各处使用一致；此处设为 文本 '\nThis is an interactive session with …。
INTERACTIVE_NOTE = ("\nThis is an interactive session with a person. A reply without a tool call ends your turn and is "
                    "shown to them; their next message continues the session.\n")
# USER_SETTINGS：用户设置常量，集中定义以保持各处使用一致；此处设为 包含 24 项的元组。
USER_SETTINGS = ("model", "reasoning_effort", "api_base", "auth", "api_key_env", "bash_timeout_s", "request_extra",
                 "shell_environment_policy", "retry_budget_s", "request_max_retries", "stream_max_retries",
                 "unbounded_connection_retries", "stream_idle_timeout_ms", "compaction", "progress_updates",
                 "next_question", "send_reasoning", "image_max_bytes",
                 "context_window", "max_output_tokens", "model_options", "service_tier",
                 "cache_keepalive_s", "cache_keepalive_max")
# RETRY_BUDGET_S：重试预算s常量，集中定义以保持各处使用一致；此处设为 空值 None。
RETRY_BUDGET_S = None
# PROVIDER_SETTINGS：协议适配器设置常量，集中定义以保持各处使用一致；此处设为 包含 10 项的元组。
PROVIDER_SETTINGS = ("model", "api_base", "auth", "api_key_env", "request_extra", "context_window",
                     "max_output_tokens", "image_max_bytes", "model_options", "service_tier")
# PROJECT_FILES：项目文件常量，集中定义以保持各处使用一致；此处设为 包含 2 项的元组。
PROJECT_FILES = ("AGENTS.md", "CLAUDE.md")     # per directory, the first that exists
# Context windows reported by GET /v1/models on the ChatGPT plan, 2026-10-11; the cache in models.json is preferred.
# Built-in service presets for `freehand login <service>` (label, provider, api_key_env, api_base, default_model).
# SERVICES：services常量，集中定义以保持各处使用一致；此处设为 按字段组织的字典。
SERVICES: dict[str, dict[str, Any]] = {
    "openai": {"label": "OpenAI", "provider": providers.RESPONSES, "api_key_env": "OPENAI_API_KEY"},
    "anthropic": {"label": "Anthropic", "provider": providers.ANTHROPIC, "api_key_env": "ANTHROPIC_API_KEY"},
    "openrouter": {"label": "OpenRouter", "provider": providers.CHAT, "api_key_env": "OPENROUTER_API_KEY",
                   "api_base": "https://openrouter.ai/api/v1", "model": "anthropic/claude-opus-5.5"},
    "aimlapi": {"label": "AI/ML API", "provider": providers.CHAT, "api_key_env": "AIMLAPI_API_KEY",
                "api_base": "https://api.aimlapi.com/v1", "model": "anthropic/claude-opus-5.5"},
    "gemini": {"label": "Google Gemini", "provider": providers.CHAT, "api_key_env": "GEMINI_API_KEY",
               "api_base": "https://generativelanguage.googleapis.com/v1beta/openai",
               "model": "gemini-4-neon"},
    "deepseek": {"label": "DeepSeek", "provider": providers.CHAT, "api_key_env": "DEEPSEEK_API_KEY",
                 "api_base": "https://api.deepseek.com/v1", "model": "deepseek-v4-pro"},
    "kimi": {"label": "Moonshot Kimi", "provider": providers.CHAT, "api_key_env": "MOONSHOT_API_KEY",
             "api_base": "https://api.moonshot.ai/v1", "model": "kimi-k3.1-pro"},
    "kimi-cn": {"label": "Moonshot Kimi (CN)", "provider": providers.CHAT, "api_key_env": "MOONSHOT_API_KEY",
                "api_base": "https://api.moonshot.cn/v1", "model": "kimi-k3.1-pro"},
    "qwen": {"label": "Alibaba Qwen", "provider": providers.CHAT, "api_key_env": "DASHSCOPE_API_KEY",
             "api_base": "https://dashscope-intl.aliyuncs.com/compatible-mode/v1", "model": "qwen3.8-max"},
    "qwen-cn": {"label": "Alibaba Qwen (CN)", "provider": providers.CHAT, "api_key_env": "DASHSCOPE_API_KEY",
                "api_base": "https://dashscope.aliyuncs.com/compatible-mode/v1", "model": "qwen3.8-max"},
    "zai": {"label": "Z.ai GLM", "provider": providers.CHAT, "api_key_env": "ZAI_API_KEY",
            "api_base": "https://api.z.ai/api/paas/v4", "model": "glm-5.3"},
    "zhipu": {"label": "Zhipu GLM (CN)", "provider": providers.CHAT, "api_key_env": "ZHIPU_API_KEY",
              "api_base": "https://open.bigmodel.cn/api/paas/v4", "model": "glm-5.3"},
    "minimax": {"label": "MiniMax", "provider": providers.CHAT, "api_key_env": "MINIMAX_API_KEY",
                "api_base": "https://api.minimax.io/v1", "model": "MiniMax-M3"},
    "minimax-cn": {"label": "MiniMax (CN)", "provider": providers.CHAT, "api_key_env": "MINIMAX_API_KEY",
                   "api_base": "https://api.minimax.cn/v1", "model": "MiniMax-M3"},
    "xai": {"label": "xAI", "provider": providers.CHAT, "api_key_env": "XAI_API_KEY",
            "api_base": "https://api.x.ai/v1", "model": "grok-4.7"},
    "groq": {"label": "Groq", "provider": providers.CHAT, "api_key_env": "GROQ_API_KEY",
             "api_base": "https://api.groq.com/openai/v1", "model": "openai/gpt-oss-120b"},
    "mistral": {"label": "Mistral", "provider": providers.CHAT, "api_key_env": "MISTRAL_API_KEY",
                "api_base": "https://api.mistral.ai/v1", "model": "mistral-large-4"},
    # A Bedrock API key is sent as the Anthropic SDK's key or a bearer token; both routes have no GET /models, and
    # which models an account may call depends on the account and its region, so the model is only a starting point.
    "bedrock": {"label": "Amazon Bedrock", "provider": providers.ANTHROPIC, "api_key_env": "AWS_BEARER_TOKEN_BEDROCK",
                "api_base": "https://bedrock-runtime.{region}.amazonaws.com/anthropic", "region": "us-east-1",
                "model": "global.anthropic.claude-opus-5-5"},
    "bedrock-openai": {"label": "Bedrock (OpenAI API)", "provider": providers.CHAT,
                       "api_key_env": "AWS_BEARER_TOKEN_BEDROCK",
                       "api_base": "https://bedrock-runtime.{region}.amazonaws.com/openai/v1", "region": "us-east-1",
                       "model": "openai.gpt-oss-120b-1:0"},
    # Azure names a model by the deployment the person made of it, so the model is asked for ("deployment") and the
    # preset's is only the name offered first. Each key variable is the one its vendor's own SDK reads.
    "azure": {"label": "Azure OpenAI", "provider": providers.RESPONSES, "api_key_env": "AZURE_OPENAI_API_KEY",
              "api_base": "https://{resource}.openai.azure.com/openai/v1", "model": DEFAULT_MODEL, "deployment": True},
    "azure-claude": {"label": "Azure Foundry Claude", "provider": providers.ANTHROPIC,
                     "api_key_env": "ANTHROPIC_FOUNDRY_API_KEY",
                     "api_base": "https://{resource}.services.ai.azure.com/anthropic", "model": "claude-opus-5-5",
                     "deployment": True},
    # Vertex AI signs requests with the person's Google Cloud sign-in instead of a key (auth "google"), in their
    # project; the global location, which Google recommends for its newest models, so the project is all that is asked
    "vertex": {"label": "Google Vertex AI", "provider": providers.CHAT, "auth": "google",
               "api_base": "https://aiplatform.googleapis.com/v1/projects/{project}/locations/global/endpoints/openapi",
               "model": "google/gemini-4-neon"},
    "vertex-claude": {"label": "Vertex AI Claude", "provider": providers.ANTHROPIC, "auth": "google",
                      "api_base": "https://aiplatform.googleapis.com/v1/projects/{project}/locations/global",
                      "model": "claude-opus-5-5"},
}
# What a preset's address leaves open ("{region}"), filled in at sign-in: the pattern a value must match, so that no
# value can move the address to another host, and how one is described.
# PLACES：部署参数常量，集中定义以保持各处使用一致；此处设为 按字段组织的字典。
PLACES = {"region": (re.compile(r"[a-z]{2}(?:-[a-z]+)+-\d{1,2}"), "a region name like us-east-1"),
          "resource": (re.compile(r"[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?"), "a resource name like my-resource"),
          "project": (re.compile(r"[a-z][a-z0-9-]{4,28}[a-z0-9]"), "a Google Cloud project ID like my-project")}
# Context windows reported by GET /v1/models on the ChatGPT plan, 2026-10-11; the cache in models.json is preferred.
# CONTEXT_WINDOWS：上下文windows常量，集中定义以保持各处使用一致；此处设为 按字段组织的字典。
CONTEXT_WINDOWS = {"gpt-6.2-astra": 1050000, "gpt-6.2-sol": 1050000, "gpt-6.1-terra": 1050000,
                   "gpt-6.1-sol": 500000, "gpt-6-astra": 272000, "gpt-6-sol": 272000, "gpt-6-luna": 272000,
                   "gpt-5.6-sol": 272000, "gpt-5.6-terra": 272000, "gpt-5.6-luna": 272000,
                   # Anthropic documented model context windows, 2026-11
                   "claude-fable-5-2": 1000000, "claude-fable-5-1": 1000000, "claude-fable-5": 1000000,
                   "claude-opus-5-5": 1000000,
                   "claude-opus-5": 1000000, "claude-opus-4-8": 1000000, "claude-opus-4-7": 1000000,
                   "claude-opus-4-6": 1000000, "claude-sonnet-4-6": 1000000, "claude-sonnet-5-5": 1000000,
                   "claude-sonnet-5": 1000000, "claude-haiku-5-5": 1000000, "claude-haiku-4-5": 200000,
                   "claude-sonnet-4-5": 200000, "claude-opus-4-5": 200000,
                   # Mainstream third-party models when GET /models omits a context window.
                   "gemini-4-neon": 1048576, "gemini-4-hydrogen": 1048576, "gemini-4-carbon": 1048576,
                   "gemini-4-argon": 1048576, "gemini-3.8-flash": 1048576, "gemini-3.1-pro-preview": 1048576,
                   "gemini-2.5-pro": 1048576, "gemini-2.5-flash": 1048576,
                   "deepseek-v4-pro": 1048576, "deepseek-v4.1-flash": 1048576, "deepseek-v4-flash": 1048576,
                   "deepseek-chat": 128000, "deepseek-reasoner": 128000,
                   "kimi-k3.1-pro": 1048576, "kimi-k3": 1048576, "kimi-k2.7-code": 262144, "kimi-k2.6": 262144,
                   "qwen4-max": 1000000, "qwen3.8-max": 1000000, "qwen3.8-flash": 1000000,
                   "glm-5.3": 1048576, "glm-5.3-flash": 1048576, "glm-5": 200000, "glm-4.7": 200000,
                   "MiniMax-M3": 1000000, "MiniMax-M3.1-Flash": 1048576, "minimax-m3": 1000000,
                   "minimax-m3.1-flash": 1048576, "mistral-large-4": 1048576, "mistral-large-4-0": 1048576,
                   "devstral-2512": 262144, "gpt-oss-120b": 131072,
                   "grok-4.7": 500000, "grok-4.6": 500000, "grok-4.5": 500000, "grok-4": 256000}
# MODELS_TTL_S：模型ttls常量，集中定义以保持各处使用一致；此处设为 由 24 * 3600 计算得到的值。
MODELS_TTL_S = 24 * 3600


# sessions_dir：会话目录；封装会话与用户配置中的这一处理环节。
def sessions_dir() -> Path:
    # 将 由 auth.home() / 'sessions' 计算得到的值 返回给调用方；本函数到此结束。
    return auth.home() / "sessions"


# SettingsError：自定义异常类型：让调用方识别并单独处理SettingsError这一类失败。
class SettingsError(ValueError):
    """config.json is there but cannot be used; the message says where and why."""


# settings_path：设置路径；封装会话与用户配置中的这一处理环节。
def settings_path() -> Path:
    # 将 由 auth.home() / 'config.json' 计算得到的值 返回给调用方；本函数到此结束。
    return auth.home() / "config.json"


# read_settings：读取用户设置并保留可诊断的格式错误，避免悄悄用默认值掩盖损坏配置。
def read_settings() -> dict[str, Any]:
    """The person's settings; {} when there is no file. A file that is not a JSON object raises SettingsError, so
    that nothing goes on as if the settings were the defaults (and nothing writes over what is in the file)."""
    # path：文件或资源路径；此处设为 调用 settings_path 得到的结果。
    path = settings_path()
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # text：当前文本；此处设为 读取 UTF-8 等指定编码的文本：path。
        text = path.read_text(encoding="utf-8")
    # 捕获 FileNotFoundError，在此执行对应的处理策略。
    except FileNotFoundError:
        # 将 空字典 返回给调用方；本函数到此结束。
        return {}
    # 捕获 (OSError, UnicodeDecodeError)，在此执行对应的处理策略。
    # 异常变量 exc：保留本次失败原因，供此处理分支使用。
    except (OSError, UnicodeDecodeError) as exc:
        # 抛出 调用 SettingsError（按变量插值得到的文本） 得到的结果，让上层按错误路径处理。
        raise SettingsError(f"{path} cannot be read ({exc}).") from None
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # data：本次读写的数据；此处设为 解析 JSON 文本：json（text）。
        data = json.loads(text)
    # 捕获 json.JSONDecodeError，在此执行对应的处理策略。
    # 异常变量 exc：保留本次失败原因，供此处理分支使用。
    except json.JSONDecodeError as exc:
        # 抛出 调用 SettingsError（按变量插值得到的文本） 得到的结果，让上层按错误路径处理。
        raise SettingsError(f"{path} is not valid JSON (line {exc.lineno}, column {exc.colno}: {exc.msg}). Fix it, or "
                            "move the file away to start from the defaults.") from None
    # 分支条件：调用 isinstance（data, dict） 得到的结果 不成立。
    if not isinstance(data, dict):
        # 抛出 调用 SettingsError（按变量插值得到的文本） 得到的结果，让上层按错误路径处理。
        raise SettingsError(f"{path} must hold a JSON object ({{...}}), not {type(data).__name__}. Fix it, or move "
                            "the file away to start from the defaults.")
    # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
    from freehand.runtime.compaction import validate
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # validate：执行校验，传入 从 data 读取键 文本 'compaction'，缺失时得到 None。
        validate(data.get("compaction"))
    # 捕获 ValueError，在此执行对应的处理策略。
    # 异常变量 exc：保留本次失败原因，供此处理分支使用。
    except ValueError as exc:
        # 抛出 调用 SettingsError（按变量插值得到的文本） 得到的结果，让上层按错误路径处理。
        raise SettingsError(f"{path}: {exc}") from None
    # 将 data 返回给调用方；本函数到此结束。
    return data


# load_settings：把保存设置与默认值合并，生成应用可直接使用的配置。
def load_settings() -> dict[str, Any]:
    """The settings, or {} when the file cannot be used: the command line refuses to start with such a file
    (cli.main), so this only happens when it breaks while a session is open."""
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # 将 调用 read_settings 得到的结果 返回给调用方；本函数到此结束。
        return read_settings()
    # 捕获 SettingsError，在此执行对应的处理策略。
    except SettingsError:
        # 将 空字典 返回给调用方；本函数到此结束。
        return {}


# gateway：gateway；封装会话与用户配置中的这一处理环节。
def gateway() -> dict[str, Any] | None:
    """The "gateway" setting: one service that serves GPT through the Responses API and Claude through the Messages
    API with one key (such as LiteLLM), e.g. {"api_base": "http://127.0.0.1:4000/v1", "api_key_env": "..."}.
    With it, the model's name picks the API, for new sessions and for /model."""
    # gw：当前网关的路由和认证设置；此处设为 从 load_settings() 读取键 文本 'gateway'，缺失时得到 None。
    gw = load_settings().get("gateway")
    # 将 按 调用 isinstance（gw, dict） 得到的结果 且 从 gw 读取键 'ap… 选择两个候选值之一 返回给调用方；本函数到此结束。
    return gw if isinstance(gw, dict) and gw.get("api_base") else None


# gateway_route：gateway路由；封装会话与用户配置中的这一处理环节。
# 参数 model：模型标识。
# 参数 gw：当前网关的路由和认证设置。
def gateway_route(model: str, gw: dict[str, Any]) -> dict[str, Any]:
    """Provider settings for *model* through the gateway: Claude models (a name containing "claude-") take the
    Messages API at the base without /v1 (the SDK adds it), or at gw["anthropic_api_base"]; Gemini models (a name
    containing "gemini-") Chat Completions at the base, since some gateways serve them only there; the rest the
    Responses API. gw["accounts"] (prefix -> account) goes along: the runtime pins those models to that account."""
    # base：基准路径或基准状态；此处设为 移除右侧指定字符：str(gw['api_base'])（文本 '/'）。
    base = str(gw["api_base"]).rstrip("/")
    # route：路由；此处设为 按字段组织的字典。
    route = {"api_key_env": gw.get("api_key_env"), "auth": "api_key", "accounts": gw.get("accounts")}
    # 分支条件：文本 'claude-' 属于 model。
    if "claude-" in model:
        # 将 按字段组织的字典 返回给调用方；本函数到此结束。
        return {"provider": providers.ANTHROPIC, **route,
                "api_base": gw.get("anthropic_api_base") or (base[:-3] if base.endswith("/v1") else base)}
    # 分支条件：文本 'gemini-' 属于 model。
    if "gemini-" in model:
        # 将 按字段组织的字典 返回给调用方；本函数到此结束。
        return {"provider": providers.CHAT, "api_base": base, **route}
    # 将 按字段组织的字典 返回给调用方；本函数到此结束。
    return {"provider": providers.RESPONSES, "api_base": base, **route}


# _settings_lock：为跨进程设置修改加锁，避免两个窗口同时保存时丢失更新。
@contextlib.contextmanager
def _settings_lock() -> Iterator[None]:
    """Serialize config.json / models.json read-modify-write across concurrent CLI and Web processes."""
    # home：用户数据目录；此处设为 调用 auth.home 得到的结果。
    home = auth.home()
    # home.mkdir：创建所需目录。
    home.mkdir(parents=True, exist_ok=True)
    # 进入受管理区域：调用 open（由 home / 'config.lock' 计算得到的值, 文本 'a+'） 得到的结果；退出时由上下文管理器收尾。
    # 区域变量 f：当前文件句柄或回调。
    with open(home / "config.lock", "a+") as f:
        # 分支条件：fcntl。
        if fcntl:
            # fcntl.flock：执行flock，传入 f, fcntl.LOCK_EX。
            fcntl.flock(f, fcntl.LOCK_EX)
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # 逐项产出 空值，由调用方按需消费。
            yield
        finally:
            # 分支条件：fcntl。
            if fcntl:
                # fcntl.flock：执行flock，传入 f, fcntl.LOCK_UN。
                fcntl.flock(f, fcntl.LOCK_UN)


# _atomic_write_json：先写完整临时文件再替换目标，避免中途退出留下半个 JSON。
# 参数 path：文件或资源路径。
# 参数 data：本次读写的数据。
def _atomic_write_json(path: Path, data: Any) -> None:
    # path.parent.mkdir：创建所需目录。
    path.parent.mkdir(parents=True, exist_ok=True)
    # tmp：临时；此处设为 调用 path.with_name（按变量插值得到的文本） 得到的结果。
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex[:6]}.tmp")
    # tmp.write_text：将文本保存到磁盘。
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    # os.replace：执行替换，传入 tmp, path。
    os.replace(tmp, path)


# write_settings：写入设置；封装会话与用户配置中的这一处理环节。
# 参数 data：本次读写的数据。
def write_settings(data: dict[str, Any]) -> None:
    """Through a temporary file, so that an interrupted write leaves the old settings."""
    # _atomic_write_json：执行原子写入写入JSON，传入 调用 settings_path 得到的结果, data。
    _atomic_write_json(settings_path(), data)


# CONNECTION_SETTINGS：连接设置常量，集中定义以保持各处使用一致；此处设为 包含 4 项的元组。
CONNECTION_SETTINGS = ("provider", "gateway", "reasoning_effort", *PROVIDER_SETTINGS)


# sync_connection：sync连接；封装会话与用户配置中的这一处理环节。
# 参数 data：本次读写的数据。
def sync_connection(data: dict[str, Any]) -> None:
    """Keep the active profile in step with older CLI and Advanced settings writers."""
    # cid：连接标识；此处设为 从 data 读取键 文本 'active_connection'，缺失时得到 None。
    cid = data.get("active_connection")
    # profiles：配置档；此处设为 从 data 读取键 文本 'connections'，缺失时用 空字典。
    profiles = data.get("connections", {})
    # 分支条件：cid 且 调用 isinstance（profiles, dict） 得到的结果 且 调用 isinstance（从 profiles 读取键 cid，缺失时得到 None, dict） 得到的结果。
    if cid and isinstance(profiles, dict) and isinstance(profiles.get(cid), dict):
        # 更新 profiles[cid]['config']，写入 遍历并筛选后生成 data[k]。
        # 推导式变量 k：从 CONNECTION_SETTINGS 逐项取得；仅在本推导式中使用。
        profiles[cid]["config"] = {k: data[k] for k in CONNECTION_SETTINGS if k in data}


# model_efforts：模型推理强度；封装会话与用户配置中的这一处理环节。
# 参数 config：配置对象。
# 参数 model：模型标识。
def model_efforts(config: dict[str, Any], model: str | None = None) -> list[str]:
    """The reasoning efforts to offer for *model* (default: the config's) at the config's service: those the service
    publishes, [] when it cannot be set, and every level but "none" when nothing is known (a gateway, say)."""
    # name：当前名称；此处设为 转换成文本（按 model 不是同一对象 None 选择两个候选值之一）。
    name = str(model if model is not None else config.get("model") or "")
    # cached：缓存读取结果或命中计数，具体结构由右侧来源确定；此处设为 调用 modelmetadata.clean_efforts（从 models_cache() 读取键 文本 'efforts'，缺失时得到 None）
    # …。
    cached = modelmetadata.clean_efforts(models_cache().get("efforts"))
    # found：查询或匹配结果；此处设为 调用 modelmetadata.efforts（包含 2 项的列表, 从 config 读取键 文本 'api_base'，缺失时得到 None） 得到…。
    found = modelmetadata.efforts([cached, modelmetadata.bundled_efforts()], config.get("api_base"), name)
    # 将 按 found 是同一对象 空值 None 选择两个候选值之一 返回给调用方；本函数到此结束。
    return list(modelmetadata.DEFAULT_EFFORTS) if found is None else found


# fit_effort：把当前推理强度调整到模型声明支持的候选范围。
# 参数 effort：推理强度。
# 参数 efforts：推理强度。
def fit_effort(effort: Any, efforts: list[str]) -> Any:
    """The offered level nearest to *effort*, a higher one on a tie; thinking is never turned off in its place."""
    # 分支条件：efforts 不成立 或 effort 属于 efforts。
    if not efforts or effort in efforts:
        # 将 effort 返回给调用方；本函数到此结束。
        return effort
    # levels：级别；此处设为 modelmetadata.LEVELS。
    levels = modelmetadata.LEVELS
    # at：当前处理位置或索引；此处设为 按 effort 属于 levels 选择两个候选值之一。
    at = levels.index(effort) if effort in levels else levels.index(DEFAULT_CONFIG["reasoning_effort"])
    # choices：choices；此处设为 遍历并筛选后生成 e 或 efforts。
    # 推导式变量 e：从 efforts 逐项取得；仅在本推导式中使用。
    choices = [e for e in efforts if e != "none"] or efforts
    # 将 调用 min（choices） 得到的结果 返回给调用方；本函数到此结束。
    # 回调参数 e：当前事件或异常；调用匿名函数时才传入。
    return min(choices, key=lambda e: (abs(levels.index(e) - at), -levels.index(e)))


# model_changes：切换模型时一起调整相关能力设置，避免旧模型参数残留。
# 参数 config：配置对象。
# 参数 model：模型标识。
def model_changes(config: dict[str, Any], model: str) -> dict[str, Any]:
    """Only explicitly configured per-model options override connection defaults. An effort the model does not take
    becomes the nearest one it does."""
    # Copilot auto is a router, not the unrelated model named "auto" in a shared catalog.
    # routed：routed；此处设为 从 config 读取键 'provider'，缺失时得到 None 等于 providers.COPILOT 且 model 等于 文本 'auto'。
    routed = config.get("provider") == providers.COPILOT and model == "auto"
    # options：选项集合；此处设为 从 config 读取键 文本 'model_options'，缺失时得到 None 或 空字典。
    options = config.get("model_options") or {}
    # 分支条件：options 不成立。
    if not options:
        # window：窗口；此处设为 从 config.get('model_defaults') or {} 读取键 文本 'context_window'，缺失时得到 None。
        window = (config.get("model_defaults") or {}).get("context_window")
        # changed：是否发生变化；此处设为 按字段组织的字典。
        changed: dict[str, Any] = {"context_window": window or (None if routed else context_window(model))}
    else:
        # defaults：默认值；此处设为 从 config 读取键 文本 'model_defaults'，缺失时得到 None 或 空字典。
        defaults = config.get("model_defaults") or {}
        # 更新 changed，采用 遍历并筛选后生成 defaults.get(k)。
        # 推导式变量 k：从 ('context_window', 'max_output_tokens', 'image_max_byt… 逐项取得；仅在本推导式中使用。
        changed = {k: defaults.get(k) for k in ("context_window", "max_output_tokens", "image_max_bytes",
                                                "request_extra", "service_tier")}
        # 更新 changed['reasoning_effort']，写入 从 defaults 读取键 文本 'reasoning_effort'，缺失时用 DEFAULT_CONFIG 中 文本 'r…。
        changed["reasoning_effort"] = defaults.get("reasoning_effort", DEFAULT_CONFIG["reasoning_effort"])
        # changed.update：合并新字段或新成员。
        # 推导式变量 k：从 (options.get(model) or {}).items() 逐项取得；仅在本推导式中使用。
        # 推导式变量 v：从 (options.get(model) or {}).items() 逐项取得；仅在本推导式中使用。
        changed.update({k: v for k, v in (options.get(model) or {}).items() if v is not None})
        # 分支条件：routed 不成立 且 从 changed 读取键 'context_window'，缺失时得到 None 不成立。
        if not routed and not changed.get("context_window"):
            # 更新 changed['context_window']，写入 调用 context_window（model） 得到的结果。
            changed["context_window"] = context_window(model)
    # effort：推理强度；此处设为 从 changed 读取键 文本 'reasoning_effort'，缺失时用 从 config 读取键 文本 'reasoning_effort'，缺…。
    effort = changed.get("reasoning_effort", config.get("reasoning_effort"))
    # fitted：fitted；此处设为 调用 fit_effort（effort, 调用 model_efforts（按字段组织的字典, model） 得到的结果） 得到的结果。
    fitted = fit_effort(effort, model_efforts({**config, **changed}, model))
    # 分支条件：fitted 不等于 effort。
    if fitted != effort:
        # 更新 changed['reasoning_effort']，写入 fitted。
        changed["reasoning_effort"] = fitted
    # 将 changed 返回给调用方；本函数到此结束。
    return changed


# save_setting：保存设置项；封装会话与用户配置中的这一处理环节。
# 参数 key：查找键。
# 参数 value：当前待处理的值。
def save_setting(key: str, value: Any) -> None:
    """Set one key. Raises SettingsError rather than replace a file it could not read."""
    # 进入受管理区域：调用 _settings_lock 得到的结果；退出时由上下文管理器收尾。
    with _settings_lock():
        # data：本次读写的数据；此处设为 调用 read_settings 得到的结果。
        data = read_settings()
        # 更新 data[key]，写入 value。
        data[key] = value
        # sync_connection：执行sync连接，传入 data。
        sync_connection(data)
        # write_settings：执行写入设置，传入 data。
        write_settings(data)


# save_session_setting：保存会话设置项；封装会话与用户配置中的这一处理环节。
# 参数 config：配置对象。
# 参数 key：查找键。
# 参数 value：当前待处理的值。
def save_session_setting(config: dict[str, Any], key: str, value: Any) -> None:
    """A model selected in an older connection must not overwrite a different new-session default."""
    # 进入受管理区域：调用 _settings_lock 得到的结果；退出时由上下文管理器收尾。
    with _settings_lock():
        # data：本次读写的数据；此处设为 调用 read_settings 得到的结果。
        data = read_settings()
        # 分支条件：从 data 读取键 文本 'active_connection'，缺失时得到 None 且 从 config 读取键 'connection_id'，缺失时得到 None 不等于 data 中 '…。
        if data.get("active_connection") and config.get("connection_id") != data["active_connection"]:
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # 分支条件：从 config 读取键 文本 'gateway'，缺失时得到 None 不等于 从 data 读取键 文本 'gateway'，缺失时得到 None。
        if config.get("gateway") != data.get("gateway"):
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # 分支条件：从 config 读取键 文本 'gateway'，缺失时得到 None 不成立。
        if not config.get("gateway"):
            # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
            from freehand.connections import identity
            # 分支条件：调用 identity（config） 得到的结果 不等于 调用 identity（data） 得到的结果。
            if identity(config) != identity(data):
                # 将 空值 返回给调用方；本函数到此结束。
                return
        # 更新 data[key]，写入 value。
        data[key] = value
        # sync_connection：执行sync连接，传入 data。
        sync_connection(data)
        # write_settings：执行写入设置，传入 data。
        write_settings(data)


# service_places：服务部署参数；封装会话与用户配置中的这一处理环节。
# 参数 service：服务。
def service_places(service: str) -> dict[str, str]:
    """What *service*'s address leaves open, each with the value offered first: a region or a project from the
    setting the vendor's own tools read, else the preset's; nothing for a resource, whose name only the person
    knows."""
    # preset：预设；此处设为 从 SERVICES 读取键 service，缺失时得到 None 或 空字典。
    preset = SERVICES.get(service) or {}
    # places：部署参数；此处设为 空字典。
    places = {}
    # 遍历 调用 re.findall（文本 '\\{(\\w+)\\}', 转换成文本（preset.get('api_base')…） 得到的结果；逐项处理以保留条目之间的对应关系。
    # 循环变量 place：位置。
    for place in re.findall(r"\{(\w+)\}", str(preset.get("api_base") or "")):
        # names：名称集合；此处设为 调用 {'region': ('AWS_REGION', 'AWS_DEFAULT_REGION'), 'project': (…（place, 空元组）…。
        names = {"region": ("AWS_REGION", "AWS_DEFAULT_REGION"),
                 "project": ("GOOGLE_CLOUD_PROJECT", "CLOUDSDK_CORE_PROJECT", "GCLOUD_PROJECT")}.get(place, ())
        # value：当前待处理的值；此处设为 调用 next（遍历并筛选后生成 os.environ[name].strip(), 文本 ''） 得到的结果。
        # 推导式变量 name：从 names 逐项取得；仅在本推导式中使用。
        value = next((os.environ[name].strip() for name in names
                      if PLACES[place][0].fullmatch(os.environ.get(name, "").strip())), "")
        # 更新 places[place]，写入 value 或 转换成文本（preset.get(place) 或 ''）。
        places[place] = value or str(preset.get(place) or "")
    # 将 places 返回给调用方；本函数到此结束。
    return places


# place_problem：位置问题；封装会话与用户配置中的这一处理环节。
# 参数 place：位置。
# 参数 value：当前待处理的值。
def place_problem(place: str, value: str) -> str | None:
    """What is wrong with *value* for an address's *place*, in words for the person; None when nothing is."""
    # pattern：匹配模式；此处设为 PLACES 中 place 对应的部分。
    # what：处理内容；此处设为 PLACES 中 place 对应的部分。
    pattern, what = PLACES[place]
    # 分支条件：value 不成立。
    if not value:
        # 将 按变量插值得到的文本 返回给调用方；本函数到此结束。
        return f"Enter {what}."
    # 将 按 检查整个文本是否符合规则：pattern（value） 选择两个候选值之一 返回给调用方；本函数到此结束。
    return None if pattern.fullmatch(value) else f"{value!r} is not {what}."


# service_settings：服务设置；封装会话与用户配置中的这一处理环节。
# 参数 service：服务。
# 参数 places：部署参数。
# 参数 model：模型标识。
def service_settings(service: str, places: dict[str, str] | None = None, model: str | None = None) -> dict[str, Any]:
    """What a key service sets besides its provider: its address (with *places* filled in), the variable its key is
    saved under and its model (*model*, an Azure deployment's name, else the preset's). Nothing for the two whose
    provider is the service. ValueError when a place is missing or malformed."""
    # preset：预设；此处设为 从 SERVICES 读取键 service，缺失时得到 None 或 空字典。
    preset = SERVICES.get(service) or {}
    # 分支条件：从 preset 读取键 文本 'api_base'，缺失时得到 None 不成立。
    if not preset.get("api_base"):
        # 将 空字典 返回给调用方；本函数到此结束。
        return {}
    # base：基准路径或基准状态；此处设为 转换成文本（preset 中 文本 'api_base' 对应的部分）。
    base = str(preset["api_base"])
    # 遍历 调用 service_places(service).items 得到的结果；逐项处理以保留条目之间的对应关系。
    # 循环变量 place：位置。
    # 循环变量 offered：当前服务或界面允许选择的候选值。
    for place, offered in service_places(service).items():
        # value：当前待处理的值；此处设为 移除首尾指定字符：str((places or {}).get(place) or offered)。
        value = str((places or {}).get(place) or offered).strip()
        # problem：问题；此处设为 调用 place_problem（place, value） 得到的结果。
        problem = place_problem(place, value)
        # 分支条件：problem。
        if problem:
            # 抛出 调用 ValueError（problem） 得到的结果，让上层按错误路径处理。
            raise ValueError(problem)
        # 更新 base，采用 替换匹配片段：base（由 '{' + place + '}' 计算得到的值, value）。
        base = base.replace("{" + place + "}", value)
    # 将 按字段组织的字典 返回给调用方；本函数到此结束。
    # 推导式变量 k：从 ('api_key_env', 'model', 'auth') 逐项取得；仅在本推导式中使用。
    return {"api_base": base, **{k: preset[k] for k in ("api_key_env", "model", "auth") if k in preset},
            **({"model": model} if model else {})}


# service_of：服务所属；封装会话与用户配置中的这一处理环节。
# 参数 provider：模型协议适配器。
# 参数 api_base：模型服务地址。
def service_of(provider: str, api_base: str) -> str | None:
    """The preset an address belongs to, in whichever region it names; None for an address of the person's own."""
    # base：基准路径或基准状态；此处设为 移除右侧指定字符：str(api_base or '')（文本 '/'）。
    base = str(api_base or "").rstrip("/")
    # 遍历 调用 SERVICES.items 得到的结果；逐项处理以保留条目之间的对应关系。
    # 循环变量 name：当前名称。
    # 循环变量 spec：协议配置。
    for name, spec in SERVICES.items():
        # own：自身；此处设为 调用 str(spec.get('api_base') or providers.get(spec['provider']).a…（文本 '/'） 得到的…。
        own = str(spec.get("api_base") or providers.get(spec["provider"]).api_base).rstrip("/")
        # pattern：匹配模式；此处设为 调用 re.escape（own） 得到的结果。
        pattern = re.escape(own)
        # 遍历 调用 PLACES.items 得到的结果；逐项处理以保留条目之间的对应关系。
        # 循环变量 place：位置。
        # 循环变量 allowed：允许。
        # 循环变量 _：内部辅助操作。
        for place, (allowed, _) in PLACES.items():
            # 更新 pattern，采用 替换匹配片段：pattern（调用 re.escape（由 '{' + place + '}' 计算得到的值） 得到的结果,…）。
            pattern = pattern.replace(re.escape("{" + place + "}"), allowed.pattern)
        # 分支条件：spec 中 'provider' 对应的部分 等于 provider 且 检查整个文本是否符合规则：re（pattern, base）。
        if spec["provider"] == provider and re.fullmatch(pattern, base):
            # 将 name 返回给调用方；本函数到此结束。
            return name
    # 将 空值 None 返回给调用方；本函数到此结束。
    return None


# set_default_provider：设置默认协议适配器；封装会话与用户配置中的这一处理环节。
# 参数 name：当前名称。
# 参数 extra：附加。
def set_default_provider(name: str, extra: dict[str, Any] | None = None) -> list[str]:
    """Make *name* the provider of new sessions (with optional preset keys like api_base / api_key_env / model).
    Prior connections are retained as profiles; removed active keys are returned for the CLI notice."""
    # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
    from freehand import connections
    # 进入受管理区域：调用 _settings_lock 得到的结果；退出时由上下文管理器收尾。
    with _settings_lock():
        # data：本次读写的数据；此处设为 调用 read_settings 得到的结果。
        data = read_settings()
        # updated：updated；此处设为 调用 connections.switch_provider（data, name） 得到的结果。
        # dropped：被丢弃的内容或数量；此处设为 调用 connections.switch_provider（data, name） 得到的结果。
        updated, dropped = connections.switch_provider(data, name, extra or {})
        # write_settings：执行写入设置，传入 updated。
        write_settings(updated)
        # 将 dropped 返回给调用方；本函数到此结束。
        return dropped


# credentials_problem：credentials问题；封装会话与用户配置中的这一处理环节。
# 参数 cfg：运行配置。
def credentials_problem(cfg: dict[str, Any]) -> str | None:
    """Why a session with this config has nothing to sign its requests with, in words for the person. None when it
    has, and for any service but the two public ones: a gateway or a local server may need no key at all."""
    # name：当前名称；此处设为 转换成文本（从 cfg 读取键 'provider'，缺失时得到 None 或 providers.RES…）。
    name = str(cfg.get("provider") or providers.RESPONSES)
    # prov：当前协议适配器；此处设为 从 providers 读取键 name，缺失时得到 None。
    prov = providers.get(name)
    # 分支条件：name 等于 providers.COPILOT。
    if name == providers.COPILOT:
        # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
        from freehand.runtime import copilot
        # 分支条件：调用 copilot.available 得到的结果 不成立。
        if not copilot.available():
            # 将 copilot.INSTALL 返回给调用方；本函数到此结束。
            return copilot.INSTALL
        # 将 按 调用 copilot.ready 得到的结果 选择两个候选值之一 返回给调用方；本函数到此结束。
        return None if copilot.ready() else "Not signed in with GitHub Copilot. Run `freehand login copilot`."
    # mode：当前处理模式；此处设为 转换成文本（从 cfg 读取键 'auth'，缺失时得到 None 或 文本 'auto'）。
    mode = str(cfg.get("auth") or "auto")
    # env：子进程环境变量；此处设为 转换成文本（调用 providers.key_env（cfg, prov） 得到的结果 或 文本 ''）。
    env = str(providers.key_env(cfg, prov) or "")
    # 分支条件：mode 等于 文本 'google'。
    if mode == "google":
        # 将 调用 auth.google_problem 得到的结果 返回给调用方；本函数到此结束。
        return auth.google_problem()
    # 分支条件：mode 等于 文本 'none' 或 name 等于 providers.CHAT。
    if mode == "none" or name == providers.CHAT:
        # 将 空值 None 返回给调用方；本函数到此结束。
        return None
    # 分支条件：移除右侧指定字符：str(cfg.get('api_base') or prov.api_base)（文本 '/'） 不等于 移除右侧指定字符：prov.api_base（文本 '/'）。
    if str(cfg.get("api_base") or prov.api_base).rstrip("/") != prov.api_base.rstrip("/"):
        # 将 空值 None 返回给调用方；本函数到此结束。
        return None
    # 分支条件：name 等于 providers.RESPONSES 且 mode 属于 包含 2 项的元组 且 调用 auth.Store().has_login 得到的结果。
    if name == providers.RESPONSES and mode in ("auto", "chatgpt") and auth.Store().has_login():
        # 将 空值 None 返回给调用方；本函数到此结束。
        return None                         # (only OpenAI's own address gets the sign-in: agent.plan_signs)
    # 分支条件：mode 属于 包含 2 项的元组 且 调用 providers.api_key（env） 得到的结果。
    if mode in ("auto", "api_key") and providers.api_key(env):
        # 将 空值 None 返回给调用方；本函数到此结束。
        return None
    # 分支条件：name 等于 providers.ANTHROPIC。
    if name == providers.ANTHROPIC:
        # 将 按变量插值得到的文本 返回给调用方；本函数到此结束。
        return (f"No Anthropic API key. Save one with `freehand login anthropic`, or set {env}.\n"
                "(Claude subscriptions cannot be used; Claude models need an API key.)")
    # 分支条件：mode 等于 文本 'chatgpt'。
    if mode == "chatgpt":
        # 将 文本 'Not signed in with ChatGPT. Run `freeh… 返回给调用方；本函数到此结束。
        return "Not signed in with ChatGPT. Run `freehand login`."
    # 将 按变量插值得到的文本 返回给调用方；本函数到此结束。
    return ("Not signed in. One of these sets Freehand up:\n"
            "  freehand login             sign in with ChatGPT (uses your Plus or Pro plan)\n"
            f"  freehand login openai      save an OpenAI API key (or set {env})\n"
            "  freehand login anthropic   save an Anthropic API key and use Claude models")


# models_cache：模型缓存；封装会话与用户配置中的这一处理环节。
def models_cache() -> dict[str, Any]:
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # data：本次读写的数据；此处设为 解析 JSON 文本：json（读取 UTF-8 等指定编码的文本：auth.home() / 'models.json'）。
        data = json.loads((auth.home() / "models.json").read_text(encoding="utf-8"))
        # 将 按 调用 isinstance（data, dict） 得到的结果 选择两个候选值之一 返回给调用方；本函数到此结束。
        return data if isinstance(data, dict) else {}
    # 捕获 (FileNotFoundError, ValueError)，在此执行对应的处理策略。
    except (FileNotFoundError, ValueError):
        # 将 空字典 返回给调用方；本函数到此结束。
        return {}


# refresh_models：刷新模型；封装会话与用户配置中的这一处理环节。
# 参数 token：当前认证令牌或协议标记。
# 参数 api_base：模型服务地址。
# 参数 provider：模型协议适配器。
# 参数 timeout：允许等待的最长时间。
def refresh_models(token: str, api_base: str, provider: str = providers.RESPONSES,
                   timeout: float = 60) -> list[dict[str, Any]]:
    """Fetch the model list with its metadata (context windows) and cache it in $FREEHAND_HOME/models.json."""
    # 分支条件：provider 等于 providers.ANTHROPIC。
    if provider == providers.ANTHROPIC:
        # 进入受管理区域：调用 providers.anthropic_client（token, api_base） 得到的结果；退出时由上下文管理器收尾。
        # 区域变量 client：客户端实例或客户端标识。
        with providers.anthropic_client(token, api_base, max_retries=0, timeout=timeout) as client:
            # One page is enough for discovery; iterating the SDK pager can issue unbounded requests.
            # models：模型列表；此处设为 遍历并筛选后生成 {'slug': m.id, 'display_name': m.display_name, …。
            # 推导式变量 m：从 client.models.list(limit=1000).data 逐项取得；仅在本推导式中使用。
            models = [{"slug": m.id, "display_name": m.display_name, "context_window": m.max_input_tokens,
                       "visibility": "list"} for m in client.models.list(limit=1000).data]
    else:
        # data：本次读写的数据；此处设为 调用 auth.get_json（按变量插值得到的文本, token） 得到的结果。
        data = auth.get_json(f"{api_base.rstrip('/')}/models", token, timeout=timeout)
        # 更新 models，采用 从 data 读取键 文本 'models'，缺失时得到 None 或 遍历并筛选后生成 {'slug': m.get('id'), 'display_nam…。
        # 推导式变量 m：从 data.get('data') or [] 逐项取得；仅在本推导式中使用。
        models = data.get("models") or [
            {"slug": m.get("id"), "display_name": m.get("name") or m.get("display_name"),
             "context_window": (m.get("context_window") or m.get("context_length") or m.get("max_model_len")
                                or m.get("input_token_limit") or (m.get("top_provider") or {}).get("context_length"))}
            for m in data.get("data") or [] if isinstance(m, dict)
        ]
    # 进入受管理区域：调用 _settings_lock 得到的结果；退出时由上下文管理器收尾。
    with _settings_lock():
        # previous：上一次的值；此处设为 调用 models_cache 得到的结果。
        previous = models_cache()
        # known：已经掌握的映射或集合；此处设为 从 previous 读取键 文本 'models'，缺失时得到 None 或 空字典。
        known = previous.get("models") or {}               # one cache for every provider: keep the others' entries
        # 遍历 models；逐项处理以保留条目之间的对应关系。
        # 循环变量 m：当前元数据或正则匹配结果。
        for m in models:
            # 分支条件：从 m 读取键 文本 'slug'，缺失时得到 None 不成立。
            if not m.get("slug"):
                # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                continue
            # prev：前值；此处设为 按 调用 isinstance（从 known 读取键 m['slug']，缺失时得到 No… 选择两个候选值之一。
            prev = known.get(m["slug"]) if isinstance(known.get(m["slug"]), dict) else {}
            # merged：按规则合并后的结果；此处设为 按字段组织的字典。
            # 推导式变量 k：从 ('display_name', 'context_window', 'visibility', 'inpu… 逐项取得；仅在本推导式中使用。
            merged = {**prev, **{k: m.get(k) for k in ("display_name", "context_window", "visibility",
                                                       "input_modalities") if m.get(k) is not None}}
            # 更新 known[m['slug']]，写入 merged。
            known[m["slug"]] = merged
        # cache：缓存条目或缓存设置；此处设为 按字段组织的字典。
        cache = {"fetched": time.time(), "models": known}
        # 分支条件：从 previous 读取键 文本 'efforts'，缺失时得到 None。
        if previous.get("efforts"):                  # synced from the catalog, which a service's list does not carry
            # 更新 cache['efforts']，写入 previous 中 文本 'efforts' 对应的部分。
            cache["efforts"] = previous["efforts"]
        # _atomic_write_json：执行原子写入写入JSON，传入 由 auth.home() / 'models.json' 计算得到的值, cache。
        _atomic_write_json(auth.home() / "models.json", cache)
    # 将 models 返回给调用方；本函数到此结束。
    return models


# sync_catalog：sync模型目录；封装会话与用户配置中的这一处理环节。
# 参数 url：目标 URL。
# 参数 timeout：允许等待的最长时间。
def sync_catalog(url: str | None = None, timeout: float = 15.0) -> int:
    """Sync model context windows and per-token pricing from an external JSON catalog (default: models.dev/api.json)
    into models.json, including output limits and capabilities. Returns the number of updated model entries;
    returns 0 if catalog sync is disabled."""
    # settings：用户设置；此处设为 调用 load_settings 得到的结果。
    settings = load_settings()
    # target：目标位置或对象；此处设为 按 url 不是同一对象 空值 None 选择两个候选值之一。
    target = url if url is not None else settings.get("model_catalog_url", DEFAULT_CATALOG_URL)
    # 分支条件：target 不成立。
    if not target:
        # 将 0 返回给调用方；本函数到此结束。
        return 0
    # raw：尚未解析或规范化的原始输入；此处设为 调用 auth.get_json（转换成文本（target）） 得到的结果。
    raw = auth.get_json(str(target), timeout=timeout)
    # 分支条件：调用 isinstance（raw, dict） 得到的结果 不成立。
    if not isinstance(raw, dict):
        # 将 0 返回给调用方；本函数到此结束。
        return 0
    # updates：updates；此处设为 调用 modelmetadata.build（raw） 得到的结果。
    updates: dict[str, dict[str, Any]] = modelmetadata.build(raw)
    # efforts：推理强度；此处设为 调用 modelmetadata.build_efforts（raw） 得到的结果。
    efforts = modelmetadata.build_efforts(raw)
    # 遍历 调用 raw.values 得到的结果；逐项处理以保留条目之间的对应关系。
    # 循环变量 prov：当前协议适配器。
    for prov in raw.values():
        # models：模型列表；此处设为 按 调用 isinstance（prov, dict） 得到的结果 选择两个候选值之一。
        models = prov.get("models") if isinstance(prov, dict) else None
        # 分支条件：调用 isinstance（models, dict） 得到的结果 不成立。
        if not isinstance(models, dict):
            # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
            continue
        # 遍历 调用 models.items 得到的结果；逐项处理以保留条目之间的对应关系。
        # 循环变量 slug：规范化名称。
        # 循环变量 info：当前对象的说明信息。
        for slug, info in models.items():
            # 分支条件：调用 isinstance（info, dict） 得到的结果 不成立。
            if not isinstance(info, dict):
                # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                continue
            # entry：当前记录；此处设为 空字典。
            entry: dict[str, Any] = {}
            # 分支条件：从 info 读取键 文本 'name'，缺失时得到 None。
            if info.get("name"):
                # 更新 entry['display_name']，写入 转换成文本（info 中 文本 'name' 对应的部分）。
                entry["display_name"] = str(info["name"])
            # cost：本次计算的费用；此处设为 按 调用 isinstance（从 info 读取键 'cost'，缺失时得到 None, … 选择两个候选值之一。
            cost = info.get("cost") if isinstance(info.get("cost"), dict) else None
            # 分支条件：cost 且 调用 isinstance（从 cost 读取键 'input'，缺失时得到 None, 包含 2 项的元组） 得到的结果 且 调用 isinstance（从 cost 读取键
            # 'ou…。
            if cost and isinstance(cost.get("input"), (int, float)) and isinstance(cost.get("output"), (int, float)):
                # inp：输入 token 数；此处设为 由 float(cost['input']) / 1000000.0 计算得到的值。
                inp = float(cost["input"]) / 1e6
                # out：逐步构建的输出；此处设为 由 float(cost['output']) / 1000000.0 计算得到的值。
                out = float(cost["output"]) / 1e6
                # cr：cr；此处设为 由 float(cost.get('cache_read') if isinstance(cost.get('cache_re… 计算得到的值。
                cr = float(cost.get("cache_read") if isinstance(cost.get("cache_read"), (int, float)) else 0.0) / 1e6
                # cw_raw：cw原始；此处设为 从 cost 读取键 文本 'cache_write'，缺失时得到 None。
                cw_raw = cost.get("cache_write")
                # cw：cw；此处设为 按 调用 isinstance（cw_raw, 包含 2 项的元组） 得到的结果 选择两个候选值之一。
                cw = float(cw_raw) / 1e6 if isinstance(cw_raw, (int, float)) else inp
                # 更新 entry['pricing']，写入 按字段组织的字典。
                entry["pricing"] = {"input": inp, "cached_input": cr, "cache_write": cw, "output": out}
            # 分支条件：entry。
            if entry:
                # 遍历 调用 dict.fromkeys（包含 2 项的元组） 得到的结果；逐项处理以保留条目之间的对应关系。
                # 循环变量 key：查找键。
                for key in dict.fromkeys((str(slug), str(slug).rsplit("/", 1)[-1])):
                    # updates.setdefault(key, {}).update：合并新字段或新成员。
                    updates.setdefault(key, {}).update(entry)
    # 分支条件：updates 不成立。
    if not updates:
        # 将 0 返回给调用方；本函数到此结束。
        return 0
    # 进入受管理区域：调用 _settings_lock 得到的结果；退出时由上下文管理器收尾。
    with _settings_lock():
        # cache：缓存条目或缓存设置；此处设为 调用 models_cache 得到的结果。
        cache = models_cache()
        # known：已经掌握的映射或集合；此处设为 按 调用 isinstance（从 cache 读取键 'models'，缺失时得到 Non… 选择两个候选值之一。
        known = cache.get("models") if isinstance(cache.get("models"), dict) else {}
        # 遍历 调用 updates.items 得到的结果；逐项处理以保留条目之间的对应关系。
        for slug, entry in updates.items():
            # prev：前值；此处设为 按 调用 isinstance（从 known 读取键 slug，缺失时得到 None, d… 选择两个候选值之一。
            prev = known.get(slug) if isinstance(known.get(slug), dict) else {}
            # 更新 known[slug]，写入 按字段组织的字典。
            known[slug] = {**prev, **entry}
        # _atomic_write_json：执行原子写入写入JSON，传入 由 auth.home() / 'models.json' 计算得到的值, 按字段组织的字典。
        _atomic_write_json(auth.home() / "models.json", {"fetched": time.time(), "catalog_synced": time.time(),
                                                          "models": known,
                                                          "efforts": efforts or cache.get("efforts") or {}})
    # 将 计算长度（updates） 返回给调用方；本函数到此结束。
    return len(updates)


# models_stale：模型stale；封装会话与用户配置中的这一处理环节。
def models_stale() -> bool:
    # 将 由 time.time() - float(models_cache().get('fetched') or 0) 计算得到的值 大于 MODELS_TTL_S 返回给调用方；本函数到此结束。
    return time.time() - float(models_cache().get("fetched") or 0) > MODELS_TTL_S


# context_window：上下文窗口；封装会话与用户配置中的这一处理环节。
# 参数 model：模型标识。
# 参数 cache：缓存条目或缓存设置。
def context_window(model: str, *, cache: dict[str, Any] | None = None) -> int | None:
    # known：已经掌握的映射或集合；此处设为 按 cache 是同一对象 空值 None 选择两个候选值之一。
    known = (models_cache().get("models") or {}) if cache is None else cache
    # cached：缓存读取结果或命中计数，具体结构由右侧来源确定；此处设为 调用 modelmetadata.clean（从 known 读取键 model，缺失时得到 None） 得到的结果。
    cached = modelmetadata.clean(known.get(model))
    # bm：bm；此处设为 调用 base_model（model） 得到的结果。
    bm = base_model(model)
    # 将 从 cached 读取键 文本 'context_window'，缺失时得到 None 或 从 CONTEXT_WINDOWS 读取键 model，缺失时得到 None 或 从 CONTEX…
    # 返回给调用方；本函数到此结束。
    return (cached.get("context_window") or CONTEXT_WINDOWS.get(model)
            or CONTEXT_WINDOWS.get(bm) or CONTEXT_WINDOWS.get(bm.lower())
            or modelmetadata.lookup(model).get("context_window") or modelmetadata.lookup(bm).get("context_window"))


# model_metadata：模型元数据；封装会话与用户配置中的这一处理环节。
# 参数 model：模型标识。
# 参数 cache：缓存条目或缓存设置。
def model_metadata(model: str, *, cache: dict[str, Any] | None = None) -> dict[str, Any]:
    # known：已经掌握的映射或集合；此处设为 按 cache 是同一对象 空值 None 选择两个候选值之一。
    known = (models_cache().get("models") or {}) if cache is None else cache
    # metadata：元数据；此处设为 调用 modelmetadata.lookup（model） 得到的结果 或 调用 modelmetadata.lookup（调用 base_model（…。
    metadata = modelmetadata.lookup(model) or modelmetadata.lookup(base_model(model))
    # metadata.update：合并新字段或新成员。
    metadata.update(modelmetadata.clean(known.get(model)))
    # window：窗口；此处设为 调用 context_window（model） 得到的结果。
    window = context_window(model, cache=known)
    # 分支条件：window。
    if window:
        # 更新 metadata['context_window']，写入 window。
        metadata["context_window"] = window
    # 将 调用 modelmetadata.clean（metadata） 得到的结果 返回给调用方；本函数到此结束。
    return modelmetadata.clean(metadata)


# new_config：新建配置；封装会话与用户配置中的这一处理环节。
# 参数 cwd：命令执行的工作目录。
# 参数 interactive：交互式。
# 参数 overrides：本次调用覆盖默认配置的键值。
def new_config(cwd: Path, *, interactive: bool, overrides: dict[str, Any] | None = None) -> dict[str, Any]:
    """The config.json a session started in *cwd* now would get: the settings, the gateway's route, the overrides."""
    # settings：用户设置；此处设为 调用 load_settings 得到的结果。
    settings = load_settings()
    # gw：当前网关的路由和认证设置；此处设为 从 settings 读取键 文本 'gateway'，缺失时得到 None。
    gw = settings.get("gateway")
    # 更新 gw，采用 按 调用 isinstance（gw, dict） 得到的结果 且 从 gw 读取键 'ap… 选择两个候选值之一。
    gw = gw if isinstance(gw, dict) and gw.get("api_base") else None
    # 分支条件：从 overrides or {} 读取键 文本 'provider'，缺失时得到 None。
    if (overrides or {}).get("provider"):
        # 更新 gw，采用 空值 None。
        gw = None
    # route：路由；此处设为 空值 None。
    route = None
    # 分支条件：gw。
    if gw:
        # model：模型标识；此处设为 转换成文本（从 overrides or {} 读取键 'model'，缺失时得到 None 或 从 se…）。
        model = str((overrides or {}).get("model") or settings.get("model") or DEFAULT_MODEL)
        # 更新 route，采用 按字段组织的字典。
        route = {"model": model, **gateway_route(model, gw)}
    # name：当前名称；此处设为 从 route or {} 读取键 文本 'provider'，缺失时得到 None 或 从 overrides or {} 读取键 文本 'provid…。
    name = ((route or {}).get("provider") or (overrides or {}).get("provider")
            or settings.get("provider") or providers.RESPONSES)
    # prov：当前协议适配器；此处设为 从 providers 读取键 name，缺失时得到 None。
    prov = providers.get(name)
    # config：配置对象；此处设为 按字段组织的字典。
    config: dict[str, Any] = {"provider": name, "model": DEFAULT_MODELS.get(name),
                              "reasoning_effort": DEFAULT_CONFIG["reasoning_effort"], "workdir": str(cwd),
                              "auth": "auto",
                              "api_key_env": None, "retry_budget_s": RETRY_BUDGET_S}
    # 分支条件：prov.api_base。
    if prov.api_base:
        # 更新 config['api_base']，写入 prov.api_base。
        config["api_base"] = prov.api_base
    # same：same；此处设为 转换成真假值（route） 或 settings.get('provider') 或 providers.RESPONSES 等于 name。
    same = bool(route) or (settings.get("provider") or providers.RESPONSES) == name
    # config.update：合并新字段或新成员。
    # 推导式变量 k：从 settings.items() 逐项取得；仅在本推导式中使用。
    # 推导式变量 v：从 settings.items() 逐项取得；仅在本推导式中使用。
    config.update({k: v for k, v in settings.items() if k in USER_SETTINGS and (same or k not in PROVIDER_SETTINGS)})
    # config.update：合并新字段或新成员。
    config.update(route or {})
    # 分支条件：interactive。
    if interactive:
        # config.update：合并新字段或新成员。
        config.update(max_turns=None, reasoning_summary="auto")   # no turn cap: the person can interrupt any time
        # Someone is watching: tell them what is happening unless they said no. Headless runs keep the runtime's off.
        # config.setdefault：执行setdefault，传入 文本 'progress_updates', 真值 True。
        config.setdefault("progress_updates", True)
    # 更新 config['gateway']，写入 gw。
    config["gateway"] = gw
    # 更新 config['connection_id']，写入 从 settings 读取键 文本 'active_connection'，缺失时得到 None 或 文本 'current'。
    config["connection_id"] = settings.get("active_connection") or "current"
    # 更新 config['model_defaults']，写入 遍历并筛选后生成 (overrides or {}).get(k, config.get(k))。
    # 推导式变量 k：从 ('reasoning_effort', 'context_window', 'max_output_tok… 逐项取得；仅在本推导式中使用。
    config["model_defaults"] = {k: (overrides or {}).get(k, config.get(k)) for k in
                                ("reasoning_effort", "context_window", "max_output_tokens", "image_max_bytes",
                                 "request_extra", "service_tier")}
    # 更新 model，采用 转换成文本（从 overrides or {} 读取键 'model'，缺失时得到 None 或 从 co…）。
    model = str((overrides or {}).get("model") or config.get("model") or "")
    # config.update：合并新字段或新成员。
    config.update(model_changes(config, model))
    # config.update：合并新字段或新成员。
    config.update(overrides or {})
    # config.setdefault：执行setdefault，传入 文本 'context_window', 按 从 config 读取键 文本 'model'，缺失时得到 None 选择两个候选…。
    config.setdefault("context_window", context_window(str(config["model"])) if config.get("model") else None)
    # 更新 config['reasoning_effort']，写入 调用 fit_effort（从 config 读取键 文本 'reasoning_effort'，缺失时得到 None, …） …。
    config["reasoning_effort"] = fit_effort(config.get("reasoning_effort"), model_efforts(config))
    # Last, once the address is settled: the provider's own key only goes to the provider's own address.
    # 更新 config['api_key_env']，写入 调用 providers.key_env（config, 从 providers 读取键 从 config 读取键 'provi…。
    config["api_key_env"] = providers.key_env(config, providers.get(config.get("provider")))
    # 将 config 返回给调用方；本函数到此结束。
    return config


# create：创建会话目录和初始运行文件，使执行器能够仅凭目录恢复任务。
# 参数 cwd：命令执行的工作目录。
# 参数 interactive：交互式。
# 参数 overrides：本次调用覆盖默认配置的键值。
# 参数 project：当前项目。
# 参数 worktree：工作树。
# 参数 web：web。
def create(cwd: Path | None, *, interactive: bool, overrides: dict[str, Any] | None = None,
           project: bool = True, worktree: dict[str, Any] | None = None, web: bool = False) -> Path:
    # sid：会话编号；此处设为 由 time.strftime('%Y%m%d-%H%M%S') + '-' + uuid.uuid4().hex[:6] 计算得到的值。
    sid = time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
    # d：当前目录或记录；此处设为 由 sessions_dir() / sid 计算得到的值。
    d = sessions_dir() / sid
    # d.mkdir：创建所需目录。
    d.mkdir(parents=True)
    # 分支条件：cwd 是同一对象 空值 None。
    if cwd is None:
        # 更新 project，采用 假值 False。
        project = False
        # Outside the session: trashing its conversation must not remove files a branch still works on.
        # 更新 cwd，采用 解析实际路径：auth.home() / 'workspaces' / sid。
        cwd = (auth.home() / "workspaces" / sid).resolve()
        # cwd.mkdir：创建所需目录。
        cwd.mkdir(parents=True)
    # prompt：系统提示词或输入提示；此处设为 读取 UTF-8 等指定编码的文本：PROMPT。
    prompt = PROMPT.read_text(encoding="utf-8")
    # 更新 prompt：prompt += DISPLAY_NOTE if web else ''；在原有值上应用本次变化。
    prompt += DISPLAY_NOTE if web else ""
    # (d / 'prompt.md').write_text：将文本保存到磁盘。
    (d / "prompt.md").write_text(prompt + (INTERACTIVE_NOTE if interactive else ""), encoding="utf-8")
    # config：配置对象；此处设为 调用 new_config（cwd） 得到的结果。
    config = new_config(cwd, interactive=interactive, overrides=overrides)
    # Decided once, when the session starts: a folder the person has not said they trust keeps its AGENTS.md and
    # project skills out of the context, wherever the session was started from.
    # a worktree of a project (its own branch and folder) is trusted as the project's main folder is
    # trusted_in：可信内部；此处设为 按 worktree 选择两个候选值之一。
    trusted_in = Path(worktree["project"]) if worktree else cwd
    # config.setdefault：执行setdefault，传入 文本 'project_instructions', 按 project 选择两个候选值之一。
    config.setdefault("project_instructions", trust(trusted_in) is True if project else False)
    # 分支条件：project 不成立。
    if not project:
        # config.update：合并新字段或新成员。
        config.update(workdir=str(cwd), project_instructions=False)
    # (d / 'config.json').write_text：将文本保存到磁盘。
    (d / "config.json").write_text(json.dumps(config, indent=1) + "\n", encoding="utf-8")
    # info：当前对象的说明信息；此处设为 按字段组织的字典。
    info = {"id": sid, "cwd": str(cwd), "project": str(cwd) if project else None,
            "created": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "interactive": interactive}
    # 分支条件：worktree 且 project。
    if worktree and project:
        # info.update：合并新字段或新成员。
        # 推导式变量 k：从 ('branch', 'base') 逐项取得；仅在本推导式中使用。
        info.update(project=str(worktree["project"]), worktree={k: str(worktree.get(k) or "")
                                                                 for k in ("branch", "base")})
    # (d / 'session.json').write_text：将文本保存到磁盘。
    (d / "session.json").write_text(json.dumps(info, indent=1) + "\n", encoding="utf-8")
    # 将 d 返回给调用方；本函数到此结束。
    return d


# project_path：项目路径；封装会话与用户配置中的这一处理环节。
# 参数 info：当前对象的说明信息。
def project_path(info: dict[str, Any]) -> str | None:
    """The selected folder, not the working directory; older sessions were always started in a project."""
    # 将 从 info 读取键 文本 'project'，缺失时用 从 info 读取键 文本 'cwd'，缺失时得到 None 返回给调用方；本函数到此结束。
    return info.get("project", info.get("cwd"))


# info：信息；封装会话与用户配置中的这一处理环节。
# 参数 d：当前目录或记录。
def info(d: Path) -> dict[str, Any]:
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # data：本次读写的数据；此处设为 解析 JSON 文本：json（读取 UTF-8 等指定编码的文本：d / 'session.json'）。
        data = json.loads((d / "session.json").read_text(encoding="utf-8"))
    # 捕获 (FileNotFoundError, ValueError)，在此执行对应的处理策略。
    except (FileNotFoundError, ValueError):
        # 将 空字典 返回给调用方；本函数到此结束。
        return {}
    # 分支条件：调用 isinstance（data, dict） 得到的结果 不成立。
    if not isinstance(data, dict):
        # 将 空字典 返回给调用方；本函数到此结束。
        return {}
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # meta：会话统计与状态元数据；此处设为 解析 JSON 文本：json（读取 UTF-8 等指定编码的文本：d / '.state' / 'meta.json'）。
        meta = json.loads((d / ".state" / "meta.json").read_text(encoding="utf-8"))
    # 捕获 (FileNotFoundError, ValueError)，在此执行对应的处理策略。
    except (FileNotFoundError, ValueError):
        # 更新 meta，采用 空字典。
        meta = {}
    # 分支条件：调用 isinstance（meta, dict） 得到的结果 不成立。
    if not isinstance(meta, dict):
        # 更新 meta，采用 空字典。
        meta = {}
    # 更新 data['turns']，写入 从 meta 读取键 文本 'turn'，缺失时用 0。
    data["turns"] = meta.get("turn", 0)
    # 更新 data['updated']，写入 按 meta 选择两个候选值之一。
    data["updated"] = (d / ".state" / "meta.json").stat().st_mtime if meta else (d / "session.json").stat().st_mtime
    # when the person last sent a message: what lists are ordered by, so a session does not move while it works
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # records：持久记录集合；此处设为 解析 JSON 文本：json（读取 UTF-8 等指定编码的文本：d / 'messages.json'）。
        records = json.loads((d / "messages.json").read_text(encoding="utf-8"))
        # 更新 data['asked']，写入 按 records 选择两个候选值之一。
        data["asked"] = float(records[-1]["time"]) if records else 0.0
        # 更新 data['has_messages']，写入 转换成真假值（records）。
        data["has_messages"] = bool(records)
    # 捕获 (FileNotFoundError, ValueError, KeyError, TypeError, IndexErr…，在此执行对应的处理策略。
    except (FileNotFoundError, ValueError, KeyError, TypeError, IndexError):
        # 更新 (data['asked'], data['has_messages'])，写入 包含 2 项的元组。
        data["asked"], data["has_messages"] = 0.0, False
    # 更新 data['asked']，写入 data 中 文本 'asked' 对应的部分 或 data 中 文本 'updated' 对应的部分。
    data["asked"] = data["asked"] or data["updated"]
    # 更新 data['title']，写入 从 data 读取键 文本 'title'，缺失时得到 None 或 调用 first_user_text（d） 得到的结果。
    data["title"] = data.get("title") or first_user_text(d)
    # 更新 data['path']，写入 d。
    data["path"] = d
    # 更新 data['meta']，写入 meta。
    data["meta"] = meta
    # 将 data 返回给调用方；本函数到此结束。
    return data


# _transcript_items：模型历史条目；封装会话与用户配置中的这一处理环节。
# 参数 d：当前目录或记录。
def _transcript_items(d: Path) -> list[dict[str, Any]]:
    """Read transcript.json whether wrapped in {"items": [...]} or edited as a bare list."""
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # data：本次读写的数据；此处设为 解析 JSON 文本：json（读取 UTF-8 等指定编码的文本：d / 'transcript.json'）。
        data = json.loads((d / "transcript.json").read_text(encoding="utf-8"))
    # 捕获 (FileNotFoundError, ValueError, OSError)，在此执行对应的处理策略。
    except (FileNotFoundError, ValueError, OSError):
        # 将 空列表 返回给调用方；本函数到此结束。
        return []
    # items：待处理条目列表；此处设为 按 调用 isinstance（data, dict） 得到的结果 选择两个候选值之一。
    items = data.get("items") if isinstance(data, dict) else data
    # 分支条件：调用 isinstance（items, list） 得到的结果 不成立。
    if not isinstance(items, list):
        # 将 空列表 返回给调用方；本函数到此结束。
        return []
    # 将 遍历并筛选后生成 it 返回给调用方；本函数到此结束。
    # 推导式变量 it：从 items 逐项取得；仅在本推导式中使用。
    return [it for it in items if isinstance(it, dict)]


# first_user_text：首次用户文本；封装会话与用户配置中的这一处理环节。
# 参数 d：当前目录或记录。
def first_user_text(d: Path) -> str:
    """The person's first words in the session, without the context block that precedes them."""
    # 遍历 调用 _transcript_items（d） 得到的结果；逐项处理以保留条目之间的对应关系。
    # 循环变量 it：当前条目或迭代器。
    for it in _transcript_items(d):
        # 分支条件：从 it 读取键 文本 'role'，缺失时得到 None 等于 文本 'user'。
        if it.get("role") == "user":
            # content：消息或文件内容；此处设为 从 it 读取键 文本 'content'，缺失时得到 None 或 空列表。
            content = it.get("content") or []
            # Chat Completions keeps a message without images as a bare string, the other APIs as a list of parts
            # 分支条件：调用 isinstance（content, str） 得到的结果。
            if isinstance(content, str):
                # text：当前文本；此处设为 content。
                text = content
            # 分支条件：调用 isinstance（content, list） 得到的结果。
            elif isinstance(content, list):
                # 更新 text，采用 拼接片段：''（遍历并筛选后生成 c['text']）。
                # 推导式变量 c：从 content 逐项取得；仅在本推导式中使用。
                text = "".join(c["text"] for c in content if isinstance(c, dict) and isinstance(c.get("text"), str))
            else:
                # 更新 text，采用 文本 ''。
                text = ""
            # 更新 text，采用 移除首尾指定字符：text.rsplit('</context>', 1)[-1]。
            text = text.rsplit("</context>", 1)[-1].strip()
            # 将 按 text 选择两个候选值之一 返回给调用方；本函数到此结束。
            return clip_title(text.splitlines()[0]) if text else ""
    # 将 文本 '' 返回给调用方；本函数到此结束。
    return ""


# clip_title：截断标题；封装会话与用户配置中的这一处理环节。
# 参数 line：当前一行文本。
# 参数 limit：本次操作上限。
def clip_title(line: str, limit: int = 80) -> str:
    """A first line too long to be a title, ended at a word with an ellipsis: cut mid-word, it reads as a fault."""
    # 分支条件：计算长度（line） 不大于 limit。
    if len(line) <= limit:
        # 将 line 返回给调用方；本函数到此结束。
        return line
    # cut：截断或切分位置；此处设为 line 中 :limit - 1 对应的部分。
    cut = line[:limit - 1]
    # space：space；此处设为 调用 cut.rfind（文本 ' '） 得到的结果。
    space = cut.rfind(" ")
    # 分支条件：space 大于 由 limit // 2 计算得到的值。
    if space > limit // 2:                            # text without spaces (Chinese, a path) is cut where it is
        # 更新 cut，采用 cut 中 :space 对应的部分。
        cut = cut[:space]
    # 将 由 cut.rstrip(' ,;:-') + '…' 计算得到的值 返回给调用方；本函数到此结束。
    return cut.rstrip(" ,;:-") + "…"


# all_sessions：全部会话；封装会话与用户配置中的这一处理环节。
def all_sessions() -> list[dict[str, Any]]:
    """Every session the person has sent a message in, or that has run a model call; the one they wrote to last
    first."""
    # root：根目录或入口节点；此处设为 调用 sessions_dir 得到的结果。
    root = sessions_dir()
    # 分支条件：调用 root.is_dir 得到的结果 不成立。
    if not root.is_dir():
        # 将 空列表 返回给调用方；本函数到此结束。
        return []
    # found：查询或匹配结果；此处设为 遍历并筛选后生成 info(d)。
    # 推导式变量 d：从 root.iterdir() 逐项取得；仅在本推导式中使用。
    found = [info(d) for d in root.iterdir() if d.is_dir() and (d / "session.json").exists()]
    # 将 排序后生成新列表（遍历并筛选后生成 s） 返回给调用方；本函数到此结束。
    # 推导式变量 s：从 found 逐项取得；仅在本推导式中使用。
    # 回调参数 s：当前字符串或状态对象；调用匿名函数时才传入。
    return sorted((s for s in found if s.get("turns") or s.get("has_messages")), key=lambda s: s["asked"],
                  reverse=True)


# find：查找；封装会话与用户配置中的这一处理环节。
# 参数 prefix：前缀。
def find(prefix: str) -> Path | None:
    # root：根目录或入口节点；此处设为 调用 sessions_dir 得到的结果。
    root = sessions_dir()
    # matches：匹配集合；此处设为 按 调用 root.is_dir 得到的结果 选择两个候选值之一。
    # 推导式变量 d：从 root.iterdir() 逐项取得；仅在本推导式中使用。
    matches = [d for d in root.iterdir() if d.is_dir() and d.name.startswith(prefix)] if root.is_dir() else []
    # 将 按 计算长度（matches） 等于 1 选择两个候选值之一 返回给调用方；本函数到此结束。
    return matches[0] if len(matches) == 1 else None


# fork：从已有历史建立新的会话分支，保留原会话以便继续查看或恢复。
# 参数 d：当前目录或记录。
# 参数 items：待处理条目列表。
# 参数 messages：消息列表。
# 参数 rewind_users：rewindusers。
def fork(d: Path, items: list[dict[str, Any]] | None = None, messages: list[dict[str, Any]] | None = None,
         rewind_users: int | None = None) -> Path:
    """A new session in *d*'s folder holding its conversation: the transcript (or *items*, the part of it kept),
    the journal it is shown from (with a rewind of every message from number *rewind_users* on), the message
    records (or *messages*), the images and the file snapshots; titled "… (branch)". *d* is left as it is, and so
    are the files in the folder: both sessions work on them. (/fork in the terminal, `--resume ID --fork`.)"""
    # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
    import shutil

    from freehand.runtime.agent import Agent
    # 分支条件：items 是同一对象 空值 None。
    if items is None:
        # 更新 items，采用 调用 _transcript_items（d） 得到的结果。
        items = _transcript_items(d)
    # src：来源；此处设为 调用 info（d） 得到的结果。
    src = info(d)
    # new：新值或新状态；此处设为 调用 create（构造路径对象（src.get('cwd') 或 Path.cwd()）） 得到的结果。
    new = create(Path(src.get("cwd") or Path.cwd()), interactive=bool(src.get("interactive", True)),
                 project=project_path(src) is not None)
    # 遍历 包含 3 项的元组；逐项处理以保留条目之间的对应关系。
    # 循环变量 name：当前名称。
    for name in ("config.json", "prompt.md", "snapshots.json"):
        # 分支条件：检查路径是否存在：d / name。
        if (d / name).exists():
            # shutil.copy2：执行copy2，传入 由 d / name 计算得到的值, 由 new / name 计算得到的值。
            shutil.copy2(d / name, new / name)
    # 遍历 包含 3 项的元组；逐项处理以保留条目之间的对应关系。
    for name in ("images", imagefiles.DIRECTORY, "snapshots.git"):
        # 分支条件：调用 (d / name).is_dir 得到的结果。
        if (d / name).is_dir():
            # shutil.copytree：执行copytree，传入 由 d / name 计算得到的值, 由 new / name 计算得到的值。
            shutil.copytree(d / name, new / name)
    # (new / 'log').mkdir：创建所需目录。
    (new / "log").mkdir(exist_ok=True)
    # 分支条件：检查路径是否存在：d / 'log' / 'journal.jsonl'。
    if (d / "log" / "journal.jsonl").exists():
        # shutil.copy2：执行copy2，传入 由 d / 'log' / 'journal.jsonl' 计算得到的值, 由 new / 'log' / 'journal.j…。
        shutil.copy2(d / "log" / "journal.jsonl", new / "log" / "journal.jsonl")
    # meta：会话统计与状态元数据；此处设为 空字典。
    meta = {}
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # 更新 meta，采用 解析 JSON 文本：json（读取 UTF-8 等指定编码的文本：d / '.state' / 'meta.json'）。
        meta = json.loads((d / ".state" / "meta.json").read_text(encoding="utf-8"))
    # 捕获 (FileNotFoundError, ValueError)，在此执行对应的处理策略。
    except (FileNotFoundError, ValueError):
        # 此分支不追加操作；是否继续或结束由外层流程决定。
        pass
    # 分支条件：rewind_users 不是同一对象 空值 None。
    if rewind_users is not None:                    # what came after, taken back as a rewind takes it back
        # 进入受管理区域：调用 open（由 new / 'log' / 'journal.jsonl' 计算得到的值, 文本 'a'） 得到的结果；退出时由上下文管理器收尾。
        # 区域变量 f：当前文件句柄或回调。
        with open(new / "log" / "journal.jsonl", "a", encoding="utf-8") as f:
            # f.write：把内容写到目标流。
            f.write(json.dumps({"ts": round(time.time(), 3), "turn": meta.get("turn", 0), "kind": "rewind",
                                "users": rewind_users}) + "\n")
    # 分支条件：messages 是同一对象 空值 None。
    if messages is None:
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # 更新 messages，采用 解析 JSON 文本：json（读取 UTF-8 等指定编码的文本：d / 'messages.json'）。
            messages = json.loads((d / "messages.json").read_text(encoding="utf-8"))
        # 捕获 (FileNotFoundError, ValueError)，在此执行对应的处理策略。
        except (FileNotFoundError, ValueError):
            # 更新 messages，采用 空列表。
            messages = []
    # _atomic_write_json：执行原子写入写入JSON，传入 由 new / 'messages.json' 计算得到的值, messages。
    _atomic_write_json(new / "messages.json", messages)
    # (new / '.state').mkdir：创建所需目录。
    (new / ".state").mkdir(exist_ok=True)
    # 更新 meta，采用 按字段组织的字典。
    meta = {**meta, "status": "idle", "finish_summary": None}
    # _atomic_write_json：执行原子写入写入JSON，传入 由 new / '.state' / 'meta.json' 计算得到的值, meta。
    _atomic_write_json(new / ".state" / "meta.json", meta)
    # copy：复制；此处设为 调用 Agent（new） 得到的结果。
    copy = Agent(new)                               # writes the transcript with its hash and last good copy
    # 更新 copy.log_to_stderr，写入 假值 False。
    copy.log_to_stderr = False
    # copy.start：启动后台操作。
    copy.start()
    # 更新 copy.items，写入 构造列表（items）。
    copy.items = list(items)
    # copy.save_transcript：把下一次模型要使用的历史持久化。
    copy.save_transcript()
    # copy.save_meta：保存计数和状态，供恢复会话读取。
    copy.save_meta()
    # title：界面标题；此处设为 从 src 读取键 文本 'title'，缺失时得到 None 或 文本 'Untitled'。
    title = src.get("title") or "Untitled"
    # set_title：执行设置标题，传入 new, 按 调用 title.endswith（文本 '(branch)'） 得到的结果 选择两个候选值之一。
    set_title(new, title if title.endswith("(branch)") else f"{title} (branch)")
    # 将 new 返回给调用方；本函数到此结束。
    return new


# trash：移入回收站；封装会话与用户配置中的这一处理环节。
# 参数 d：当前目录或记录。
def trash(d: Path) -> Path:
    """Take a session out of every list by moving it to trash/ under Freehand's home (as the web's delete does):
    not deleted, so a mistake can be undone by moving it back. Refused while a turn runs in it elsewhere."""
    # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
    import fcntl
    # Taken even when no turn has made the lock file yet (a branch that never ran), and held until the folder has
    # moved: a turn starting meanwhile in another Freehand is refused instead of writing into it.
    # (d / '.state').mkdir：创建所需目录。
    (d / ".state").mkdir(exist_ok=True)
    # 进入受管理区域：调用 open（由 d / '.state' / 'session.lock' 计算得到的值, 文本 'a+'） 得到的结果；退出时由上下文管理器收尾。
    # 区域变量 f：当前文件句柄或回调。
    with open(d / ".state" / "session.lock", "a+") as f:
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # fcntl.flock：执行flock，传入 f, 由 fcntl.LOCK_EX | fcntl.LOCK_NB 计算得到的值。
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        # 捕获 BlockingIOError，在此执行对应的处理策略。
        except BlockingIOError:
            # 抛出 调用 RuntimeError（文本 'the model is working in that session i…） 得到的结果，让上层按错误路径处理。
            raise RuntimeError("the model is working in that session in another Freehand; stop it there "
                               "first") from None
        # 将 调用 _move_to_trash（d） 得到的结果 返回给调用方；本函数到此结束。
        return _move_to_trash(d)


# _move_to_trash：move转为移入回收站；封装会话与用户配置中的这一处理环节。
# 参数 d：当前目录或记录。
def _move_to_trash(d: Path) -> Path:
    # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
    import shutil
    # target：目标位置或对象；此处设为 由 auth.home() / 'trash' / d.name 计算得到的值。
    target = auth.home() / "trash" / d.name
    # target.parent.mkdir：创建所需目录。
    target.parent.mkdir(parents=True, exist_ok=True)
    # 分支条件：检查路径是否存在：target。
    if target.exists():
        # 更新 target，采用 调用 target.with_name（按变量插值得到的文本） 得到的结果。
        target = target.with_name(f"{d.name}-{int(time.time())}")
    # Write the timestamp before the session becomes visible to gc.
    # (d / TRASHED_AT).touch：执行touch，传入 。
    (d / TRASHED_AT).touch()
    # shutil.move：执行move，传入 转换成文本（d）, 转换成文本（target）。
    shutil.move(str(d), str(target))
    # 将 target 返回给调用方；本函数到此结束。
    return target


# set_title：设置标题；封装会话与用户配置中的这一处理环节。
# 参数 d：当前目录或记录。
# 参数 title：界面标题。
def set_title(d: Path, title: str) -> None:
    # path：文件或资源路径；此处设为 由 d / 'session.json' 计算得到的值。
    path = d / "session.json"
    # data：本次读写的数据；此处设为 解析 JSON 文本：json（读取 UTF-8 等指定编码的文本：path）。
    data = json.loads(path.read_text(encoding="utf-8"))
    # 更新 data['title']，写入 title。
    data["title"] = title
    # _atomic_write_json：执行原子写入写入JSON，传入 path, data。
    _atomic_write_json(path, data)


# TITLE_PROMPT：标题提示常量，集中定义以保持各处使用一致；此处设为 文本 'You name conversations. Given the star…。
TITLE_PROMPT = ("You name conversations. Given the start of one, reply with a title for it and nothing else: at most "
                "six words, in the language the person writes in, without quotes, Markdown or a full stop. Do not "
                "call a tool.")


# auto_titles：autotitles；封装会话与用户配置中的这一处理环节。
def auto_titles() -> bool:
    # 将 从 load_settings() 读取键 文本 'session_titles'，缺失时用 文本 'auto' 不等于 文本 'off' 返回给调用方；本函数到此结束。
    return load_settings().get("session_titles", "auto") != "off"


# auto_title：auto标题；封装会话与用户配置中的这一处理环节。
# 参数 d：当前目录或记录。
def auto_title(d: Path) -> str | None:
    """Name a session after its first exchange, with one small call to its own model, and keep the name. Nothing is
    done when the person named it already, or when the call fails: the first line of their message stays the name.
    The model of the session never sees this call, and its tokens are not in the session's cost."""
    # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
    import tempfile

    from freehand import export
    from freehand.runtime.agent import Agent
    # 分支条件：调用 json.loads((d / 'session.json').read_text(encoding='utf-8')).…（文本 'title'） 得到的结果。
    if json.loads((d / "session.json").read_text(encoding="utf-8")).get("title"):
        # 将 空值 None 返回给调用方；本函数到此结束。
        return None
    # entries：记录列表；此处设为 构造列表（调用 export.timeline（d） 得到的结果）。
    entries = list(export.timeline(d))
    # asked：用户请求；此处设为 调用 next((e['text'] for e in entries if e['kind'] == 'user' and (… 得到的结果。
    # 推导式变量 e：从 entries 逐项取得；仅在本推导式中使用。
    asked = next((e["text"] for e in entries if e["kind"] == "user" and not e.get("queued")), "").strip()
    # said：已输出；此处设为 调用 next((e['text'] for e in entries if e['kind'] == 'assistant')… 得到的结果。
    # 推导式变量 e：从 entries 逐项取得；仅在本推导式中使用。
    said = next((e["text"] for e in entries if e["kind"] == "assistant"), "").strip()
    # 分支条件：asked 不成立。
    if not asked:
        # 将 空值 None 返回给调用方；本函数到此结束。
        return None
    # cfg：运行配置；此处设为 解析 JSON 文本：json（读取 UTF-8 等指定编码的文本：d / 'config.json'）。
    cfg = json.loads((d / "config.json").read_text(encoding="utf-8"))
    # 进入受管理区域：调用 tempfile.TemporaryDirectory 得到的结果；退出时由上下文管理器收尾。
    # 区域变量 td：临时目录。
    with tempfile.TemporaryDirectory(prefix="freehand-title-") as td:
        # h：会话根目录或当前句柄；此处设为 由 Path(td) / 'title' 计算得到的值。
        h = Path(td) / "title"
        # h.mkdir：创建所需目录。
        h.mkdir()
        # cfg.update：合并新字段或新成员。
        cfg.update({"workdir": td, "reasoning_effort": "low", "max_turns": 1, "status_line": False,
                    "progress_updates": False})
        # (h / 'config.json').write_text：将文本保存到磁盘。
        (h / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
        # (h / 'prompt.md').write_text：将文本保存到磁盘。
        (h / "prompt.md").write_text(TITLE_PROMPT, encoding="utf-8")
        # agent：当前 Agent 实例；此处设为 调用 Agent（h） 得到的结果。
        agent = Agent(h)
        # 更新 agent.log_to_stderr，写入 假值 False。
        agent.log_to_stderr = False
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # agent.start：启动后台操作。
            agent.start()
            # text：当前文本；此处设为 由 f'The person wrote:\n{asked[:2000]}' + (f'\n\nThe reply began… 计算得到的值。
            text = f"The person wrote:\n{asked[:2000]}" + (f"\n\nThe reply began:\n{said[:1000]}" if said else "")
            # 更新 agent.items，写入 包含 1 项的列表。
            agent.items = [agent.provider.user([{"type": "input_text", "text": text}])]
            # _：内部辅助操作；此处设为 调用 agent.provider.digest（调用 agent.call_model 得到的结果, 假值 False） 得到的结果。
            # calls：本次工具调用集合；此处设为 调用 agent.provider.digest（调用 agent.call_model 得到的结果, 假值 False） 得到的结果。
            # reply：模型回复或服务响应；此处设为 调用 agent.provider.digest（调用 agent.call_model 得到的结果, 假值 False） 得到的结果。
            _, calls, reply = agent.provider.digest(agent.call_model(), False)
        # 捕获 Exception，在此执行对应的处理策略。
        except Exception:  # noqa: BLE001  -- a name is a nicety: any failure leaves the session as it was
            # 将 空值 None 返回给调用方；本函数到此结束。
            return None
    # title：界面标题；此处设为 调用 clean_title（reply） 得到的结果。
    title = clean_title(reply)
    # 分支条件：title 不成立 或 calls 或 调用 json.loads((d / 'session.json').read_text(encoding='utf-8')).…（文本 'title'） 得…。
    if not title or calls or json.loads((d / "session.json").read_text(encoding="utf-8")).get("title"):
        # 将 空值 None 返回给调用方；本函数到此结束。
        return None                                   # named by the person meanwhile: theirs stays
    # set_title：执行设置标题，传入 d, title。
    set_title(d, title)
    # 将 title 返回给调用方；本函数到此结束。
    return title


# clean_title：清理标题；封装会话与用户配置中的这一处理环节。
# 参数 reply：模型回复或服务响应。
def clean_title(reply: str) -> str:
    # line：当前一行文本；此处设为 调用 next（遍历并筛选后生成 x, 文本 ''） 得到的结果。
    # 推导式变量 x：从 (reply or '').strip().splitlines() 逐项取得；仅在本推导式中使用。
    line = next((x for x in (reply or "").strip().splitlines() if x.strip()), "")
    # 遍历 生成整数遍历范围（2）；逐项处理以保留条目之间的对应关系。
    # 循环变量 _：内部辅助操作。
    for _ in range(2):                                # **Title: "x"**: the wrapping, the label, the wrapping again
        # 更新 line，采用 移除首尾指定字符：line.strip().lstrip('#').strip().strip('*_`"\'“”‘’「」『』')。
        line = line.strip().lstrip("#").strip().strip("*_`\"'“”‘’「」『』").strip()
        # 更新 line，采用 调用 re.sub（文本 '^(title|标题)\\s*[:：]\\s*', 文本 ''） 得到的结果。
        line = re.sub(r"^(title|标题)\s*[:：]\s*", "", line, flags=re.I)
    # 将 移除首尾指定字符：line.rstrip('.。!！') 中 :80 对应的部分 返回给调用方；本函数到此结束。
    return line.rstrip(".。!！").strip()[:80]


# export_markdown：exportMarkdown；封装会话与用户配置中的这一处理环节。
# 参数 d：当前目录或记录。
# 参数 max_output_lines：最大输出行。
def export_markdown(d: Path, max_output_lines: int = 60) -> str:
    """The whole session as Markdown, from its journal: every message, command, output, patch and context edit,
    including what the model later removed from its own context."""
    # s：当前字符串或状态对象；此处设为 调用 info（d） 得到的结果。
    s = info(d)
    # meta：会话统计与状态元数据；此处设为 从 s 读取键 文本 'meta'，缺失时得到 None 或 空字典。
    meta = s.get("meta") or {}
    # cfg：运行配置；此处设为 空字典。
    cfg: dict[str, Any] = {}
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # 更新 cfg，采用 解析 JSON 文本：json（读取 UTF-8 等指定编码的文本：d / 'config.json'）。
        cfg = json.loads((d / "config.json").read_text(encoding="utf-8"))
    # 捕获 (FileNotFoundError, ValueError)，在此执行对应的处理策略。
    except (FileNotFoundError, ValueError):
        # 此分支不追加操作；是否继续或结束由外层流程决定。
        pass
    # out：逐步构建的输出；此处设为 包含 4 项的列表。
    out = [f"# {s.get('title') or d.name}", "",
           f"Freehand session `{d.name}` · {s.get('cwd')} · {cfg.get('provider', 'openai-responses')} "
           f"{cfg.get('model')} · started {s.get('created')}", ""]
    # fence：fence；此处设为 文本 '````'。
    fence = "````"
    # open_console：打开console；此处设为 假值 False。
    open_console = False
    # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
    from freehand import export
    # known：已经掌握的映射或集合；此处设为 调用 export._known_calls（d） 得到的结果。
    known = export._known_calls(d)
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # lines：文本行集合；此处设为 调用 (d / 'log' / 'journal.jsonl').read_text(encoding='utf-8').spl… 得到的结果。
        lines = (d / "log" / "journal.jsonl").read_text(encoding="utf-8").splitlines()
    # 捕获 FileNotFoundError，在此执行对应的处理策略。
    except FileNotFoundError:
        # 更新 lines，采用 空列表。
        lines = []
    # 遍历 lines；逐项处理以保留条目之间的对应关系。
    # 循环变量 raw：尚未解析或规范化的原始输入。
    for raw in lines:
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # ev：当前事件；此处设为 解析 JSON 文本：json（raw）。
            ev = json.loads(raw)
        # 捕获 ValueError，在此执行对应的处理策略。
        except ValueError:
            # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
            continue
        # kind：条目或事件类型；此处设为 从 ev 读取键 文本 'kind'，缺失时得到 None。
        kind = ev.get("kind")
        # 分支条件：open_console 且 kind 属于 包含 5 项的元组。
        if open_console and kind in ("user", "assistant", "tool_call", "transcript_edit", "interrupt"):
            # 更新 out：out += [fence, '']；在原有值上应用本次变化。
            out += [fence, ""]
            # 更新 open_console，采用 假值 False。
            open_console = False
        # 分支条件：kind 等于 文本 'user' 且 从 ev 读取键 'context_only'，缺失时得到 None 不成立。
        if kind == "user" and not ev.get("context_only"):
            # text：当前文本；此处设为 调用 export.user_text（转换成文本（从 ev 读取键 'text'，缺失时用 ''）） 得到的结果。
            text = export.user_text(str(ev.get("text", "")))
            # 更新 out：out += ['## You' + (' (queued while the model worked)' if ev.…；在原有值上应用本次变化。
            out += ["## You" + (" (queued while the model worked)" if ev.get("queued") else ""), "", text, ""]
        # 分支条件：kind 等于 文本 'user'。
        elif kind == "user":
            # 更新 out：out += ['## You (shared)', '', f'{fence}text', str(ev.get('te…；在原有值上应用本次变化。
            out += ["## You (shared)", "", f"{fence}text", str(ev.get("text", "")), fence, ""]
        # 分支条件：kind 等于 文本 'assistant' 且 从 ev 读取键 文本 'text'，缺失时得到 None。
        elif kind == "assistant" and ev.get("text"):
            # 更新 out：out += ['## Model', '', str(ev['text']), '']；在原有值上应用本次变化。
            out += ["## Model", "", str(ev["text"]), ""]
        # 分支条件：kind 等于 文本 'tool_call'。
        elif kind == "tool_call":
            # args：解析后的参数；此处设为 调用 export._args（转换成文本（ev.get('args') 或 ''）, known） 得到的结果。
            args = export._args(str(ev.get("args") or ""), known)
            # 分支条件：从 ev 读取键 文本 'tool'，缺失时得到 None 等于 文本 'bash'。
            if ev.get("tool") == "bash":
                # 更新 out：out += [f'{fence}console', f"$ {args.get('command', '')}"]；在原有值上应用本次变化。
                out += [f"{fence}console", f"$ {args.get('command', '')}"]
                # 更新 open_console，采用 真值 True。
                open_console = True
            # 分支条件：从 ev 读取键 文本 'tool'，缺失时得到 None 等于 文本 'apply_patch'。
            elif ev.get("tool") == "apply_patch":
                # 更新 out：out += [f'{fence}diff', str(args.get('patch', '')).strip(), f…；在原有值上应用本次变化。
                out += [f"{fence}diff", str(args.get("patch", "")).strip(), fence, ""]
            # 分支条件：从 ev 读取键 文本 'tool'，缺失时得到 None 等于 文本 'finish'。
            elif ev.get("tool") == "finish":
                # 更新 out：out += [f"**Finished:** {args.get('summary', '')}", '']；在原有值上应用本次变化。
                out += [f"**Finished:** {args.get('summary', '')}", ""]
            else:
                # 更新 out：out += [f"`{ev.get('tool')}` {json.dumps(args)}", '']；在原有值上应用本次变化。
                out += [f"`{ev.get('tool')}` {json.dumps(args)}", ""]
        # 分支条件：kind 等于 文本 'tool_result' 且 从 ev 读取键 'tool'，缺失时得到 None 等于 文本 'bash'。
        elif kind == "tool_result" and ev.get("tool") == "bash":
            # 分支条件：open_console 不成立。
            if not open_console:
                # 更新 out：out += [f'{fence}console']；在原有值上应用本次变化。
                out += [f"{fence}console"]
            # 更新 text，采用 文本 ''。
            text = ""
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # 更新 text，采用 调用 Path(str(ev.get('output'))).read_text(encoding='utf-8', error…（文本 '\n', 1） 得…。
                text = Path(str(ev.get("output"))).read_text(encoding="utf-8", errors="replace").split("\n", 1)[-1]
            # 捕获 (OSError, ValueError)，在此执行对应的处理策略。
            except (OSError, ValueError):
                # 此分支不追加操作；是否继续或结束由外层流程决定。
                pass
            # body：请求、响应或文档正文；此处设为 按换行拆分文本：text.rstrip('\n')。
            body = text.rstrip("\n").splitlines()
            # 分支条件：计算长度（body） 大于 max_output_lines。
            if len(body) > max_output_lines:
                # 更新 body，采用 由 body[:max_output_lines // 2] + [f'… {len(body) - max_output_l… 计算得到的值。
                body = body[: max_output_lines // 2] + [f"… {len(body) - max_output_lines} lines …"] + body[-max_output_lines // 2:]
            # status：操作状态；此处设为 按 从 ev 读取键 文本 'killed'，缺失时得到 None 选择两个候选值之一。
            status = "killed (timeout)" if ev.get("killed") else f"exit {ev.get('exit_code')}"
            # 更新 out：out += [*body, f"[{status}, {ev.get('duration_s')}s]", fence,…；在原有值上应用本次变化。
            out += [*body, f"[{status}, {ev.get('duration_s')}s]", fence, ""]
            # 更新 open_console，采用 假值 False。
            open_console = False
        # 分支条件：kind 等于 文本 'transcript_edit' 且 从 ev 读取键 文本 'viewed'，缺失时得到 None。
        elif kind == "transcript_edit" and ev.get("viewed"):
            # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
            from freehand.ui import viewed_note
            # 更新 out：out += [f"> ◉ The model viewed {viewed_note(ev['viewed'])}", …；在原有值上应用本次变化。
            out += [f"> ◉ The model viewed {viewed_note(ev['viewed'])}", ""]
        # 分支条件：kind 等于 文本 'transcript_edit'。
        elif kind == "transcript_edit":
            # who：主体；此处设为 按 从 ev 读取键 'when'，缺失时得到 None 等于 文本 'between tu… 选择两个候选值之一。
            who = "You edited" if ev.get("when") == "between turns" else "The model edited"
            # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
            from freehand.ui import edit_note
            # note：补充说明；此处设为 调用 edit_note（按字段组织的字典） 得到的结果。
            note = edit_note({**ev, "before": ev.get("items_before"), "after": ev.get("items_after")})
            # 更新 out：out += [f'> ↺ {who} the context: {note}', '']；在原有值上应用本次变化。
            out += [f"> ↺ {who} the context: {note}", ""]
        # 分支条件：kind 等于 文本 'interrupt'。
        elif kind == "interrupt":
            # 更新 out：out += ['> ⏹ interrupted', '']；在原有值上应用本次变化。
            out += ["> ⏹ interrupted", ""]
    # 分支条件：open_console。
    if open_console:
        # 更新 out：out += [fence, '']；在原有值上应用本次变化。
        out += [fence, ""]
    # m：当前元数据或正则匹配结果；此处设为 meta。
    m = meta
    # 分支条件：m。
    if m:
        # cached：缓存读取结果或命中计数，具体结构由右侧来源确定；此处设为 按 从 m 读取键 文本 'input_tokens'，缺失时得到 None 选择两个候选值之一。
        cached = 100 * m.get("cached_tokens", 0) / m["input_tokens"] if m.get("input_tokens") else 0
        # 更新 out：out += ['---', '', f"{m.get('model_calls', 0)} model calls · …；在原有值上应用本次变化。
        out += ["---", "", f"{m.get('model_calls', 0)} model calls · {m.get('tool_calls', 0)} tool calls · input "
                f"{m.get('input_tokens', 0):,} tokens ({cached:.0f}% cached) · output {m.get('output_tokens', 0):,} · "
                + (f"${m.get('cost_usd', 0):.2f} at API prices" if m.get("cost_known", True) else "cost unknown"), ""]
    # 将 拼接片段：'\n'（out） 返回给调用方；本函数到此结束。
    return "\n".join(out)


# for_cwd：用于cwd；封装会话与用户配置中的这一处理环节。
# 参数 cwd：命令执行的工作目录。
# 参数 interactive_only：交互式仅保留。
def for_cwd(cwd: Path, interactive_only: bool = True) -> list[dict[str, Any]]:
    """Sessions started in *cwd* (the interactive ones, unless told otherwise), most recently used first."""
    # root：根目录或入口节点；此处设为 调用 sessions_dir 得到的结果。
    root = sessions_dir()
    # 分支条件：调用 root.is_dir 得到的结果 不成立。
    if not root.is_dir():
        # 将 空列表 返回给调用方；本函数到此结束。
        return []
    # found：查询或匹配结果；此处设为 遍历并筛选后生成 info(d)。
    # 推导式变量 d：从 root.iterdir() 逐项取得；仅在本推导式中使用。
    found = [info(d) for d in root.iterdir() if d.is_dir()]
    # 将 排序后生成新列表（遍历并筛选后生成 s） 返回给调用方；本函数到此结束。
    # 推导式变量 s：从 found 逐项取得；仅在本推导式中使用。
    # 回调参数 s：当前字符串或状态对象；调用匿名函数时才传入。
    return sorted((s for s in found if s.get("cwd") == str(cwd) and (s.get("turns") or s.get("has_messages"))
                   and (s.get("interactive") or not interactive_only)), key=lambda s: s["asked"], reverse=True)


# ---- context for the first message ------------------------------------------------------------------------------- #
# Git run by Freehand itself in a folder nobody has looked at yet: a repository's own .git/config can name a command
# (core.fsmonitor) that `git ls-files` or `git status` would run, so opening a folder would run code from it.
# GIT：Git常量，集中定义以保持各处使用一致；此处设为 包含 3 项的元组。
GIT = ("git", "-c", "core.fsmonitor=false")


# git_root：Git根目录；封装会话与用户配置中的这一处理环节。
# 参数 cwd：命令执行的工作目录。
def git_root(cwd: Path) -> Path | None:
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # out：逐步构建的输出；此处设为 调用 subprocess.run（包含 3 项的列表） 得到的结果。
        out = subprocess.run([*GIT, "rev-parse", "--show-toplevel"], cwd=cwd, capture_output=True, text=True,
                             timeout=5)
    # 捕获 (OSError, subprocess.SubprocessError)，在此执行对应的处理策略。
    except (OSError, subprocess.SubprocessError):
        # 将 空值 None 返回给调用方；本函数到此结束。
        return None
    # 将 按 out.returncode 等于 0 且 移除首尾指定字符：out.stdout 选择两个候选值之一 返回给调用方；本函数到此结束。
    return Path(out.stdout.strip()) if out.returncode == 0 and out.stdout.strip() else None


# project_key：项目键；封装会话与用户配置中的这一处理环节。
# 参数 cwd：命令执行的工作目录。
def project_key(cwd: Path) -> str:
    """What a trust decision is recorded for: the repository a folder is in, or the folder itself."""
    # 将 转换成文本（调用 git_root（cwd.resolve()） 得到的结果 或 解析实际路径：cwd） 返回给调用方；本函数到此结束。
    return str(git_root(cwd.resolve()) or cwd.resolve())


# trust：信任；封装会话与用户配置中的这一处理环节。
# 参数 cwd：命令执行的工作目录。
def trust(cwd: Path) -> bool | None:
    """True or False once the person has said whether they trust this folder (`projects` in config.json), else None."""
    # projects：项目；此处设为 从 load_settings() 读取键 文本 'projects'，缺失时得到 None。
    projects = load_settings().get("projects")
    # level：级别；此处设为 按 调用 isinstance（projects, dict） 得到的结果 选择两个候选值之一。
    level = projects.get(project_key(cwd)) if isinstance(projects, dict) else None
    # a value edited by hand into something else is asked about again, rather than stopping every session
    # 将 按 调用 isinstance（level, str） 得到的结果 选择两个候选值之一 返回给调用方；本函数到此结束。
    return {"trusted": True, "untrusted": False}.get(level) if isinstance(level, str) else None


# set_trust：设置信任；封装会话与用户配置中的这一处理环节。
# 参数 cwd：命令执行的工作目录。
# 参数 trusted：可信。
def set_trust(cwd: Path, trusted: bool) -> None:
    # 进入受管理区域：调用 _settings_lock 得到的结果；退出时由上下文管理器收尾。
    with _settings_lock():
        # data：本次读写的数据；此处设为 调用 read_settings 得到的结果。
        data = read_settings()
        # projects：项目；此处设为 按 调用 isinstance（从 data 读取键 'projects'，缺失时得到 No… 选择两个候选值之一。
        projects = dict(data["projects"]) if isinstance(data.get("projects"), dict) else {}
        # 更新 projects[project_key(cwd)]，写入 按 trusted 选择两个候选值之一。
        projects[project_key(cwd)] = "trusted" if trusted else "untrusted"
        # 更新 data['projects']，写入 projects。
        data["projects"] = projects
        # write_settings：执行写入设置，传入 data。
        write_settings(data)


# project_files：项目文件；封装会话与用户配置中的这一处理环节。
# 参数 cwd：命令执行的工作目录。
def project_files(cwd: Path) -> list[Path]:
    """AGENTS.md (or CLAUDE.md) from the repository root down to cwd, outermost first."""
    # 更新 cwd，采用 解析实际路径：cwd。
    cwd = cwd.resolve()
    # root：根目录或入口节点；此处设为 调用 git_root（cwd） 得到的结果 或 cwd。
    root = git_root(cwd) or cwd
    # dirs：目录；此处设为 由 [cwd] + [p for p in cwd.parents if root == p or root in p.par… 计算得到的值。
    # 推导式变量 p：从 cwd.parents 逐项取得；仅在本推导式中使用。
    dirs = [cwd] + [p for p in cwd.parents if root == p or root in p.parents]
    # found：查询或匹配结果；此处设为 空列表。
    found = []
    # 遍历 调用 reversed（dirs） 得到的结果；逐项处理以保留条目之间的对应关系。
    # 循环变量 d：当前目录或记录。
    for d in reversed(dirs):
        # 遍历 PROJECT_FILES；逐项处理以保留条目之间的对应关系。
        # 循环变量 name：当前名称。
        for name in PROJECT_FILES:
            # 分支条件：检查是否为普通文件：d / name。
            if (d / name).is_file():
                # found.append：追加到集合，留给后续步骤处理。
                found.append(d / name)
                # 结束当前循环，转到循环后面的处理。
                break
    # 将 found 返回给调用方；本函数到此结束。
    return found


# environment：环境；封装会话与用户配置中的这一处理环节。
# 参数 cwd：命令执行的工作目录。
def environment(cwd: Path) -> str:
    # system：系统；此处设为 调用 platform.system 得到的结果。
    system = platform.system()
    # os_name：os名称；此处设为 按 system 等于 文本 'Darwin' 选择两个候选值之一。
    os_name = f"macOS {platform.mac_ver()[0]}" if system == "Darwin" else f"{system} {platform.release()}"
    # shell：shell；此处设为 Path(os.environ.get('SHELL') or 'sh').name。
    shell = Path(os.environ.get("SHELL") or "sh").name
    # lines：文本行集合；此处设为 包含 4 项的列表。
    lines = [f"cwd: {cwd}", f"os: {os_name} ({platform.machine()})", f"shell: {shell} (commands run in bash -lc)",
             f"date: {time.strftime('%Y-%m-%d')}"]
    # root：根目录或入口节点；此处设为 调用 git_root（cwd） 得到的结果。
    root = git_root(cwd)
    # 分支条件：root。
    if root:
        # lines.append：追加到集合，留给后续步骤处理。
        lines.append(f"git repository: {root}")
    # 将 拼接片段：'\n'（lines） 返回给调用方；本函数到此结束。
    return "\n".join(lines)


# user_file：用户文件；封装会话与用户配置中的这一处理环节。
def user_file() -> Path | None:
    """The person's own instructions for every session: AGENTS.md in $FREEHAND_HOME."""
    # f：当前文件句柄或回调；此处设为 由 auth.home() / 'AGENTS.md' 计算得到的值。
    f = auth.home() / "AGENTS.md"
    # 将 按 检查是否为普通文件：f 选择两个候选值之一 返回给调用方；本函数到此结束。
    return f if f.is_file() else None


# front_matter：frontmatter；封装会话与用户配置中的这一处理环节。
# 参数 text：当前文本。
def front_matter(text: str) -> dict[str, str]:
    """The `key: value` lines between the two `---` lines that open a SKILL.md; a value may be quoted, or run over
    indented lines after `>` or `|`. Nothing else of YAML is read: a skill needs its name and description only."""
    # lines：文本行集合；此处设为 按换行拆分文本：text。
    lines = text.splitlines()
    # 分支条件：lines 不成立 或 移除首尾指定字符：lines[0] 不等于 文本 '---'。
    if not lines or lines[0].strip() != "---":
        # 将 空字典 返回给调用方；本函数到此结束。
        return {}
    # out：逐步构建的输出；此处设为 空字典。
    out: dict[str, str] = {}
    # key：查找键；此处设为 空值 None。
    key = None
    # 遍历 lines 中 1: 对应的部分；逐项处理以保留条目之间的对应关系。
    # 循环变量 line：当前一行文本。
    for line in lines[1:]:
        # 分支条件：移除首尾指定字符：line 等于 文本 '---'。
        if line.strip() == "---":
            # 结束当前循环，转到循环后面的处理。
            break
        # 分支条件：key 且 line 中 :1 对应的部分 属于 包含 2 项的元组。
        if key and line[:1] in (" ", "\t"):
            # 更新 out[key]，写入 移除首尾指定字符：out[key] + ' ' + line.strip()。
            out[key] = (out[key] + " " + line.strip()).strip()
            # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
            continue
        # name：当前名称；此处设为 调用 line.partition（文本 ':'） 得到的结果。
        # sep：sep；此处设为 调用 line.partition（文本 ':'） 得到的结果。
        # value：当前待处理的值；此处设为 调用 line.partition（文本 ':'） 得到的结果。
        name, sep, value = line.partition(":")
        # 分支条件：sep 不成立 或 移除首尾指定字符：name 不成立 或 调用 name.lstrip().startswith（文本 '#'） 得到的结果。
        if not sep or not name.strip() or name.lstrip().startswith("#"):
            # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
            continue
        # 更新 key, value，采用 包含 2 项的元组。
        key, value = name.strip(), value.strip()
        # 更新 out[key]，写入 按 value 属于 包含 4 项的元组 选择两个候选值之一。
        out[key] = "" if value in (">", "|", ">-", "|-") else value.strip("\"'")
    # 将 out 返回给调用方；本函数到此结束。
    return out


# skill_dirs：skill目录；封装会话与用户配置中的这一处理环节。
# 参数 cwd：命令执行的工作目录。
# 参数 project：当前项目。
def skill_dirs(cwd: Path, project: bool = True) -> list[Path]:
    """Where skills are looked for: the person's own, then (in a folder they trust) the repository's and cwd's."""
    # dirs：目录；此处设为 包含 1 项的列表。
    dirs = [auth.home() / "skills"]
    # 分支条件：project。
    if project:
        # 更新 cwd，采用 解析实际路径：cwd。
        cwd = cwd.resolve()
        # 遍历 调用 dict.fromkeys（包含 2 项的列表） 得到的结果；逐项处理以保留条目之间的对应关系。
        # 循环变量 base：基准路径或基准状态。
        for base in dict.fromkeys([git_root(cwd) or cwd, cwd]):
            # 更新 dirs：dirs += [base / '.agents' / 'skills', base / '.freehand' / 's…；在原有值上应用本次变化。
            dirs += [base / ".agents" / "skills", base / ".freehand" / "skills"]
    # 将 dirs 返回给调用方；本函数到此结束。
    return dirs


# skills：按可信范围发现技能文件并提取元数据，供首条上下文和命令补全使用。
# 参数 cwd：命令执行的工作目录。
# 参数 project：当前项目。
def skills(cwd: Path, project: bool = True) -> list[dict[str, str]]:
    """Skills as the Agent Skills format has them: a directory with a SKILL.md that opens with a name and a
    description. One entry per name; a later directory (the project's) replaces an earlier one (the person's)."""
    # found：查询或匹配结果；此处设为 空字典。
    found: dict[str, dict[str, str]] = {}
    # 遍历 调用 skill_dirs（cwd, project） 得到的结果；逐项处理以保留条目之间的对应关系。
    # 循环变量 root：根目录或入口节点。
    for root in skill_dirs(cwd, project):
        # 遍历 按 调用 root.is_dir 得到的结果 选择两个候选值之一；逐项处理以保留条目之间的对应关系。
        # 循环变量 f：当前文件句柄或回调。
        for f in sorted(root.glob("*/SKILL.md")) if root.is_dir() else []:
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # meta：会话统计与状态元数据；此处设为 调用 front_matter（读取 UTF-8 等指定编码的文本：f 中 :8000 对应的部分） 得到的结果。
                meta = front_matter(f.read_text(encoding="utf-8", errors="replace")[:8000])
            # 捕获 OSError，在此执行对应的处理策略。
            except OSError:
                # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                continue
            # name：当前名称；此处设为 从 meta 读取键 文本 'name'，缺失时得到 None 或 f.parent.name。
            name = meta.get("name") or f.parent.name
            # 更新 found[name]，写入 按字段组织的字典。
            found[name] = {"name": name, "description": " ".join((meta.get("description") or "").split())[:500],
                           "path": str(f), "model_invocation": _model_invocation(meta.get("disable-model-invocation"))}
    # 将 构造列表（调用 found.values 得到的结果） 返回给调用方；本函数到此结束。
    return list(found.values())


# _model_invocation：模型invocation；封装会话与用户配置中的这一处理环节。
# 参数 value：当前待处理的值。
def _model_invocation(value: str | None) -> bool:
    """Whether a skill may be offered to the model. `disable-model-invocation: true` (or yes) in a SKILL.md's
    frontmatter keeps it out of the model's context while leaving it available to the person as a slash command."""
    # 将 转成小写便于比较：(value or '').strip() 不属于 包含 3 项的元组 返回给调用方；本函数到此结束。
    return (value or "").strip().lower() not in ("true", "yes", "1")


# context_block：构造首条消息的环境与项目说明；返回内容直接影响模型输入，注释放在字符串外。
# 参数 cwd：命令执行的工作目录。
# 参数 max_chars：允许保留的字符数。
# 参数 project：当前项目。
# 参数 mcp_names：mcp名称。
def context_block(cwd: Path, max_chars: int = 40000, project: bool = True,
                  mcp_names: list[str] | None = None) -> str:
    """Environment and instructions, sent once at the start of a session as part of the first message: the person's
    own AGENTS.md, the project's, where the skills are, and which MCP servers there are. *project* is False in a
    folder the person does not trust, whose AGENTS.md and skills are then left out.
    Nothing is added for what is not there, so a session without these files starts as it always did."""
    # parts：拆分后的内容片段；此处设为 包含 1 项的列表。
    parts = [f"<environment>\n{environment(cwd)}\n</environment>"]
    # mine：本方内容；此处设为 调用 user_file 得到的结果。
    mine = user_file()
    # 遍历 由 ([(mine, 'user_instructions')] if mine else []) + [(f, 'proje… 计算得到的值；逐项处理以保留条目之间的对应关系。
    # 循环变量 f：当前文件句柄或回调。
    # 循环变量 tag：节点标签。
    # 推导式变量 f：从 project_files(cwd) if project else [] 逐项取得；仅在本推导式中使用。
    for f, tag in ([(mine, "user_instructions")] if mine else []) + [
            (f, "project_instructions") for f in (project_files(cwd) if project else [])]:
        # text：当前文本；此处设为 读取 UTF-8 等指定编码的文本：f。
        text = f.read_text(encoding="utf-8", errors="replace")
        # 分支条件：计算长度（text） 大于 max_chars。
        if len(text) > max_chars:
            # 更新 text，采用 由 text[:max_chars] + f'\n…[truncated; full file: {f}]' 计算得到的值。
            text = text[:max_chars] + f"\n…[truncated; full file: {f}]"
        # parts.append：追加到集合，留给后续步骤处理。
        parts.append(f'<{tag} path="{f}">\n{text.strip()}\n</{tag}>')
    # listed：已列出；此处设为 遍历并筛选后生成 s。
    # 推导式变量 s：从 skills(cwd, project) 逐项取得；仅在本推导式中使用。
    listed = [s for s in skills(cwd, project) if s["model_invocation"]]
    # 分支条件：listed。
    if listed:
        # rows：行记录或屏幕行数；此处设为 拼接片段：'\n'（遍历并筛选后生成 f"- {s['name']}: {s['description']} ({…）。
        # 推导式变量 s：从 listed 逐项取得；仅在本推导式中使用。
        rows = "\n".join(f"- {s['name']}: {s['description']} ({s['path']})" for s in listed)
        # parts.append：追加到集合，留给后续步骤处理。
        parts.append("<skills>\nInstructions the person keeps for particular kinds of task, one file each. Read a "
                     f"file when your task matches its description.\n{rows}\n</skills>")
    # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
    from freehand import mcp
    # names：名称集合；此处设为 按 mcp_names 是同一对象 空值 None 选择两个候选值之一。
    names = list(mcp.servers(load_settings())) if mcp_names is None else mcp_names
    # 分支条件：names。
    if names:
        # parts.append：追加到集合，留给后续步骤处理。
        parts.append(mcp.note(names, own_command() + " mcp"))
    # 将 由 '<context>\n' + '\n'.join(parts) + '\n</context>\n\n' 计算得到的值 返回给调用方；本函数到此结束。
    return "<context>\n" + "\n".join(parts) + "\n</context>\n\n"


# own_command：自身命令；封装会话与用户配置中的这一处理环节。
def own_command() -> str:
    """How a command the model runs reaches this Freehand: `freehand` when that name on PATH is this installation,
    else this interpreter (a source checkout, or a PATH without the installation's directory). The desktop app's
    bundled CLI is the program itself, not a Python that takes `-m`."""
    # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
    import shlex
    import shutil
    import sys
    # found：查询或匹配结果；此处设为 调用 shutil.which（文本 'freehand'） 得到的结果。
    found = shutil.which("freehand")
    # 分支条件：found 且 Path(found).resolve().parent 等于 Path(sys.executable).parent。
    if found and Path(found).resolve().parent == Path(sys.executable).parent:
        # 将 文本 'freehand' 返回给调用方；本函数到此结束。
        return "freehand"
    # 分支条件：调用 getattr（sys, 文本 'frozen'） 得到的结果。
    if getattr(sys, "frozen", False):
        # 将 调用 shlex.quote（sys.executable） 得到的结果 返回给调用方；本函数到此结束。
        return shlex.quote(sys.executable)
    # 将 按变量插值得到的文本 返回给调用方；本函数到此结束。
    return f"{shlex.quote(sys.executable)} -m freehand"
