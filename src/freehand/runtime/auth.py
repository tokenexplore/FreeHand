# 中文导读｜认证与凭据：处理 ChatGPT 登录、令牌刷新、账户存储和可选 Google 凭据。
# 主流程：读取账户 → 判断凭据有效期 → 按需刷新 → 只向匹配服务发送认证信息 → 把更新安全写回。
# 设计原因：令牌刷新需要并发协调；身份令牌会检查预期字段。JWT 载荷解码本身不等于完整签名验证，不能据此信任任意令牌。
"""Sign in with ChatGPT: OpenAI's documented self-serve flow for open-source, locally run apps.

Docs: developers.openai.com/siwc/token-sharing-open-source (sign-in, token-reference, errors-and-recovery).
The first sign-in registers this app with `client_id=dynamic_agent_client`; OpenAI returns an issued client ID bound to
the user and workspace, which every later sign-in and refresh uses. The access token is a Bearer token for the normal
`api.openai.com/v1/responses` endpoint and draws on the user's ChatGPT plan usage.

Credentials live in $FREEHAND_HOME/auth.json (default ~/.freehand), written atomically with mode 0600. Tokens are never
logged or printed. Standard library only, Python 3.9+.
"""
# 延后求值类型注解：注解先作为字符串保存，避免导入时解析尚未定义的类型；也支持运行时的 Python 3.9 边界。
# 依赖在本区域集中引入；运行时模块优先使用标准库，便于复制到任务容器执行。
from __future__ import annotations

import base64
import contextlib
import hashlib
import importlib.util
import json
import os
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Iterator

# 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
try:
    # 依赖在本区域集中引入；运行时模块优先使用标准库，便于复制到任务容器执行。
    import fcntl
# 捕获 ImportError，在此执行对应的处理策略。
except ImportError:  # Windows: refreshes are not serialized across processes
    # fcntl：文件锁模块；不支持该模块的平台使用空值作为兼容标记；此处设为 空值 None。
    fcntl = None  # type: ignore[assignment]

# 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
try:
    # 依赖在本区域集中引入；运行时模块优先使用标准库，便于复制到任务容器执行。
    from .. import __version__ as _version
# 捕获 (ImportError, ValueError)，在此执行对应的处理策略。
except (ImportError, ValueError):  # copied into a container, where the package around it is absent
    # _version：版本；此处设为 文本 ''。
    _version = ""
# Some gateways refuse urllib's own "Python-urllib/3.x" (Cloudflare answers 403, error 1010).
# USER_AGENT：用户agent常量，集中定义以保持各处使用一致；此处设为 按 _version 选择两个候选值之一。
USER_AGENT = f"freehand/{_version}" if _version else "freehand"

# AGENT_NAME：agent名称常量，集中定义以保持各处使用一致；此处设为 文本 'Freehand'。
AGENT_NAME = "Freehand"
# DYNAMIC_CLIENT_ID：dynamic客户端id常量，集中定义以保持各处使用一致；此处设为 文本 'dynamic_agent_client'。
DYNAMIC_CLIENT_ID = "dynamic_agent_client"
# RESOURCE：resource常量，集中定义以保持各处使用一致；此处设为 文本 'https://api.openai.com/v1'。
RESOURCE = "https://api.openai.com/v1"
# PLAN_SCOPE：plan作用范围常量，集中定义以保持各处使用一致；此处设为 文本 'chatgpt.tokens.use.direct'。
PLAN_SCOPE = "chatgpt.tokens.use.direct"
# SCOPE：作用范围常量，集中定义以保持各处使用一致；此处设为 按变量插值得到的文本。
SCOPE = f"openid profile email offline_access resource.invoke {PLAN_SCOPE}"
# CALLBACK_PATH：回调路径常量，集中定义以保持各处使用一致；此处设为 文本 '/auth/callback'。
CALLBACK_PATH = "/auth/callback"
# DEFAULT_PORT：默认port常量，集中定义以保持各处使用一致；此处设为 1455。
DEFAULT_PORT = 1455
# USAGE_URL：用量URL常量，集中定义以保持各处使用一致；此处设为 文本 'https://chatgpt.com/settings/usage'。
USAGE_URL = "https://chatgpt.com/settings/usage"
# REFRESH_MARGIN_S：刷新margins常量，集中定义以保持各处使用一致；此处设为 300。
REFRESH_MARGIN_S = 300           # refresh this close to expiry so no request starts with a token about to lapse
# Refresh errors after which the token set is unusable: clear it and sign in again with the issued client ID.
# TERMINAL_REFRESH_ERRORS：终端刷新errors常量，集中定义以保持各处使用一致；此处设为 包含 6 项的集合。
TERMINAL_REFRESH_ERRORS = {"invalid_grant", "invalid_refresh_token", "token_expired", "refresh_token_expired",
                           "refresh_token_invalidated", "refresh_token_reused"}


# AuthError：自定义异常类型：让调用方识别并单独处理AuthError这一类失败。
class AuthError(Exception):
    """A sign-in or refresh problem; temporary unless it is a NeedLogin."""


# NeedLogin：自定义异常类型：让调用方识别并单独处理NeedLogin这一类失败。
class NeedLogin(AuthError):
    """No usable credentials: the user has to run `freehand login`."""


# _PRIVATE_HOMES：私有homes常量，集中定义以保持各处使用一致；此处设为 构造去重集合。
_PRIVATE_HOMES: set[str] = set()


# home：用户目录；封装认证与凭据中的这一处理环节。
def home() -> Path:
    """$FREEHAND_HOME (default ~/.freehand), kept private to its owner (0700) like ~/.ssh.

    Everything under it (sessions, transcripts, traces, snapshots, logs) is written with the default umask, so the
    directory itself is what keeps other local accounts out. A home created or left wider by an older version is
    tightened the first time this process uses it."""
    # path：文件或资源路径；此处设为 构造路径对象（从 os.environ 读取键 'FREEHAND_HOME'，缺失时得到 None 或 由…）。
    path = Path(os.environ.get("FREEHAND_HOME") or (Path.home() / ".freehand"))
    # key：查找键；此处设为 转换成文本（path）。
    key = str(path)
    # 分支条件：key 不属于 _PRIVATE_HOMES。
    if key not in _PRIVATE_HOMES:
        # _PRIVATE_HOMES.add：加入集合，利用集合避免重复。
        _PRIVATE_HOMES.add(key)
        # 进入受管理区域：调用 contextlib.suppress（OSError） 得到的结果；退出时由上下文管理器收尾。
        with contextlib.suppress(OSError):
            # path.mkdir：创建所需目录。
            path.mkdir(parents=True, exist_ok=True, mode=0o700)
            # 分支条件：由 path.stat().st_mode & 63 计算得到的值 且 path.stat().st_uid 等于 调用 os.getuid 得到的结果。
            if path.stat().st_mode & 0o077 and path.stat().st_uid == os.getuid():
                # path.chmod：执行chmod，传入 448。
                path.chmod(0o700)
    # 将 path 返回给调用方；本函数到此结束。
    return path


