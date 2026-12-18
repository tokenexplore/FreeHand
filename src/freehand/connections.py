# 中文导读｜模型连接管理：把用户命名的连接映射到运行时使用的扁平配置，并处理模型发现与连接切换。
# 主流程：读取保存的连接 → 验证服务商、地址和认证 → 激活连接 → 查询或缓存模型列表。
# 设计原因：界面的多连接表示与旧命令行配置保持兼容；凭据引用和显示信息分开，减少密钥在界面中流转。
"""Named, human-managed model connections. Flat settings remain the active connection for CLI compatibility."""
# 延后求值类型注解：注解先作为字符串保存，避免导入时解析尚未定义的类型；也支持运行时的 Python 3.9 边界。
# 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
from __future__ import annotations

from copy import deepcopy
import json
import os
from pathlib import Path
import re
from typing import Any
import uuid
import urllib.error

from freehand import session
from freehand.runtime import auth, providers
from freehand.workbench import WorkbenchError, endpoint, require, validate_advanced


# config_of：配置所属；封装模型连接管理中的这一处理环节。
# 参数 settings：用户设置。
def config_of(settings: dict) -> dict:
    # 将 遍历并筛选后生成 deepcopy(settings[k]) 返回给调用方；本函数到此结束。
    # 推导式变量 k：从 session.CONNECTION_SETTINGS 逐项取得；仅在本推导式中使用。
    return {k: deepcopy(settings[k]) for k in session.CONNECTION_SETTINGS if k in settings}


# label：标签；封装模型连接管理中的这一处理环节。
# 参数 config：配置对象。
def label(config: dict) -> str:
    # 分支条件：从 config 读取键 文本 'provider'，缺失时得到 None 等于 providers.COPILOT。
    if config.get("provider") == providers.COPILOT:
        # 将 文本 'GitHub Copilot' 返回给调用方；本函数到此结束。
        return "GitHub Copilot"
    # 分支条件：从 config 读取键 文本 'gateway'，缺失时得到 None。
    if config.get("gateway"):
        # 将 文本 'Gateway' 返回给调用方；本函数到此结束。
        return "Gateway"
    # name：当前名称；此处设为 调用 identity（config） 得到的结果 中 :3 对应的部分。
    # base：基准路径或基准状态；此处设为 调用 identity（config） 得到的结果 中 :3 对应的部分。
    # env：子进程环境变量；此处设为 调用 identity（config） 得到的结果 中 :3 对应的部分。
    name, base, env = identity(config)[:3]
    # found：查询或匹配结果；此处设为 调用 session.service_of（name, base） 得到的结果。
    found = session.service_of(name, base)
    # 分支条件：found 且 env 等于 identity(session.SERVICES[found]) 中 2 对应的部分。
    if found and env == identity(session.SERVICES[found])[2]:
        # 将 session.SERVICES 中 found 对应的部分 中 文本 'label' 对应的部分 返回给调用方；本函数到此结束。
        return session.SERVICES[found]["label"]
    # 将 文本 'Current connection' 返回给调用方；本函数到此结束。
    return "Current connection"


# identity：身份标识；封装模型连接管理中的这一处理环节。
# 参数 config：配置对象。
def identity(config: dict) -> tuple:
    # name：当前名称；此处设为 从 config 读取键 文本 'provider'，缺失时得到 None 或 providers.RESPONSES。
    name = config.get("provider") or providers.RESPONSES
    # prov：当前协议适配器；此处设为 从 providers 读取键 name，缺失时得到 None。
    prov = providers.get(name)
    # base：基准路径或基准状态；此处设为 移除右侧指定字符：str(config.get('api_base') or prov.api_base)（文本 '/'）。
    base = str(config.get("api_base") or prov.api_base).rstrip("/")
    # mode：当前处理模式；此处设为 从 config 读取键 文本 'auth'，缺失时得到 None 或 文本 'auto'。
    mode = config.get("auth") or "auto"
    # 分支条件：mode 等于 文本 'auto' 且 （name 不等于 providers.RESPONSES 或 base 不等于 prov.api_base.rstrip('/')）。
    if mode == "auto" and (name != providers.RESPONSES or base != prov.api_base.rstrip("/")):
        # 更新 mode，采用 文本 'api_key'。
        mode = "api_key"
    # 将 包含 5 项的元组 返回给调用方；本函数到此结束。
    return (name, base, providers.key_env(config, prov) or "", mode,
            config.get("gateway"))


# materialize：把旧的扁平设置整理为命名连接，同时保留旧调用方可读的活动配置。
# 参数 settings：用户设置。
def materialize(settings: dict) -> dict:
    """Migration happens only on an explicit write; merely opening Settings changes no files."""
    # data：本次读写的数据；此处设为 建立深副本，隔离嵌套对象（settings）。
    data = deepcopy(settings)
    # profiles：配置档；此处设为 调用 data.setdefault（文本 'connections', 空字典） 得到的结果。
    profiles = data.setdefault("connections", {})
    # require：执行require，传入 调用 isinstance（profiles, dict） 得到的结果 且 计算长度（profiles） 不大于 100, 文本…。
    require(isinstance(profiles, dict) and len(profiles) <= 100, "Invalid connection profiles.")
    # require：执行require，传入 调用 all（遍历并筛选后生成 isinstance(cid, str) and isinstance(p,…） 得到的结果, …。
    # 推导式变量 cid：从 profiles.items() 逐项取得；仅在本推导式中使用。
    # 推导式变量 p：从 profiles.items() 逐项取得；仅在本推导式中使用。
    require(all(isinstance(cid, str) and isinstance(p, dict) and isinstance(p.get("name"), str)
                and isinstance(p.get("config"), dict) for cid, p in profiles.items()),
            "Each saved connection needs an ID, a name and a configuration object.")
    # cid：连接标识；此处设为 从 data 读取键 文本 'active_connection'，缺失时得到 None。
    cid = data.get("active_connection")
    # 分支条件：cid 不成立 或 cid 不属于 profiles。
    if not cid or cid not in profiles:
        # require：执行require，传入 计算长度（profiles） 小于 100, 文本 'Choose an active connection in config…。
        require(len(profiles) < 100, "Choose an active connection in config.json before adding another.")
        # 更新 cid，采用 按 文本 'current' 不属于 profiles 选择两个候选值之一。
        cid = "current" if "current" not in profiles else uuid.uuid4().hex[:12]
        # 更新 profiles[cid]，写入 按字段组织的字典。
        profiles[cid] = {"name": label(config_of(data)), "config": config_of(data)}
        # 更新 data['active_connection']，写入 cid。
        data["active_connection"] = cid
    # session.sync_connection：执行sync连接，传入 data。
    session.sync_connection(data)
    # 将 data 返回给调用方；本函数到此结束。
    return data


