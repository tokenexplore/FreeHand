# 中文导读｜历史消耗统计：读取本机 Freehand、Codex 与 Claude Code 日志，汇总时间范围内的 token 和费用。
# 主流程：按服务扫描日志 → 解析时间与用量 → 按日期、模型和来源聚合 → 输出报告。
# 设计原因：费用可能是估算值；缓存读取、缓存写入和普通输入的单价分开计算，防止把总输入全部按原价计费。
"""Token use over a period: Freehand sessions, and for comparison Codex and Claude Code from their local logs.

Codex: ~/.codex/sessions/**/rollout-*.jsonl, the last `token_count` event of each rollout (cumulative usage; input
includes cached). Claude Code: ~/.claude/projects/*/*.jsonl, assistant entries' `message.usage`, deduplicated by
message ID and request ID (input excludes cache reads and writes, which are added here). Costs are estimates at API
prices from the runtime's price table; models without a price are counted but not priced.
"""
# 延后求值类型注解：注解先作为字符串保存，避免导入时解析尚未定义的类型；也支持运行时的 Python 3.9 边界。
# 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from freehand import session
from freehand.runtime.agent import PRICING, base_model, cached_pricing


# Totals：集中管理Totals相关状态与操作。
@dataclass
class Totals:
    # sessions：会话；此处设为 调用 field 得到的结果。
    sessions: set[str] = field(default_factory=set)
    # calls：本次工具调用集合；此处设为 0。
    calls: int = 0
    # input：输入；此处设为 0。
    input: int = 0          # all input tokens, cached included
    # cached：缓存读取结果或命中计数，具体结构由右侧来源确定；此处设为 0。
    cached: int = 0
    # written：缓存写入量或已写入数量；此处设为 0。
    written: int = 0
    # output：输出内容；此处设为 0。
    output: int = 0
    # cost：本次计算的费用；此处设为 0.0。
    cost: float = 0.0
    # unpriced：unpriced；此处设为 0。
    unpriced: int = 0       # input tokens of models without a price

    # add：加入；封装历史消耗统计中的这一处理环节。
    # 参数 sid：会话编号。
    # 参数 model：模型标识。
    # 参数 calls：本次工具调用集合。
    # 参数 inp：输入 token 数。
    # 参数 cached：缓存读取结果或命中计数，具体结构由右侧来源确定。
    # 参数 written：缓存写入量或已写入数量。
    # 参数 out：逐步构建的输出。
    # 参数 cost：本次计算的费用。
    def add(self, sid: str, model: str | None, calls: int, inp: int, cached: int, written: int, out: int,
            cost: float | None = None) -> None:
        # self.sessions.add：加入集合，利用集合避免重复。
        self.sessions.add(sid)
        # 更新 self.calls：self.calls += calls；在原有值上应用本次变化。
        self.calls += calls
        # 更新 self.input：self.input += inp；在原有值上应用本次变化。
        self.input += inp
        # 更新 self.cached：self.cached += cached；在原有值上应用本次变化。
        self.cached += cached
        # 更新 self.written：self.written += written；在原有值上应用本次变化。
        self.written += written
        # 更新 self.output：self.output += out；在原有值上应用本次变化。
        self.output += out
        # 分支条件：cost 是同一对象 空值 None。
        if cost is None:
            # 更新 cost，采用 调用 estimate（model, inp） 得到的结果。
            cost = estimate(model, inp, cached, written, out)
        # 分支条件：cost 是同一对象 空值 None。
        if cost is None:
            # 更新 self.unpriced：self.unpriced += inp；在原有值上应用本次变化。
            self.unpriced += inp
        else:
            # 更新 self.cost：self.cost += cost；在原有值上应用本次变化。
            self.cost += cost