# auth_base：认证基础；封装认证与凭据中的这一处理环节。
def auth_base() -> str:
    # 将 调用 (os.environ.get('FREEHAND_AUTH_BASE') or 'https://auth.openai…（文本 '/'） 得到的结果 返回给调用方；本函数到此结束。
    return (os.environ.get("FREEHAND_AUTH_BASE") or "https://auth.openai.com").rstrip("/")


# b64url：b64url；封装认证与凭据中的这一处理环节。
# 参数 data：本次读写的数据。
def b64url(data: bytes) -> str:
    # 将 把字节解码为文本：base64.urlsafe_b64encode(data).rstrip(b'=')（文本 'ascii'） 返回给调用方；本函数到此结束。
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


# jwt_claims：解码 JWT 载荷供字段检查；读取载荷并不等于验证数字签名。
# 参数 token：当前认证令牌或协议标记。
def jwt_claims(token: str) -> dict[str, Any]:
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # payload：传输或事件载荷；此处设为 按分隔符拆分文本：token（文本 '.'） 中 1 对应的部分。
        payload = token.split(".")[1]
        # 将 解析 JSON 文本：json（调用 base64.urlsafe_b64decode（由 payload + '=' * (…） 返回给调用方；本函数到此结束。
        return json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    # 捕获 Exception，在此执行对应的处理策略。
    # 异常变量 exc：保留本次失败原因，供此处理分支使用。
    except Exception as exc:  # noqa: BLE001
        # 抛出 调用 AuthError（按变量插值得到的文本） 得到的结果，让上层按错误路径处理。
        raise AuthError(f"malformed ID token ({exc})") from None


# error_code：错误代码；封装认证与凭据中的这一处理环节。
# 参数 body：请求、响应或文档正文。
def error_code(body: str) -> str | None:
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # data：本次读写的数据；此处设为 解析 JSON 文本：json（body）。
        data = json.loads(body)
    # 捕获 (ValueError, TypeError)，在此执行对应的处理策略。
    except (ValueError, TypeError):
        # 将 空值 None 返回给调用方；本函数到此结束。
        return None
    # 分支条件：调用 isinstance（data, dict） 得到的结果 不成立。
    if not isinstance(data, dict):
        # 将 空值 None 返回给调用方；本函数到此结束。
        return None
    # err：错误信息；此处设为 从 data 读取键 文本 'error'，缺失时得到 None。
    err = data.get("error")
    # 分支条件：调用 isinstance（err, dict） 得到的结果。
    if isinstance(err, dict):
        # 将 从 err 读取键 文本 'code'，缺失时得到 None 或 从 err 读取键 文本 'type'，缺失时得到 None 返回给调用方；本函数到此结束。
        return err.get("code") or err.get("type")
    # 将 按 调用 isinstance（err, str） 得到的结果 选择两个候选值之一 返回给调用方；本函数到此结束。
    return err if isinstance(err, str) else data.get("code")


# post_form：后置form；封装认证与凭据中的这一处理环节。
# 参数 url：目标 URL。
# 参数 fields：附加字段字典。
# 参数 timeout：允许等待的最长时间。
def post_form(url: str, fields: dict[str, str], timeout: float = 60) -> dict[str, Any]:
    # req：当前请求；此处设为 调用 urllib.request.Request（url） 得到的结果。
    req = urllib.request.Request(url, data=urllib.parse.urlencode(fields).encode(), method="POST", headers={
        "Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json",
        "User-Agent": USER_AGENT})
    # 进入受管理区域：调用 urllib.request.urlopen（req） 得到的结果；退出时由上下文管理器收尾。
    # 区域变量 resp：服务端响应对象。
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        # raw：尚未解析或规范化的原始输入；此处设为 调用 resp.read 得到的结果。
        raw = resp.read()
    # 将 按 移除首尾指定字符：raw 选择两个候选值之一 返回给调用方；本函数到此结束。
    return json.loads(raw) if raw.strip() else {}


# get_json：获取JSON；封装认证与凭据中的这一处理环节。
# 参数 url：目标 URL。
# 参数 token：当前认证令牌或协议标记。
# 参数 timeout：允许等待的最长时间。
def get_json(url: str, token: str | None = None, timeout: float = 60) -> Any:
    # headers：HTTP 请求或响应头；此处设为 按字段组织的字典。
    headers = {"Accept": "application/json", "User-Agent": USER_AGENT}
    # 分支条件：token。
    if token:
        # 更新 headers['Authorization']，写入 按变量插值得到的文本。
        headers["Authorization"] = f"Bearer {token}"
    # 进入受管理区域：调用 urllib.request.urlopen（调用 urllib.request.Request（url） 得到的结果） 得到的结果；退出时由上下文管理器收尾。
    # 区域变量 resp：服务端响应对象。
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=timeout) as resp:
        # 将 解析 JSON 文本：json（调用 resp.read 得到的结果） 返回给调用方；本函数到此结束。
        return json.loads(resp.read())


