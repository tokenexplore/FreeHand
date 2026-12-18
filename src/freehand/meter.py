# 中文导读｜上下文用量动画：绘制上下文比例条、渐变颜色和精简上下文后的视觉反馈。
# 主流程：计算比例与宽度 → 生成颜色和字符单元 → 结合动画时间 → 输出终端片段。
# 设计原因：绘图只消费已有统计，不修改历史；颜色空间插值让过渡比直接混合 RGB 更均匀。
"""The context bar in the footer, and the slam it plays when the model shrinks its own context.

At rest the bar sits in the footer, filled with the accent. When the model edits its context the bar moves up
to a stage between the activity line and the input, sliding to the left edge with its length unchanged (TRAVEL
frames). There "The model is editing its own context" shimmers behind a breathing diamond for a while (WAIT), the
slam plays, the result line holds (HOLD) and the bar slides back down; the result line then stays in the scrollback
exactly as it was on the stage.

The slam follows a 30 fps keyframe plan (drawn at 60 fps, positions interpolated): the edge pulls back a little
(frames 16-30), slams back to the new level with a light trail (30-44), and on impact (44) the number turns white,
sparks fly above and below and the stage shakes by a column, before a damped wobble settles it. Glow and scaling,
which a terminal cannot draw, become brighter cells and round font-dot sparks; backgrounds stay untouched so the effect
works on any terminal colours.
"""
# 延后求值类型注解：注解先作为字符串保存，避免导入时解析尚未定义的类型；也支持运行时的 Python 3.9 边界。
# 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
from __future__ import annotations

import math
import random
import time
from dataclasses import dataclass

# FPS：fps常量，集中定义以保持各处使用一致；此处设为 30。
# ARM：arm常量，集中定义以保持各处使用一致；此处设为 16。
# GO：go常量，集中定义以保持各处使用一致；此处设为 30。
# HIT：命中常量，集中定义以保持各处使用一致；此处设为 44。
# END：结束常量，集中定义以保持各处使用一致；此处设为 90。
FPS, ARM, GO, HIT, END = 30, 16, 30, 44, 90           # keyframes, in frames of a 30 fps clock
# TRAVEL：travel常量，集中定义以保持各处使用一致；此处设为 10。
TRAVEL = 10                                           # frames to move between the footer and the stage, each way
# WAIT：等待常量，集中定义以保持各处使用一致；此处设为 60。
# HOLD：hold常量，集中定义以保持各处使用一致；此处设为 45。
WAIT, HOLD = 60, 45                                   # frames on the stage before the slam starts and after it ends
# TOTAL：总量常量，集中定义以保持各处使用一致；此处设为 由 2 * TRAVEL + WAIT + END + HOLD 计算得到的值。
TOTAL = 2 * TRAVEL + WAIT + END + HOLD
# BREATH：breath常量，集中定义以保持各处使用一致；此处设为 2.6。
# SWEEP：sweep常量，集中定义以保持各处使用一致；此处设为 3.0。
BREATH, SWEEP = 2.6, 3.0                              # seconds: one pulse of the working dot; the shortest light sweep
# PULSE：pulse常量，集中定义以保持各处使用一致；此处设为 1.2。
PULSE = 1.2                                           # seconds: one breath of the diamond while the edit is under way
# REFRESH：刷新常量，集中定义以保持各处使用一致；此处设为 60。
REFRESH = 60                                          # redraws a second while a slam plays
# STAGE_ROWS：阶段行常量，集中定义以保持各处使用一致；此处设为 4。
STAGE_ROWS = 4                                        # sparks, the label, the bar, sparks
# WHITE：white常量，集中定义以保持各处使用一致；此处设为 文本 '#ffffff'。
WHITE = "#ffffff"


# blend：混色；封装上下文用量动画中的这一处理环节。
# 参数 a：第一个操作数或当前对象。
# 参数 b：第二个操作数或当前对象。
# 参数 t：当前文本片段或时间值。
def blend(a: str, b: str, t: float) -> str:
    # 更新 t，采用 调用 max（0.0, 调用 min（1.0, t） 得到的结果） 得到的结果。
    t = max(0.0, min(1.0, t))
    # x：当前输入值或横坐标；此处设为 遍历并筛选后生成 int(a[i:i + 2], 16)。
    # y：纵坐标或当前行号；此处设为 遍历并筛选后生成 int(b[i:i + 2], 16)。
    # 推导式变量 i：从 (1, 3, 5) 逐项取得；仅在本推导式中使用。
    x, y = [int(a[i:i + 2], 16) for i in (1, 3, 5)], [int(b[i:i + 2], 16) for i in (1, 3, 5)]
    # 将 由 '#' + ''.join((f'{round(u + (v - u) * t):02x}' for u, v in zi… 计算得到的值 返回给调用方；本函数到此结束。
    # 推导式变量 u：从 zip(x, y) 逐项取得；仅在本推导式中使用。
    # 推导式变量 v：从 zip(x, y) 逐项取得；仅在本推导式中使用。
    return "#" + "".join(f"{round(u + (v - u) * t):02x}" for u, v in zip(x, y))


# _oklch：oklch；封装上下文用量动画中的这一处理环节。
# 参数 c：当前字符或组件。
def _oklch(c: str) -> tuple[float, float, float]:
    # r：当前记录或红色通道；此处设为 遍历并筛选后生成 v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1…。
    # g：当前分组或绿色通道；此处设为 遍历并筛选后生成 v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1…。
    # b：第二个操作数或当前对象；此处设为 遍历并筛选后生成 v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1…。
    # 推导式变量 v：从 (int(c[i:i + 2], 16) / 255 for i in (1, 3, 5)) 逐项取得；仅在本推导式中使用。
    # 推导式变量 i：从 (1, 3, 5) 逐项取得；仅在本推导式中使用。
    r, g, b = [(v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4) for v in
               (int(c[i:i + 2], 16) / 255 for i in (1, 3, 5))]
    # l：l；此处设为 遍历并筛选后生成 x ** (1 / 3)。
    # m：当前元数据或正则匹配结果；此处设为 遍历并筛选后生成 x ** (1 / 3)。
    # s：当前字符串或状态对象；此处设为 遍历并筛选后生成 x ** (1 / 3)。
    # 推导式变量 x：从 (0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * … 逐项取得；仅在本推导式中使用。
    l, m, s = [(x ** (1 / 3)) for x in (0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b,
                                        0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b,
                                        0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b)]
    # L：l常量，集中定义以保持各处使用一致；此处设为 由 0.2104542553 * l + 0.793617785 * m - 0.0040720468 * s 计算得到的值。
    # a：第一个操作数或当前对象；此处设为 由 1.9779984951 * l - 2.428592205 * m + 0.4505937099 * s 计算得到的值。
    # bb：bb；此处设为 由 0.0259040371 * l + 0.7827717662 * m - 0.808675766 * s 计算得到的值。
    L, a, bb = (0.2104542553 * l + 0.7936177850 * m - 0.0040720468 * s, 1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s,
                0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s)
    # 将 包含 3 项的元组 返回给调用方；本函数到此结束。
    return L, math.hypot(a, bb), math.atan2(bb, a)


