# 中文导读｜Harbor 容器适配：把会话配置、运行时代码和任务传入 Harbor 的任务容器。
# 主流程：框架创建适配器 → 准备容器目录 → 上传运行时与配置 → 容器内执行 → 收集结果。
# 设计原因：命令实际运行在任务容器，不在宿主机；配置类型转换和结果收集由适配层处理，核心循环不用了解 Harbor。
"""Harbor adapter: the whole Freehand runtime runs inside the task container.

    harbor run -p tasks/<task> -a freehand.integrations.harbor:FreehandAgent -m gpt-6-astra \
        --ak reasoning_effort=high --ak api_base=http://<proxy>/v1

api_base includes the API version (".../v1"); a tagged proxy path keeps its tag, e.g. http://<host>:<port>/t/<job>/v1.
The host side only uploads the session dir (src/, prompt.md, config.json, task.md), starts src/run.sh in the container,
polls .state/meta.json for Harbor's token/cost fields, and downloads the session dir into the trial's agent dir afterwards.
"""

# 延后求值类型注解：注解先作为字符串保存，避免导入时解析尚未定义的类型；也支持运行时的 Python 3.9 边界。
# 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
from __future__ import annotations

import asyncio
import json
import logging
import shlex
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any

# 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
try:
    # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
    from harbor.agents.base import BaseAgent
    from harbor.environments.base import BaseEnvironment
    from harbor.models.agent.context import AgentContext
# 捕获 ImportError，在此执行对应的处理策略。
# 异常变量 exc：保留本次失败原因，供此处理分支使用。
except ImportError as exc:      # not a dependency of freehand-ai: only benchmark runs need it, and it needs Python 3.12
    # 抛出 调用 ImportError（文本 'the Harbor adapter needs the harbor pa…） 得到的结果，让上层按错误路径处理。
    raise ImportError("the Harbor adapter needs the harbor package, which Freehand does not install: "
                      "`pip install harbor` (Python 3.12 or later) in the environment that runs `harbor run`") from exc

import freehand

# log：日志；此处设为 调用 logging.getLogger（文本 'freehand.harbor'） 得到的结果。
log = logging.getLogger("freehand.harbor")
# PKG：pkg常量，集中定义以保持各处使用一致；此处设为 Path(__file__).resolve().parents 中 1 对应的部分。
PKG = Path(__file__).resolve().parents[1]
# RUNTIME：runtime常量，集中定义以保持各处使用一致；此处设为 由 PKG / 'runtime' 计算得到的值。
RUNTIME = PKG / "runtime"
# PROMPT：发给模型的提示词模板；中文学习说明放在字符串外；此处设为 由 PKG / 'prompt.md' 计算得到的值。
PROMPT = PKG / "prompt.md"
# ENV_NOTE：环境说明常量，集中定义以保持各处使用一致；此处设为 文本 "<environment>\ncwd: /app (the task's c…。
ENV_NOTE = "<environment>\ncwd: /app (the task's container; you are {user})\n</environment>\n\n"


# _coerce：coerce；封装Harbor 容器适配中的这一处理环节。
# 参数 raw：尚未解析或规范化的原始输入。
# 参数 like：like。
def _coerce(raw: str, like: Any) -> Any:
    # bool_words：boolwords；此处设为 包含 8 项的元组。
    bool_words = ("1", "0", "true", "false", "yes", "no", "on", "off")
    # 分支条件：调用 isinstance（like, bool） 得到的结果 或 （like 等于 'auto' 且 raw.lower() 属于 bool_words）。
    if isinstance(like, bool) or (like == "auto" and raw.lower() in bool_words):
        # 将 转成小写便于比较：raw 属于 包含 4 项的元组 返回给调用方；本函数到此结束。
        return raw.lower() in ("1", "true", "yes", "on")
    # 分支条件：like 是同一对象 空值 None 或 调用 isinstance（like, 包含 2 项的元组） 得到的结果。
    if like is None or isinstance(like, (int, float)):
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # 将 按 文本 '.' 不属于 raw 选择两个候选值之一 返回给调用方；本函数到此结束。
            return int(raw) if "." not in raw else float(raw)
        # 捕获 ValueError，在此执行对应的处理策略。
        except ValueError:
            # 将 按 转成小写便于比较：raw 属于 包含 2 项的元组 选择两个候选值之一 返回给调用方；本函数到此结束。
            return None if raw.lower() in ("null", "none") else raw
    # 分支条件：调用 isinstance（like, 包含 2 项的元组） 得到的结果。
    if isinstance(like, (dict, list)):          # e.g. --ak 'pricing_per_token={"input": 5e-6, ...}'
        # 将 按 调用 isinstance（raw, 包含 2 项的元组） 得到的结果 选择两个候选值之一 返回给调用方；本函数到此结束。
        return raw if isinstance(raw, (dict, list)) else json.loads(raw)
    # 将 raw 返回给调用方；本函数到此结束。
    return raw


