# 中文导读｜模型品牌图标索引：根据模型名和目录信息选择品牌图标，在浏览器模型列表中展示。
# 主流程：规范化名称 → 结合目录投票建立索引 → 查找最可能的品牌 → 返回内置 SVG。
# 设计原因：图标是界面装饰，不参与请求路由；离线索引减少打开模型选择器时的网络依赖。
"""Brand icons for model names in the browser interface: Claude's spark before claude-opus-5-5, OpenAI's mark before
gpt-6.1, without a table of models kept here.

The index and the icons ship with Freehand in model-icons.json, which scripts/model-icons.py writes from two public
sources, so nothing is fetched while Freehand runs:
- the models.dev catalog: gateways list models as "<maker>/<model>" ("anthropic/claude-opus-4.5", "meta-llama/llama-4")
  and give each model a family, so the catalog says who made a model and what its family is called;
- the LobeHub icon set (@lobehub/icons-static-svg): a model's family ("claude", "gemini", "qwen") or its maker
  ("openai", "xai", "meta"), in colour where there is one. Only the icons some name leads to are kept.
A name neither knows gets no icon.
"""
# 延后求值类型注解：注解先作为字符串保存，避免导入时解析尚未定义的类型；也支持运行时的 Python 3.9 边界。
# 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
from __future__ import annotations

import json
import re
import threading
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

# BUNDLED：bundled常量，集中定义以保持各处使用一致；此处设为 调用 Path(__file__).with_name（文本 'model-icons.json'） 得到的结果。
BUNDLED = Path(__file__).with_name("model-icons.json")
# SLUG：规范化名称常量，集中定义以保持各处使用一致；此处设为 调用 re.compile（文本 '^[a-z0-9][a-z0-9-]{0,60}$'） 得到的结果。
SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,60}$")
# DATED：dated常量，集中定义以保持各处使用一致；此处设为 调用 re.compile（文本 '-(\\d{8}|\\d{4}-\\d{2}-\\d{2}|\\d{4}|l…） 得到的结果。
DATED = re.compile(r"-(\d{8}|\d{4}-\d{2}-\d{2}|\d{4}|latest|preview|free|thinking|exp)$")

# _lock：互斥锁；此处设为 创建互斥锁以协调并发访问：threading。
_lock = threading.Lock()
# _index：索引或索引表；此处设为 空值 None。
_index: dict[str, Any] | None = None


# norm：规范化；封装模型品牌图标索引中的这一处理环节。
# 参数 name：当前名称。
def norm(name: str) -> str:
    """"Claude-Opus-4.5" and "claude_opus_4_5" are one name: lower case, words joined by "-"."""
    # 将 拼接片段：'-'（遍历并筛选后生成 w） 返回给调用方；本函数到此结束。
    # 推导式变量 w：从 re.split('[^a-z0-9]+', str(name).lower()) 逐项取得；仅在本推导式中使用。
    return "-".join(w for w in re.split(r"[^a-z0-9]+", str(name).lower()) if w)


# base：基础；封装模型品牌图标索引中的这一处理环节。
# 参数 name：当前名称。
def base(name: str) -> str:
    """A model's own name, without the date, a "latest" or the ":free" a service adds."""
    # 更新 name，采用 调用 norm（移除左侧指定字符：str(name).split('/')[-1].split(':')[0]…） 得到的结果。
    name = norm(str(name).split("/")[-1].split(":")[0].lstrip("~"))
    # 循环条件：搜索正则匹配：DATED（name）；退出由条件变化、break 或返回控制。
    while DATED.search(name):
        # 更新 name，采用 调用 DATED.sub（文本 '', name） 得到的结果。
        name = DATED.sub("", name)
    # 将 name 返回给调用方；本函数到此结束。
    return name


