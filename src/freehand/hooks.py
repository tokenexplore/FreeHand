# 中文导读｜用户生命周期钩子：在指定生命周期执行用户全局设置里的外部命令。
# 主流程：读取允许的事件配置 → 构造事件载荷 → 启动钩子 → 将退出状态交回调用方。
# 设计原因：只接受用户目录配置，防止打开仓库就执行仓库提供的钩子；钩子不应把凭据或完整私密历史写进诊断信息。
"""Human-side lifecycle hooks, configured only in ~/.freehand/config.json (never from a repository).

Hooks let the person wire notifications, audit logs or policy checks without changing the model's tools or prompt:

    {"hooks": {
        "pre_bash":  [{"command": "~/.freehand/hooks/check.sh", "timeout_s": 10}],
        "post_bash": ["~/.freehand/hooks/log.sh"],
        "post_turn": ["~/.freehand/hooks/notify.sh"]
    }}

Each hook receives a JSON event object on stdin. A non-zero exit from `pre_bash` blocks the command and returns its
stderr (or stdout) to the model as the refusal reason; other hooks are observational and never fail a turn.
Freehand waits for the hook command itself; processes it starts in the background keep running after it exits.
"""
# 延后求值类型注解：注解先作为字符串保存，避免导入时解析尚未定义的类型；也支持运行时的 Python 3.9 边界。
# 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from freehand import session

# EVENTS：事件常量，集中定义以保持各处使用一致；此处设为 包含 4 项的元组。
EVENTS = ("on_session_start", "pre_bash", "post_bash", "post_turn")
# DEFAULT_TIMEOUT_S：默认超时s常量，集中定义以保持各处使用一致；此处设为 15.0。
DEFAULT_TIMEOUT_S = 15.0
# MAX_TIMEOUT_S：最大超时s常量，集中定义以保持各处使用一致；此处设为 120.0。
MAX_TIMEOUT_S = 120.0


# configured：configured；封装用户生命周期钩子中的这一处理环节。
# 参数 event：当前事件。
def configured(event: str) -> list[dict[str, Any]]:
    """Hook specs for *event* from user config.json: [{"command": str, "timeout_s": float}, ...]."""
    # raw：尚未解析或规范化的原始输入；此处设为 从 session.load_settings() 读取键 文本 'hooks'，缺失时得到 None。
    raw = session.load_settings().get("hooks")
    # 分支条件：调用 isinstance（raw, dict） 得到的结果 不成立。
    if not isinstance(raw, dict):
        # 将 空列表 返回给调用方；本函数到此结束。
        return []
    # entries：记录列表；此处设为 从 raw 读取键 event，缺失时得到 None。
    entries = raw.get(event)
    # 分支条件：调用 isinstance（entries, 包含 2 项的元组） 得到的结果。
    if isinstance(entries, (str, dict)):
        # 更新 entries，采用 包含 1 项的列表。
        entries = [entries]
    # 分支条件：调用 isinstance（entries, list） 得到的结果 不成立。
    if not isinstance(entries, list):
        # 将 空列表 返回给调用方；本函数到此结束。
        return []
    # out：逐步构建的输出；此处设为 空列表。
    out: list[dict[str, Any]] = []
    # 遍历 entries；逐项处理以保留条目之间的对应关系。
    # 循环变量 item：当前条目。
    for item in entries:
        # 分支条件：调用 isinstance（item, str） 得到的结果 且 移除首尾指定字符：item。
        if isinstance(item, str) and item.strip():
            # out.append：追加到集合，留给后续步骤处理。
            out.append({"command": item.strip(), "timeout_s": DEFAULT_TIMEOUT_S})
        # 分支条件：调用 isinstance（item, dict） 得到的结果 且 调用 isinstance（从 item 读取键 'command'，缺失时得到 None, str） 得到的结果 且 移除首尾指…。
        elif isinstance(item, dict) and isinstance(item.get("command"), str) and item["command"].strip():
            # raw_t：原始t；此处设为 从 item 读取键 文本 'timeout_s'，缺失时用 DEFAULT_TIMEOUT_S。
            raw_t = item.get("timeout_s", DEFAULT_TIMEOUT_S)
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # t：当前文本片段或时间值；此处设为 调用 max（1.0, 调用 min（转换成浮点数（raw_t）, MAX_TIMEOUT_S） 得到的结果） 得到的结果。
                t = max(1.0, min(float(raw_t), MAX_TIMEOUT_S))
            # 捕获 (TypeError, ValueError)，在此执行对应的处理策略。
            except (TypeError, ValueError):
                # 更新 t，采用 DEFAULT_TIMEOUT_S。
                t = DEFAULT_TIMEOUT_S
            # out.append：追加到集合，留给后续步骤处理。
            out.append({"command": item["command"].strip(), "timeout_s": t})
    # 将 out 返回给调用方；本函数到此结束。
    return out


# _hook_reason：hookreason；封装用户生命周期钩子中的这一处理环节。
# 参数 stderr：标准错误。
# 参数 stdout：标准输出。
def _hook_reason(stderr: Any, stdout: Any) -> str:
    """The refusal reason from a non-zero hook: stderr if it has anything, else stdout (at most 64 KiB each)."""
    # 遍历 包含 2 项的元组；逐项处理以保留条目之间的对应关系。
    # 循环变量 stream：流式连接。
    for stream in (stderr, stdout):
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # stream.seek：执行seek，传入 0。
            stream.seek(0)
            # text：当前文本；此处设为 移除首尾指定字符：stream.read(64 * 1024).decode('utf-8', 'replace')。
            text = stream.read(64 * 1024).decode("utf-8", "replace").strip()
        # 捕获 OSError，在此执行对应的处理策略。
        except OSError:
            # 更新 text，采用 文本 ''。
            text = ""
        # 分支条件：text。
        if text:
            # 将 text 中 :1000 对应的部分 返回给调用方；本函数到此结束。
            return text[:1000]
    # 将 文本 '' 返回给调用方；本函数到此结束。
    return ""