# estimate：估算；封装历史消耗统计中的这一处理环节。
# 参数 model：模型标识。
# 参数 inp：输入 token 数。
# 参数 cached：缓存读取结果或命中计数，具体结构由右侧来源确定。
# 参数 written：缓存写入量或已写入数量。
# 参数 out：逐步构建的输出。
def estimate(model: str | None, inp: int, cached: int, written: int, out: int) -> float | None:
    # name：当前名称；此处设为 转换成文本（model 或 文本 ''）。
    name = str(model or "")
    # pr：拉取请求；此处设为 从 PRICING 读取键 name，缺失时得到 None 或 从 PRICING 读取键 调用 base_model（name） 得到的结果，缺失时得到…。
    pr = PRICING.get(name) or PRICING.get(base_model(name)) or cached_pricing(name)
    # 分支条件：pr 不成立。
    if not pr:
        # 将 空值 None 返回给调用方；本函数到此结束。
        return None
    # plain：纯文本；此处设为 调用 max（由 inp - cached - written 计算得到的值, 0） 得到的结果。
    plain = max(inp - cached - written, 0)
    # 将 由 plain * pr['input'] + cached * pr['cached_input'] + written *… 计算得到的值 返回给调用方；本函数到此结束。
    return (plain * pr["input"] + cached * pr["cached_input"] + written * pr.get("cache_write", pr["input"])
            + out * pr["output"])


# _lines：行；封装历史消耗统计中的这一处理环节。
# 参数 path：文件或资源路径。
def _lines(path: Path) -> Iterable[dict[str, Any]]:
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # 进入受管理区域：调用 open（path） 得到的结果；退出时由上下文管理器收尾。
        # 区域变量 f：当前文件句柄或回调。
        with open(path, encoding="utf-8", errors="replace") as f:
            # 遍历 f；逐项处理以保留条目之间的对应关系。
            # 循环变量 line：当前一行文本。
            for line in f:
                # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
                try:
                    # 逐项产出 解析 JSON 文本：json（line），由调用方按需消费。
                    yield json.loads(line)
                # 捕获 ValueError，在此执行对应的处理策略。
                except ValueError:
                    # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                    continue
    # 捕获 OSError，在此执行对应的处理策略。
    except OSError:
        # 将 空值 返回给调用方；本函数到此结束。
        return


# freehand：freehand；封装历史消耗统计中的这一处理环节。
# 参数 since：上次进度更新或提醒的时间。
# 参数 by：依据。
def freehand(since: float, by: dict[str, Totals]) -> None:
    # 遍历 调用 session.all_sessions 得到的结果；逐项处理以保留条目之间的对应关系。
    # 循环变量 s：当前字符串或状态对象。
    for s in session.all_sessions():
        # 分支条件：s 中 文本 'updated' 对应的部分 小于 since。
        if s["updated"] < since:
            # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
            continue
        # m：当前元数据或正则匹配结果；此处设为 从 s 读取键 文本 'meta'，缺失时得到 None 或 空字典。
        m = s.get("meta") or {}
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # model：模型标识；此处设为 调用 json.loads((s['path'] / 'config.json').read_text(encoding='ut…（文本 'model'）…。
            model = json.loads((s["path"] / "config.json").read_text(encoding="utf-8")).get("model")
        # 捕获 (OSError, ValueError)，在此执行对应的处理策略。
        except (OSError, ValueError):
            # 更新 model，采用 空值 None。
            model = None
        # cost：本次计算的费用；此处设为 按 从 m 读取键 文本 'cost_known'，缺失时用 真值 True 选择两个候选值之一。
        cost = float(m.get("cost_usd") or 0) if m.get("cost_known", True) else None
        # by.setdefault(f'Freehand|{model}', Totals()).add：加入集合，利用集合避免重复。
        by.setdefault(f"Freehand|{model}", Totals()).add(
            s["id"], model, int(m.get("model_calls") or 0), int(m.get("input_tokens") or 0),
            int(m.get("cached_tokens") or 0), int(m.get("cache_write_tokens") or 0), int(m.get("output_tokens") or 0), cost)