# _vote：加权计票；封装模型品牌图标索引中的这一处理环节。
# 参数 table：查询表。
# 参数 key：查找键。
# 参数 maker：厂商。
# 参数 weight：weight。
def _vote(table: dict[str, Counter], key: str, maker: str, weight: int = 1) -> None:
    # 分支条件：key 且 maker。
    if key and maker:
        # 更新 table[key][maker]：table[key][maker] += weight；在原有值上应用本次变化。
        table[key][maker] += weight


# build：构建；封装模型品牌图标索引中的这一处理环节。
# 参数 catalog：模型目录。
# 参数 icons：图标。
# 参数 version：版本。
def build(catalog: dict[str, Any], icons: list[str], version: str) -> dict[str, Any]:
    """The index the names are looked up in: model -> maker, family -> maker, model -> family, and the icons."""
    # models：模型列表；此处设为 调用 defaultdict（Counter） 得到的结果。
    models: dict[str, Counter] = defaultdict(Counter)
    # families：families；此处设为 调用 defaultdict（Counter） 得到的结果。
    families: dict[str, Counter] = defaultdict(Counter)
    # family_of：系列所属；此处设为 调用 defaultdict（Counter） 得到的结果。
    family_of: dict[str, Counter] = defaultdict(Counter)
    # providers：providers；此处设为 遍历并筛选后生成 v。
    # 推导式变量 k：从 catalog.items() 逐项取得；仅在本推导式中使用。
    # 推导式变量 v：从 catalog.items() 逐项取得；仅在本推导式中使用。
    providers = {norm(k): v for k, v in catalog.items() if isinstance(v, dict) and isinstance(v.get("models"), dict)}
    # who makes models: the words gateways put before them
    # makers：makers；此处设为 调用 Counter（遍历并筛选后生成 norm(k.lstrip('~').split('/')[0])） 得到的结果。
    # 推导式变量 p：从 providers.values() 逐项取得；仅在本推导式中使用。
    # 推导式变量 k：从 p['models'] 逐项取得；仅在本推导式中使用。
    makers = Counter(norm(k.lstrip("~").split("/")[0]) for p in providers.values() for k in p["models"]
                     if "/" in k and not k.startswith("@"))
    # 遍历 调用 providers.items 得到的结果；逐项处理以保留条目之间的对应关系。
    # 循环变量 pid：进程编号。
    # 循环变量 prov：当前协议适配器。
    for pid, prov in providers.items():
        # 遍历 调用 prov['models'].items 得到的结果；逐项处理以保留条目之间的对应关系。
        # 循环变量 key：查找键。
        # 循环变量 info：当前对象的说明信息。
        for key, info in prov["models"].items():
            # 更新 info，采用 按 调用 isinstance（info, dict） 得到的结果 选择两个候选值之一。
            info = info if isinstance(info, dict) else {}
            # maker：厂商；此处设为 按 '/' 属于 key 且 key.startswith('@') 不成立 选择两个候选值之一。
            maker = norm(key.lstrip("~").split("/")[0]) if "/" in key and not key.startswith("@") else ""
            # a maker's own service names its models without a prefix: "anthropic" lists "claude-opus-4-5"
            # own：自身；此处设为 按 maker 不成立 且 makers[pid] 不小于 2 选择两个候选值之一。
            own = pid if not maker and makers[pid] >= 2 else ""
            # name：当前名称；此处设为 调用 base（key） 得到的结果。
            # family：系列；此处设为 调用 norm（从 info 读取键 'family'，缺失时得到 None 或 文本 ''） 得到的结果。
            name, family = base(key), norm(info.get("family") or "")
            # 遍历 包含 2 项的元组；逐项处理以保留条目之间的对应关系。
            # 循环变量 who：主体。
            # 循环变量 weight：weight。
            for who, weight in ((maker, 1), (own, 3)):
                # _vote：执行加权计票，传入 models, name, who, weight。
                _vote(models, name, who, weight)
                # _vote：执行加权计票，传入 families, family, who, weight。
                _vote(families, family, who, weight)
            # 分支条件：family。
            if family:
                # 更新 family_of[name][family]：family_of[name][family] += 1；在原有值上应用本次变化。
                family_of[name][family] += 1
    # pick：当前选择的候选项；此处设为 延后调用的匿名函数。
    # 回调参数 table：查询表；调用匿名函数时才传入。
    # 推导式变量 k：从 table.items() 逐项取得；仅在本推导式中使用。
    # 推导式变量 v：从 table.items() 逐项取得；仅在本推导式中使用。
    pick = lambda table: {k: v.most_common(1)[0][0] for k, v in table.items() if v}  # noqa: E731
    # heads：heads；此处设为 由 {f.split('-')[0] for f in families} | {f.split('-')[0] for v … 计算得到的值。
    # 推导式变量 f：从 families 逐项取得；仅在本推导式中使用。
    # 推导式变量 v：从 family_of.values() 逐项取得；仅在本推导式中使用。
    # 推导式变量 f：从 v 逐项取得；仅在本推导式中使用。
    heads = {f.split("-")[0] for f in families} | {f.split("-")[0] for v in family_of.values() for f in v}
    # 将 按字段组织的字典 返回给调用方；本函数到此结束。
    # 推导式变量 h：从 heads 逐项取得；仅在本推导式中使用。
    return {"version": version, "icons": sorted(set(icons)),
            "models": pick(models), "families": pick(families), "family_of": pick(family_of),
            "heads": sorted(h for h in heads if re.search(r"[a-z]{3}", h))}