# ----------------------------------------------------------------------------------------------------------------- #
# Store：集中管理Store相关状态与操作。
class Store:
    """auth.json: {"active": <subject>, "accounts": {<subject>: record}}, plus a stable per-install host ID."""

    # __init__：初始化对象状态；把跨方法共享的数据保存在实例字段中。
    # 参数 root：根目录或入口节点。
    def __init__(self, root: Path | None = None) -> None:
        # self.root：根目录或入口节点；此处设为 按 root 选择两个候选值之一。
        self.root = Path(root) if root else home()
        # self.path：文件或资源路径；此处设为 由 self.root / 'auth.json' 计算得到的值。
        self.path = self.root / "auth.json"

    # load：加载；封装认证与凭据中的这一处理环节。
    def load(self) -> dict[str, Any]:
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # data：本次读写的数据；此处设为 解析 JSON 文本：json（读取 UTF-8 等指定编码的文本：self.path）。
            data = json.loads(self.path.read_text(encoding="utf-8"))
        # 捕获 FileNotFoundError，在此执行对应的处理策略。
        except FileNotFoundError:
            # 更新 data，采用 空字典。
            data = {}
        # data.setdefault：执行setdefault，传入 文本 'active', 空值 None。
        data.setdefault("active", None)
        # data.setdefault：执行setdefault，传入 文本 'accounts', 空字典。
        data.setdefault("accounts", {})
        # 将 data 返回给调用方；本函数到此结束。
        return data

    # _write_private：以受限文件权限写入账户数据，凭据不进入普通日志。
    # 参数 path：文件或资源路径。
    # 参数 text：当前文本。
    def _write_private(self, path: Path, text: str) -> None:
        # self.root.mkdir：创建所需目录。
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        # tmp：临时；此处设为 调用 path.with_name（按变量插值得到的文本） 得到的结果。
        tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
        # fd：文件描述符；此处设为 调用 os.open（tmp, 由 os.O_WRONLY | os.O_CREAT | os.O_TRUNC 计算…） 得到的结果。
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        # 进入受管理区域：调用 os.fdopen（fd, 文本 'w'） 得到的结果；退出时由上下文管理器收尾。
        # 区域变量 f：当前文件句柄或回调。
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            # f.write：把内容写到目标流。
            f.write(text)
            # f.flush：把缓冲内容提交到目标。
            f.flush()
            # os.fsync：执行fsync，传入 调用 f.fileno 得到的结果。
            os.fsync(f.fileno())
        # os.replace：执行替换，传入 tmp, path。
        os.replace(tmp, path)
        # os.chmod：执行chmod，传入 path, 384。
        os.chmod(path, 0o600)

    # save：保存；封装认证与凭据中的这一处理环节。
    # 参数 data：本次读写的数据。
    def save(self, data: dict[str, Any]) -> None:
        # self._write_private：执行写入私有，传入 self.path, 由 json.dumps(data, indent=1) + '\n' 计算得到的值。
        self._write_private(self.path, json.dumps(data, indent=1) + "\n")

    # host_id：主机id；封装认证与凭据中的这一处理环节。
    def host_id(self) -> str:
        """Opaque, stable, per-install ID (urn:uuid form), created once before the first sign-in."""
        # path：文件或资源路径；此处设为 由 self.root / 'host_id' 计算得到的值。
        path = self.root / "host_id"
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # value：当前待处理的值；此处设为 移除首尾指定字符：path.read_text(encoding='utf-8')。
            value = path.read_text(encoding="utf-8").strip()
            # 分支条件：调用 value.startswith（文本 'urn:uuid:'） 得到的结果。
            if value.startswith("urn:uuid:"):
                # 将 value 返回给调用方；本函数到此结束。
                return value
        # 捕获 FileNotFoundError，在此执行对应的处理策略。
        except FileNotFoundError:
            # 此分支不追加操作；是否继续或结束由外层流程决定。
            pass
        # 更新 value，采用 按变量插值得到的文本。
        value = f"urn:uuid:{uuid.uuid4()}"
        # self._write_private：执行写入私有，传入 path, 由 value + '\n' 计算得到的值。
        self._write_private(path, value + "\n")
        # 将 value 返回给调用方；本函数到此结束。
        return value

    # active：活跃；封装认证与凭据中的这一处理环节。
    def active(self) -> dict[str, Any] | None:
        # data：本次读写的数据；此处设为 调用 self.load 得到的结果。
        data = self.load()
        # 将 按 data 中 文本 'active' 对应的部分 选择两个候选值之一 返回给调用方；本函数到此结束。
        return data["accounts"].get(data["active"]) if data["active"] else None

    # has_login：是否包含登录；封装认证与凭据中的这一处理环节。
    def has_login(self) -> bool:
        # acct：账户记录；此处设为 调用 self.active 得到的结果。
        acct = self.active()
        # 将 转换成真假值（acct 且 从 acct 读取键 'refresh_token'，缺失时得到 None 且 …） 返回给调用方；本函数到此结束。
        return bool(acct and acct.get("refresh_token") and acct.get("plan_usage"))

    # api_keys：API键；封装认证与凭据中的这一处理环节。
    def api_keys(self) -> dict[str, str]:
        """API keys saved with `freehand login <provider>`, each under the name of the environment variable it
        stands in for (OPENAI_API_KEY, ANTHROPIC_API_KEY, ...)."""
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # keys：键集合；此处设为 从 self.load() 读取键 文本 'api_keys'，缺失时得到 None。
            keys = self.load().get("api_keys")
        # 捕获 (OSError, ValueError)，在此执行对应的处理策略。
        except (OSError, ValueError):
            # 将 空字典 返回给调用方；本函数到此结束。
            return {}
        # 将 按 调用 isinstance（keys, dict） 得到的结果 选择两个候选值之一 返回给调用方；本函数到此结束。
        # 推导式变量 k：从 keys.items() 逐项取得；仅在本推导式中使用。
        # 推导式变量 v：从 keys.items() 逐项取得；仅在本推导式中使用。
        return {k: v for k, v in keys.items() if isinstance(v, str) and v} if isinstance(keys, dict) else {}

    # set_api_key：设置API键；封装认证与凭据中的这一处理环节。
    # 参数 name：当前名称。
    # 参数 value：当前待处理的值。
    def set_api_key(self, name: str, value: str | None) -> bool:
        """Save a key under *name*, or remove it with None. Returns whether anything changed."""
        # 进入受管理区域：调用 self._locked 得到的结果；退出时由上下文管理器收尾。
        with self._locked():
            # data：本次读写的数据；此处设为 调用 self.load 得到的结果。
            data = self.load()
            # keys：键集合；此处设为 按 调用 isinstance（从 data 读取键 'api_keys'，缺失时得到 No… 选择两个候选值之一。
            keys = data.get("api_keys") if isinstance(data.get("api_keys"), dict) else {}
            # 分支条件：value 是同一对象 空值 None 且 name 不属于 keys。
            if value is None and name not in keys:
                # 将 假值 False 返回给调用方；本函数到此结束。
                return False
            # 分支条件：value 是同一对象 空值 None。
            if value is None:
                # keys.pop：取出并移除已处理的成员。
                keys.pop(name)
            else:
                # 更新 keys[name]，写入 value。
                keys[name] = value
            # 更新 data['api_keys']，写入 keys。
            data["api_keys"] = keys
            # self.save：保存当前状态。
            self.save(data)
            # 将 真值 True 返回给调用方；本函数到此结束。
            return True

    # _locked：协调多个进程对账户文件的读改写，避免令牌刷新竞争。
    @contextlib.contextmanager
    def _locked(self) -> Iterator[None]:
        """Serialize refreshes across processes: refresh tokens rotate, and a race invalidates one of them."""
        # self.root.mkdir：创建所需目录。
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        # 进入受管理区域：调用 open（由 self.root / 'auth.lock' 计算得到的值, 文本 'a'） 得到的结果；退出时由上下文管理器收尾。
        # 区域变量 f：当前文件句柄或回调。
        with open(self.root / "auth.lock", "a") as f:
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

    # access_token：读取可用令牌，必要时在锁保护下刷新，避免并发刷新覆盖新凭据。
    # 参数 force_refresh：强制刷新。
    # 参数 timeout：允许等待的最长时间。
    def access_token(self, force_refresh: bool = False, timeout: float = 60) -> str:
        """A valid access token for the active account, refreshing it when it is near expiry (or when forced)."""
        # acct：账户记录；此处设为 调用 self.active 得到的结果。
        acct = self.active()
        # 分支条件：acct 不成立 或 从 acct 读取键 'refresh_token'，缺失时得到 None 不成立。
        if not acct or not acct.get("refresh_token"):
            # 抛出 调用 NeedLogin（文本 'not signed in with ChatGPT; run `freeh…） 得到的结果，让上层按错误路径处理。
            raise NeedLogin("not signed in with ChatGPT; run `freehand login`")
        # 分支条件：force_refresh 不成立 且 由 float(acct.get('expires_at') or 0) - REFRESH_MARGIN_S 计算得到的值 大于 读取当前时间戳：time。
        if not force_refresh and float(acct.get("expires_at") or 0) - REFRESH_MARGIN_S > time.time():
            # 将 acct 中 文本 'access_token' 对应的部分 返回给调用方；本函数到此结束。
            return acct["access_token"]
        # seen：已经遇到的标识集合；此处设为 从 acct 读取键 文本 'access_token'，缺失时得到 None。
        seen = acct.get("access_token")
        # 进入受管理区域：调用 self._locked 得到的结果；退出时由上下文管理器收尾。
        with self._locked():
            # data：本次读写的数据；此处设为 调用 self.load 得到的结果。
            data = self.load()                       # another process may have refreshed while we waited
            # 更新 acct，采用 按 data 中 文本 'active' 对应的部分 选择两个候选值之一。
            acct = data["accounts"].get(data["active"]) if data["active"] else None
            # 分支条件：acct 不成立 或 从 acct 读取键 'refresh_token'，缺失时得到 None 不成立。
            if not acct or not acct.get("refresh_token"):
                # 抛出 调用 NeedLogin（文本 'not signed in with ChatGPT; run `freeh…） 得到的结果，让上层按错误路径处理。
                raise NeedLogin("not signed in with ChatGPT; run `freehand login`")
            # fresh：强制刷新；此处设为 由 float(acct.get('expires_at') or 0) - REFRESH_MARGIN_S 计算得到的值 大于 读取当前时间戳：time。
            fresh = float(acct.get("expires_at") or 0) - REFRESH_MARGIN_S > time.time()
            # 分支条件：fresh 且 （force_refresh 不成立 或 acct.get('access_token') 不等于 seen）。
            if fresh and (not force_refresh or acct.get("access_token") != seen):
                # 将 acct 中 文本 'access_token' 对应的部分 返回给调用方；本函数到此结束。
                return acct["access_token"]
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # token：当前认证令牌或协议标记；此处设为 调用 post_form（按变量插值得到的文本, 按字段组织的字典） 得到的结果。
                token = post_form(f"{auth_base()}/api/accounts/oauth/token", {
                    "grant_type": "refresh_token", "client_id": acct["client_id"],
                    "refresh_token": acct["refresh_token"], "resource": RESOURCE},
                    timeout=timeout)                # no scope: keep the grant
            # 捕获 urllib.error.HTTPError，在此执行对应的处理策略。
            # 异常变量 exc：保留本次失败原因，供此处理分支使用。
            except urllib.error.HTTPError as exc:
                # code：状态码、代码文本或错误代号；此处设为 调用 error_code（把字节解码为文本：exc.read()（文本 'utf-8', 文本 'replace'）） 得到的结果。
                code = error_code(exc.read().decode("utf-8", "replace"))
                # 分支条件：code 属于 TERMINAL_REFRESH_ERRORS。
                if code in TERMINAL_REFRESH_ERRORS:
                    # _clear_tokens：执行清空token，传入 acct。
                    _clear_tokens(acct)
                    # self.save：保存当前状态。
                    self.save(data)
                    # 抛出 调用 NeedLogin（按变量插值得到的文本） 得到的结果，让上层按错误路径处理。
                    raise NeedLogin(f"the ChatGPT sign-in is no longer valid ({code}); run `freehand login`") from None
                # 抛出 调用 AuthError（按变量插值得到的文本） 得到的结果，让上层按错误路径处理。
                raise AuthError(f"token refresh failed (HTTP {exc.code}, {code or 'no error code'})") from None
            # 捕获 (urllib.error.URLError, TimeoutError, ConnectionError, ValueE…，在此执行对应的处理策略。
            # 异常变量 exc：保留本次失败原因，供此处理分支使用。
            except (urllib.error.URLError, TimeoutError, ConnectionError, ValueError) as exc:
                # 抛出 调用 AuthError（按变量插值得到的文本） 得到的结果，让上层按错误路径处理。
                raise AuthError(f"token refresh failed ({exc.__class__.__name__})") from None
            # _apply_token_response：执行apply令牌响应，传入 acct, token。
            _apply_token_response(acct, token)
            # self.save：保存当前状态。
            self.save(data)
            # 将 acct 中 文本 'access_token' 对应的部分 返回给调用方；本函数到此结束。
            return acct["access_token"]