# _hex：hex；封装上下文用量动画中的这一处理环节。
# 参数 L：l常量，集中定义以保持各处使用一致。
# 参数 C：c常量，集中定义以保持各处使用一致。
# 参数 h：会话根目录或当前句柄。
def _hex(L: float, C: float, h: float) -> str | None:
    # a：第一个操作数或当前对象；此处设为 由 C * math.cos(h) 计算得到的值。
    # b：第二个操作数或当前对象；此处设为 由 C * math.sin(h) 计算得到的值。
    a, b = C * math.cos(h), C * math.sin(h)
    # l：l；此处设为 遍历并筛选后生成 x ** 3。
    # m：当前元数据或正则匹配结果；此处设为 遍历并筛选后生成 x ** 3。
    # s：当前字符串或状态对象；此处设为 遍历并筛选后生成 x ** 3。
    # 推导式变量 x：从 (L + 0.3963377774 * a + 0.2158037573 * b, L - 0.105561… 逐项取得；仅在本推导式中使用。
    l, m, s = [x ** 3 for x in (L + 0.3963377774 * a + 0.2158037573 * b, L - 0.1055613458 * a - 0.0638541728 * b,
                                L - 0.0894841775 * a - 1.2914855480 * b)]
    # rgb：rgb；此处设为 包含 3 项的元组。
    rgb = (4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s, -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
           -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s)
    # 分支条件：调用 any（遍历并筛选后生成 v < -0.0001 or v > 1 + 0.0001） 得到的结果。
    # 推导式变量 v：从 rgb 逐项取得；仅在本推导式中使用。
    if any(v < -1e-4 or v > 1 + 1e-4 for v in rgb):
        # 将 空值 None 返回给调用方；本函数到此结束。
        return None
    # 将 由 '#' + ''.join((f'{round(255 * (12.92 * v if v <= 0.0031308 el… 计算得到的值 返回给调用方；本函数到此结束。
    # 推导式变量 v：从 (min(max(v, 0.0), 1.0) for v in rgb) 逐项取得；仅在本推导式中使用。
    # 推导式变量 v：从 rgb 逐项取得；仅在本推导式中使用。
    return "#" + "".join(f"{round(255 * (12.92 * v if v <= 0.0031308 else 1.055 * max(v, 0) ** (1 / 2.4) - 0.055)):02x}"
                         for v in (min(max(v, 0.0), 1.0) for v in rgb))


# tint：调色；封装上下文用量动画中的这一处理环节。
# 参数 grey：grey。
# 参数 colour：颜色值。
# 参数 t：当前文本片段或时间值。
# 参数 lift：lift。
def tint(grey: str, colour: str, t: float, lift: float = 0.0) -> str:
    """From *grey* (its lightness only) to *colour* along that colour's own hue, so every step in between is the same
    colour, only greyer, never drifting toward yellow or blue the way a plain RGB blend does. *lift* moves the far end's
    lightness; chroma is trimmed where the terminal's sRGB cannot show it."""
    # 更新 t，采用 调用 max（0.0, 调用 min（1.0, t） 得到的结果） 得到的结果。
    t = max(0.0, min(1.0, t))
    # l0：l0；此处设为 调用 _oklch（grey） 得到的结果 中 0 对应的部分。
    # l1：l1；此处设为 调用 _oklch（colour） 得到的结果。
    # c1：c1；此处设为 调用 _oklch（colour） 得到的结果。
    # h：会话根目录或当前句柄；此处设为 调用 _oklch（colour） 得到的结果。
    l0, (l1, c1, h) = _oklch(grey)[0], _oklch(colour)
    # L：l常量，集中定义以保持各处使用一致；此处设为 由 l0 + (l1 + lift - l0) * t 计算得到的值。
    # C：c常量，集中定义以保持各处使用一致；此处设为 由 c1 * t 计算得到的值。
    L, C = l0 + (l1 + lift - l0) * t, c1 * t
    # 循环条件：C 大于 0 且 调用 _hex（L, C） 得到的结果 是同一对象 空值 None；退出由条件变化、break 或返回控制。
    while C > 0 and _hex(L, C, h) is None:
        # 更新 C：C -= 0.005；在原有值上应用本次变化。
        C -= 0.005
    # 将 调用 _hex（L, 调用 max（C, 0.0） 得到的结果） 得到的结果 或 调用 blend（grey, colour） 得到的结果 返回给调用方；本函数到此结束。
    return _hex(L, max(C, 0.0), h) or blend(grey, colour, t)


# shimmer：shimmer；封装上下文用量动画中的这一处理环节。
# 参数 n：数量或长度。
# 参数 secs：秒数。
# 参数 p：当前路径或处理对象。
# 参数 dark：深色。
def shimmer(n: int, secs: float, p: dict[str, str], dark: bool) -> list[str]:
    """Colours for n letters with a band of light sweeping slowly along them: grey letters lit toward white on a dark
    terminal, toward the text colour on a light one. No hue at all, so nothing in between can look muddy."""
    # peak：peak；此处设为 按 dark 选择两个候选值之一。
    peak = WHITE if dark else p["text"]
    # period：period；此处设为 调用 max（SWEEP, 由 (n + 8) / 9 计算得到的值） 得到的结果。
    period = max(SWEEP, (n + 8) / 9)                  # about nine letters a second, at least SWEEP seconds a pass
    # centre：centre；此处设为 由 secs % period / period * (n + 8) - 4 计算得到的值。
    centre = ((secs % period) / period) * (n + 8) - 4
    # out：逐步构建的输出；此处设为 空列表。
    out = []
    # 遍历 生成整数遍历范围（n）；逐项处理以保留条目之间的对应关系。
    # 循环变量 i：当前遍历位置。
    for i in range(n):
        # lit：字面文本；此处设为 由 max(0.0, 1 - abs(i - centre) / 5) ** 1.2 计算得到的值。
        lit = max(0.0, 1 - abs(i - centre) / 5) ** 1.2
        # out.append：追加到集合，留给后续步骤处理。
        out.append(blend(p["dim"], peak, 0.9 * lit))
    # 将 out 返回给调用方；本函数到此结束。
    return out