# activate：选中连接并把其设置投影为当前活动配置。
# 参数 data：本次读写的数据。
# 参数 cid：连接标识。
def activate(data: dict, cid: str) -> None:
    # require：执行require，传入 cid 属于 data 中 文本 'connections' 对应的部分, 文本 'Connection not found.'…。
    require(cid in data["connections"], "Connection not found.", 404)
    # Only the outgoing active connection's profile is brought in step with the flat settings; the incoming one
    # already was (materialize), and copying the flat settings over it would drop a model mutate just wrote.
    # 分支条件：cid 不等于 从 data 读取键 文本 'active_connection'，缺失时得到 None。
    if cid != data.get("active_connection"):
        # session.sync_connection：执行sync连接，传入 data。
        session.sync_connection(data)
    # 遍历 session.CONNECTION_SETTINGS；逐项处理以保留条目之间的对应关系。
    # 循环变量 key：查找键。
    for key in session.CONNECTION_SETTINGS:
        # data.pop：取出并移除已处理的成员。
        data.pop(key, None)
    # data.update：合并新字段或新成员。
    data.update(deepcopy(data["connections"][cid]["config"]))
    # data.setdefault：执行setdefault，传入 文本 'provider', providers.RESPONSES。
    data.setdefault("provider", providers.RESPONSES)
    # 更新 data['active_connection']，写入 cid。
    data["active_connection"] = cid


# switch_provider：switch协议适配器；封装模型连接管理中的这一处理环节。
# 参数 settings：用户设置。
# 参数 name：当前名称。
# 参数 extra：附加。
def switch_provider(settings: dict, name: str, extra: dict) -> tuple[dict, list[str]]:
    # data：本次读写的数据；此处设为 调用 materialize（settings） 得到的结果。
    data = materialize(settings)
    # config：配置对象；此处设为 按字段组织的字典。
    # 推导式变量 k：从 extra.items() 逐项取得；仅在本推导式中使用。
    # 推导式变量 v：从 extra.items() 逐项取得；仅在本推导式中使用。
    config = {"provider": name, **{k: v for k, v in extra.items() if v is not None}}
    # changed：是否发生变化；此处设为 调用 identity（config） 得到的结果 不等于 调用 identity（调用 config_of（data） 得到的结果） 得到的结果。
    changed = identity(config) != identity(config_of(data))
    # dropped：被丢弃的内容或数量；此处设为 按 changed 选择两个候选值之一。
    # 推导式变量 k：从 session.PROVIDER_SETTINGS 逐项取得；仅在本推导式中使用。
    dropped = [k for k in session.PROVIDER_SETTINGS if k in data and k not in extra] if changed else []
    # found：查询或匹配结果；此处设为 调用 next（遍历并筛选后生成 cid, 空值 None） 得到的结果。
    # 推导式变量 cid：从 data['connections'].items() 逐项取得；仅在本推导式中使用。
    # 推导式变量 p：从 data['connections'].items() 逐项取得；仅在本推导式中使用。
    found = next((cid for cid, p in data["connections"].items()
                  if identity(p["config"]) == identity(config)), None)
    # 分支条件：found。
    if found:
        # activate：执行activate，传入 data, found。
        activate(data, found)
    else:
        # cid：连接标识；此处设为 uuid.uuid4().hex 中 :12 对应的部分。
        cid = uuid.uuid4().hex[:12]
        # 更新 data['connections'][cid]，写入 按字段组织的字典。
        data["connections"][cid] = {"name": label(config), "config": config}
        # activate：执行activate，传入 data, cid。
        activate(data, cid)
    # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
    return data, dropped