# _clear_tokens：清空token；封装认证与凭据中的这一处理环节。
# 参数 acct：账户记录。
def _clear_tokens(acct: dict[str, Any]) -> None:
    # 遍历 包含 4 项的元组；逐项处理以保留条目之间的对应关系。
    # 循环变量 key：查找键。
    for key in ("access_token", "refresh_token", "id_token", "expires_at"):
        # acct.pop：取出并移除已处理的成员。
        acct.pop(key, None)


# _apply_token_response：apply令牌响应；封装认证与凭据中的这一处理环节。
# 参数 acct：账户记录。
# 参数 token：当前认证令牌或协议标记。
def _apply_token_response(acct: dict[str, Any], token: dict[str, Any]) -> None:
    """Replace access token, expiry, scopes and (rotated) refresh token together."""
    # 遍历 包含 3 项的元组；逐项处理以保留条目之间的对应关系。
    # 循环变量 field：字段。
    for field in ("access_token", "refresh_token", "expires_in"):
        # 分支条件：从 token 读取键 field，缺失时得到 None 不成立。
        if not token.get(field):
            # 抛出 调用 AuthError（按变量插值得到的文本） 得到的结果，让上层按错误路径处理。
            raise AuthError(f"token response is missing {field}")
    # scopes：scopes；此处设为 按分隔符拆分文本：str(token.get('scope') or '') 或 从 acct 读取键 文本 'scopes'，缺失时得到 None 或 …。
    scopes = str(token.get("scope") or "").split() or acct.get("scopes") or []
    # acct.update：合并新字段或新成员。
    acct.update(access_token=token["access_token"], refresh_token=token["refresh_token"],
                token_type=token.get("token_type") or "Bearer", expires_at=time.time() + float(token["expires_in"]),
                scopes=scopes, plan_usage=PLAN_SCOPE in scopes, saved_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
    # 分支条件：从 token 读取键 文本 'id_token'，缺失时得到 None。
    if token.get("id_token"):
        # 更新 acct['id_token']，写入 token 中 文本 'id_token' 对应的部分。
        acct["id_token"] = token["id_token"]


# ----------------------------------------------------------------------------------------------------------------- #
# _Callback：集中管理Callback相关状态与操作。
class _Callback:
    """Loopback listener for the browser redirect. It is started before the browser opens."""

    # __init__：初始化对象状态；把跨方法共享的数据保存在实例字段中。
    # 参数 state：当前状态。
    # 参数 port：监听或连接端口。
    def __init__(self, state: str, port: int) -> None:
        # self.state：当前状态；此处设为 state。
        self.state = state
        # self.result：处理结果；此处设为 空字典。
        self.result: dict[str, str] = {}
        # self.done：是否完成或已完成对象；此处设为 创建跨线程信号：threading。
        self.done = threading.Event()
        # cb：cb；此处设为 self。
        cb = self

        # Handler：HTTP 请求处理器：在校验边界内把请求分派到业务对象。
        class Handler(BaseHTTPRequestHandler):
            # log_message：日志消息；封装认证与凭据中的这一处理环节。
            # 参数 a：第一个操作数或当前对象。
            def log_message(self, *a: Any) -> None:
                # 此分支不追加操作；是否继续或结束由外层流程决定。
                pass

            # _page：页面；封装认证与凭据中的这一处理环节。
            # 参数 status：操作状态。
            # 参数 text：当前文本。
            def _page(self, status: int, text: str) -> None:
                # body：请求、响应或文档正文；此处设为 调用 f"<!doctype html><meta charset=utf-8><title>Freehand</title><… 得到的结果。
                body = (f"<!doctype html><meta charset=utf-8><title>Freehand</title>"
                        f"<body style='font-family:system-ui;padding:3em'><p>{text}</p></body>").encode()
                # self.send_response：写入 HTTP 状态码。
                self.send_response(status)
                # self.send_header：写入 HTTP 响应头。
                self.send_header("Content-Type", "text/html; charset=utf-8")
                # self.send_header：写入 HTTP 响应头。
                self.send_header("Content-Length", str(len(body)))
                # self.end_headers：结束 HTTP 响应头，后续开始发送正文。
                self.end_headers()
                # self.wfile.write：把内容写到目标流。
                self.wfile.write(body)

            # do_GET：处理GET；封装认证与凭据中的这一处理环节。
            def do_GET(self) -> None:
                # url：目标 URL；此处设为 调用 urllib.parse.urlsplit（self.path） 得到的结果。
                url = urllib.parse.urlsplit(self.path)
                # 分支条件：url.path 不等于 CALLBACK_PATH。
                if url.path != CALLBACK_PATH:
                    # self._page：执行页面，传入 404, 文本 'Not found.'。
                    self._page(404, "Not found.")
                    # 将 空值 返回给调用方；本函数到此结束。
                    return
                # q：当前查询或队列；此处设为 遍历并筛选后生成 v[0]。
                # 推导式变量 k：从 urllib.parse.parse_qs(url.query).items() 逐项取得；仅在本推导式中使用。
                # 推导式变量 v：从 urllib.parse.parse_qs(url.query).items() 逐项取得；仅在本推导式中使用。
                q = {k: v[0] for k, v in urllib.parse.parse_qs(url.query).items()}
                # 分支条件：从 q 读取键 文本 'state'，缺失时得到 None 不等于 cb.state。
                if q.get("state") != cb.state:              # validate state before anything else
                    # self._page：执行页面，传入 400, 文本 'This sign-in link does not match the p…。
                    self._page(400, "This sign-in link does not match the pending Freehand sign-in.")
                    # 将 空值 返回给调用方；本函数到此结束。
                    return
                # 分支条件：从 q 读取键 文本 'error'，缺失时得到 None。
                if q.get("error"):
                    # self._page：执行页面，传入 400, 文本 'ChatGPT was not connected. You can clo…。
                    self._page(400, "ChatGPT was not connected. You can close this window.")
                # 分支条件：从 q 读取键 文本 'code'，缺失时得到 None 不成立。
                elif not q.get("code"):
                    # self._page：执行页面，传入 400, 文本 'The callback did not contain an author…。
                    self._page(400, "The callback did not contain an authorization code.")
                    # 更新 q，采用 按字段组织的字典。
                    q = {"error": "missing_code"}
                else:
                    # self._page：执行页面，传入 200, 文本 'Signed in. You can close this window a…。
                    self._page(200, "Signed in. You can close this window and return to the terminal.")
                # 更新 cb.result，写入 q。
                cb.result = q
                # cb.done.set：发出信号或设置状态，通知其他等待方。
                cb.done.set()

        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # self.server：服务端对象；此处设为 调用 ThreadingHTTPServer（包含 2 项的元组, Handler） 得到的结果。
            self.server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        # 捕获 OSError，在此执行对应的处理策略。
        except OSError:
            # 分支条件：port 等于 0。
            if port == 0:
                # 继续向上抛出当前异常，保留原始错误上下文。
                raise
            # 更新 self.server，采用 调用 ThreadingHTTPServer（包含 2 项的元组, Handler） 得到的结果。
            self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)   # only the port may vary
        # 更新 self.server.daemon_threads，写入 真值 True。
        self.server.daemon_threads = True
        # self.port：监听或连接端口；此处设为 self.server.server_address 中 1 对应的部分。
        self.port = self.server.server_address[1]
        # threading.Thread(target=self.server.serve_forever, daemon=Tru…：执行提供服务forever, daemon=Tru…，传入 。
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    # redirect_uri：redirecturi；封装认证与凭据中的这一处理环节。
    @property
    def redirect_uri(self) -> str:
        # 将 按变量插值得到的文本 返回给调用方；本函数到此结束。
        return f"http://127.0.0.1:{self.port}{CALLBACK_PATH}"   # 127.0.0.1, never localhost

    # close：关闭；封装认证与凭据中的这一处理环节。
    def close(self) -> None:
        # self.server.shutdown：执行关闭服务，传入 。
        self.server.shutdown()
        # self.server.server_close：执行服务端关闭，传入 。
        self.server.server_close()