# is_dark：判断是否深色；封装上下文用量动画中的这一处理环节。
# 参数 p：当前路径或处理对象。
def is_dark(p: dict[str, str]) -> bool:
    # 将 调用 _oklch（p['text']） 得到的结果 中 0 对应的部分 大于 0.6 返回给调用方；本函数到此结束。
    return _oklch(p["text"])[0] > 0.6


# hot：高亮；封装上下文用量动画中的这一处理环节。
# 参数 p：当前路径或处理对象。
def hot(p: dict[str, str]) -> str:
    """What a flash of light heads for: white on a dark terminal; on a light one white would vanish, so the text."""
    # 将 按 调用 is_dark（p） 得到的结果 选择两个候选值之一 返回给调用方；本函数到此结束。
    return WHITE if is_dark(p) else p["text"]


# ease：ease；封装上下文用量动画中的这一处理环节。
# 参数 u：当前用量或归一化进度。
def ease(u: float) -> float:
    # 更新 u，采用 调用 max（0.0, 调用 min（1.0, u） 得到的结果） 得到的结果。
    u = max(0.0, min(1.0, u))
    # 将 由 u * u * (3 - 2 * u) 计算得到的值 返回给调用方；本函数到此结束。
    return u * u * (3 - 2 * u)


# KINDS：kinds常量，集中定义以保持各处使用一致；此处设为 包含 3 项的元组。
KINDS = ("line", "wide", "block")                     # a thin line; a longer thin line; a solid bar in 1/8 cells
# PARTS：片段常量，集中定义以保持各处使用一致；此处设为 文本 ' ▏▎▍▌▋▊▉█'。
PARTS = " ▏▎▍▌▋▊▉█"


# bar_width：进度条宽度；封装上下文用量动画中的这一处理环节。
# 参数 columns：终端可用列数。
# 参数 kind：条目或事件类型。
def bar_width(columns: int, kind: str = "line") -> int:
    """How many cells the footer's bar gets in a footer this wide (0: no room for a bar)."""
    # 分支条件：columns 小于 72。
    if columns < 72:
        # 将 0 返回给调用方；本函数到此结束。
        return 0
    # 分支条件：kind 等于 文本 'wide'。
    if kind == "wide":
        # 将 按 columns 小于 90 选择两个候选值之一 返回给调用方；本函数到此结束。
        return 16 if columns < 90 else 24 if columns < 100 else 40 if columns < 140 else 48
    # 将 按 columns 小于 90 选择两个候选值之一 返回给调用方；本函数到此结束。
    return 12 if columns < 90 else 16 if columns < 100 else 24 if columns < 140 else 32


# Cell：集中管理Cell相关状态与操作。
@dataclass
class Cell:
    # ch：当前字符；此处先声明类型，实际值由后续流程提供。
    ch: str
    # fg：fg；此处设为 空值 None。
    fg: str | None = None
    # bg：bg；此处设为 空值 None。
    bg: str | None = None
    # bold：bold；此处设为 假值 False。
    bold: bool = False

    # style：样式；封装上下文用量动画中的这一处理环节。
    def style(self) -> str:
        # 将 拼接片段：' '（遍历并筛选后生成 s） 返回给调用方；本函数到此结束。
        # 推导式变量 s：从 (f'fg:{self.fg}' if self.fg else '', f'bg:{self.bg}' i… 逐项取得；仅在本推导式中使用。
        return " ".join(s for s in (f"fg:{self.fg}" if self.fg else "", f"bg:{self.bg}" if self.bg else "",
                                    "bold" if self.bold else "") if s)