# credential：credential；封装模型连接管理中的这一处理环节。
# 参数 config：配置对象。
def credential(config: dict) -> dict:
    # prov：当前协议适配器；此处设为 从 providers 读取键 从 config 读取键 'provider'，缺失时得到 None 或 providers.RESPONSES，缺失时得…。
    prov = providers.get(config.get("provider") or providers.RESPONSES)
    # 分支条件：prov.name 等于 providers.COPILOT。
    if prov.name == providers.COPILOT:
        # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
        from freehand.runtime import copilot
        # 将 按字段组织的字典 返回给调用方；本函数到此结束。
        return {"source": "sign-in" if copilot.ready() else "", "variable": "COPILOT_GITHUB_TOKEN",
                "ready": copilot.ready(), "saved": False}
    # mode：当前处理模式；此处设为 从 config 读取键 文本 'auth'，缺失时得到 None 或 文本 'auto'。
    mode = config.get("auth") or "auto"
    # 分支条件：mode 等于 文本 'google'。
    if mode == "google":                                    # Vertex AI: the Google Cloud sign-in, never a saved key
        # ready：是否已就绪；此处设为 调用 auth.google_problem 得到的结果 是同一对象 空值 None。
        ready = auth.google_problem() is None
        # 将 按字段组织的字典 返回给调用方；本函数到此结束。
        return {"source": "sign-in" if ready else "", "variable": "", "ready": ready, "saved": False}
    # env：子进程环境变量；此处设为 从 config.get('gateway') or {} 读取键 文本 'api_key_env'，缺失时得到 None 或 调用 providers.…。
    env = (config.get("gateway") or {}).get("api_key_env") or providers.key_env(config, prov) or ""
    # source：原始来源；此处设为 文本 ''。
    source = ""
    # 分支条件：mode 等于 文本 'none'。
    if mode == "none":
        # 更新 source，采用 文本 'none'。
        source = "none"
    else:
        # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
        from freehand.runtime.agent import plan_signs
        # 分支条件：调用 plan_signs（config） 得到的结果。
        if plan_signs(config):
            # 更新 source，采用 按 调用 auth.Store().has_login 得到的结果 选择两个候选值之一。
            source = "sign-in" if auth.Store().has_login() else ""
        # 分支条件：从 os.environ 读取键 env，缺失时得到 None。
        elif os.environ.get(env):
            # 更新 source，采用 文本 'environment'。
            source = "environment"
        # 分支条件：从 auth.Store().api_keys() 读取键 env，缺失时得到 None。
        elif auth.Store().api_keys().get(env):
            # 更新 source，采用 文本 'saved'。
            source = "saved"
    # 将 按字段组织的字典 返回给调用方；本函数到此结束。
    return {"source": source, "variable": env, "ready": bool(source),
            "saved": bool(auth.Store().api_keys().get(env))}


# service_preset：服务预设；封装模型连接管理中的这一处理环节。
# 参数 name：当前名称。
# 参数 spec：协议配置。
def service_preset(name: str, spec: dict) -> dict:
    """A built-in service as the page offers it. An address that leaves places open ("{region}") comes with them,
    their patterns and the template, filled in with what is known so far; the page asks for the rest and fills the
    template itself (validate() refuses an address left open)."""
    # config：配置对象；此处设为 遍历并筛选后生成 v。
    # 推导式变量 k：从 spec.items() 逐项取得；仅在本推导式中使用。
    # 推导式变量 v：从 spec.items() 逐项取得；仅在本推导式中使用。
    config = {k: v for k, v in spec.items() if k not in ("label", "region", "deployment")}
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # config.update：合并新字段或新成员。
        config.update(session.service_settings(name))
    # 捕获 ValueError，在此执行对应的处理策略。
    except ValueError:                                  # an Azure resource: only the person knows its name
        # 此分支不追加操作；是否继续或结束由外层流程决定。
        pass
    # places：部署参数；此处设为 遍历并筛选后生成 {'value': value, 'pattern': session.PLACES[plac…。
    # 推导式变量 place：从 session.service_places(name).items() 逐项取得；仅在本推导式中使用。
    # 推导式变量 value：从 session.service_places(name).items() 逐项取得；仅在本推导式中使用。
    places = {place: {"value": value, "pattern": session.PLACES[place][0].pattern, "what": session.PLACES[place][1]}
              for place, value in session.service_places(name).items()}
    # 将 按字段组织的字典 返回给调用方；本函数到此结束。
    return {"id": name, "name": spec["label"], "config": {**config, "auth": spec.get("auth", "api_key")},
            **({"places": places, "address": spec["api_base"]} if places else {}),
            **({"deployment": True} if spec.get("deployment") else {}),
            **({"signin": auth.google_problem() or ""} if spec.get("auth") == "google" else {})}


# overview：overview；封装模型连接管理中的这一处理环节。
def overview() -> dict:
    # data：本次读写的数据；此处设为 调用 materialize（调用 session.read_settings 得到的结果） 得到的结果。
    data = materialize(session.read_settings())
    # presets：presets；此处设为 遍历并筛选后生成 service_preset(name, spec)。
    # 推导式变量 name：从 session.SERVICES.items() 逐项取得；仅在本推导式中使用。
    # 推导式变量 spec：从 session.SERVICES.items() 逐项取得；仅在本推导式中使用。
    presets = [service_preset(name, spec) for name, spec in session.SERVICES.items()]
    # items：待处理条目列表；此处设为 遍历并筛选后生成 {'id': cid, 'name': p['name'], 'config': p['con…。
    # 推导式变量 cid：从 data['connections'].items() 逐项取得；仅在本推导式中使用。
    # 推导式变量 p：从 data['connections'].items() 逐项取得；仅在本推导式中使用。
    items = [{"id": cid, "name": p["name"], "config": p["config"], "credential": credential(p["config"]),
              "default_model": session.DEFAULT_MODELS.get(p["config"].get("provider") or providers.RESPONSES),
              "models": p.get("models") if isinstance(p.get("models"), list) else None}
             for cid, p in data["connections"].items()]
    # 更新 presets[:0]，写入 包含 5 项的列表。
    presets[:0] = [
        {"id": "custom", "name": "Custom compatible service", "config": {"provider": providers.CHAT,
         "auth": "api_key"}},
        {"id": "copilot", "name": "GitHub Copilot", "config": {"provider": providers.COPILOT, "auth": "auto"}},
        {"id": "chatgpt", "name": "ChatGPT sign-in", "config": {"provider": providers.RESPONSES,
         "auth": "chatgpt"}},
        {"id": "ollama", "name": "Ollama (local)", "config": {"provider": providers.CHAT,
         "api_base": "http://localhost:11434/v1", "auth": "none"}},
        {"id": "lmstudio", "name": "LM Studio (local)", "config": {"provider": providers.CHAT,
         "api_base": "http://localhost:1234/v1", "auth": "none"}},
    ]
    # 将 按字段组织的字典 返回给调用方；本函数到此结束。
    return {"active": data["active_connection"], "items": items, "presets": presets}