# check_id_token：核对身份令牌中的预期客户端、随机数等约束。
# 参数 id_token：id令牌。
# 参数 client_id：客户端标识。
# 参数 nonce：nonce。
def check_id_token(id_token: str, client_id: str, nonce: str) -> dict[str, Any]:
    """Validate the ID token's claims. It comes straight from the token endpoint over TLS, which OpenID Connect Core
    (3.1.3.7) accepts in place of checking the signature; the standard library has no RS256 verifier."""
    # claims：claims；此处设为 调用 jwt_claims（id_token） 得到的结果。
    claims = jwt_claims(id_token)
    # aud：aud；此处设为 从 claims 读取键 文本 'aud'，缺失时得到 None。
    aud = claims.get("aud")
    # 分支条件：从 claims 读取键 文本 'iss'，缺失时得到 None 不等于 调用 auth_base 得到的结果。
    if claims.get("iss") != auth_base():
        # 抛出 调用 AuthError（文本 'ID token issuer does not match'） 得到的结果，让上层按错误路径处理。
        raise AuthError("ID token issuer does not match")
    # 分支条件：client_id 不属于 按 调用 isinstance（aud, list） 得到的结果 选择两个候选值之一。
    if client_id not in (aud if isinstance(aud, list) else [aud]):
        # 抛出 调用 AuthError（文本 'ID token audience does not match the i…） 得到的结果，让上层按错误路径处理。
        raise AuthError("ID token audience does not match the issued client ID")
    # 分支条件：转换成浮点数（claims.get('exp') 或 0） 小于 由 time.time() - 60 计算得到的值。
    if float(claims.get("exp") or 0) < time.time() - 60:
        # 抛出 调用 AuthError（文本 'ID token has expired'） 得到的结果，让上层按错误路径处理。
        raise AuthError("ID token has expired")
    # 分支条件：从 claims 读取键 文本 'nonce'，缺失时得到 None 不等于 nonce。
    if claims.get("nonce") != nonce:
        # 抛出 调用 AuthError（文本 'ID token nonce does not match this sig…） 得到的结果，让上层按错误路径处理。
        raise AuthError("ID token nonce does not match this sign-in")
    # 分支条件：从 claims 读取键 文本 'sub'，缺失时得到 None 不成立。
    if not claims.get("sub"):
        # 抛出 调用 AuthError（文本 'ID token has no subject'） 得到的结果，让上层按错误路径处理。
        raise AuthError("ID token has no subject")
    # 将 claims 返回给调用方；本函数到此结束。
    return claims