# FreehandAgent：集中管理FreehandAgent相关状态与操作。
class FreehandAgent(BaseAgent):
    # SUPPORTS_ATIF：是否支持atif常量，集中定义以保持各处使用一致；此处设为 假值 False。
    SUPPORTS_ATIF = False

    # __init__：初始化对象状态；把跨方法共享的数据保存在实例字段中。
    # 参数 logs_dir：logs目录。
    # 参数 model_name：模型名称。
    # 参数 logger：logger。
    # 参数 mcp_servers：mcpservers。
    # 参数 skills_dir：skills目录。
    # 参数 extra_env：附加环境。
    # 参数 load_trajectory：加载trajectory。
    # 参数 environment_logs_dir：环境logs目录。
    # 参数 args：解析后的参数。
    # 参数 kwargs：按名称传入的附加参数字典。
    def __init__(self, logs_dir: Path, model_name: str | None = None, logger: logging.Logger | None = None,
                 mcp_servers=None, skills_dir: str | None = None, *args, extra_env=None, load_trajectory=None,
                 environment_logs_dir=None, **kwargs) -> None:
        # super().__init__：执行init，传入 logs_dir, model_name, logger, mcp_servers, skills_dir, *args。
        super().__init__(logs_dir, model_name, logger, mcp_servers, skills_dir, *args, extra_env=extra_env,
                         load_trajectory=load_trajectory, environment_logs_dir=environment_logs_dir)
        # self.overrides：本次调用覆盖默认配置的键值；此处设为 构造字典副本或新字典（kwargs）。
        self.overrides: dict[str, Any] = dict(kwargs)
        # self.root：根目录或入口节点；此处设为 转换成文本（调用 self.overrides.pop（文本 'session_root', 文本 '/f…）。
        self.root = str(self.overrides.pop("session_root", "/freehand"))
        # self._user：用户；此处设为 文本 'root'。
        self._user = "root"
        # self._context：上下文；此处设为 空值 None。
        self._context: AgentContext | None = None
        # self._t0：计时起点；此处设为 0.0。
        self._t0 = 0.0

    # name：名称；封装Harbor 容器适配中的这一处理环节。
    @staticmethod
    def name() -> str:
        # 将 文本 'freehand' 返回给调用方；本函数到此结束。
        return "freehand"

    # version：版本；封装Harbor 容器适配中的这一处理环节。
    def version(self) -> str | None:
        # 将 freehand.__version__ 返回给调用方；本函数到此结束。
        return freehand.__version__

    # ------------------------------------------------------------------ #
    # _config：配置；封装Harbor 容器适配中的这一处理环节。
    def _config(self) -> dict[str, Any]:
        # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
        import importlib.util
        # spec：协议配置；此处设为 调用 importlib.util.spec_from_file_location（文本 'freehand_runtime_defaults', 由 R…。
        spec = importlib.util.spec_from_file_location("freehand_runtime_defaults", RUNTIME / "agent.py")
        # mod：mod；此处设为 调用 importlib.util.module_from_spec（spec） 得到的结果。
        mod = importlib.util.module_from_spec(spec)
        assert spec.loader is not None
        # spec.loader.exec_module：执行execmodule，传入 mod。
        spec.loader.exec_module(mod)
        # cfg：运行配置；此处设为 解析 JSON 文本：json（序列化为 JSON 文本：json（mod.DEFAULT_CONFIG））。
        cfg = json.loads(json.dumps(mod.DEFAULT_CONFIG))
        # Benchmark runs keep a fixed transport: one JSON response, no prompt_cache_key, and the key from the
        # environment (or none behind a proxy).
        # cfg.update：合并新字段或新成员。
        cfg.update(stream=False, prompt_cache_key=False, auth="api_key")
        # ...and flat prices, so the cost in the model's status line matches the benchmark records.
        # cfg.update：合并新字段或新成员。
        cfg.update(pricing_per_token={"input": 1e-5, "cached_input": 1e-6, "output": 5e-5})
        # 分支条件：self.model_name。
        if self.model_name:
            # 更新 cfg['model']，写入 按分隔符拆分文本：self.model_name（文本 '/', 1） 中 -1 对应的部分。
            cfg["model"] = self.model_name.split("/", 1)[-1]
        # 遍历 调用 self.overrides.items 得到的结果；逐项处理以保留条目之间的对应关系。
        # 循环变量 key：查找键。
        # 循环变量 raw：尚未解析或规范化的原始输入。
        for key, raw in self.overrides.items():
            # 分支条件：key 属于 cfg 且 key 不等于 文本 '_doc'。
            if key in cfg and key != "_doc":
                # 更新 cfg[key]，写入 调用 _coerce（按 调用 isinstance（raw, (dict, list)） 得到的结果 选择两个候选…） 得到的…。
                cfg[key] = _coerce(raw if isinstance(raw, (dict, list)) else str(raw), cfg[key])
            else:
                # self.logger.warning：执行warning，传入 文本 'freehand: ignoring unknown agent kwarg…, key。
                self.logger.warning("freehand: ignoring unknown agent kwarg %s", key)
        # 将 cfg 返回给调用方；本函数到此结束。
        return cfg

    # The in-container harness is pure stdlib, so an image without python3 only needs the distro package: the harness
    # bootstraps its own runtime, never the task's.
    # _PY_BOOTSTRAP：pybootstrap常量，集中定义以保持各处使用一致；此处设为 文本 'command -v python3 >/dev/null 2>&1 || …。
    _PY_BOOTSTRAP = (
        "command -v python3 >/dev/null 2>&1 || { "
        "if command -v apt-get >/dev/null 2>&1; then export DEBIAN_FRONTEND=noninteractive; "
        "apt-get update -qq && apt-get install -y -qq --no-install-recommends python3; "
        "elif command -v apk >/dev/null 2>&1; then apk add --no-cache python3; "
        "elif command -v microdnf >/dev/null 2>&1; then microdnf install -y python3; "
        "elif command -v dnf >/dev/null 2>&1; then dnf install -y python3; "
        "elif command -v yum >/dev/null 2>&1; then yum install -y python3; "
        "elif command -v zypper >/dev/null 2>&1; then zypper -n install python3; "
        "fi; }"
    )

    # The agent user is whatever the task image declares (USER in its Dockerfile); it is not always root,
    # and a non-root user cannot create a directory at / . Probe candidates and keep the first writable one.
    # _ROOT_CANDIDATES：根目录candidates常量，集中定义以保持各处使用一致；此处设为 包含 3 项的元组。
    _ROOT_CANDIDATES = ("$HOME/.freehand/session", "/tmp/.freehand/session", "/var/tmp/.freehand/session")

    # _pick_root：选择根目录；封装Harbor 容器适配中的这一处理环节。
    # 参数 environment：环境。
    async def _pick_root(self, environment: BaseEnvironment) -> None:
        # cands：cands；此处设为 包含 2 项的列表。
        # 推导式变量 c：从 self._ROOT_CANDIDATES 逐项取得；仅在本推导式中使用。
        cands = [self.root, *(c for c in self._ROOT_CANDIDATES if c != self.root)]
        # probe：探测；此处设为 拼接片段：'; '（遍历并筛选后生成 f'r="{c}"; mkdir -p "$r/src" "$r/log" …）。
        # 推导式变量 c：从 cands 逐项取得；仅在本推导式中使用。
        probe = "; ".join(
            f'r="{c}"; mkdir -p "$r/src" "$r/log" "$r/.state" 2>/dev/null && '
            'touch "$r/.state/.w" 2>/dev/null && { rm -f "$r/.state/.w"; echo "$r"; exit 0; }'
            for c in cands
        )
        # r：当前记录或红色通道；此处设为 等待 调用 environment.exec（按变量插值得到的文本） 得到的结果。
        r = await environment.exec(f"sh -c {shlex.quote(probe)}")
        # picked：picked；此处设为 按 移除首尾指定字符：r.stdout or '' 选择两个候选值之一。
        picked = (r.stdout or "").strip().splitlines()[-1].strip() if (r.stdout or "").strip() else ""
        # 分支条件：picked 不成立。
        if not picked:
            # 抛出 调用 RuntimeError（按变量插值得到的文本） 得到的结果，让上层按错误路径处理。
            raise RuntimeError("freehand setup failed: no writable harness root among "
                               f"{cands} (agent user {self._user or '?'}): {(r.stderr or '')[-400:]}")
        # 分支条件：picked 不等于 self.root。
        if picked != self.root:
            # log.info：执行信息，传入 文本 "freehand: %s is not writable for this …, self.root, picked。
            log.info("freehand: %s is not writable for this image's agent user, using %s instead", self.root, picked)
        # self.root：根目录或入口节点；此处设为 picked。
        self.root = picked

    # setup：setup；封装Harbor 容器适配中的这一处理环节。
    # 参数 environment：环境。
    async def setup(self, environment: BaseEnvironment) -> None:
        # u：当前用量或归一化进度；此处设为 等待 调用 environment.exec（文本 'id -un 2>/dev/null || id -u'） 得到的结果。
        u = await environment.exec("id -un 2>/dev/null || id -u")
        # self._user：用户；此处设为 移除首尾指定字符：u.stdout or '' 或 文本 'an unknown user'。
        self._user = (u.stdout or "").strip() or "an unknown user"
        # 等待异步操作完成后再继续，避免抢先读取尚未就绪的结果。
        await self._pick_root(environment)
        # q：当前查询或队列；此处设为 调用 shlex.quote（self.root） 得到的结果。
        q = shlex.quote(self.root)
        # r：当前记录或红色通道；此处设为 等待 调用 environment.exec（按变量插值得到的文本） 得到的结果。
        r = await environment.exec(f"mkdir -p {q}/src {q}/log {q}/.state && python3 --version")
        # 分支条件：r.return_code 不等于 0。
        if r.return_code != 0:
            # log.info：执行信息，传入 文本 'freehand: no python3 in the image, ins…。
            log.info("freehand: no python3 in the image, installing it with the distro package manager")
            # b：第二个操作数或当前对象；此处设为 等待 调用 environment.exec（self._PY_BOOTSTRAP） 得到的结果。
            b = await environment.exec(self._PY_BOOTSTRAP)
            # 更新 r，采用 等待 调用 environment.exec（文本 'python3 --version'） 得到的结果。
            r = await environment.exec("python3 --version")
            # 分支条件：r.return_code 不等于 0。
            if r.return_code != 0:
                # 抛出 调用 RuntimeError（按变量插值得到的文本） 得到的结果，让上层按错误路径处理。
                raise RuntimeError("freehand setup failed (python3 missing and could not be installed): "
                                   f"{(b.stdout or '')[-800:]} {(b.stderr or '')[-800:]}")
            # log.info：执行信息，传入 文本 'freehand: installed %s (bootstrap exit…, 移除首尾指定字符：r.stdout o…。
            log.info("freehand: installed %s (bootstrap exit %s)", (r.stdout or "").strip(), b.return_code)
        # log.info：执行信息，传入 文本 'freehand %s: container %s', freehand.__version__, 移除首尾指定字符：r…。
        log.info("freehand %s: container %s", freehand.__version__, (r.stdout or "").strip())

    # run：运行；封装Harbor 容器适配中的这一处理环节。
    # 参数 instruction：instruction。
    # 参数 environment：环境。
    # 参数 context：上下文。
    async def run(self, instruction: str, environment: BaseEnvironment, context: AgentContext) -> None:
        # self._context：上下文；此处设为 context。
        self._context = context
        # self._t0：计时起点；此处设为 读取当前时间戳：time。
        self._t0 = time.time()
        # cfg：运行配置；此处设为 调用 self._config 得到的结果。
        cfg = self._config()
        # 进入受管理区域：调用 tempfile.TemporaryDirectory 得到的结果；退出时由上下文管理器收尾。
        # 区域变量 td：临时目录。
        with tempfile.TemporaryDirectory() as td:
            # tmp：临时；此处设为 构造路径对象（td）。
            tmp = Path(td)
            # (tmp / 'config.json').write_text：将文本保存到磁盘。
            (tmp / "config.json").write_text(json.dumps(cfg, indent=1) + "\n", encoding="utf-8")
            # (tmp / 'task.md').write_text：将文本保存到磁盘。
            (tmp / "task.md").write_text(ENV_NOTE.format(user=self._user) + instruction.strip() + "\n", encoding="utf-8")
            # `docker cp` keeps the host mode; a 0600 tempfile would be unreadable for a non-root agent user.
            # 遍历 包含 2 项的元组；逐项处理以保留条目之间的对应关系。
            # 循环变量 f：当前文件句柄或回调。
            for f in ("config.json", "task.md"):
                # (tmp / f).chmod：执行chmod，传入 420。
                (tmp / f).chmod(0o644)
            # Harbor uploads with `docker cp`, which preserves the host uid/gid and mode. When the task image
            # runs the agent as a non-root user (USER in its Dockerfile) those files are unreadable and
            # unwritable for it. Stage the upload and copy it into place as the agent user so it can read
            # the harness and write its transcript, state and logs.
            # Sibling of the harness root: `docker cp` creates it root-owned, so a non-root agent user
            # cannot delete it afterwards and it must not sit inside the tree we download later.
            # stage：阶段；此处设为 按变量插值得到的文本。
            stage = f"{self.root}.stage"
            # 等待异步操作完成后再继续，避免抢先读取尚未就绪的结果。
            await environment.exec(f"rm -rf {shlex.quote(stage)} && mkdir -p {shlex.quote(stage)}")
            # Copy the harness into the tempdir first: that drops __pycache__ and gives every uploaded file a
            # predictable mode, instead of inheriting whatever the checkout's umask left behind.
            # src：来源；此处设为 由 tmp / 'harness' 计算得到的值。
            src = tmp / "harness"
            # shutil.copytree：执行copytree，传入 RUNTIME, src。
            shutil.copytree(RUNTIME, src, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
            # src.chmod：执行chmod，传入 493。
            src.chmod(0o755)  # copytree preserves a checkout's private root mode; non-root task users must read it.
            # shutil.copy2：执行copy2，传入 PROMPT, 由 tmp / 'prompt.md' 计算得到的值。
            shutil.copy2(PROMPT, tmp / "prompt.md")
            # 遍历 调用 src.rglob（文本 '*'） 得到的结果；逐项处理以保留条目之间的对应关系。
            for f in src.rglob("*"):
                # f.chmod：执行chmod，传入 按 调用 f.is_dir 得到的结果 或 f.suffix 等于 '.sh' 或 f.na… 选择两个候选值之一。
                f.chmod(0o755 if (f.is_dir() or f.suffix == ".sh" or f.name == "agent.py") else 0o644)
            # (tmp / 'prompt.md').chmod：执行chmod，传入 420。
            (tmp / "prompt.md").chmod(0o644)
            # 等待异步操作完成后再继续，避免抢先读取尚未就绪的结果。
            await environment.upload_dir(src, f"{stage}/src")
            # 等待异步操作完成后再继续，避免抢先读取尚未就绪的结果。
            await environment.upload_file(tmp / "prompt.md", f"{stage}/prompt.md")
            # 等待异步操作完成后再继续，避免抢先读取尚未就绪的结果。
            await environment.upload_file(tmp / "config.json", f"{stage}/config.json")
            # 等待异步操作完成后再继续，避免抢先读取尚未就绪的结果。
            await environment.upload_file(tmp / "task.md", f"{stage}/task.md")
        # q：当前查询或队列；此处设为 调用 shlex.quote（self.root） 得到的结果。
        q = shlex.quote(self.root)
        # st：当前状态；此处设为 调用 shlex.quote（按变量插值得到的文本） 得到的结果。
        st = shlex.quote(f"{self.root}.stage")
        # install：install；此处设为 按变量插值得到的文本。
        install = (
            f"set -ex; cd {q}; mkdir -p src log .state; "
            f"cp -r {st}/src/. src/; cp {st}/prompt.md {st}/config.json {st}/task.md .; "
            f"rm -rf {st} 2>/dev/null || true; "
            "rm -rf src/__pycache__; chmod +x src/run.sh src/agent.py; chmod -R u+rwX ."
        )
        # r：当前记录或红色通道；此处设为 等待 调用 environment.exec（按变量插值得到的文本） 得到的结果。
        r = await environment.exec(f"sh -c {shlex.quote(install)} 2>&1")
        # 分支条件：r.return_code 不等于 0。
        if r.return_code != 0:
            # 抛出 调用 RuntimeError（按变量插值得到的文本） 得到的结果，让上层按错误路径处理。
            raise RuntimeError(f"freehand: could not install the harness into {self.root} "
                               f"(agent user {self._user}, exit {r.return_code}): "
                               f"{((r.stdout or '') + (r.stderr or ''))[-900:]}")
        # log.info：执行信息，传入 文本 'freehand: model=%s effort=%s api=%s', cfg 中 文本 'model' 对应的部分…。
        log.info("freehand: model=%s effort=%s api=%s", cfg["model"], cfg["reasoning_effort"], cfg["api_base"])

        # poller：poller；此处设为 调用 asyncio.create_task（调用 self._poll_meta（environment） 得到的结果） 得到的结果。
        poller = asyncio.create_task(self._poll_meta(environment))
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # 更新 r，采用 等待 调用 environment.exec（按变量插值得到的文本） 得到的结果。
            r = await environment.exec(f"bash {self.root}/src/run.sh", cwd=self.root, env={"FREEHAND_SESSION": self.root})
            # log.info：执行信息，传入 文本 'freehand: run.sh exited %s', r.return_code。
            log.info("freehand: run.sh exited %s", r.return_code)
        finally:
            # poller.cancel：发送取消请求，使正在等待的操作尽快停止。
            poller.cancel()
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # 等待异步操作完成后再继续，避免抢先读取尚未就绪的结果。
                await poller
            # 捕获 (asyncio.CancelledError, Exception)，在此执行对应的处理策略。
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                # 此分支不追加操作；是否继续或结束由外层流程决定。
                pass
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # 等待异步操作完成后再继续，避免抢先读取尚未就绪的结果。
                await self._refresh(environment)
                # 等待异步操作完成后再继续，避免抢先读取尚未就绪的结果。
                await environment.download_dir(self.root, self.logs_dir / "harness")
            # 捕获 Exception，在此执行对应的处理策略。
            except Exception:  # noqa: BLE001
                # log.warning：执行warning，传入 文本 'freehand: could not download the harne…。
                log.warning("freehand: could not download the harness dir", exc_info=True)

    # ------------------------------------------------------------------ #
    # _poll_meta：pollmeta；封装Harbor 容器适配中的这一处理环节。
    # 参数 environment：环境。
    async def _poll_meta(self, environment: BaseEnvironment) -> None:
        # 循环条件：真值 True；退出由条件变化、break 或返回控制。
        while True:
            # 等待异步操作完成后再继续，避免抢先读取尚未就绪的结果。
            await asyncio.sleep(60)
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # 等待异步操作完成后再继续，避免抢先读取尚未就绪的结果。
                await self._refresh(environment)
            # 捕获 Exception，在此执行对应的处理策略。
            except Exception:  # noqa: BLE001
                # log.debug：执行debug，传入 文本 'freehand: meta poll failed'。
                log.debug("freehand: meta poll failed", exc_info=True)

    # _refresh：刷新；封装Harbor 容器适配中的这一处理环节。
    # 参数 environment：环境。
    async def _refresh(self, environment: BaseEnvironment) -> None:
        # r：当前记录或红色通道；此处设为 等待 调用 environment.exec（按变量插值得到的文本） 得到的结果。
        r = await environment.exec(f"cat {self.root}/.state/meta.json 2>/dev/null")
        # 分支条件：r.return_code 不等于 0 或 移除首尾指定字符：r.stdout or '' 不成立。
        if r.return_code != 0 or not (r.stdout or "").strip():
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # meta：会话统计与状态元数据；此处设为 解析 JSON 文本：json（r.stdout）。
        meta = json.loads(r.stdout)
        # ctx：ctx；此处设为 self._context。
        ctx = self._context
        # 分支条件：ctx 是同一对象 空值 None。
        if ctx is None:
            # 将 空值 返回给调用方；本函数到此结束。
            return
        # 更新 ctx.n_input_tokens，写入 转换成整数（从 meta 读取键 'input_tokens'，缺失时得到 None 或 0）。
        ctx.n_input_tokens = int(meta.get("input_tokens") or 0)
        # 更新 ctx.n_cache_tokens，写入 转换成整数（从 meta 读取键 'cached_tokens'，缺失时得到 None 或 0）。
        ctx.n_cache_tokens = int(meta.get("cached_tokens") or 0)
        # 更新 ctx.n_output_tokens，写入 转换成整数（从 meta 读取键 'output_tokens'，缺失时得到 None 或 0）。
        ctx.n_output_tokens = int(meta.get("output_tokens") or 0)
        # 更新 ctx.cost_usd，写入 转换成浮点数（从 meta 读取键 'cost_usd'，缺失时得到 None 或 0.0）。
        ctx.cost_usd = float(meta.get("cost_usd") or 0.0)
        # 更新 ctx.metadata，写入 按字段组织的字典。
        # 推导式变量 k：从 meta.items() 逐项取得；仅在本推导式中使用。
        # 推导式变量 v：从 meta.items() 逐项取得；仅在本推导式中使用。
        ctx.metadata = {"harness": "freehand", "version": freehand.__version__, **{k: v for k, v in meta.items() if k not in ("t0",)},
                        "run_elapsed_s": round(time.time() - self._t0, 1), "logs": str(self.logs_dir / "harness")}