# validate：检查连接字段、服务商与地址组合，再允许保存或使用。
# 参数 config：配置对象。
def validate(config: Any) -> dict:
    # require：执行require，传入 调用 isinstance（config, dict） 得到的结果 且 构造去重集合（config） 不大于 构造去重集合（se…。
    require(isinstance(config, dict) and set(config) <= set(session.CONNECTION_SETTINGS),
            "Unknown connection setting.")
    # require：执行require，传入 计算长度（序列化为 JSON 文本：json（config）） 不大于 100000, 文本 'Connection is to…。
    require(len(json.dumps(config)) <= 100_000, "Connection is too large.")
    # validate_advanced：执行校验advanced，传入 config。
    validate_advanced(config)
    # 更新 config，采用 遍历并筛选后生成 deepcopy(v)。
    # 推导式变量 k：从 config.items() 逐项取得；仅在本推导式中使用。
    # 推导式变量 v：从 config.items() 逐项取得；仅在本推导式中使用。
    config = {k: deepcopy(v) for k, v in config.items() if v is not None}
    # config.setdefault：执行setdefault，传入 文本 'provider', providers.RESPONSES。
    config.setdefault("provider", providers.RESPONSES)
    # require：执行require，传入 从 config 读取键 'auth'，缺失时得到 None 不等于 文本 'none' 或 config 中 'provide…。
    require(config.get("auth") != "none" or config["provider"] != providers.ANTHROPIC,
            "Anthropic Messages currently requires an API key; use an API-key connection.")
    # 分支条件：config 中 文本 'provider' 对应的部分 等于 providers.COPILOT。
    if config["provider"] == providers.COPILOT:
        # require：执行require，传入 从 config 读取键 'auth'，缺失时得到 None 属于 包含 2 项的元组 且 从 config 读取键 'gate…。
        require(config.get("auth") in (None, "auto") and not config.get("gateway")
                and not config.get("request_extra") and not config.get("max_output_tokens")
                and (config.get("api_base") or providers.Copilot.api_base)
                .rstrip("/") == providers.Copilot.api_base, "Copilot uses the official SDK sign-in, not a custom API.")
    # 分支条件：从 config 读取键 文本 'auth'，缺失时得到 None 等于 文本 'google'。
    if config.get("auth") == "google":
        # require：执行require，传入 config 中 'provider' 对应的部分 属于 包含 2 项的元组 且 从 config 读取键 'gateway'，…。
        require(config["provider"] in (providers.CHAT, providers.ANTHROPIC) and not config.get("gateway"),
                "The Google Cloud sign-in is for Vertex AI's Chat Completions or Claude.")
        # require：执行require，传入 config 中 'provider' 对应的部分 不等于 providers.ANTHROPIC 或 检查整个文本是否符合规则…。
        require(config["provider"] != providers.ANTHROPIC or providers.VERTEX.fullmatch(str(config.get("api_base"))),
                "Claude on Vertex AI is reached at https://aiplatform.googleapis.com/v1/projects/<project>/locations/"
                "<location>.")
    # 分支条件：从 config 读取键 文本 'auth'，缺失时得到 None 等于 文本 'chatgpt'。
    if config.get("auth") == "chatgpt":
        # require：执行require，传入 config 中 'provider' 对应的部分 等于 providers.RESPONSES 且 从 config 读取键 …。
        require(config["provider"] == providers.RESPONSES and not config.get("gateway")
                and (config.get("api_base") or "https://api.openai.com/v1").rstrip("/")
                == "https://api.openai.com/v1", "ChatGPT sign-in requires the official OpenAI Responses endpoint.")
    # 分支条件：从 config 读取键 文本 'api_base'，缺失时得到 None。
    if config.get("api_base"):
        # require：执行require，传入 文本 '{' 不属于 转换成文本（config 中 'api_base' 对应的部分）, 文本 "Fill in the reg…。
        require("{" not in str(config["api_base"]), "Fill in the region, resource or project in the service's address.")
        # 更新 config['api_base']，写入 调用 endpoint（config 中 文本 'api_base' 对应的部分） 得到的结果。
        config["api_base"] = endpoint(config["api_base"])
    # 将 config 返回给调用方；本函数到此结束。
    return config


# clean_models：清理模型；封装模型连接管理中的这一处理环节。
# 参数 models：模型列表。
def clean_models(models: Any) -> list[str]:
    """The model list a connection saves: nonempty IDs without control characters, de-duplicated in order,
    within the same bounds as the rest of a connection. The error names the limit and the offending count."""
    # require：执行require，传入 调用 isinstance（models, list） 得到的结果, 文本 'models is a list of model…。
    require(isinstance(models, list), "models is a list of model IDs.")
    # clean：清理；此处设为 空列表。
    clean = []
    # seen：已经遇到的标识集合；此处设为 构造去重集合。
    seen: set[str] = set()
    # 遍历 models；逐项处理以保留条目之间的对应关系。
    # 循环变量 name：当前名称。
    for name in models:
        # require：执行require，传入 调用 isinstance（name, str） 得到的结果, 文本 'models is a list of model ID…。
        require(isinstance(name, str), "models is a list of model IDs.")
        # 更新 name，采用 移除首尾指定字符：name。
        name = name.strip()
        # 分支条件：name 不成立。
        if not name:
            # 跳过本轮余下步骤，回到当前循环顶部处理下一次。
            continue
        # require：执行require，传入 计算长度（name） 不大于 1000, 按变量插值得到的文本。
        require(len(name) <= 1000, f"Each model ID is 1-1000 characters (got {len(name)}).")
        # require：执行require，传入 调用 any（遍历并筛选后生成 ord(c) < 32 or ord(c) == 127） 得到的结果 不成立, 文本 'Eac…。
        # 推导式变量 c：从 name 逐项取得；仅在本推导式中使用。
        require(not any(ord(c) < 32 or ord(c) == 127 for c in name),
                "Each model ID must be a single line without control characters.")
        # 分支条件：name 不属于 seen。
        if name not in seen:
            # seen.add：加入集合，利用集合避免重复。
            seen.add(name)
            # clean.append：追加到集合，留给后续步骤处理。
            clean.append(name)
    # require：执行require，传入 计算长度（clean） 不大于 1000, 按变量插值得到的文本。
    require(len(clean) <= 1000, f"models is a list of up to 1000 model IDs (got {len(clean)}).")
    # require：执行require，传入 计算长度（序列化为 JSON 文本：json（clean）） 不大于 100000, 按变量插值得到的文本。
    require(len(json.dumps(clean)) <= 100_000,
            f"models is a list whose JSON is up to 100000 characters (got {len(json.dumps(clean))}).")
    # 将 clean 返回给调用方；本函数到此结束。
    return clean