# Slam：集中管理Slam相关状态与操作。
class Slam:
    """One context edit, from the share of the window in use before it to the share after (0..1). `note` follows
    the label once it lands, e.g. "48.2K → ≈9.6K tokens (-80%)"; `by_model` is False when the user edited it."""

    # __init__：初始化对象状态；把跨方法共享的数据保存在实例字段中。
    # 参数 before：变更前的状态。
    # 参数 after：变更后的状态。
    # 参数 note：补充说明。
    # 参数 start：起始位置或起始状态。
    # 参数 by_model：依据模型。
    def __init__(self, before: float, after: float, note: str = "", start: float | None = None,
                 by_model: bool = True) -> None:
        # self.a：第一个操作数或当前对象；此处设为 由 max(0.0, min(1.0, before)) * 100 计算得到的值。
        # self.b：第二个操作数或当前对象；此处设为 由 max(0.0, min(1.0, after)) * 100 计算得到的值。
        # self.note：补充说明；此处设为 note。
        self.a, self.b, self.note = max(0.0, min(1.0, before)) * 100, max(0.0, min(1.0, after)) * 100, note
        # self.doing：当前活动；此处设为 按 by_model 选择两个候选值之一。
        # self.done_label：完成标签；此处设为 按 by_model 选择两个候选值之一。
        self.doing, self.done_label = (("The model is editing its own context", "The model edited its own context")
                                       if by_model else ("Loading your edited context", "You edited the context"))
        # self.t0：计时起点；此处设为 按 start 是同一对象 空值 None 选择两个候选值之一。
        self.t0 = time.monotonic() if start is None else start
        # rnd：rnd；此处设为 调用 random.Random（44） 得到的结果。
        rnd = random.Random(44)
        # self.sparks：sparks；此处设为 空列表。
        self.sparks = []                                  # (columns per frame, rows per frame, life, delay)
        # 遍历 生成整数遍历范围（24）；逐项处理以保留条目之间的对应关系。
        # 循环变量 _：内部辅助操作。
        for _ in range(24):
            # ang：ang；此处设为 调用 math.radians（由 rnd.random() * 360 计算得到的值） 得到的结果。
            # v：遍历时对应的值；此处设为 由 0.5 + rnd.random() * 1.2 计算得到的值。
            ang, v = math.radians(rnd.random() * 360), 0.5 + rnd.random() * 1.2
            # self.sparks.append：追加到集合，留给后续步骤处理。
            self.sparks.append((math.cos(ang) * v * 1.3, math.sin(ang) * v * 0.22, 14 + rnd.random() * 16, rnd.random() * 3))
        # self.top_speed：topspeed；此处设为 调用 max（遍历并筛选后生成 abs(self.edge(f) - self.edge(f - 1))） 得到的结果 或 1.0。
        # 推导式变量 f：从 range(GO, HIT + 1) 逐项取得；仅在本推导式中使用。
        self.top_speed = max(abs(self.edge(f) - self.edge(f - 1)) for f in range(GO, HIT + 1)) or 1.0

    # clock：时钟；封装上下文用量动画中的这一处理环节。
    # 参数 now：当前时刻。
    def clock(self, now: float | None = None) -> float:
        """Frames since the bar started moving up: travel, wait, slam, hold and travel back."""
        # 将 由 ((time.monotonic() if now is None else now) - self.t0) * FPS 计算得到的值 返回给调用方；本函数到此结束。
        return ((time.monotonic() if now is None else now) - self.t0) * FPS

    # done：完成；封装上下文用量动画中的这一处理环节。
    # 参数 now：当前时刻。
    def done(self, now: float | None = None) -> bool:
        # 将 调用 self.clock（now） 得到的结果 不小于 TOTAL 返回给调用方；本函数到此结束。
        return self.clock(now) >= TOTAL

    # line：行；封装上下文用量动画中的这一处理环节。
    # 参数 p：当前路径或处理对象。
    def line(self, p: dict[str, str]) -> list[Cell]:
        """The result line, cell for cell as the scrollback prints it once the stage closes."""
        # cells：终端显示单元；此处设为 由 [Cell(' '), Cell('◆', p['text']), Cell(' ')] + [Cell(ch, p['t… 计算得到的值。
        # 推导式变量 ch：从 self.done_label 逐项取得；仅在本推导式中使用。
        cells = [Cell(" "), Cell("◆", p["text"]), Cell(" ")] + [Cell(ch, p["text"], bold=True) for ch in self.done_label]
        # 分支条件：self.note。
        if self.note:
            # 更新 cells：cells += [Cell(ch, p['dim']) for ch in ' · '] + [Cell(ch, p['…；在原有值上应用本次变化。
            # 推导式变量 ch：从 ' · ' 逐项取得；仅在本推导式中使用。
            # 推导式变量 ch：从 self.note 逐项取得；仅在本推导式中使用。
            cells += [Cell(ch, p["dim"]) for ch in " · "] + [Cell(ch, p["text"]) for ch in self.note]
        # 将 cells 返回给调用方；本函数到此结束。
        return cells

    # edge：edge；封装上下文用量动画中的这一处理环节。
    # 参数 f：当前文件句柄或回调。
    def edge(self, f: float) -> float:
        """Where the bar ends at slam frame f (travel excluded), in percent."""
        # 分支条件：f 小于 ARM。
        if f < ARM:
            # 将 self.a 返回给调用方；本函数到此结束。
            return self.a
        # pull：拉取；此处设为 调用 min（2.5, 由 (100 - self.a) / 2 计算得到的值） 得到的结果。
        pull = min(2.5, (100 - self.a) / 2)
        # 分支条件：f 小于 GO。
        if f < GO:
            # 将 由 self.a + pull * (1 - (1 - (f - ARM) / (GO - ARM)) ** 3) 计算得到的值 返回给调用方；本函数到此结束。
            return self.a + pull * (1 - (1 - (f - ARM) / (GO - ARM)) ** 3)
        # 分支条件：f 小于 HIT。
        if f < HIT:
            # 将 由 self.a + pull + (self.b - self.a - pull) * ((f - GO) / (HIT -… 计算得到的值 返回给调用方；本函数到此结束。
            return self.a + pull + (self.b - self.a - pull) * ((f - GO) / (HIT - GO)) ** 4
        # t：当前文本片段或时间值；此处设为 由 f - HIT 计算得到的值。
        t = f - HIT
        # 将 调用 max（0.0, 由 self.b + 2.6 * math.exp(-t / 5) * math.s…） 得到的结果 返回给调用方；本函数到此结束。
        return max(0.0, self.b + 2.6 * math.exp(-t / 5) * math.sin(t * 0.8))


# ramp：ramp；封装上下文用量动画中的这一处理环节。
# 参数 stops：渐变控制点。
# 参数 t：当前文本片段或时间值。
def ramp(stops: list[str], t: float) -> str:
    """The colour at t (0..1) along *stops*, which are spread evenly."""
    # 更新 t，采用 由 max(0.0, min(1.0, t)) * (len(stops) - 1) 计算得到的值。
    t = max(0.0, min(1.0, t)) * (len(stops) - 1)
    # i：当前遍历位置；此处设为 调用 min（转换成整数（t）, 由 len(stops) - 2 计算得到的值） 得到的结果。
    i = min(int(t), len(stops) - 2)
    # 将 调用 blend（stops 中 i 对应的部分, stops 中 由 i + 1 计算得到的值 对应的部分） 得到的结果 返回给调用方；本函数到此结束。
    return blend(stops[i], stops[i + 1], t - i)


# spectrum：spectrum；封装上下文用量动画中的这一处理环节。
# 参数 p：当前路径或处理对象。
def spectrum(p: dict[str, str]) -> list[str]:
    """The logo's spectrum in this palette, from the ribbon's left tip to its right one (drawn in brand.mark only)."""
    # 将 遍历并筛选后生成 p[f's{i}'] 返回给调用方；本函数到此结束。
    # 推导式变量 i：从 range(1, 9) 逐项取得；仅在本推导式中使用。
    return [p[f"s{i}"] for i in range(1, 9)]


