# 中文导读｜离线模型能力：整理模型上下文窗口、能力和支持的推理强度，供配置和界面查询。
# 主流程：清理目录数据 → 构建紧凑索引 → 按服务商和模型查找 → 返回可用 effort 选项。
# 设计原因：服务商可能对相同模型暴露不同参数；模型元数据帮助界面收窄候选，但最终仍由 API 校验。
"""Small, offline model capabilities shared by catalog sync and the connection editor."""
# 延后求值类型注解：注解先作为字符串保存，避免导入时解析尚未定义的类型；也支持运行时的 Python 3.9 边界。
# 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any
import urllib.parse

# LIMITS：额度常量，集中定义以保持各处使用一致；此处设为 包含 2 项的元组。
LIMITS = ("context_window", "max_output_tokens")
# Freehand's reasoning effort levels, in order; "none" turns thinking off where a model allows that.
# LEVELS：级别常量，集中定义以保持各处使用一致；此处设为 包含 6 项的元组。
LEVELS = ("none", "low", "medium", "high", "xhigh", "max")
# DEFAULT_EFFORTS：默认推理强度常量，集中定义以保持各处使用一致；此处设为 包含 5 项的元组。
DEFAULT_EFFORTS = ("low", "medium", "high", "xhigh", "max")      # what a model without published levels is offered
# A service decides which levels a model takes, so they are kept per service: by the host of its API address, or by
# the catalog's provider name where the catalog gives no address. Several names may serve one host, tried in order.
# HOST_PROVIDERS：主机providers常量，集中定义以保持各处使用一致；此处设为 包含 13 项的元组。
HOST_PROVIDERS = (("api.openai.com", "openai"), ("chatgpt.com", "openai"), ("api.anthropic.com", "anthropic"),
                  ("generativelanguage.googleapis.com", "google"), ("api.x.ai", "xai"), ("api.groq.com", "groq"),
                  ("api.mistral.ai", "mistral"), ("amazonaws.com", "amazon-bedrock"), ("openai.azure.com", "azure"),
                  ("services.ai.azure.com", "azure-cognitive-services"), ("services.ai.azure.com", "azure"),
                  ("aiplatform.googleapis.com", "google-vertex"),
                  ("aiplatform.googleapis.com", "google-vertex-anthropic"))


# clean：清理；封装离线模型能力中的这一处理环节。
# 参数 value：当前待处理的值。
def clean(value: Any) -> dict[str, Any]:
    """Only public, well-formed capability fields may reach the connection editor."""
    # 分支条件：调用 isinstance（value, dict） 得到的结果 不成立。
    if not isinstance(value, dict):
        # 将 空字典 返回给调用方；本函数到此结束。
        return {}
    # result：处理结果；此处设为 遍历并筛选后生成 value[k]。
    # 推导式变量 k：从 LIMITS 逐项取得；仅在本推导式中使用。
    result = {k: value[k] for k in LIMITS if type(value.get(k)) is int and 0 < value[k] <= 100_000_000}
    # modalities：modalities；此处设为 从 value 读取键 文本 'input_modalities'，缺失时得到 None。
    modalities = value.get("input_modalities")
    # 分支条件：调用 isinstance（modalities, list） 得到的结果 且 modalities 且 调用 all（遍历并筛选后生成 isinstance(m, str) and m） 得到的结果。
    # 推导式变量 m：从 modalities 逐项取得；仅在本推导式中使用。
    if isinstance(modalities, list) and modalities and all(isinstance(m, str) and m for m in modalities):
        # 更新 result['input_modalities']，写入 排序后生成新列表（构造去重集合（modalities））。
        result["input_modalities"] = sorted(set(modalities))
    # 分支条件：调用 type（从 value 读取键 'reasoning'，缺失时得到 None） 得到的结果 是同一对象 bool。
    if type(value.get("reasoning")) is bool:
        # 更新 result['reasoning']，写入 value 中 文本 'reasoning' 对应的部分。
        result["reasoning"] = value["reasoning"]
    # 将 result 返回给调用方；本函数到此结束。
    return result