# saved_models：已保存模型；封装模型连接管理中的这一处理环节。
# 参数 cfg：运行配置。
def saved_models(cfg: dict) -> list[str] | None:
    """The model list saved for the connection a config names, when the profile still describes the same
    service: an old session whose profile's endpoint was edited keeps discovering, as does a config without
    a connection or with a gateway that changed."""
    # profiles：配置档；此处设为 从 session.load_settings() 读取键 文本 'connections'，缺失时得到 None。
    profiles = session.load_settings().get("connections")
    # profile：配置档；此处设为 按 调用 isinstance（profiles, dict） 得到的结果 选择两个候选值之一。
    profile = profiles.get(cfg.get("connection_id")) if isinstance(profiles, dict) else None
    # models：模型列表；此处设为 按 调用 isinstance（profile, dict） 得到的结果 选择两个候选值之一。
    models = profile.get("models") if isinstance(profile, dict) else None
    # 分支条件：调用 isinstance（models, list） 得到的结果 不成立 或 models 不成立 或 调用 all（(isinstance(m, str) and m for m in mode…。
    # 推导式变量 m：从 models 逐项取得；仅在本推导式中使用。
    if not isinstance(models, list) or not models or not all(isinstance(m, str) and m for m in models):
        # 将 空值 None 返回给调用方；本函数到此结束。
        return None
    # config：配置对象；此处设为 按 调用 isinstance（profile, dict） 得到的结果 选择两个候选值之一。
    config = profile.get("config") if isinstance(profile, dict) else None
    # 分支条件：调用 isinstance（config, dict） 得到的结果 不成立。
    if not isinstance(config, dict):
        # 将 空值 None 返回给调用方；本函数到此结束。
        return None
    # 分支条件：从 cfg 读取键 文本 'gateway'，缺失时得到 None 不等于 从 config 读取键 文本 'gateway'，缺失时得到 None。
    if cfg.get("gateway") != config.get("gateway"):
        # 将 空值 None 返回给调用方；本函数到此结束。
        return None
    # 分支条件：从 cfg 读取键 'gateway'，缺失时得到 None 不成立 且 调用 identity（cfg） 得到的结果 不等于 调用 identity（config） 得到的结果。
    if not cfg.get("gateway") and identity(cfg) != identity(config):
        # 将 空值 None 返回给调用方；本函数到此结束。
        return None
    # 将 构造列表（models） 返回给调用方；本函数到此结束。
    return list(models)