# index：索引；封装模型品牌图标索引中的这一处理环节。
def index() -> dict[str, Any]:
    """The bundled index, read once."""
    # 声明 _index 使用外层已有绑定，赋值将更新共享状态。
    global _index
    # 进入受管理区域：_lock；退出时由上下文管理器收尾。
    with _lock:
        # 分支条件：_index 是同一对象 空值 None。
        if _index is None:
            # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
            try:
                # _index：索引或索引表；此处设为 解析 JSON 文本：json（读取 UTF-8 等指定编码的文本：BUNDLED）。
                _index = json.loads(BUNDLED.read_text(encoding="utf-8"))
            # 捕获 (OSError, ValueError)，在此执行对应的处理策略。
            except (OSError, ValueError):
                # 更新 _index，采用 空字典。
                _index = {}
        # 将 _index 返回给调用方；本函数到此结束。
        return _index


# _brand：品牌；封装模型品牌图标索引中的这一处理环节。
# 参数 word：当前单词。
# 参数 icons：图标。
# 参数 loose：宽松匹配。
def _brand(word: str, icons: set[str], loose: bool = False) -> str:
    """The icon of a family or maker word: "qwen3" is qwen, "x-ai" xai, "mistralai" mistral, "meta-llama" meta;
    *loose*, for a maker, also an icon named after it ("xiaomi" is xiaomimimo)."""
    # 更新 word，采用 调用 norm（word） 得到的结果。
    word = norm(word)
    # tries：尝试次数；此处设为 包含 4 项的列表。
    tries = [word, re.sub(r"\d+$", "", word), word.replace("-", ""), word.split("-")[0]]
    # 更新 tries：tries += [t[:-2] for t in tries if t.endswith('ai') and len(t…；在原有值上应用本次变化。
    # 推导式变量 t：从 tries 逐项取得；仅在本推导式中使用。
    tries += [t[:-2] for t in tries if t.endswith("ai") and len(t) > 4]
    # 遍历 调用 dict.fromkeys（遍历并筛选后生成 t） 得到的结果；逐项处理以保留条目之间的对应关系。
    # 循环变量 t：当前文本片段或时间值。
    # 推导式变量 t：从 tries 逐项取得；仅在本推导式中使用。
    for t in dict.fromkeys(t for t in tries if t):
        # 分支条件：由 t + '-color' 计算得到的值 属于 icons。
        if t + "-color" in icons:
            # 将 由 t + '-color' 计算得到的值 返回给调用方；本函数到此结束。
            return t + "-color"
        # 分支条件：t 属于 icons。
        if t in icons:
            # 将 t 返回给调用方；本函数到此结束。
            return t
    # 分支条件：loose 且 计算长度（word） 不小于 4。
    if loose and len(word) >= 4:
        # 将 调用 next（遍历并筛选后生成 i, 调用 next（遍历并筛选后生成 i, 文本 ''） 得到的结果） 得到的结果 返回给调用方；本函数到此结束。
        # 推导式变量 i：从 sorted(icons) 逐项取得；仅在本推导式中使用。
        return next((i for i in sorted(icons) if i.startswith(word.replace("-", "")) and i.endswith("-color")),
                    next((i for i in sorted(icons) if i.startswith(word.replace("-", ""))), ""))
    # 将 文本 '' 返回给调用方；本函数到此结束。
    return ""