# gradient：渐变；封装上下文用量动画中的这一处理环节。
# 参数 p：当前路径或处理对象。
# 参数 k：遍历时的键或位置。
# 参数 n：数量或长度。
def gradient(p: dict[str, str], k: int, n: int) -> str:
    """The fill of cell k of an n-cell bar: the accent, the same in every cell. The logo's spectrum is kept for the
    mark in the welcome; a bar that is on screen all day stays one calm colour."""
    # 将 转成小写便于比较：p['accent'] 返回给调用方；本函数到此结束。
    return p["accent"].lower()                            # as blend() writes colours, which is what cells hold


# bar：进度条；封装上下文用量动画中的这一处理环节。
# 参数 pct：占比。
# 参数 n：数量或长度。
# 参数 p：当前路径或处理对象。
# 参数 heat：热度。
# 参数 head：保留的头部。
# 参数 trail：轨迹。
# 参数 glint：闪光。
# 参数 afterglow：余辉。
# 参数 freed：释放量。
# 参数 kind：条目或事件类型。
def bar(pct: float, n: int, p: dict[str, str], heat: float = 0.0, head: float = 0.0, trail: float = 0.0,
        glint: float = 0.0, afterglow: float = 0.0, freed: float = 0.0, kind: str = "line") -> list[Cell]:
    """n cells filled to pct percent with the gradient, plus the slam's light: heat whitens the fill toward its end,
    head the end itself, trail lights cells behind a moving edge, glint the cells around it at impact.
    A line ends on a whole cell; a block bar ends to an eighth of a cell, its edge cell split between the fill
    (foreground of a partial block) and the track (background)."""
    # 分支条件：kind 等于 文本 'block'。
    if kind == "block":
        # 将 调用 _block（pct, n） 得到的结果 返回给调用方；本函数到此结束。
        return _block(pct, n, p, heat, head, trail, glint, afterglow, freed)
    # ke：ke；此处设为 由 pct / 100 * n 计算得到的值。
    ke = pct / 100 * n
    # ek：ek；此处设为 调用 min（由 n - 1 计算得到的值, 转换成整数（ke）） 得到的结果。
    # fr：fr；此处设为 由 ke - int(ke) 计算得到的值。
    ek, fr = min(n - 1, int(ke)), ke - int(ke)
    # last：最后一项或上次状态；此处设为 调用 max（按 fr >= 0.5 或 ke >= n 选择两个候选值之一, 按 pct 不小于 0.5 …） 得到的结果。
    last = max(ek if fr >= 0.5 or ke >= n else ek - 1, 0 if pct >= 0.5 else -1)   # any use at all shows one cell
    # cells：终端显示单元；此处设为 空列表。
    cells: list[Cell] = []
    # 遍历 生成整数遍历范围（n）；逐项处理以保留条目之间的对应关系。
    # 循环变量 k：遍历时的键或位置。
    for k in range(n):
        # 分支条件：k 不大于 last。
        if k <= last:                                     # the bar always ends on a whole cell
            # toward：toward；此处设为 调用 min（1.0, 由 (k + 0.5) / max(ke, 1) 计算得到的值） 得到的结果。
            toward = min(1.0, (k + 0.5) / max(ke, 1))
            # c：当前字符或组件；此处设为 调用 blend（调用 gradient（p, k） 得到的结果, WHITE） 得到的结果。
            c = blend(gradient(p, k, n), WHITE, heat * (0.2 + 0.65 * toward * toward))
            # 分支条件：k 等于 last 且 head 大于 0.02。
            if k == last and head > 0.02:
                # 更新 c，采用 调用 blend（c, WHITE） 得到的结果。
                c = blend(c, WHITE, head)
            # cells.append：追加到集合，留给后续步骤处理。
            cells.append(Cell("━", c))
            # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
            continue
        # d：当前目录或记录；此处设为 由 k + 0.5 - ke 计算得到的值。
        c, d = p["rule"], k + 0.5 - ke
        # 分支条件：trail 大于 0.5 且 d 小于 trail。
        if trail > 0.5 and d < trail:
            # 更新 c，采用 调用 blend（c, 调用 blend（调用 gradient（p, k） 得到的结果, WHITE） 得到的…） 得到的结果。
            c = blend(c, blend(gradient(p, k, n), WHITE, 0.55 + heat * 0.4), (1 - d / trail) ** 1.1)
        # 分支条件：afterglow 大于 0 且 k 小于 freed。
        elif afterglow > 0 and k < freed:
            # 更新 c，采用 调用 blend（c, 调用 gradient（p, k） 得到的结果） 得到的结果。
            c = blend(c, gradient(p, k, n), 0.4 * afterglow * max(0.0, 1 - d / max(2.0, (freed - ke) * 0.7)))
        # cells.append：追加到集合，留给后续步骤处理。
        cells.append(Cell("━", c))
    # 分支条件：glint 大于 0.05。
    if glint > 0.05:
        # 遍历 同时取得序号和元素（cells）；逐项处理以保留条目之间的对应关系。
        # 循环变量 cell：显示单元。
        for k, cell in enumerate(cells):
            # g：当前分组或绿色通道；此处设为 由 glint * max(0.0, 1 - abs(k + 0.5 - ke) / 4) 计算得到的值。
            g = glint * max(0.0, 1 - abs(k + 0.5 - ke) / 4)
            # 分支条件：g 大于 0.05 且 cell.fg。
            if g > 0.05 and cell.fg:
                # 更新 cell.fg，写入 调用 blend（cell.fg, WHITE） 得到的结果。
                cell.fg = blend(cell.fg, WHITE, g)
    # 将 cells 返回给调用方；本函数到此结束。
    return cells