# login：执行登录握手、等待回调并保存账户；每次登录用临时状态关联请求与响应。
# 参数 store：持久化存储对象。
# 参数 new_account：新建账户。
# 参数 port：监听或连接端口。
# 参数 open_browser：打开browser。
# 参数 notify：通知。
# 参数 timeout：允许等待的最长时间。
def login(store: Store, *, new_account: bool = False, port: int = DEFAULT_PORT,
          open_browser: Callable[[str], Any] | None = None, notify: Callable[[str], Any] = print,
          timeout: float = 600) -> tuple[dict[str, Any], bool]:
    """Run the browser sign-in. Returns (account record, first_sign_in)."""
    # host_id：主机标识；此处设为 调用 store.host_id 得到的结果。
    host_id = store.host_id()
    # existing：existing；此处设为 按 new_account 选择两个候选值之一。
    existing = None if new_account else store.active()
    # reauth：reauth；此处设为 转换成真假值（existing 且 从 existing 读取键 'client_id'，缺失时得到 None）。
    reauth = bool(existing and existing.get("client_id"))
    # client_id：客户端标识；此处设为 按 reauth 选择两个候选值之一。
    client_id = existing["client_id"] if reauth else DYNAMIC_CLIENT_ID
    # verifier：verifier；此处设为 调用 b64url（调用 secrets.token_bytes（32） 得到的结果） 得到的结果。
    verifier = b64url(secrets.token_bytes(32))
    # state：当前状态；此处设为 调用 secrets.token_urlsafe（32） 得到的结果。
    # nonce：nonce；此处设为 调用 secrets.token_urlsafe（32） 得到的结果。
    state, nonce = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    # cb：cb；此处设为 调用 _Callback（state, port） 得到的结果。
    cb = _Callback(state, port)
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # params：调用参数；此处设为 按字段组织的字典。
        params = {"client_id": client_id, "response_type": "code", "redirect_uri": cb.redirect_uri,
                  "scope": SCOPE, "resource": RESOURCE, "state": state, "nonce": nonce,
                  "code_challenge": b64url(hashlib.sha256(verifier.encode()).digest()),
                  "code_challenge_method": "S256", "ext_agent_host_id": host_id}
        # 分支条件：reauth。
        if reauth:
            # 分支条件：从 existing 读取键 文本 'email'，缺失时得到 None。
            if existing.get("email"):
                # 更新 params['login_hint']，写入 existing 中 文本 'email' 对应的部分。
                params["login_hint"] = existing["email"]
        else:
            # 更新 params['agent_name_hint']，写入 AGENT_NAME。
            params["agent_name_hint"] = AGENT_NAME          # first registration only
        # url：目标 URL；此处设为 按变量插值得到的文本。
        url = f"{auth_base()}/api/accounts/authorize?{urllib.parse.urlencode(params)}"
        # notify：执行通知，传入 按变量插值得到的文本。
        notify(f"Continue with ChatGPT in your browser. If it does not open, visit:\n{url}")
        # 分支条件：open_browser 是同一对象 空值 None。
        if open_browser is None:
            # 依赖在本区域集中引入；运行时模块优先使用标准库，便于复制到任务容器执行。
            import webbrowser
            # 更新 open_browser，采用 webbrowser.open。
            open_browser = webbrowser.open
        # open_browser：执行打开browser，传入 url。
        open_browser(url)
        # 分支条件：调用 cb.done.wait（timeout） 得到的结果 不成立。
        if not cb.done.wait(timeout):
            # 抛出 调用 AuthError（文本 'timed out waiting for the browser sign…） 得到的结果，让上层按错误路径处理。
            raise AuthError("timed out waiting for the browser sign-in")
        # result：处理结果；此处设为 cb.result。
        result = cb.result
    finally:
        # cb.close：关闭资源，释放连接或文件句柄。
        cb.close()
    # 分支条件：从 result 读取键 文本 'error'，缺失时得到 None。
    if result.get("error"):
        # 抛出 调用 AuthError（按变量插值得到的文本） 得到的结果，让上层按错误路径处理。
        raise AuthError(f"ChatGPT sign-in was not completed ({result['error']})")
    # issued：issued；此处设为 从 result 读取键 文本 'client_id'，缺失时得到 None。
    issued = result.get("client_id")
    # 分支条件：reauth。
    if reauth:
        # 分支条件：issued 且 issued 不等于 client_id。
        if issued and issued != client_id:
            # 抛出 调用 AuthError（文本 'the callback returned a different clie…） 得到的结果，让上层按错误路径处理。
            raise AuthError("the callback returned a different client ID than this registration; not saved")
        # 更新 issued，采用 client_id。
        issued = client_id
    # 分支条件：issued 不成立 或 issued 等于 DYNAMIC_CLIENT_ID。
    elif not issued or issued == DYNAMIC_CLIENT_ID:
        # 抛出 调用 AuthError（文本 'registration incomplete: the callback …） 得到的结果，让上层按错误路径处理。
        raise AuthError("registration incomplete: the callback did not contain an issued client ID")
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # token：当前认证令牌或协议标记；此处设为 调用 post_form（按变量插值得到的文本, 按字段组织的字典） 得到的结果。
        token = post_form(f"{auth_base()}/api/accounts/oauth/token", {
            "grant_type": "authorization_code", "client_id": issued, "code": result["code"],
            "code_verifier": verifier, "redirect_uri": cb.redirect_uri, "resource": RESOURCE})
    # 捕获 urllib.error.HTTPError，在此执行对应的处理策略。
    # 异常变量 exc：保留本次失败原因，供此处理分支使用。
    except urllib.error.HTTPError as exc:
        # code：状态码、代码文本或错误代号；此处设为 调用 error_code（把字节解码为文本：exc.read()（文本 'utf-8', 文本 'replace'）） 得到的结果。
        code = error_code(exc.read().decode("utf-8", "replace"))
        # 抛出 调用 AuthError（按变量插值得到的文本） 得到的结果，让上层按错误路径处理。
        raise AuthError(f"code exchange failed (HTTP {exc.code}, {code or 'no error code'}); run `freehand login` again") from None
    # 分支条件：从 token 读取键 文本 'id_token'，缺失时得到 None 不成立。
    if not token.get("id_token"):
        # 抛出 调用 AuthError（文本 'token response did not contain an ID t…） 得到的结果，让上层按错误路径处理。
        raise AuthError("token response did not contain an ID token")
    # claims：claims；此处设为 调用 check_id_token（token 中 文本 'id_token' 对应的部分, issued） 得到的结果。
    claims = check_id_token(token["id_token"], issued, nonce)
    # 分支条件：reauth 且 从 existing 读取键 文本 'subject'，缺失时得到 None 且 claims 中 'sub' 对应的部分 不等于 existing 中 'subject' 对应的…。
    if reauth and existing.get("subject") and claims["sub"] != existing["subject"]:
        # 抛出 调用 AuthError（文本 'signed in as a different account; use …） 得到的结果，让上层按错误路径处理。
        raise AuthError("signed in as a different account; use `freehand login --new-account` to add it")
    # data：本次读写的数据；此处设为 调用 store.load 得到的结果。
    data = store.load()
    # acct：账户记录；此处设为 从 data['accounts'] 读取键 claims 中 'sub' 对应的部分，缺失时得到 None 或 空字典。
    acct = data["accounts"].get(claims["sub"]) or {}
    # first：首项或首次处理标记；此处设为 从 acct 读取键 文本 'client_id'，缺失时得到 None 不成立。
    first = not acct.get("client_id")
    # acct.update：合并新字段或新成员。
    acct.update(subject=claims["sub"], email=claims.get("email"), issuer=claims.get("iss"),
                client_id=issued, ext_agent_host_id=host_id)
    # _apply_token_response：执行apply令牌响应，传入 acct, token。
    _apply_token_response(acct, token)
    # 更新 data['accounts'][claims['sub']]，写入 acct。
    data["accounts"][claims["sub"]] = acct
    # 更新 data['active']，写入 claims 中 文本 'sub' 对应的部分。
    data["active"] = claims["sub"]
    # store.save：保存当前状态。
    store.save(data)
    # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
    return acct, first