# mutate：集中处理连接新增、修改与删除，让设置写入保持一致。
# 参数 request：请求数据。
def mutate(request: dict) -> dict:
    # operation：操作；此处设为 从 request 读取键 文本 'operation'，缺失时用 文本 'save'。
    operation = request.get("operation", "save")
    # require：执行require，传入 operation 属于 包含 4 项的元组, 文本 'Unknown connection operation.'。
    require(operation in ("save", "activate", "delete", "models"), "Unknown connection operation.")
    # 遍历 包含 3 项的元组；逐项处理以保留条目之间的对应关系。
    # 循环变量 flag：flag。
    for flag in ("default", "remove_key", "confirm"):
        # require：执行require，传入 flag 不属于 request 或 调用 type（request[flag]） 得到的结果 是同一对象 bool, 按变量插…。
        require(flag not in request or type(request[flag]) is bool, f"{flag} must be true or false.")
    # cid：连接标识；此处设为 从 request 读取键 文本 'id'，缺失时得到 None。
    cid = request.get("id")
    # require：执行require，传入 cid 是同一对象 空值 None 或 （调用 isinstance（cid, str） 得到的结果 且 检查整个文本是否符合规…。
    require(cid is None or isinstance(cid, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,80}", cid),
            "Invalid connection ID.")
    # config：配置对象；此处设为 按 operation 等于 文本 'save' 选择两个候选值之一。
    config = validate(request.get("config")) if operation == "save" else None
    # 分支条件：operation 等于 文本 'save'。
    if operation == "save":
        # name：当前名称；此处设为 从 request 读取键 文本 'name'，缺失时得到 None。
        name = request.get("name")
        # require：执行require，传入 调用 isinstance（name, str） 得到的结果 且 0 小于 计算长度（name.strip()），且 不大于 8…。
        require(isinstance(name, str) and 0 < len(name.strip()) <= 80, "Name the connection (1–80 characters).")
        # key：查找键；此处设为 从 request 读取键 文本 'key'，缺失时得到 None。
        key = request.get("key")
        # require：执行require，传入 key 是同一对象 空值 None 或 （调用 isinstance（key, str） 得到的结果 且 0 小于 len(ke…。
        require(key is None or isinstance(key, str) and 0 < len(key.strip()) <= 20000, "Invalid API key.")
        # require：执行require，传入 key 或 request.get('remove_key') 不成立 或 config 中 'provider' 对应的部分 …。
        require(not (key or request.get("remove_key")) or config["provider"] != providers.COPILOT,
                "Use GitHub Copilot sign-in instead of saving an API key.")
        # require：执行require，传入 key 且 从 request 读取键 'remove_key'，缺失时得到 None 不成立, 文本 'Choose eith…。
        require(not (key and request.get("remove_key")), "Choose either replacing or removing the key.")
    # models：模型列表；此处设为 按 operation 等于 文本 'models' 选择两个候选值之一。
    models = clean_models(request.get("models")) if operation == "models" else None
    # 分支条件：operation 等于 文本 'models'。
    if operation == "models":
        # require：执行require，传入 cid 不是同一对象 空值 None, 文本 'Choose a connection.'。
        require(cid is not None, "Choose a connection.")
    # check_required：检查必需；此处设为 假值 False。
    check_required = False
    # 进入受管理区域：调用 session._settings_lock 得到的结果；退出时由上下文管理器收尾。
    with session._settings_lock():
        # data：本次读写的数据；此处设为 调用 materialize（调用 session.read_settings 得到的结果） 得到的结果。
        data = materialize(session.read_settings())
        # profiles：配置档；此处设为 data 中 文本 'connections' 对应的部分。
        profiles = data["connections"]
        # 分支条件：cid。
        if cid:
            # require：执行require，传入 cid 属于 profiles, 文本 'Connection not found.', 404。
            require(cid in profiles, "Connection not found.", 404)
        # 分支条件：operation 等于 文本 'save'。
        if operation == "save":
            # 分支条件：cid 等于 data 中 'active_connection' 对应的部分 或 从 request 读取键 'default'，缺失时得到 None 是同一对象 真值 True。
            if cid == data["active_connection"] or request.get("default") is True:
                # require：执行require，传入 从 config 读取键 文本 'model'，缺失时得到 None 或 从 session.DEFAULT_MODELS 读取…。
                require(config.get("model") or session.DEFAULT_MODELS.get(config["provider"]),
                        "Choose a default model before using this connection for new conversations.")
            # require：执行require，传入 cid 或 计算长度（profiles） 小于 100, 文本 'At most 100 connections may be …。
            require(cid or len(profiles) < 100, "At most 100 connections may be saved.")
            # 更新 cid，采用 cid 或 uuid.uuid4().hex 中 :12 对应的部分。
            cid = cid or uuid.uuid4().hex[:12]
            # Custom connections get isolated credentials unless the person explicitly shares a variable (and those
            # signed by a sign-in, Copilot's or Google's, take none).
            # 分支条件：从 config 读取键 'api_key_env'，缺失时得到 None 不成立 且 从 config 读取键 'gateway'，缺失时得到 None 不成立 且 cid 不等于 文本
            # 'cur…。
            if (not config.get("api_key_env") and not config.get("gateway") and cid != "current"
                    and config["provider"] != providers.COPILOT and config.get("auth") != "google"):
                # 更新 config['api_key_env']，写入 按变量插值得到的文本。
                config["api_key_env"] = f"FREEHAND_CONNECTION_{cid.upper()}_API_KEY"
            # previous：上一次的值；此处设为 从 profiles 读取键 cid，缺失时得到 None。
            previous = profiles.get(cid)
            # 更新 check_required，采用 previous 是同一对象 空值 None 或 调用 identity（previous['config']） 得到的结果 不等于 调用 identity（…。
            check_required = (previous is None or identity(previous["config"]) != identity(config)
                              or bool(key) or request.get("remove_key", False))
            # 分支条件：key 或 从 request 读取键 文本 'remove_key'，缺失时得到 None。
            if key or request.get("remove_key"):
                # env：子进程环境变量；此处设为 从 config.get('gateway') or {} 读取键 文本 'api_key_env'，缺失时得到 None。
                env = (config.get("gateway") or {}).get("api_key_env")
                # 更新 env，采用 env 或 调用 providers.key_env（config, 从 providers 读取键 config['provider']，缺失时得…） 得到…。
                env = env or providers.key_env(config, providers.get(config["provider"]))
                # never under the provider's own name for another address: that would replace the provider's key
                # require：执行require，传入 env, 文本 'Name the environment variable that hol…。
                require(env, "Name the environment variable that holds the key for this address.")
                # auth.Store().set_api_key：执行设置API键，传入 env, 按 key 选择两个候选值之一。
                auth.Store().set_api_key(env, key.strip() if key else None)
            # 分支条件：cid 等于 data 中 文本 'active_connection' 对应的部分。
            if cid == data["active_connection"]:
                # 遍历 session.CONNECTION_SETTINGS；逐项处理以保留条目之间的对应关系。
                # 循环变量 setting：设置项。
                for setting in session.CONNECTION_SETTINGS:
                    # data.pop：取出并移除已处理的成员。
                    data.pop(setting, None)
                # data.update：合并新字段或新成员。
                data.update(deepcopy(config))
            # profile：配置档；此处设为 按字段组织的字典。
            profile = {"name": name.strip(), "config": config}
            # a rename or model save keeps a saved list; any other hand-edited value is dropped here
            # 分支条件：previous 且 调用 isinstance（从 previous 读取键 'models'，缺失时得到 None, list） 得到的结果 且 previous 中 文本 'models'
            # 对…。
            if previous and isinstance(previous.get("models"), list) and previous["models"]:
                # 更新 profile['models']，写入 构造列表（previous 中 文本 'models' 对应的部分）。
                profile["models"] = list(previous["models"])
            # 更新 profiles[cid]，写入 profile。
            profiles[cid] = profile
            # 分支条件：从 request 读取键 文本 'default'，缺失时得到 None 是同一对象 真值 True。
            if request.get("default") is True:
                # activate：执行activate，传入 data, cid。
                activate(data, cid)
        # 分支条件：operation 等于 文本 'activate'。
        elif operation == "activate":
            # require：执行require，传入 cid 不是同一对象 空值 None, 文本 'Choose a connection.'。
            require(cid is not None, "Choose a connection.")
            # 更新 config，采用 profiles 中 cid 对应的部分 中 文本 'config' 对应的部分。
            config = profiles[cid]["config"]
            # 分支条件：从 request 读取键 文本 'model'，缺失时得到 None 不是同一对象 空值 None。
            if request.get("model") is not None:
                # A pick from the grouped picker for a connection without a default model: only the model is
                # set on the stored profile, never a config snapshot from the client (edits made elsewhere survive).
                # require：执行require，传入 调用 isinstance（request 中 'model' 对应的部分, str） 得到的结果 且 0 小于 计算长度（re…。
                require(isinstance(request["model"], str) and 0 < len(request["model"].strip()) <= 200,
                        "Choose a model (1–200 characters).")
                # 更新 config，采用 建立深副本，隔离嵌套对象（config）。
                config = deepcopy(config)
                # 更新 config['model']，写入 移除首尾指定字符：request['model']。
                config["model"] = request["model"].strip()
                # 更新 profiles[cid]['config']，写入 config。
                profiles[cid]["config"] = config
            # require：执行require，传入 从 config 读取键 文本 'model'，缺失时得到 None 或 从 session.DEFAULT_MODELS 读取…。
            require(config.get("model") or session.DEFAULT_MODELS.get(config.get("provider") or providers.RESPONSES),
                    "Choose a default model before using this connection for new conversations.")
            # activate：执行activate，传入 data, cid。
            activate(data, cid)
        # 分支条件：operation 等于 文本 'models'。
        elif operation == "models":
            # Saving none removes the key: with a list and without one are the only two states.
            # 分支条件：models。
            if models:
                # 更新 profiles[cid]['models']，写入 models。
                profiles[cid]["models"] = models
            else:
                # profiles[cid].pop：取出并移除已处理的成员。
                profiles[cid].pop("models", None)
        else:
            # require：执行require，传入 cid 不是同一对象 空值 None 且 cid 不等于 data 中 'active_connection' 对应的部分, 文…。
            require(cid is not None and cid != data["active_connection"],
                    "Choose another default connection before deleting this one.", 409)
            # require：执行require，传入 从 request 读取键 文本 'confirm'，缺失时得到 None 是同一对象 真值 True, 文本 'Confirm…。
            require(request.get("confirm") is True, "Confirm connection removal.")
            # 删除 profiles[cid]，避免后续继续使用这些旧状态。
            del profiles[cid]
        # Removing a connection never removes a shared key or changes existing sessions.
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # session.write_settings：执行写入设置，传入 data。
            session.write_settings(data)
        # 捕获 OSError，在此执行对应的处理策略。
        except OSError:
            # require：执行require，传入 假值 False, 文本 'Could not save the connection. A submi…, 500。
            require(False, "Could not save the connection. A submitted credential change may already be saved; "
                    "check disk permissions and try again.", 500)
    # 将 按字段组织的字典 返回给调用方；本函数到此结束。
    return {"id": cid, "ok": True, "check_required": check_required}