# _block：内容块；封装上下文用量动画中的这一处理环节。
# 参数 pct：占比。
# 参数 n：数量或长度。
# 参数 p：当前路径或处理对象。
# 参数 heat：热度。
# 参数 head：保留的头部。
# 参数 trail：轨迹。
# 参数 glint：闪光。
# 参数 afterglow：余辉。
# 参数 freed：释放量。
def _block(pct: float, n: int, p: dict[str, str], heat: float, head: float, trail: float, glint: float,
           afterglow: float, freed: float) -> list[Cell]:
    # ke：ke；此处设为 调用 max（由 pct / 100 * n 计算得到的值, 按 pct 大于 0.25 选择两个候选值之一） 得到的结果。
    ke = max(pct / 100 * n, 1 / 8 if pct > 0.25 else 0.0)  # any use at all shows a sliver
    # edge：edge；此处设为 调用 max（0, 调用 min（由 n - 1 计算得到的值, 由 math.ceil(ke) - 1 计…） 得到的结果。
    edge = max(0, min(n - 1, math.ceil(ke) - 1))
    # cells：终端显示单元；此处设为 空列表。
    cells: list[Cell] = []
    # 遍历 生成整数遍历范围（n）；逐项处理以保留条目之间的对应关系。
    # 循环变量 k：遍历时的键或位置。
    for k in range(n):
        # toward：toward；此处设为 调用 min（1.0, 由 (k + 0.5) / max(ke, 1) 计算得到的值） 得到的结果。
        toward = min(1.0, (k + 0.5) / max(ke, 1))
        # fill：填充；此处设为 调用 blend（调用 gradient（p, k） 得到的结果, WHITE） 得到的结果。
        fill = blend(gradient(p, k, n), WHITE, heat * (0.2 + 0.65 * toward * toward))
        # 分支条件：k 等于 edge 且 head 大于 0.02。
        if k == edge and head > 0.02:
            # 更新 fill，采用 调用 blend（fill, WHITE） 得到的结果。
            fill = blend(fill, WHITE, head)
        # g：当前分组或绿色通道；此处设为 由 glint * max(0.0, 1 - abs(k + 0.5 - ke) / 4) 计算得到的值。
        g = glint * max(0.0, 1 - abs(k + 0.5 - ke) / 4)
        # 分支条件：g 大于 0.05。
        if g > 0.05:
            # 更新 fill，采用 调用 blend（fill, WHITE） 得到的结果。
            fill = blend(fill, WHITE, g)
        # track：跟踪；此处设为 p 中 文本 'rule' 对应的部分。
        # d：当前目录或记录；此处设为 由 k + 0.5 - ke 计算得到的值。
        track, d = p["rule"], k + 0.5 - ke
        # 分支条件：trail 大于 0.5 且 0 小于 d，且 小于 trail。
        if trail > 0.5 and 0 < d < trail:
            # 更新 track，采用 调用 blend（track, 调用 blend（调用 gradient（p, k） 得到的结果, WHITE）…） 得到的结果。
            track = blend(track, blend(gradient(p, k, n), WHITE, 0.55 + heat * 0.4), (1 - d / trail) ** 1.1)
        # 分支条件：afterglow 大于 0 且 k 小于 freed 且 d 大于 0。
        elif afterglow > 0 and k < freed and d > 0:
            # 更新 track，采用 调用 blend（track, 调用 gradient（p, k） 得到的结果） 得到的结果。
            track = blend(track, gradient(p, k, n), 0.4 * afterglow * max(0.0, 1 - d / max(2.0, (freed - ke) * 0.7)))
        # eighths：eighths；此处设为 调用 round（由 min(1.0, max(0.0, ke - k)) * 8 计算得到的值） 得到的结果。
        eighths = round(min(1.0, max(0.0, ke - k)) * 8)
        # cells.append：追加到集合，留给后续步骤处理。
        cells.append(Cell("█", fill) if eighths >= 8 else Cell("█", track) if eighths <= 0
                     else Cell(PARTS[eighths], fill, track))
    # 将 cells 返回给调用方；本函数到此结束。
    return cells


# footer：页脚；封装上下文用量动画中的这一处理环节。
# 参数 level：级别。
# 参数 n：数量或长度。
# 参数 p：当前路径或处理对象。
# 参数 kind：条目或事件类型。
def footer(level: float, n: int, p: dict[str, str], kind: str = "line") -> list[Cell]:
    """The footer's bar at rest, then a space and the percentage."""
    # 将 由 bar(level * 100, n, p, kind=kind) + [Cell(' ')] + [Cell(ch, p… 计算得到的值 返回给调用方；本函数到此结束。
    # 推导式变量 ch：从 f'{round(level * 100):>3}%' 逐项取得；仅在本推导式中使用。
    return bar(level * 100, n, p, kind=kind) + [Cell(" ")] + [Cell(ch, p["dim"]) for ch in f"{round(level * 100):>3}%"]