# logout：退出登录；封装认证与凭据中的这一处理环节。
# 参数 store：持久化存储对象。
def logout(store: Store) -> bool:
    """Revoke the refresh token, then clear the tokens. Keeps the issued client ID and the host ID.
    Returns whether revocation was confirmed."""
    # data：本次读写的数据；此处设为 调用 store.load 得到的结果。
    data = store.load()
    # acct：账户记录；此处设为 按 data 中 文本 'active' 对应的部分 选择两个候选值之一。
    acct = data["accounts"].get(data["active"]) if data["active"] else None
    # 分支条件：acct 不成立 或 从 acct 读取键 'refresh_token'，缺失时得到 None 不成立。
    if not acct or not acct.get("refresh_token"):
        # 将 真值 True 返回给调用方；本函数到此结束。
        return True
    # revoked：撤销状态；此处设为 假值 False。
    revoked = False
    # 遍历 生成整数遍历范围（3）；逐项处理以保留条目之间的对应关系。
    # 循环变量 attempt：尝试。
    for attempt in range(3):
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # endpoint：端点；此处设为 调用 get_json（按变量插值得到的文本） 得到的结果 中 文本 'revocation_endpoint' 对应的部分。
            endpoint = get_json(f"{auth_base()}/.well-known/openid-configuration")["revocation_endpoint"]
            # post_form：执行后置form，传入 endpoint, 按字段组织的字典。
            post_form(endpoint, {"token": acct["refresh_token"], "token_type_hint": "refresh_token",
                                 "client_id": acct["client_id"]})
            # 更新 revoked，采用 真值 True。
            revoked = True
            # 结束当前循环，转到循环后面的处理。
            break
        # 捕获 urllib.error.HTTPError，在此执行对应的处理策略。
        # 异常变量 exc：保留本次失败原因，供此处理分支使用。
        except urllib.error.HTTPError as exc:
            # 分支条件：exc.code 小于 500。
            if exc.code < 500:
                # 结束当前循环，转到循环后面的处理。
                break
        # 捕获 (urllib.error.URLError, TimeoutError, ConnectionError, ValueE…，在此执行对应的处理策略。
        except (urllib.error.URLError, TimeoutError, ConnectionError, ValueError, KeyError):
            # 此分支不追加操作；是否继续或结束由外层流程决定。
            pass
        # time.sleep：等待指定时间，避免立即重试造成忙循环。
        time.sleep(1.0 * (attempt + 1))
    # _clear_tokens：执行清空token，传入 acct。
    _clear_tokens(acct)
    # store.save：保存当前状态。
    store.save(data)
    # 将 revoked 返回给调用方；本函数到此结束。
    return revoked


# list_models：列表模型；封装认证与凭据中的这一处理环节。
# 参数 token：当前认证令牌或协议标记。
# 参数 api_base：模型服务地址。
# 参数 timeout：允许等待的最长时间。
def list_models(token: str, api_base: str = RESOURCE, timeout: float = 5) -> list[dict[str, Any]]:
    """Models this credential may use, in the server's order. Plan sign-in returns {"models": [...]} with slug,
    display_name and visibility (show only "list"); an API key returns the standard {"data": [{"id": ...}]}."""
    # data：本次读写的数据；此处设为 调用 get_json（按变量插值得到的文本, token） 得到的结果。
    data = get_json(f"{api_base.rstrip('/')}/models", token, timeout=timeout)
    # 分支条件：调用 isinstance（从 data 读取键 文本 'models'，缺失时得到 None, list） 得到的结果。
    if isinstance(data.get("models"), list):
        # 将 遍历并筛选后生成 {'slug': m.get('slug'), 'name': m.get('display_… 返回给调用方；本函数到此结束。
        # 推导式变量 m：从 data['models'] 逐项取得；仅在本推导式中使用。
        return [{"slug": m.get("slug"), "name": m.get("display_name") or m.get("slug")}
                for m in data["models"] if m.get("visibility", "list") == "list" and m.get("slug")]
    # 将 遍历并筛选后生成 {'slug': m.get('id'), 'name': m.get('id')} 返回给调用方；本函数到此结束。
    # 推导式变量 m：从 data.get('data') or [] 逐项取得；仅在本推导式中使用。
    return [{"slug": m.get("id"), "name": m.get("id")} for m in data.get("data") or [] if m.get("id")]


# ---- Google Cloud (Vertex AI) -------------------------------------------------------------------------------------- #
# Vertex AI takes no API key: requests carry an access token from the person's Google sign-in (Application Default
# Credentials: `gcloud auth application-default login`, a service account's file, or the metadata server of a Google
# machine). Google's own library reads and refreshes it; it is an optional dependency, imported only here, so that
# this module still imports with nothing but the standard library.
# GOOGLE_INSTALL：Google认证install常量，集中定义以保持各处使用一致；此处设为 文本 "Vertex AI needs Google's sign-in libra…。
GOOGLE_INSTALL = "Vertex AI needs Google's sign-in library: pip install 'freehand-ai[vertex]'"
# GOOGLE_LOGIN：Google认证登录常量，集中定义以保持各处使用一致；此处设为 文本 'Not signed in to Google Cloud. Run `gc…。
GOOGLE_LOGIN = "Not signed in to Google Cloud. Run `gcloud auth application-default login`."
# GOOGLE_SCOPES：Google认证scopes常量，集中定义以保持各处使用一致；此处设为 包含 1 项的元组。
GOOGLE_SCOPES = ("https://www.googleapis.com/auth/cloud-platform",)
# _google：Google认证；此处设为 空字典。
_google: dict[str, Any] = {}
# _google_lock：协调Google认证访问的互斥锁；此处设为 创建互斥锁以协调并发访问：threading。
_google_lock = threading.Lock()