# picker_config：选择器配置；封装模型连接管理中的这一处理环节。
# 参数 cid：连接标识。
# 参数 cwd：命令执行的工作目录。
def picker_config(cid: str | None, cwd: Path) -> dict:
    """The config a new session would get were *cid* active: the models route answers what a saved connection's
    picker shows without activating it. The active connection's gateway and overrides must not leak into it."""
    # data：本次读写的数据；此处设为 调用 materialize（调用 session.read_settings 得到的结果） 得到的结果。
    data = materialize(session.read_settings())
    # require：执行require，传入 调用 isinstance（cid, str） 得到的结果 且 cid 属于 data 中 'connections' 对应的部…。
    require(isinstance(cid, str) and cid in data["connections"], "Connection not found.", 404)
    # config：配置对象；此处设为 data 中 'connections' 对应的部分 中 cid 对应的部分 中 文本 'config' 对应的部分。
    config = data["connections"][cid]["config"]
    # cfg：运行配置；此处设为 调用 session.new_config（cwd） 得到的结果。
    cfg = session.new_config(cwd, interactive=True, overrides={"provider": config.get("provider")
                                                              or providers.RESPONSES})
    # Do not let the active connection's gateway or model overrides leak into the selected connection.
    # 遍历 包含 4 项的元组；逐项处理以保留条目之间的对应关系。
    # 循环变量 key：查找键。
    for key in (*session.CONNECTION_SETTINGS, "accounts", "model_defaults", "connection_id"):
        # cfg.pop：取出并移除已处理的成员。
        cfg.pop(key, None)
    # prov：当前协议适配器；此处设为 从 providers 读取键 从 config 读取键 'provider'，缺失时得到 None 或 providers.RESPONSES，缺失时得…。
    prov = providers.get(config.get("provider") or providers.RESPONSES)
    # cfg.update：合并新字段或新成员。
    cfg.update(provider=prov.name, api_base=prov.api_base, api_key_env=None, auth="auto", gateway=None)
    # cfg.update：合并新字段或新成员。
    cfg.update(config)
    # 更新 cfg['api_key_env']，写入 调用 providers.key_env（cfg, prov） 得到的结果。
    cfg["api_key_env"] = providers.key_env(cfg, prov)       # the provider's own key only at the provider's own address
    # A profile without an explicit model runs the provider's default (new_config sets it); current answers it.
    # cfg.setdefault：执行setdefault，传入 文本 'model', 从 session.DEFAULT_MODELS 读取键 prov.name，缺失时得到 None。
    cfg.setdefault("model", session.DEFAULT_MODELS.get(prov.name))
    # gw：当前网关的路由和认证设置；此处设为 从 config 读取键 文本 'gateway'，缺失时得到 None。
    gw = config.get("gateway")
    # 分支条件：gw。
    if gw:
        # cfg.update：合并新字段或新成员。
        cfg.update(session.gateway_route(str(config.get("model") or session.DEFAULT_MODEL), gw))
    # 更新 cfg['connection_id']，写入 cid。
    cfg["connection_id"] = cid
    # 将 cfg 返回给调用方；本函数到此结束。
    return cfg