# capabilities：能力；封装离线模型能力中的这一处理环节。
# 参数 info：当前对象的说明信息。
def capabilities(info: dict[str, Any]) -> dict[str, Any]:
    # limits：额度；此处设为 按 调用 isinstance（从 info 读取键 'limit'，缺失时得到 None,… 选择两个候选值之一。
    limits = info.get("limit") if isinstance(info.get("limit"), dict) else {}
    # modalities：modalities；此处设为 按 调用 isinstance（从 info 读取键 'modalities'，缺失时得到 … 选择两个候选值之一。
    modalities = info.get("modalities") if isinstance(info.get("modalities"), dict) else {}
    # 将 调用 clean（按字段组织的字典） 得到的结果 返回给调用方；本函数到此结束。
    return clean({"context_window": limits.get("context"), "max_output_tokens": limits.get("output"),
                  "input_modalities": modalities.get("input"), "reasoning": info.get("reasoning")})


# build：构建；封装离线模型能力中的这一处理环节。
# 参数 catalog：模型目录。
def build(catalog: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Keep exact IDs; add bare aliases only when they cannot shadow an exact ID.

    Different hosts publish different limits for the same ID. Use the smallest reported limit rather than let
    catalog iteration order pick a host's larger allowance. These remain editable suggestions, not service facts.
    """
    # groups：分组；此处设为 空字典。
    groups: dict[str, list[dict[str, Any]]] = {}
    # 遍历 调用 catalog.values 得到的结果；逐项处理以保留条目之间的对应关系。
    # 循环变量 provider：模型协议适配器。
    for provider in catalog.values():
        # models：模型列表；此处设为 按 调用 isinstance（provider, dict） 得到的结果 选择两个候选值之一。
        models = provider.get("models") if isinstance(provider, dict) else None
        # 分支条件：调用 isinstance（models, dict） 得到的结果 不成立。
        if not isinstance(models, dict):
            # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
            continue
        # 遍历 调用 models.items 得到的结果；逐项处理以保留条目之间的对应关系。
        # 循环变量 name：当前名称。
        # 循环变量 info：当前对象的说明信息。
        for name, info in models.items():
            # 分支条件：调用 isinstance（name, str） 得到的结果 且 name 且 调用 isinstance（info, dict） 得到的结果。
            if isinstance(name, str) and name and isinstance(info, dict):
                # entry：当前记录；此处设为 调用 capabilities（info） 得到的结果。
                entry = capabilities(info)
                # 分支条件：entry。
                if entry:
                    # groups.setdefault(name, []).append：追加到集合，留给后续步骤处理。
                    groups.setdefault(name, []).append(entry)
    # aliases：aliases；此处设为 空字典。
    aliases: dict[str, list[dict[str, Any]]] = {}
    # 遍历 调用 groups.items 得到的结果；逐项处理以保留条目之间的对应关系。
    # 循环变量 entries：记录列表。
    for name, entries in groups.items():
        # bare：bare；此处设为 调用 name.rsplit（文本 '/', 1） 得到的结果 中 -1 对应的部分。
        bare = name.rsplit("/", 1)[-1]
        # 分支条件：bare 且 bare 不属于 groups。
        if bare and bare not in groups:
            # aliases.setdefault(bare, []).extend：批量合并到集合，保留原有顺序。
            aliases.setdefault(bare, []).extend(entries)
    # result：处理结果；此处设为 空字典。
    result = {}
    # 遍历 排序后生成新列表（调用 {**groups, **aliases}.items 得到的结果）；逐项处理以保留条目之间的对应关系。
    for name, entries in sorted({**groups, **aliases}.items()):
        # merged：按规则合并后的结果；此处设为 空字典。
        merged: dict[str, Any] = {}
        # 遍历 LIMITS；逐项处理以保留条目之间的对应关系。
        # 循环变量 key：查找键。
        for key in LIMITS:
            # values：值集合；此处设为 遍历并筛选后生成 entry[key]。
            # 推导式变量 entry：从 entries 逐项取得；仅在本推导式中使用。
            values = [entry[key] for entry in entries if key in entry]
            # 分支条件：values。
            if values:
                # 更新 merged[key]，写入 调用 min（values） 得到的结果。
                merged[key] = min(values)
        # inputs：inputs；此处设为 遍历并筛选后生成 set(entry['input_modalities'])。
        # 推导式变量 entry：从 entries 逐项取得；仅在本推导式中使用。
        inputs = [set(entry["input_modalities"]) for entry in entries if "input_modalities" in entry]
        # 分支条件：inputs。
        if inputs:
            # 更新 merged['input_modalities']，写入 排序后生成新列表（调用 set.intersection（*inputs） 得到的结果）。
            merged["input_modalities"] = sorted(set.intersection(*inputs))
        # reasoning：推理；此处设为 遍历并筛选后生成 entry['reasoning']。
        # 推导式变量 entry：从 entries 逐项取得；仅在本推导式中使用。
        reasoning = [entry["reasoning"] for entry in entries if "reasoning" in entry]
        # 分支条件：reasoning。
        if reasoning:
            # 更新 merged['reasoning']，写入 调用 all（reasoning） 得到的结果。
            merged["reasoning"] = all(reasoning)
        # 更新 result[name]，写入 调用 clean（merged） 得到的结果。
        result[name] = clean(merged)
    # 将 result 返回给调用方；本函数到此结束。
    return result


# effort_levels：推理强度级别；封装离线模型能力中的这一处理环节。
# 参数 options：选项集合。
def effort_levels(options: Any) -> str | None:
    """A model's levels as one string ("low high max"); "" when its reasoning cannot be set, None when unknown.
    A model that can only turn thinking on or off gets "none high": off, and on at the default level."""
    # 分支条件：调用 isinstance（options, list） 得到的结果 不成立。
    if not isinstance(options, list):
        # 将 空值 None 返回给调用方；本函数到此结束。
        return None
    # 分支条件：options 不成立。
    if not options:
        # 将 文本 '' 返回给调用方；本函数到此结束。
        return ""
    # levels：级别；此处设为 构造去重集合。
    levels: set[str] = set()
    # toggle：toggle；此处设为 假值 False。
    # known：已经掌握的映射或集合；此处设为 假值 False。
    toggle = known = False
    # 遍历 options；逐项处理以保留条目之间的对应关系。
    # 循环变量 option：option。
    for option in options:
        # 分支条件：调用 isinstance（option, dict） 得到的结果 且 从 option 读取键 'type'，缺失时得到 None 等于 文本 'effort' 且 调用 isinstance（从…。
        if isinstance(option, dict) and option.get("type") == "effort" and isinstance(option.get("values"), list):
            # 更新 known，采用 真值 True。
            known = True
            # levels.update：合并新字段或新成员。
            # 推导式变量 v：从 option['values'] 逐项取得；仅在本推导式中使用。
            levels.update(v for v in option["values"] if v in LEVELS)
        # 分支条件：调用 isinstance（option, dict） 得到的结果 且 从 option 读取键 'type'，缺失时得到 None 等于 文本 'toggle'。
        elif isinstance(option, dict) and option.get("type") == "toggle":
            # 更新 known, toggle，采用 真值 True。
            known = toggle = True
    # 分支条件：known 不成立。
    if not known:                                    # a token budget only: Freehand has no setting for it
        # 将 空值 None 返回给调用方；本函数到此结束。
        return None
    # 分支条件：toggle。
    if toggle:
        # levels.add：加入集合，利用集合避免重复。
        levels.add("none")
        # 分支条件：levels 等于 包含 1 项的集合。
        if levels == {"none"}:
            # levels.add：加入集合，利用集合避免重复。
            levels.add("high")
    # 将 拼接片段：' '（遍历并筛选后生成 level） 返回给调用方；本函数到此结束。
    # 推导式变量 level：从 LEVELS 逐项取得；仅在本推导式中使用。
    return " ".join(level for level in LEVELS if level in levels)


# clean_efforts：清理推理强度；封装离线模型能力中的这一处理环节。
# 参数 value：当前待处理的值。
def clean_efforts(value: Any) -> dict[str, dict[str, str]]:
    # 分支条件：调用 isinstance（value, dict） 得到的结果 不成立。
    if not isinstance(value, dict):
        # 将 空字典 返回给调用方；本函数到此结束。
        return {}
    # 将 遍历并筛选后生成 {name: levels for name, levels in models.items(… 返回给调用方；本函数到此结束。
    # 推导式变量 name：从 models.items() 逐项取得；仅在本推导式中使用。
    # 推导式变量 levels：从 models.items() 逐项取得；仅在本推导式中使用。
    # 推导式变量 level：从 levels.split() 逐项取得；仅在本推导式中使用。
    # 推导式变量 service：从 value.items() 逐项取得；仅在本推导式中使用。
    # 推导式变量 models：从 value.items() 逐项取得；仅在本推导式中使用。
    return {service: {name: levels for name, levels in models.items()
                      if isinstance(name, str) and isinstance(levels, str)
                      and all(level in LEVELS for level in levels.split())}
            for service, models in value.items() if isinstance(service, str) and isinstance(models, dict)}


# build_efforts：构建推理强度；封装离线模型能力中的这一处理环节。
# 参数 catalog：模型目录。
def build_efforts(catalog: dict[str, Any]) -> dict[str, dict[str, str]]:
    """{service: {model: levels}}, the service being an API host or, without an address, the provider's name."""
    # result：处理结果；此处设为 空字典。
    result: dict[str, dict[str, str]] = {}
    # 遍历 排序后生成新列表（调用 catalog.items 得到的结果）；逐项处理以保留条目之间的对应关系。
    # 循环变量 name：当前名称。
    # 循环变量 provider：模型协议适配器。
    for name, provider in sorted(catalog.items()):
        # models：模型列表；此处设为 按 调用 isinstance（provider, dict） 得到的结果 选择两个候选值之一。
        models = provider.get("models") if isinstance(provider, dict) else None
        # 分支条件：调用 isinstance（models, dict） 得到的结果 不成立。
        if not isinstance(models, dict):
            # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
            continue
        # api：API；此处设为 从 provider 读取键 文本 'api'，缺失时得到 None。
        api = provider.get("api")
        # host：目标主机名；此处设为 按 调用 isinstance（api, str） 得到的结果 选择两个候选值之一。
        host = urllib.parse.urlparse(api).hostname if isinstance(api, str) else None
        # service：服务；此处设为 调用 result.setdefault（host 或 转换成文本（name）, 空字典） 得到的结果。
        service = result.setdefault(host or str(name), {})
        # 遍历 调用 models.items 得到的结果；逐项处理以保留条目之间的对应关系。
        # 循环变量 model：模型标识。
        # 循环变量 info：当前对象的说明信息。
        for model, info in models.items():
            # levels：级别；此处设为 按 调用 isinstance（info, dict） 得到的结果 选择两个候选值之一。
            levels = effort_levels(info.get("reasoning_options")) if isinstance(info, dict) else None
            # 分支条件：调用 isinstance（model, str） 得到的结果 且 levels 不是同一对象 空值 None。
            if isinstance(model, str) and levels is not None:
                # 分支条件：model 属于 service。
                if model in service:                 # two providers on one host: only the levels both accept
                    # 更新 levels，采用 拼接片段：' '（遍历并筛选后生成 v）。
                    # 推导式变量 v：从 service[model].split() 逐项取得；仅在本推导式中使用。
                    levels = " ".join(v for v in service[model].split() if v in levels.split())
                # 更新 service[model]，写入 levels。
                service[model] = levels
    # 将 遍历并筛选后生成 models 返回给调用方；本函数到此结束。
    # 推导式变量 service：从 result.items() 逐项取得；仅在本推导式中使用。
    # 推导式变量 models：从 result.items() 逐项取得；仅在本推导式中使用。
    return {service: models for service, models in result.items() if models}


# efforts：推理强度；封装离线模型能力中的这一处理环节。
# 参数 tables：tables。
# 参数 api_base：模型服务地址。
# 参数 model：模型标识。
def efforts(tables: list[dict[str, dict[str, str]]], api_base: Any, model: str) -> list[str] | None:
    """The levels the service at *api_base* publishes for *model*: [] when they cannot be set, None when unknown."""
    # host：目标主机名；此处设为 调用 (urllib.parse.urlparse(str(api_base or '')).hostname or '').l… 得到的结果。
    host = (urllib.parse.urlparse(str(api_base or "")).hostname or "").lower()
    # 分支条件：host 不成立 或 model 不成立。
    if not host or not model:
        # 将 空值 None 返回给调用方；本函数到此结束。
        return None
    # services：services；此处设为 由 [name for suffix, name in HOST_PROVIDERS if host == suffix or… 计算得到的值。
    # 推导式变量 suffix：从 HOST_PROVIDERS 逐项取得；仅在本推导式中使用。
    # 推导式变量 name：从 HOST_PROVIDERS 逐项取得；仅在本推导式中使用。
    services = [name for suffix, name in HOST_PROVIDERS if host == suffix or host.endswith("." + suffix)] + [host]
    # plain：纯文本；此处设为 按分隔符拆分文本：model（文本 '@', 1） 中 0 对应的部分。
    plain = model.split("@", 1)[0]
    # names：名称集合；此处设为 构造列表（调用 dict.fromkeys（包含 4 项的元组） 得到的结果）。
    names = list(dict.fromkeys((model, plain, plain.rsplit("/", 1)[-1], plain + "@default")))
    # 遍历 tables；逐项处理以保留条目之间的对应关系。
    # 循环变量 table：查询表。
    for table in tables:
        # 遍历 services；逐项处理以保留条目之间的对应关系。
        # 循环变量 service：服务。
        for service in services:
            # found：查询或匹配结果；此处设为 从 table 读取键 service，缺失时得到 None 或 空字典。
            found = table.get(service) or {}
            # 遍历 names；逐项处理以保留条目之间的对应关系。
            # 循环变量 name：当前名称。
            for name in names:
                # 分支条件：name 属于 found。
                if name in found:
                    # 将 按分隔符拆分文本：found[name] 返回给调用方；本函数到此结束。
                    return found[name].split()
    # 将 空值 None 返回给调用方；本函数到此结束。
    return None


# bundled_efforts：bundled推理强度；封装离线模型能力中的这一处理环节。
@lru_cache(maxsize=1)
def bundled_efforts() -> dict[str, dict[str, str]]:
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # data：本次读写的数据；此处设为 解析 JSON 文本：json（读取 UTF-8 等指定编码的文本：Path(__file__).with_name('mod…）。
        data = json.loads(Path(__file__).with_name("model-metadata.json").read_text(encoding="utf-8"))
        # 将 调用 clean_efforts（按 调用 isinstance（data, dict） 得到的结果 选择两个候选值之一） 得到的结果 返回给调用方；本函数到此结束。
        return clean_efforts(data.get("efforts") if isinstance(data, dict) else None)
    # 捕获 (OSError, ValueError)，在此执行对应的处理策略。
    except (OSError, ValueError):
        # 将 空字典 返回给调用方；本函数到此结束。
        return {}


# bundled：bundled；封装离线模型能力中的这一处理环节。
@lru_cache(maxsize=1)
def bundled() -> dict[str, dict[str, Any]]:
    # No refresh here: installing, building and using Freehand must not depend on the catalog service being up.
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # data：本次读写的数据；此处设为 解析 JSON 文本：json（读取 UTF-8 等指定编码的文本：Path(__file__).with_name('mod…）。
        data = json.loads(Path(__file__).with_name("model-metadata.json").read_text(encoding="utf-8"))
        # models：模型列表；此处设为 按 调用 isinstance（data, dict） 得到的结果 选择两个候选值之一。
        models = data.get("models") if isinstance(data, dict) else None
        # 将 按 调用 isinstance（models, dict） 得到的结果 选择两个候选值之一 返回给调用方；本函数到此结束。
        # 推导式变量 name：从 models.items() 逐项取得；仅在本推导式中使用。
        # 推导式变量 info：从 models.items() 逐项取得；仅在本推导式中使用。
        return {name: clean(info) for name, info in models.items()} if isinstance(models, dict) else {}
    # 捕获 (OSError, ValueError)，在此执行对应的处理策略。
    except (OSError, ValueError):
        # 将 空字典 返回给调用方；本函数到此结束。
        return {}


# lookup：查询；封装离线模型能力中的这一处理环节。
# 参数 model：模型标识。
def lookup(model: str) -> dict[str, Any]:
    # 将 调用 clean（从 bundled() 读取键 model，缺失时得到 None） 得到的结果 返回给调用方；本函数到此结束。
    return clean(bundled().get(model))