# run_event：运行事件；封装用户生命周期钩子中的这一处理环节。
# 参数 event：当前事件。
# 参数 payload：传输或事件载荷。
# 参数 cwd：命令执行的工作目录。
# 参数 blocking：blocking。
def run_event(event: str, payload: dict[str, Any], cwd: Path | None = None, *, blocking: bool = False) -> str | None:
    """Run all configured hooks for *event*. When *blocking* is True, the first non-zero exit returns its reason."""
    # specs：协议定义；此处设为 调用 configured（event） 得到的结果。
    specs = configured(event)
    # 分支条件：specs 不成立。
    if not specs:
        # 将 空值 None 返回给调用方；本函数到此结束。
        return None
    # body：请求、响应或文档正文；此处设为 调用 (json.dumps({'event': event, **payload}, ensure_ascii=False) …（文本 'utf-8'）…。
    body = (json.dumps({"event": event, **payload}, ensure_ascii=False) + "\n").encode("utf-8")
    # 遍历 specs；逐项处理以保留条目之间的对应关系。
    # 循环变量 spec：协议配置。
    for spec in specs:
        # Files, not pipes: run() waits for EOF on captured pipes, which a background process the hook started
        # keeps open long after the hook itself exited, so the hook would be waited on until its timeout.
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # 进入受管理区域：调用 tempfile.TemporaryFile 得到的结果；调用 tempfile.TemporaryFile 得到的结果；调用
            # tempfile.TemporaryFile…；退出时由上下文管理器收尾。
            # 区域变量 stdin：标准输入。
            # 区域变量 stdout：标准输出。
            # 区域变量 stderr：标准错误。
            with tempfile.TemporaryFile() as stdin, \
                    tempfile.TemporaryFile() as stdout, \
                    tempfile.TemporaryFile() as stderr:
                # stdin.write：把内容写到目标流。
                stdin.write(body)
                # stdin.seek：执行seek，传入 0。
                stdin.seek(0)
                # done：是否完成或已完成对象；此处设为 调用 subprocess.run（spec 中 文本 'command' 对应的部分） 得到的结果。
                done = subprocess.run(
                    spec["command"], shell=True, stdin=stdin, stdout=stdout, stderr=stderr,
                    timeout=spec["timeout_s"], cwd=str(cwd) if cwd and cwd.is_dir() else None,
                )
                # reason：状态或错误原因；此处设为 按 blocking 且 done.returncode 不等于 0 选择两个候选值之一。
                reason = _hook_reason(stderr, stdout) if blocking and done.returncode != 0 else ""
        # 捕获 subprocess.TimeoutExpired，在此执行对应的处理策略。
        except subprocess.TimeoutExpired:
            # 分支条件：blocking。
            if blocking:
                # 将 按变量插值得到的文本 返回给调用方；本函数到此结束。
                return f"hook timed out after {spec['timeout_s']:g}s"
            # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
            continue
        # 捕获 OSError，在此执行对应的处理策略。
        # 异常变量 exc：保留本次失败原因，供此处理分支使用。
        except OSError as exc:
            # 分支条件：blocking。
            if blocking:
                # 将 按变量插值得到的文本 返回给调用方；本函数到此结束。
                return f"hook could not run ({exc})"
            # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
            continue
        # 分支条件：blocking 且 done.returncode 不等于 0。
        if blocking and done.returncode != 0:
            # 将 reason 或 按变量插值得到的文本 返回给调用方；本函数到此结束。
            return reason or f"hook exited with status {done.returncode}"
    # 将 空值 None 返回给调用方；本函数到此结束。
    return None


# attach：挂接；封装用户生命周期钩子中的这一处理环节。
# 参数 agent：当前 Agent 实例。
# 参数 session_dir：当前会话目录。
# 参数 cwd：命令执行的工作目录。
def attach(agent: Any, session_dir: Path, cwd: Path) -> None:
    """Wire user hooks onto *agent* without making runtime/ depend on hooks.py."""
    # sid：会话编号；此处设为 session_dir.name。
    sid = session_dir.name

    # pre_bash：前置bash；封装用户生命周期钩子中的这一处理环节。
    # 参数 command：要执行的命令。
    def pre_bash(command: str) -> str | None:
        # 将 调用 run_event（文本 'pre_bash', 按字段组织的字典） 得到的结果 返回给调用方；本函数到此结束。
        return run_event("pre_bash", {"session": sid, "cwd": str(cwd), "command": command}, cwd=cwd, blocking=True)

    # post_bash：后置bash；封装用户生命周期钩子中的这一处理环节。
    # 参数 command：要执行的命令。
    # 参数 exit_code：退出代码。
    # 参数 duration_s：时长，单位为秒。
    def post_bash(command: str, exit_code: int, duration_s: float) -> None:
        # run_event：执行运行事件，传入 文本 'post_bash', 按字段组织的字典。
        run_event("post_bash", {"session": sid, "cwd": str(cwd), "command": command, "exit_code": exit_code,
                                "duration_s": round(duration_s, 3)}, cwd=cwd, blocking=False)

    # 更新 agent.pre_bash_hook，写入 pre_bash。
    agent.pre_bash_hook = pre_bash
    # 更新 agent.post_bash_hook，写入 post_bash。
    agent.post_bash_hook = post_bash
    # run_event：执行运行事件，传入 文本 'on_session_start', 按字段组织的字典。
    run_event("on_session_start", {"session": sid, "cwd": str(cwd)}, cwd=cwd, blocking=False)