# codex：codex；封装历史消耗统计中的这一处理环节。
# 参数 since：上次进度更新或提醒的时间。
# 参数 by：依据。
# 参数 root：根目录或入口节点。
def codex(since: float, by: dict[str, Totals], root: Path | None = None) -> None:
    # 更新 root，采用 root 或 由 Path.home() / '.codex' / 'sessions' 计算得到的值。
    root = root or Path.home() / ".codex" / "sessions"
    # 遍历 按 调用 root.is_dir 得到的结果 选择两个候选值之一；逐项处理以保留条目之间的对应关系。
    # 循环变量 path：文件或资源路径。
    for path in root.glob("**/rollout-*.jsonl") if root.is_dir() else []:
        # 分支条件：path.stat().st_mtime 小于 since。
        if path.stat().st_mtime < since:
            # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
            continue
        # model：模型标识；此处设为 空值 None。
        # total：累计总量；此处设为 空值 None。
        # calls：本次工具调用集合；此处设为 0。
        model, total, calls = None, None, 0
        # 遍历 调用 _lines（path） 得到的结果；逐项处理以保留条目之间的对应关系。
        # 循环变量 ev：当前事件。
        for ev in _lines(path):
            # payload：传输或事件载荷；此处设为 从 ev 读取键 文本 'payload'，缺失时得到 None 或 空字典。
            payload = ev.get("payload") or {}
            # 分支条件：从 ev 读取键 'type'，缺失时得到 None 等于 文本 'turn_context' 且 从 payload 读取键 文本 'model'，缺失时得到 None。
            if ev.get("type") == "turn_context" and payload.get("model"):
                # 更新 model，采用 payload 中 文本 'model' 对应的部分。
                model = payload["model"]
            # 分支条件：从 ev 读取键 'type'，缺失时得到 None 等于 文本 'event_msg' 且 从 payload 读取键 'type'，缺失时得到 None 等于 文本 'token_count'
            # …。
            elif ev.get("type") == "event_msg" and payload.get("type") == "token_count" and payload.get("info"):
                # 更新 calls：calls += 1；在原有值上应用本次变化。
                calls += 1
                # 更新 total，采用 从 payload['info'] 读取键 文本 'total_token_usage'，缺失时得到 None 或 total。
                total = payload["info"].get("total_token_usage") or total
        # 分支条件：total。
        if total:
            # by.setdefault(f'Codex|{model}', Totals()).add：加入集合，利用集合避免重复。
            by.setdefault(f"Codex|{model}", Totals()).add(
                path.stem, model, calls, int(total.get("input_tokens") or 0), int(total.get("cached_input_tokens") or 0),
                int(total.get("cache_write_input_tokens") or 0), int(total.get("output_tokens") or 0))


# claude_code：claude代码；封装历史消耗统计中的这一处理环节。
# 参数 since：上次进度更新或提醒的时间。
# 参数 by：依据。
# 参数 root：根目录或入口节点。
def claude_code(since: float, by: dict[str, Totals], root: Path | None = None) -> None:
    # 更新 root，采用 root 或 由 Path.home() / '.claude' / 'projects' 计算得到的值。
    root = root or Path.home() / ".claude" / "projects"
    # 遍历 按 调用 root.is_dir 得到的结果 选择两个候选值之一；逐项处理以保留条目之间的对应关系。
    # 循环变量 path：文件或资源路径。
    for path in root.glob("*/*.jsonl") if root.is_dir() else []:
        # 分支条件：path.stat().st_mtime 小于 since。
        if path.stat().st_mtime < since:
            # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
            continue
        # seen：已经遇到的标识集合；此处设为 构造去重集合。
        seen: set[tuple[Any, Any]] = set()
        # 遍历 调用 _lines（path） 得到的结果；逐项处理以保留条目之间的对应关系。
        # 循环变量 ev：当前事件。
        for ev in _lines(path):
            # msg：当前消息；此处设为 从 ev 读取键 文本 'message'，缺失时得到 None 或 空字典。
            msg = ev.get("message") or {}
            # u：当前用量或归一化进度；此处设为 从 msg 读取键 文本 'usage'，缺失时得到 None。
            u = msg.get("usage")
            # 分支条件：从 ev 读取键 'type'，缺失时得到 None 不等于 文本 'assistant' 或 u 不成立。
            if ev.get("type") != "assistant" or not u:
                # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                continue
            # key：查找键；此处设为 包含 2 项的元组。
            key = (msg.get("id"), ev.get("requestId"))
            # 分支条件：key 属于 seen。
            if key in seen:
                # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                continue
            # seen.add：加入集合，利用集合避免重复。
            seen.add(key)
            # read：读取；此处设为 转换成整数（从 u 读取键 'cache_read_input_tokens'，缺失时得到 None 或 0）。
            # written：缓存写入量或已写入数量；此处设为 转换成整数（从 u 读取键 'cache_creation_input_tokens'，缺失时得到 Non…）。
            read, written = int(u.get("cache_read_input_tokens") or 0), int(u.get("cache_creation_input_tokens") or 0)
            # model：模型标识；此处设为 从 msg 读取键 文本 'model'，缺失时得到 None。
            model = msg.get("model")
            # by.setdefault(f'Claude Code|{model}', Totals()).add：加入集合，利用集合避免重复。
            by.setdefault(f"Claude Code|{model}", Totals()).add(
                path.stem, model, 1, int(u.get("input_tokens") or 0) + read + written, read, written,
                int(u.get("output_tokens") or 0))