# icon_for：图标用于；封装模型品牌图标索引中的这一处理环节。
# 参数 model：模型标识。
# 参数 data：本次读写的数据。
def icon_for(model: str, data: dict[str, Any] | None = None) -> str:
    """The icon's name for a model's name, or "" when neither source knows it.

    "acme-dev-anthropic-claude-opus-5-5-20260101": the longest end of the name the catalog knows (or a family it
    knows, for a model newer than the catalog) is the model, and what comes before it a gateway's words."""
    # 更新 data，采用 按 data 是同一对象 空值 None 选择两个候选值之一。
    data = index() if data is None else data
    # icons：图标；此处设为 构造去重集合（从 data 读取键 'icons'，缺失时得到 None 或 空列表）。
    icons = set(data.get("icons") or [])
    # 分支条件：icons 不成立 或 model 不成立。
    if not icons or not model:
        # 将 文本 '' 返回给调用方；本函数到此结束。
        return ""
    # models：模型列表；此处设为 从 data 读取键 文本 'models'，缺失时得到 None 或 空字典。
    # families：families；此处设为 从 data 读取键 文本 'families'，缺失时得到 None 或 空字典。
    models, families = data.get("models") or {}, data.get("families") or {}
    # family_of：系列所属；此处设为 从 data 读取键 文本 'family_of'，缺失时得到 None 或 空字典。
    family_of = data.get("family_of") or {}
    # hints：hints；此处设为 遍历并筛选后生成 norm(p)。
    # 推导式变量 p：从 str(model).split('/')[:-1] 逐项取得；仅在本推导式中使用。
    hints = [norm(p) for p in str(model).split("/")[:-1]]
    # words：单词集合；此处设为 按分隔符拆分文本：base(model)（文本 '-'）。
    words = base(model).split("-")
    # found_at：found位置；此处设为 -1。
    # maker：厂商；此处设为 文本 ''。
    # family：系列；此处设为 文本 ''。
    found_at, maker, family = -1, "", ""
    # 遍历 生成整数遍历范围（计算长度（words））；逐项处理以保留条目之间的对应关系。
    # 循环变量 i：当前遍历位置。
    for i in range(len(words)):
        # name：当前名称；此处设为 拼接片段：'-'（words 中 i: 对应的部分）。
        name = "-".join(words[i:])
        # 分支条件：name 属于 models。
        if name in models:
            # 更新 found_at, maker, family，采用 包含 3 项的元组。
            found_at, maker, family = i, models[name], family_of.get(name, "")
            # 结束当前循环，转到循环后面的处理。
            break
        # fam：fam；此处设为 调用 next（遍历并筛选后生成 '-'.join(words[i:j]), 文本 ''） 得到的结果。
        # 推导式变量 j：从 range(min(len(words), i + 3), i, -1) 逐项取得；仅在本推导式中使用。
        fam = next(("-".join(words[i:j]) for j in range(min(len(words), i + 3), i, -1)
                    if "-".join(words[i:j]) in families), "")
        # 分支条件：fam。
        if fam:
            # 更新 found_at, maker, family，采用 包含 3 项的元组。
            found_at, maker, family = i, families[fam], fam
            # 结束当前循环，转到循环后面的处理。
            break
    # heads：heads；此处设为 构造去重集合（从 data 读取键 'heads'，缺失时得到 None 或 空列表）。
    heads = set(data.get("heads") or [])
    # named：命名项；此处设为 遍历并筛选后生成 w。
    # 推导式变量 w：从 words 逐项取得；仅在本推导式中使用。
    named = [w for w in words if re.sub(r"\d+$", "", w) in heads]
    # 分支条件：found_at 小于 0。
    if found_at < 0:
        # neither knows it (or there is no catalog): a word of the name that is a brand, a family's first
        # 遍历 包含 2 项的元组；逐项处理以保留条目之间的对应关系。
        # 循环变量 w：当前宽度或等待对象。
        for w in (*named, *words):
            # got：已取得；此处设为 按 搜索正则匹配：re（文本 '[a-z]{3}', w） 选择两个候选值之一。
            got = _brand(w, icons) if re.search(r"[a-z]{3}", w) else ""
            # 分支条件：got。
            if got:
                # 将 got 返回给调用方；本函数到此结束。
                return got
        # 将 调用 next（遍历并筛选后生成 g, 文本 ''） 得到的结果 返回给调用方；本函数到此结束。
        # 推导式变量 g：从 (_brand(h, icons) for h in hints) 逐项取得；仅在本推导式中使用。
        # 推导式变量 h：从 hints 逐项取得；仅在本推导式中使用。
        return next((g for g in (_brand(h, icons) for h in hints) if g), "")
    # a family's own icon (Claude's spark, Gemini's) before its maker's (Anthropic's, Google's); a host that serves
    # a model under its own name (groq's llama-3.3-70b-versatile) is not its maker, the family's maker is
    # tries：尝试次数；此处设为 包含 6 项的列表。
    # 推导式变量 w：从 named 逐项取得；仅在本推导式中使用。
    # 推导式变量 h：从 hints 逐项取得；仅在本推导式中使用。
    tries = [(words[found_at], False), *((w, False) for w in named), (family.split("-")[0], False),
             (families.get(family, ""), True), (maker, True), *((h, True) for h in hints)]
    # 遍历 tries；逐项处理以保留条目之间的对应关系。
    # 循环变量 word：当前单词。
    # 循环变量 loose：宽松匹配。
    for word, loose in tries:
        # 更新 got，采用 按 word 且 搜索正则匹配：re（'[a-z]{2}', word） 选择两个候选值之一。
        got = _brand(word, icons, loose) if word and re.search(r"[a-z]{2}", word) else ""
        # 分支条件：got。
        if got:
            # 将 got 返回给调用方；本函数到此结束。
            return got
    # 将 文本 '' 返回给调用方；本函数到此结束。
    return ""


# icons_for：图标用于；封装模型品牌图标索引中的这一处理环节。
# 参数 names：名称集合。
def icons_for(names: list[str]) -> dict[str, str]:
    # data：本次读写的数据；此处设为 调用 index 得到的结果。
    data = index()
    # 将 遍历并筛选后生成 icon_for(n, data) 返回给调用方；本函数到此结束。
    # 推导式变量 n：从 names 逐项取得；仅在本推导式中使用。
    return {n: icon_for(n, data) for n in names}


# svg：svg；封装模型品牌图标索引中的这一处理环节。
# 参数 slug：规范化名称。
def svg(slug: str) -> bytes | None:
    """The icon's SVG, as bundled."""
    # body：请求、响应或文档正文；此处设为 按 从起始位置尝试正则匹配：SLUG（slug） 选择两个候选值之一。
    body = (index().get("svg") or {}).get(slug) if SLUG.match(slug) else None
    # 将 按 调用 isinstance（body, str） 得到的结果 选择两个候选值之一 返回给调用方；本函数到此结束。
    return body.encode("utf-8") if isinstance(body, str) else None