# google_credentials_file：Google认证credentials文件；封装认证与凭据中的这一处理环节。
def google_credentials_file() -> Path | None:
    """Where Application Default Credentials are kept on this machine, when they are; None on a Google machine that
    has only its metadata server."""
    # named：命名项；此处设为 从 os.environ 读取键 文本 'GOOGLE_APPLICATION_CREDENTIALS'，缺失时得到 None。
    named = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS")
    # 分支条件：named。
    if named:
        # 将 调用 Path(named).expanduser 得到的结果 返回给调用方；本函数到此结束。
        return Path(named).expanduser()
    # 分支条件：os.name 等于 文本 'nt'。
    if os.name == "nt":
        # root：根目录或入口节点；此处设为 由 Path(os.environ.get('APPDATA') or Path.home() / 'AppData' / '… 计算得到的值。
        root = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming") / "gcloud"
    else:
        # 更新 root，采用 构造路径对象（从 os.environ 读取键 'CLOUDSDK_CONFIG'，缺失时得到 None 或…）。
        root = Path(os.environ.get("CLOUDSDK_CONFIG") or Path.home() / ".config" / "gcloud")
    # found：查询或匹配结果；此处设为 由 root / 'application_default_credentials.json' 计算得到的值。
    found = root / "application_default_credentials.json"
    # 将 按 检查是否为普通文件：found 选择两个候选值之一 返回给调用方；本函数到此结束。
    return found if found.is_file() else None


# google_installed：Google认证installed；封装认证与凭据中的这一处理环节。
def google_installed() -> bool:
    """Whether Google's sign-in library is there to import (`freehand-ai[vertex]`), without importing it."""
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # 将 调用 importlib.util.find_spec（文本 'google.auth'） 得到的结果 不是同一对象 空值 None 返回给调用方；本函数到此结束。
        return importlib.util.find_spec("google.auth") is not None
    # 捕获 (ImportError, ValueError)，在此执行对应的处理策略。
    except (ImportError, ValueError):       # no "google" package at all, or one without a spec
        # 将 假值 False 返回给调用方；本函数到此结束。
        return False


# google_problem：Google认证问题；封装认证与凭据中的这一处理环节。
def google_problem() -> str | None:
    """Why there is no Google sign-in to use, in words for the person; None when there seems to be one. Reads files
    only: whether the sign-in still works is learned when a token is asked for."""
    # 分支条件：调用 google_installed 得到的结果 不成立。
    if not google_installed():
        # 将 GOOGLE_INSTALL 返回给调用方；本函数到此结束。
        return GOOGLE_INSTALL
    # 分支条件：从 os.environ 读取键 文本 'GOOGLE_APPLICATION_CREDENTIALS'，缺失时得到 None 且 检查是否为普通文件：google_credentials_file…。
    if os.environ.get("GOOGLE_APPLICATION_CREDENTIALS") and not google_credentials_file().is_file():
        # 将 按变量插值得到的文本 返回给调用方；本函数到此结束。
        return f"GOOGLE_APPLICATION_CREDENTIALS names {google_credentials_file()}, which does not exist."
    # 将 按 调用 google_credentials_file 得到的结果 选择两个候选值之一 返回给调用方；本函数到此结束。
    return None if google_credentials_file() else GOOGLE_LOGIN


# google_token：按需加载 Google 凭据并刷新令牌，使可选认证不影响普通运行时导入。
# 参数 force_refresh：强制刷新。
def google_token(force_refresh: bool = False) -> str:
    """An access token from the Google sign-in, refreshed when it is about to expire (they last an hour) or when
    *force_refresh* (the service refused the last one). NeedLogin when there is none to use; AuthError when Google
    could not be reached, which is worth retrying."""
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # 依赖在本区域集中引入；运行时模块优先使用标准库，便于复制到任务容器执行。
        import google.auth
        import google.auth.exceptions
        import google.auth.transport.requests
    # 捕获 ImportError，在此执行对应的处理策略。
    except ImportError:
        # 抛出 调用 NeedLogin（GOOGLE_INSTALL） 得到的结果，让上层按错误路径处理。
        raise NeedLogin(GOOGLE_INSTALL) from None
    # 进入受管理区域：_google_lock；退出时由上下文管理器收尾。
    with _google_lock:
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # creds：凭据；此处设为 从 _google 读取键 文本 'credentials'，缺失时得到 None。
            creds = _google.get("credentials")
            # 分支条件：creds 是同一对象 空值 None。
            if creds is None:
                # _：内部辅助操作；此处设为 调用 google.auth.default 得到的结果。
                creds, _ = google.auth.default(scopes=list(GOOGLE_SCOPES))
                # 更新 _google['credentials']，写入 creds。
                _google["credentials"] = creds
            # 分支条件：force_refresh 或 creds.valid 不成立 或 creds.token 不成立。
            if force_refresh or not creds.valid or not creds.token:
                # creds.refresh：刷新展示或缓存。
                creds.refresh(google.auth.transport.requests.Request())
        # 捕获 google.auth.exceptions.DefaultCredentialsError，在此执行对应的处理策略。
        except google.auth.exceptions.DefaultCredentialsError:
            # 抛出 调用 NeedLogin（GOOGLE_LOGIN） 得到的结果，让上层按错误路径处理。
            raise NeedLogin(GOOGLE_LOGIN) from None
        # 捕获 google.auth.exceptions.RefreshError，在此执行对应的处理策略。
        # 异常变量 exc：保留本次失败原因，供此处理分支使用。
        except google.auth.exceptions.RefreshError as exc:
            # _google.clear：清空已有状态，为下一阶段准备。
            _google.clear()                 # a revoked or expired sign-in: read it again once the person renews it
            # 抛出 调用 NeedLogin（按变量插值得到的文本） 得到的结果，让上层按错误路径处理。
            raise NeedLogin(f"The Google sign-in could not be refreshed ({exc}). Run "
                            "`gcloud auth application-default login`.") from None
        # 捕获 google.auth.exceptions.TransportError，在此执行对应的处理策略。
        # 异常变量 exc：保留本次失败原因，供此处理分支使用。
        except google.auth.exceptions.TransportError as exc:
            # 抛出 调用 AuthError（按变量插值得到的文本） 得到的结果，让上层按错误路径处理。
            raise AuthError(f"Google's sign-in service could not be reached: {exc}") from None
        # 将 转换成文本（creds.token） 返回给调用方；本函数到此结束。
        return str(creds.token)