# collect：汇总；封装历史消耗统计中的这一处理环节。
# 参数 days：days。
def collect(days: float) -> dict[str, Totals]:
    # since：上次进度更新或提醒的时间；此处设为 由 time.time() - days * 86400 计算得到的值。
    since = time.time() - days * 86400
    # by：依据；此处设为 空字典。
    by: dict[str, Totals] = {}
    # freehand：执行freehand，传入 since, by。
    freehand(since, by)
    # codex：执行codex，传入 since, by。
    codex(since, by)
    # claude_code：执行claude代码，传入 since, by。
    claude_code(since, by)
    # 将 by 返回给调用方；本函数到此结束。
    return by


# report：报告；封装历史消耗统计中的这一处理环节。
# 参数 by：依据。
# 参数 by_model：依据模型。
def report(by: dict[str, Totals], by_model: bool) -> list[str]:
    # groups：分组；此处设为 空字典。
    groups: dict[str, Totals] = {}
    # 遍历 调用 by.items 得到的结果；逐项处理以保留条目之间的对应关系。
    # 循环变量 key：查找键。
    # 循环变量 t：当前文本片段或时间值。
    for key, t in by.items():
        # tool：工具；此处设为 按分隔符拆分文本：key（文本 '|', 1）。
        # model：模型标识；此处设为 按分隔符拆分文本：key（文本 '|', 1）。
        tool, model = key.split("|", 1)
        # name：当前名称；此处设为 按 by_model 选择两个候选值之一。
        name = f"{tool} · {model}" if by_model else tool
        # g：当前分组或绿色通道；此处设为 调用 groups.setdefault（name, 调用 Totals 得到的结果） 得到的结果。
        g = groups.setdefault(name, Totals())
        # 更新 g.sessions：g.sessions |= t.sessions；在原有值上应用本次变化。
        g.sessions |= t.sessions
        # 遍历 包含 7 项的元组；逐项处理以保留条目之间的对应关系。
        # 循环变量 f：当前文件句柄或回调。
        for f in ("calls", "input", "cached", "written", "output", "cost", "unpriced"):
            # setattr：执行setattr，传入 g, f, 由 getattr(g, f) + getattr(t, f) 计算得到的值。
            setattr(g, f, getattr(g, f) + getattr(t, f))
    # width：可用显示宽度；此处设为 调用 max（由 [len(n) for n in groups] + [8] 计算得到的值） 得到的结果。
    # 推导式变量 n：从 groups 逐项取得；仅在本推导式中使用。
    width = max([len(n) for n in groups] + [8])
    # rows：行记录或屏幕行数；此处设为 包含 1 项的列表。
    rows = [f"{'':{width}}  sessions   calls     input  cached    output  est. cost at API prices"]
    # 遍历 排序后生成新列表（调用 groups.items 得到的结果）；逐项处理以保留条目之间的对应关系。
    # 回调参数 kv：kv；调用匿名函数时才传入。
    for name, g in sorted(groups.items(), key=lambda kv: -kv[1].input):
        # cached：缓存读取结果或命中计数，具体结构由右侧来源确定；此处设为 按 g.input 选择两个候选值之一。
        cached = f"{100 * g.cached / g.input:.0f}%" if g.input else "-"
        # cost：本次计算的费用；此处设为 由 f'${g.cost:,.2f}' + (' + unpriced' if g.unpriced else '') 计算得到的值。
        cost = f"${g.cost:,.2f}" + (" + unpriced" if g.unpriced else "")
        # rows.append：追加到集合，留给后续步骤处理。
        rows.append(f"{name:{width}}  {len(g.sessions):>8}  {g.calls:>6}  {g.input / 1e6:>7.2f}M  {cached:>6}  "
                    f"{g.output / 1e6:>7.3f}M  {cost}")
    # 将 rows 返回给调用方；本函数到此结束。
    return rows