# stage：阶段；封装上下文用量动画中的这一处理环节。
# 参数 slam：slam。
# 参数 width：可用显示宽度。
# 参数 p：当前路径或处理对象。
# 参数 origin：来源。
# 参数 now：当前时刻。
# 参数 kind：条目或事件类型。
def stage(slam: Slam, width: int, p: dict[str, str], origin: tuple[int, int], now: float | None = None,
          kind: str = "line") -> list[list[Cell]]:
    """The rows between the activity line and the input while a slam plays: sparks, the label, the bar, sparks.
    `origin` is (column, cells) of the bar in the footer, where it travels from and back to."""
    # g：当前分组或绿色通道；此处设为 调用 slam.clock（now） 得到的结果。
    g = slam.clock(now)
    # f：当前文件句柄或回调；此处设为 由 g - TRAVEL - WAIT 计算得到的值。
    f = g - TRAVEL - WAIT                                 # the slam's own frame; negative while it waits
    # rows：行记录或屏幕行数；此处设为 遍历并筛选后生成 [Cell(' ') for _ in range(width)]。
    # 推导式变量 _：从 range(width) 逐项取得；仅在本推导式中使用。
    # 推导式变量 _：从 range(STAGE_ROWS) 逐项取得；仅在本推导式中使用。
    rows = [[Cell(" ") for _ in range(width)] for _ in range(STAGE_ROWS)]
    # tx：tx；此处设为 10。
    # tn：tn；此处设为 origin 中 1 对应的部分。
    tx, tn = 10, origin[1]                                # slides to the left edge; its length never changes
    # pct：占比；此处设为 slam.a。
    # heat：热度；此处设为 0.0。
    # head：保留的头部；此处设为 0.0。
    # trail：轨迹；此处设为 0.0。
    # glint：闪光；此处设为 0.0。
    # afterglow：余辉；此处设为 0.0。
    # hit：命中；此处设为 假值 False。
    pct, heat, head, trail, glint, afterglow, hit = slam.a, 0.0, 0.0, 0.0, 0.0, 0.0, False
    # 分支条件：g 小于 TRAVEL。
    if g < TRAVEL:                                        # rising from the footer
        # u：当前用量或归一化进度；此处设为 调用 ease（由 g / TRAVEL 计算得到的值） 得到的结果。
        u = ease(g / TRAVEL)
        # x：当前输入值或横坐标；此处设为 调用 round（由 origin[0] + (tx - origin[0]) * u 计算得到的值） 得到的结果。
        # n：数量或长度；此处设为 调用 max（4, 调用 round（由 origin[1] + (tn - origin[1]) * u …） 得到的结果。
        x, n = round(origin[0] + (tx - origin[0]) * u), max(4, round(origin[1] + (tn - origin[1]) * u))
    # 分支条件：f 小于 由 END + HOLD 计算得到的值。
    elif f < END + HOLD:                                  # waiting, slamming, then holding the result
        # ht：高度；此处设为 由 f - HIT 计算得到的值。
        x, n, hit, ht = tx, tn, f >= HIT, f - HIT
        # 更新 pct，采用 调用 slam.edge（f） 得到的结果。
        pct = slam.edge(f)
        # span：span；此处设为 调用 max（由 slam.a / max(slam.b, 0.1) - 1 计算得到的值, 0.01） 得到的结果。
        span = max(slam.a / max(slam.b, 0.1) - 1, 0.01)
        # fade：fade；此处设为 按 hit 选择两个候选值之一。
        fade = max(0.0, 1 - ht / (END - HIT - 6)) if hit else 1.0
        # 更新 heat，采用 由 fade * (math.exp(-ht / 14) if hit else 0.12 * min(1.0, max(0.… 计算得到的值。
        heat = fade * (math.exp(-ht / 14) if hit else 0.12 * min(1.0, max(0.0, (f - ARM) / (GO - ARM))) if f < GO
                       else max(0.12, (slam.a / max(pct, slam.b, 0.1) - 1) / span))
        # speed：speed；此处设为 按 hit 选择两个候选值之一。
        speed = 0 if hit else abs(slam.edge(f) - slam.edge(f - 1)) / slam.top_speed
        # 更新 head，采用 由 fade * (math.exp(-ht / 5) if hit else 0.3 * min(1.0, max(0.0,… 计算得到的值。
        head = fade * (math.exp(-ht / 5) if hit else 0.3 * min(1.0, max(0.0, (f - ARM) / (GO - ARM)))
                       + 0.7 * min(1.0, speed * 1.5))
        # 更新 trail，采用 调用 min（由 n * 0.5 计算得到的值, 由 speed * n * 0.6 计算得到的值） 得到的结果。
        trail = min(n * 0.5, speed * n * 0.6)
        # 更新 glint，采用 按 hit 且 ht 小于 9 选择两个候选值之一。
        glint = math.exp(-ht / 2.2) if hit and ht < 9 else 0.0
        # 更新 afterglow，采用 按 hit 不成立 且 f 不小于 GO 选择两个候选值之一。
        afterglow = 1.0 if (not hit and f >= GO) else 0.0
    else:                                                 # going back down
        # 更新 u，采用 调用 ease（由 (g - TRAVEL - WAIT - END - HOLD) / TRAVEL 计算得…） 得到的结果。
        u = ease((g - TRAVEL - WAIT - END - HOLD) / TRAVEL)
        # 更新 pct，采用 slam.b。
        pct = slam.b
        # 更新 x, n，采用 包含 2 项的元组。
        x, n = round(tx + (origin[0] - tx) * u), max(4, round(tn + (origin[1] - tn) * u))
    # 更新 x，采用 调用 max（0, 调用 min（x, 由 width - n - 6 计算得到的值） 得到的结果） 得到的结果。
    x = max(0, min(x, width - n - 6))

    # 分支条件：f 不小于 HIT。
    if f >= HIT:                                          # the result line, the diamond flashing white as it lands
        # label：用于显示的简短标签；此处设为 调用 slam.line（p） 得到的结果。
        label = slam.line(p)
        # 更新 label[1]，写入 调用 Cell（文本 '◆', 调用 blend（p 中 'text' 对应的部分, 调用 hot（p） 得到…） 得到的结果。
        label[1] = Cell("◆", blend(p["text"], hot(p), math.exp(-(f - HIT) / 4)), bold=f - HIT < 12)
    else:                                                 # under way: a breathing diamond, the words shimmering
        # secs：秒数；此处设为 由 g / FPS 计算得到的值。
        secs = g / FPS
        # pulse：pulse；此处设为 由 0.5 - 0.5 * math.cos(2 * math.pi * secs / PULSE) 计算得到的值。
        pulse = 0.5 - 0.5 * math.cos(2 * math.pi * secs / PULSE)
        # mark：显示标记；此处设为 调用 Cell（文本 '◇◈◆' 中 调用 min（2, int(pulse * 3)） 得到的结果 对应的部…） 得到的结果。
        mark = Cell("◇◈◆"[min(2, int(pulse * 3))], blend(p["dim"], hot(p), 0.2 + 0.8 * pulse), bold=pulse > 0.66)
        # 更新 label，采用 由 [Cell(' '), mark, Cell(' ')] + [Cell(ch, c) for ch, c in zip(… 计算得到的值。
        # 推导式变量 ch：从 zip(slam.doing, shimmer(len(slam.doing), secs, p, is_d… 逐项取得；仅在本推导式中使用。
        # 推导式变量 c：从 zip(slam.doing, shimmer(len(slam.doing), secs, p, is_d… 逐项取得；仅在本推导式中使用。
        label = [Cell(" "), mark, Cell(" ")] + [Cell(ch, c) for ch, c in
                                                zip(slam.doing, shimmer(len(slam.doing), secs, p, is_dark(p)))]
    # 遍历 同时取得序号和元素（label 中 :width 对应的部分）；逐项处理以保留条目之间的对应关系。
    # 循环变量 i：当前遍历位置。
    # 循环变量 cell：显示单元。
    for i, cell in enumerate(label[:width]):
        # 更新 rows[1][i]，写入 cell。
        rows[1][i] = cell
    # 分支条件：x 不小于 8。
    if x >= 8:                                            # the label sits where it sits in the footer
        # 遍历 同时取得序号和元素（文本 'context'）；逐项处理以保留条目之间的对应关系。
        # 循环变量 ch：当前字符。
        for i, ch in enumerate("context"):
            # 更新 rows[2][x - 8 + i]，写入 调用 Cell（ch, p 中 文本 'dim' 对应的部分） 得到的结果。
            rows[2][x - 8 + i] = Cell(ch, p["dim"])
    # 遍历 同时取得序号和元素（调用 bar（pct, n） 得到的结果）；逐项处理以保留条目之间的对应关系。
    for i, cell in enumerate(bar(pct, n, p, heat, head, trail, glint, afterglow, slam.a / 100 * n, kind)):
        # 更新 rows[2][x + i]，写入 cell。
        rows[2][x + i] = cell
    # number：编号；此处设为 按变量插值得到的文本。
    number = f"{round(pct):>3}%"
    # ns：ns；此处设为 遍历并筛选后生成 Cell(ch, blend(p['dim'], hot(p), heat), bold=he…。
    # 推导式变量 ch：从 number 逐项取得；仅在本推导式中使用。
    ns = [Cell(ch, blend(p["dim"], hot(p), heat), bold=heat > 0.3) for ch in number]
    # 遍历 同时取得序号和元素（ns）；逐项处理以保留条目之间的对应关系。
    for i, cell in enumerate(ns):
        # 分支条件：由 x + n + 1 + i 计算得到的值 小于 width。
        if x + n + 1 + i < width:
            # 更新 rows[2][x + n + 1 + i]，写入 cell。
            rows[2][x + n + 1 + i] = cell

    # 分支条件：hit。
    if hit:                                               # sparks: round font dots with a short fading tail
        # tip：tip；此处设为 由 x + slam.b / 100 * n 计算得到的值。
        ht, tip = f - HIT, x + slam.b / 100 * n
        # lit_at：字面文本位置；此处设为 空字典。
        lit_at: dict[tuple[int, int], tuple[float, str]] = {}
        # 遍历 slam.sparks；逐项处理以保留条目之间的对应关系。
        # 循环变量 vx：vx。
        # 循环变量 vy：vy。
        # 循环变量 life：life。
        # 循环变量 delay：重试前的等待间隔。
        for vx, vy, life, delay in slam.sparks:
            # lt：lt；此处设为 由 ht - delay 计算得到的值。
            lt = ht - delay
            # 分支条件：lt 小于 0.5 或 lt 大于 life。
            if lt < 0.5 or lt > life:
                # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                continue
            # 遍历 包含 3 项的元组；逐项处理以保留条目之间的对应关系。
            # 循环变量 back：back。
            # 循环变量 dim：dim。
            for back, dim in ((0.0, 1.0), (1.0, 0.5), (2.0, 0.22)):
                # 更新 u，采用 由 lt - back 计算得到的值。
                u = lt - back
                # 分支条件：u 小于 0。
                if u < 0:
                    # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                    continue
                # k：遍历时的键或位置；此处设为 由 (1 - 0.86 ** u) / 0.14 计算得到的值。
                k = (1 - 0.86 ** u) / 0.14
                # sx：sx；此处设为 由 tip + vx * k 计算得到的值。
                # sy：sy；此处设为 由 2.5 + vy * k + 0.006 * u * u 计算得到的值。
                sx, sy = tip + vx * k, 2.5 + vy * k + 0.006 * u * u
                # cx：cx；此处设为 转换成整数（sx）。
                # cy：cy；此处设为 调用 math.floor（sy） 得到的结果。
                cx, cy = int(sx), math.floor(sy)
                # 分支条件：0 不大于 cy，且 小于 STAGE_ROWS 且 0 不大于 cx，且 小于 width 不成立。
                if not (0 <= cy < STAGE_ROWS and 0 <= cx < width):
                    # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
                    continue
                # lit：字面文本；此处设为 由 (1 - lt / life) * dim 计算得到的值。
                lit = (1 - lt / life) * dim
                # glyph：glyph；此处设为 按 由 sy - cy 计算得到的值 小于 0.36 选择两个候选值之一。
                glyph = "˙" if sy - cy < 0.36 else "·" if sy - cy < 0.64 else "."
                # 分支条件：lit 大于 从 lit_at 读取键 (cx, cy)，缺失时用 (0.0, '') 中 0 对应的部分。
                if lit > lit_at.get((cx, cy), (0.0, ""))[0]:
                    # 更新 lit_at[cx, cy]，写入 包含 2 项的元组。
                    lit_at[(cx, cy)] = (lit, glyph)
        # text_end：文本结束；此处设为 由 len(label) + 1 计算得到的值。
        text_end = len(label) + 1
        # 遍历 调用 lit_at.items 得到的结果；逐项处理以保留条目之间的对应关系。
        for (cx, cy), (lit, glyph) in lit_at.items():
            # 分支条件：rows[cy][cx].ch 等于 文本 ' ' 且 cy == 1 且 cx < text_end 不成立。
            if rows[cy][cx].ch == " " and not (cy == 1 and cx < text_end):     # never between the label's words
                # 更新 rows[cy][cx]，写入 调用 Cell（glyph, 调用 blend（调用 blend（p['rule'], p['accent']…） 得到的结果。
                rows[cy][cx] = Cell(glyph, blend(blend(p["rule"], p["accent"], 0.4), blend(p["accent"], hot(p), lit),
                                                 0.3 + 0.7 * lit), bold=lit > 0.7)
        # 分支条件：ht 小于 8。
        if ht < 8:                                        # the impact shakes the stage by a column
            # shake：shake；此处设为 调用 max（-1, 调用 min（1, 调用 round（(random.Random(int(f)).r…） 得到的结果。
            shake = max(-1, min(1, round((random.Random(int(f)).random() - 0.5) * 3.2 * math.exp(-ht / 3.5))))
            # 遍历 同时取得序号和元素（rows）；逐项处理以保留条目之间的对应关系。
            # 循环变量 r：当前记录或红色通道。
            # 循环变量 row：当前行。
            for r, row in enumerate(rows):
                # 更新 rows[r]，写入 按 shake 大于 0 选择两个候选值之一。
                rows[r] = [Cell(" ")] + row[:-1] if shake > 0 else row[1:] + [Cell(" ")] if shake < 0 else row
    # 将 rows 返回给调用方；本函数到此结束。
    return rows