# models：按指定连接发现模型，避免把另一连接的认证或列表误用于当前选择。
# 参数 request：请求数据。
# 参数 cwd：命令执行的工作目录。
def models(request: dict, cwd: Path) -> dict:
    # 依赖在本区域集中引入；具体业务仍由下面的函数和对象组织。
    from freehand import ui
    # cfg：运行配置；此处设为 调用 picker_config（从 request 读取键 文本 'id'，缺失时得到 None, cwd） 得到的结果。
    cfg = picker_config(request.get("id"), cwd)
    # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
    try:
        # names：名称集合；此处设为 调用 ui.list_models（cfg） 得到的结果。
        names = ui.list_models(cfg)
        # cache：缓存条目或缓存设置；此处设为 从 session.models_cache() 读取键 文本 'models'，缺失时得到 None 或 空字典。
        cache = session.models_cache().get("models") or {}
        # 将 按字段组织的字典 返回给调用方；本函数到此结束。
        # 推导式变量 name：从 names 逐项取得；仅在本推导式中使用。
        return {"models": names, "current": cfg.get("model"),
                "metadata": {name: session.model_metadata(name, cache=cache) for name in names}}
    # 捕获 Exception，在此执行对应的处理策略。
    # 异常变量 exc：保留本次失败原因，供此处理分支使用。
    except Exception as exc:
        # code：状态码、代码文本或错误代号；此处设为 调用 discovery_error（exc） 得到的结果。
        # message：消息文本或消息对象；此处设为 调用 discovery_error（exc） 得到的结果。
        code, message = discovery_error(exc)
        # 抛出 调用 WorkbenchError（message, 502） 得到的结果，让上层按错误路径处理。
        raise WorkbenchError(message, 502, code="discovery_" + code) from None


# DiscoveryGuidance：自定义异常类型：让调用方识别并单独处理DiscoveryGuidance这一类失败。
class DiscoveryGuidance(LookupError):
    """Freehand's own model-discovery advice, rather than an untrusted service error."""


# discovery_error：discovery错误；封装模型连接管理中的这一处理环节。
# 参数 exc：捕获的异常，供此分支诊断和分类。
def discovery_error(exc: Exception) -> tuple[str, str]:
    # 分支条件：调用 isinstance（exc, DiscoveryGuidance） 得到的结果。
    if isinstance(exc, DiscoveryGuidance):
        # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
        return "credentials", str(exc)
    # Only known categories and numeric status codes leave the server: third-party text can contain credentials.
    # status：操作状态；此处设为 按 调用 isinstance（exc, urllib.error.HTTPError） 得… 选择两个候选值之一。
    status = exc.code if isinstance(exc, urllib.error.HTTPError) else getattr(exc, "status_code", None)
    # 分支条件：调用 type（status） 得到的结果 是同一对象 int。
    if type(status) is int:
        # 分支条件：status 等于 401。
        if status == 401:
            # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
            return "unauthorized", "Authentication failed (HTTP 401). Check the API key or sign in again."
        # 分支条件：status 等于 403。
        if status == 403:
            # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
            return "forbidden", "Access denied (HTTP 403). Check this credential's permissions."
        # 分支条件：status 属于 包含 2 项的元组。
        if status in (404, 405):
            # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
            return "unsupported", (f"Model list endpoint not found or unsupported (HTTP {status}). "
                                   "Check the address; a model ID can still be entered manually.")
        # 分支条件：status 属于 包含 2 项的元组。
        if status in (408, 504):
            # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
            return "timeout", "Connection check timed out. Try again later."
        # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
        return "http", f"The service could not list models (HTTP {status}). Try again later."
    # reason：状态或错误原因；此处设为 按 调用 isinstance（exc, urllib.error.URLError） 得到… 选择两个候选值之一。
    reason = exc.reason if isinstance(exc, urllib.error.URLError) else exc
    # 分支条件：调用 isinstance（reason, TimeoutError） 得到的结果 或 type(reason).__name__ 等于 文本 'APITimeoutError'。
    if isinstance(reason, TimeoutError) or type(reason).__name__ == "APITimeoutError":
        # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
        return "timeout", "Connection check timed out. Try again later."
    # 分支条件：调用 isinstance（exc, 包含 2 项的元组） 得到的结果。
    if isinstance(exc, (auth.NeedLogin, LookupError)):
        # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
        return "credentials", "Credentials are unavailable. Check the key variable or sign in again."
    # 分支条件：调用 isinstance（exc, auth.AuthError） 得到的结果。
    if isinstance(exc, auth.AuthError):
        # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
        return "signin", "Could not refresh the sign-in. Check the network or sign in again."
    # 分支条件：调用 isinstance（exc, 包含 3 项的元组） 得到的结果 或 type(exc).__name__ 等于 文本 'APIConnectionError'。
    if isinstance(exc, (urllib.error.URLError, ConnectionError, OSError)) or type(exc).__name__ == "APIConnectionError":
        # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
        return "network", "Could not reach the service. Check the address, network and TLS certificates."
    # 将 包含 2 项的元组 返回给调用方；本函数到此结束。
    return "unknown", ("Could not load models. This service may not support model discovery; "
                       "a model ID can still be entered manually.")
