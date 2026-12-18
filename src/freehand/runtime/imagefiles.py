# 中文导读｜图片冻结与出站展开：把历史中的本地图片固定为会话资产，在请求时转换成服务商接受的图片格式。
# 主流程：识别本地路径或 data URL → 校验大小和类型 → 内容寻址保存 → 历史保留引用 → 发送时展开字节。
# 设计原因：同一个路径的文件可能被改动；冻结可确保恢复后看到的仍是当时那张图，也避免 transcript 堆积重复的 base64 数据。
"""Freeze local transcript images once and expand their session-relative references only for requests."""
# 延后求值类型注解：注解先作为字符串保存，避免导入时解析尚未定义的类型；也支持运行时的 Python 3.9 边界。
# 依赖在本区域集中引入；运行时模块优先使用标准库，便于复制到任务容器执行。
from __future__ import annotations

import base64
import hashlib
import os
import re
import tempfile
import urllib.parse
from pathlib import Path
from typing import Any, Callable


# PREFIX：前缀常量，集中定义以保持各处使用一致；此处设为 文本 'freehand-image:'。
PREFIX = "freehand-image:"
# DIRECTORY：目录常量，集中定义以保持各处使用一致；此处设为 文本 'image-blobs'。
DIRECTORY = "image-blobs"
# MAX_BYTES：最大字节常量，集中定义以保持各处使用一致；此处设为 20000000。
MAX_BYTES = 20_000_000


# image_mime：图片媒体类型；封装图片冻结与出站展开中的这一处理环节。
# 参数 data：本次读写的数据。
def image_mime(data: bytes) -> str:
    """Supported image MIME sniffed from the leading bytes, or "" when the payload is not one.

    The extension is not evidence: a .png that is an HTML error page, a truncated download or a placeholder will be
    rejected by the API for the whole request, and because the part stays in the transcript every later turn (and every
    crash resume) fails the same way. Sniffing keeps a bad file a tool error the model can see and work around."""
    # 分支条件：data 中 :8 对应的部分 等于 b'\x89PNG\r\n\x1a\n'。
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        # 将 文本 'image/png' 返回给调用方；本函数到此结束。
        return "image/png"
    # 分支条件：data 中 :3 对应的部分 等于 b'\xff\xd8\xff'。
    if data[:3] == b"\xff\xd8\xff":
        # 将 文本 'image/jpeg' 返回给调用方；本函数到此结束。
        return "image/jpeg"
    # 分支条件：data 中 :6 对应的部分 属于 包含 2 项的元组。
    if data[:6] in (b"GIF87a", b"GIF89a"):
        # 将 文本 'image/gif' 返回给调用方；本函数到此结束。
        return "image/gif"
    # 分支条件：data 中 :4 对应的部分 等于 b'RIFF' 且 data 中 8:12 对应的部分 等于 b'WEBP'。
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        # 将 文本 'image/webp' 返回给调用方；本函数到此结束。
        return "image/webp"
    # 将 文本 '' 返回给调用方；本函数到此结束。
    return ""


# _read：读取；封装图片冻结与出站展开中的这一处理环节。
# 参数 path：文件或资源路径。
# 参数 limit：本次操作上限。
def _read(path: Path, limit: int) -> bytes:
    # 分支条件：检查是否为普通文件：path 不成立。
    if not path.is_file():
        # 抛出 调用 ValueError（文本 'image does not exist or is not a regul…） 得到的结果，让上层按错误路径处理。
        raise ValueError("image does not exist or is not a regular file.")
    # 进入受管理区域：调用 path.open（文本 'rb'） 得到的结果；退出时由上下文管理器收尾。
    # 区域变量 f：当前文件句柄或回调。
    with path.open("rb") as f:
        # data：本次读写的数据；此处设为 调用 f.read（由 limit + 1 计算得到的值） 得到的结果。
        data = f.read(limit + 1)
    # 分支条件：计算长度（data） 大于 limit。
    if len(data) > limit:
        # 抛出 调用 ValueError（文本 'image is too large.'） 得到的结果，让上层按错误路径处理。
        raise ValueError("image is too large.")
    # 分支条件：调用 image_mime（data） 得到的结果 不成立。
    if not image_mime(data):
        # 抛出 调用 ValueError（文本 'not a supported PNG, JPEG, GIF or WEBP…） 得到的结果，让上层按错误路径处理。
        raise ValueError("not a supported PNG, JPEG, GIF or WEBP image.")
    # 将 data 返回给调用方；本函数到此结束。
    return data


# local_data：解析允许的本地图片来源，读取前检查路径、格式与大小。
# 参数 raw：尚未解析或规范化的原始输入。
# 参数 workdir：任务工作目录。
# 参数 home：用户数据目录。
# 参数 limit：本次操作上限。
def local_data(raw: str, workdir: Path, home: Path | None = None, limit: int = MAX_BYTES) -> bytes:
    # 分支条件：调用 raw.lower().startswith（文本 'file:'） 得到的结果。
    if raw.lower().startswith("file:"):
        # url：目标 URL；此处设为 调用 urllib.parse.urlsplit（raw） 得到的结果。
        url = urllib.parse.urlsplit(raw)
        # 分支条件：转成小写便于比较：url.netloc 不属于 包含 2 项的元组 或 调用 url.path.startswith（'/'） 得到的结果 不成立。
        if url.netloc.lower() not in ("", "localhost") or not url.path.startswith("/"):
            # 抛出 调用 ValueError（文本 'not a local file URL.'） 得到的结果，让上层按错误路径处理。
            raise ValueError("not a local file URL.")
        # 更新 raw，采用 调用 urllib.parse.unquote（url.path） 得到的结果。
        raw = urllib.parse.unquote(url.path, errors="strict")
    # 分支条件：文本 '\x00' 属于 raw。
    if "\x00" in raw:
        # 抛出 调用 ValueError（文本 'local image path contains a NUL byte.'） 得到的结果，让上层按错误路径处理。
        raise ValueError("local image path contains a NUL byte.")
    # path：文件或资源路径；此处设为 解析实际路径：workdir / Path(raw).expanduser()。
    path = (workdir / Path(raw).expanduser()).resolve()
    # roots：根目录；此处设为 包含 3 项的列表。
    roots = [workdir, Path(tempfile.gettempdir()), Path("/tmp")]
    # 分支条件：home 且 调用 (home / 'images').is_symlink 得到的结果 不成立。
    if home and not (home / "images").is_symlink():
        # roots.append：追加到集合，留给后续步骤处理。
        roots.append(home / "images")
    # 分支条件：调用 any（遍历并筛选后生成 root.resolve() in path.parents） 得到的结果 不成立。
    # 推导式变量 root：从 roots 逐项取得；仅在本推导式中使用。
    if not any(root.resolve() in path.parents for root in roots):
        # 抛出 调用 ValueError（文本 'image is outside the working, attachme…） 得到的结果，让上层按错误路径处理。
        raise ValueError("image is outside the working, attachment and temporary directories.")
    # 将 调用 _read（path, limit） 得到的结果 返回给调用方；本函数到此结束。
    return _read(path, limit)


# _store：按图片内容生成资产引用，相同内容可复用已存文件。
# 参数 home：用户数据目录。
# 参数 data：本次读写的数据。
def _store(home: Path, data: bytes) -> str:
    # folder：项目目录；此处设为 由 home / DIRECTORY 计算得到的值。
    folder = home / DIRECTORY
    # folder.mkdir：创建所需目录。
    folder.mkdir(mode=0o700, exist_ok=True)
    # 分支条件：调用 folder.is_symlink 得到的结果。
    if folder.is_symlink():
        # 抛出 调用 ValueError（文本 'invalid image storage directory.'） 得到的结果，让上层按错误路径处理。
        raise ValueError("invalid image storage directory.")
    # digest：拆解响应；此处设为 把摘要转为可保存的十六进制文本：hashlib.sha256(data)。
    digest = hashlib.sha256(data).hexdigest()
    # target：目标位置或对象；此处设为 由 folder / digest 计算得到的值。
    target = folder / digest
    # 分支条件：检查路径是否存在：target 不成立。
    if not target.exists():
        # Publish a complete snapshot even if a different process opens the conversation during the write.
        # file：当前文件；此处设为 调用 tempfile.NamedTemporaryFile 得到的结果。
        file = tempfile.NamedTemporaryFile(dir=folder, delete=False)
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # 进入受管理区域：file；退出时由上下文管理器收尾。
            with file:
                # file.write：把内容写到目标流。
                file.write(data)
            # os.replace：执行替换，传入 file.name, target。
            os.replace(file.name, target)
        finally:
            # Path(file.name).unlink：移除指定文件。
            Path(file.name).unlink(missing_ok=True)
    # 将 由 PREFIX + digest 计算得到的值 返回给调用方；本函数到此结束。
    return PREFIX + digest


# _url：URL；封装图片冻结与出站展开中的这一处理环节。
# 参数 block：当前内容块。
def _url(block: dict[str, Any]) -> str | None:
    # kind：条目或事件类型；此处设为 从 block 读取键 文本 'type'，缺失时得到 None。
    kind = block.get("type")
    # 分支条件：kind 等于 文本 'image'。
    if kind == "image":
        # source：原始来源；此处设为 从 block 读取键 文本 'source'，缺失时得到 None 或 空字典。
        source = block.get("source") or {}
        # 分支条件：调用 isinstance（source, dict） 得到的结果。
        if isinstance(source, dict):
            # 分支条件：从 source 读取键 'type'，缺失时得到 None 等于 文本 'base64' 且 从 source 读取键 文本 'data'，缺失时得到 None。
            if source.get("type") == "base64" and source.get("data"):
                # 将 空值 None 返回给调用方；本函数到此结束。
                return None
            # 分支条件：从 source 读取键 'type'，缺失时得到 None 等于 文本 'url' 且 从 source 读取键 文本 'url'，缺失时得到 None。
            if source.get("type") == "url" and source.get("url"):
                # 将 source 中 文本 'url' 对应的部分 返回给调用方；本函数到此结束。
                return source["url"]
        # 将 从 block 读取键 文本 'path'，缺失时得到 None 返回给调用方；本函数到此结束。
        return block.get("path")
    # 分支条件：kind 属于 包含 2 项的元组。
    if kind in ("image_url", "input_image"):
        # raw：尚未解析或规范化的原始输入；此处设为 从 block 读取键 文本 'image_url'，缺失时得到 None。
        raw = block.get("image_url")
        # 循环条件：调用 isinstance（raw, dict） 得到的结果；退出由条件变化、break 或返回控制。
        while isinstance(raw, dict):
            # 更新 raw，采用 从 raw 读取键 文本 'url'，缺失时得到 None 或 从 raw 读取键 文本 'image_url'，缺失时得到 None。
            raw = raw.get("url") or raw.get("image_url")
        # 将 raw 或 从 block 读取键 文本 'path'，缺失时得到 None 返回给调用方；本函数到此结束。
        return raw or block.get("path")
    # 将 空值 None 返回给调用方；本函数到此结束。
    return None


# _replace：替换；封装图片冻结与出站展开中的这一处理环节。
# 参数 items：待处理条目列表。
# 参数 provider：模型协议适配器。
# 参数 convert：转换。
def _replace(items: list[dict[str, Any]], provider: str, convert: Callable[[str], str | None]) -> list[dict[str, Any]]:
    # part：片段；封装图片冻结与出站展开中的这一处理环节。
    # 参数 block：当前内容块。
    def part(block: Any) -> Any:
        # 分支条件：调用 isinstance（block, dict） 得到的结果 不成立。
        if not isinstance(block, dict):
            # 将 block 返回给调用方；本函数到此结束。
            return block
        # 分支条件：从 block 读取键 'type'，缺失时得到 None 等于 文本 'tool_result' 且 调用 isinstance（从 block 读取键 'content'，缺失时得到 None,…。
        if block.get("type") == "tool_result" and isinstance(block.get("content"), list):
            # 将 调用 message（block） 得到的结果 返回给调用方；本函数到此结束。
            return message(block)
        # url：目标 URL；此处设为 调用 _url（block） 得到的结果。
        url = _url(block)
        # 分支条件：调用 isinstance（url, str） 得到的结果 不成立 或 url 不成立。
        if not isinstance(url, str) or not url:
            # 将 block 返回给调用方；本函数到此结束。
            return block
        # cache：缓存条目或缓存设置；此处设为 按 文本 'cache_control' 属于 block 选择两个候选值之一。
        cache = {"cache_control": block["cache_control"]} if "cache_control" in block else {}
        # 把可能失败的操作放在 try 中，后面的 except 按异常类型选择恢复或报错路径。
        try:
            # value：当前待处理的值；此处设为 调用 convert（url） 得到的结果。
            value = convert(url)
        # 捕获 (OSError, ValueError, RuntimeError)，在此执行对应的处理策略。
        # 异常变量 exc：保留本次失败原因，供此处理分支使用。
        except (OSError, ValueError, RuntimeError) as exc:
            # kind：条目或事件类型；此处设为 按 provider 等于 文本 'openai-responses' 选择两个候选值之一。
            kind = "input_text" if provider == "openai-responses" else "text"
            # reason：状态或错误原因；此处设为 按 调用 isinstance（exc, OSError） 得到的结果 选择两个候选值之一。
            reason = (exc.strerror or "could not read image") if isinstance(exc, OSError) else str(exc)
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            return {"type": kind, "text": "[harness] image not sent: " + reason, **cache}
        # 分支条件：value 是同一对象 空值 None。
        if value is None:
            # 将 block 返回给调用方；本函数到此结束。
            return block
        # detail：详细信息；此处设为 从 block 读取键 文本 'detail'，缺失时得到 None。
        detail = block.get("detail")
        # raw：尚未解析或规范化的原始输入；此处设为 从 block 读取键 文本 'image_url'，缺失时得到 None。
        raw = block.get("image_url")
        # 分支条件：调用 isinstance（raw, dict） 得到的结果。
        if isinstance(raw, dict):
            # 更新 detail，采用 从 raw 读取键 文本 'detail'，缺失时用 detail。
            detail = raw.get("detail", detail)
        # options：选项集合；此处设为 按 detail 属于 包含 3 项的元组 选择两个候选值之一。
        options = {"detail": detail} if detail in ("auto", "low", "high") else {}
        # 分支条件：provider 等于 文本 'anthropic'。
        if provider == "anthropic":
            # 分支条件：调用 value.startswith（PREFIX） 得到的结果。
            if value.startswith(PREFIX):
                # source：原始来源；此处设为 按字段组织的字典。
                source = {"type": "url", "url": value}
            else:
                # mime：内容的媒体类型；此处设为 按分隔符拆分文本：value[5:]（文本 ';base64,', 1）。
                # data：本次读写的数据；此处设为 按分隔符拆分文本：value[5:]（文本 ';base64,', 1）。
                mime, data = value[5:].split(";base64,", 1)
                # 更新 source，采用 按字段组织的字典。
                source = {"type": "base64", "media_type": mime, "data": data}
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            return {"type": "image", "source": source, **cache}
        # 分支条件：provider 等于 文本 'openai-responses'。
        if provider == "openai-responses":
            # 将 按字段组织的字典 返回给调用方；本函数到此结束。
            return {"type": "input_image", "image_url": value, **options}
        # 将 按字段组织的字典 返回给调用方；本函数到此结束。
        return {"type": "image_url", "image_url": {"url": value, **options}, **cache}

    # message：消息；封装图片冻结与出站展开中的这一处理环节。
    # 参数 item：当前条目。
    def message(item: dict[str, Any]) -> dict[str, Any]:
        # old：旧值或旧状态；此处设为 item 中 文本 'content' 对应的部分。
        old = item["content"]
        # new：新值或新状态；此处设为 遍历并筛选后生成 part(b)。
        # 推导式变量 b：从 old 逐项取得；仅在本推导式中使用。
        new = [part(b) for b in old]
        # 将 按 调用 all（遍历并筛选后生成 a is b） 得到的结果 选择两个候选值之一 返回给调用方；本函数到此结束。
        # 推导式变量 a：从 zip(old, new) 逐项取得；仅在本推导式中使用。
        # 推导式变量 b：从 zip(old, new) 逐项取得；仅在本推导式中使用。
        return item if all(a is b for a, b in zip(old, new)) else {**item, "content": new}

    # Never interpret a path in free text, an assistant response, or a tool's arguments as an attachment.
    # result：处理结果；此处设为 遍历并筛选后生成 message(m) if isinstance(m, dict) and m.get('ro…。
    # 推导式变量 m：从 items 逐项取得；仅在本推导式中使用。
    result = [message(m) if isinstance(m, dict) and m.get("role") == "user" and isinstance(m.get("content"), list)
              else m for m in items]
    # 将 按 调用 all（遍历并筛选后生成 a is b） 得到的结果 选择两个候选值之一 返回给调用方；本函数到此结束。
    # 推导式变量 a：从 zip(items, result) 逐项取得；仅在本推导式中使用。
    # 推导式变量 b：从 zip(items, result) 逐项取得；仅在本推导式中使用。
    return items if all(a is b for a, b in zip(items, result)) else result


# capture：读取本地图片并冻结为会话资产，避免同路径文件变化改变历史含义。
# 参数 agent：当前 Agent 实例。
def capture(agent: Any) -> list[dict[str, Any]]:
    # freeze：freeze；封装图片冻结与出站展开中的这一处理环节。
    # 参数 url：目标 URL。
    def freeze(url: str) -> str | None:
        # 分支条件：转成小写便于比较：url[:5] 不等于 文本 'file:' 且 从起始位置尝试正则匹配：re（文本 '^[a-zA-Z][a-zA-Z0-9+.-]*:', url）。
        if url[:5].lower() != "file:" and re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", url):
            # 将 空值 None 返回给调用方；本函数到此结束。
            return None
        # workdir：任务工作目录；此处设为 构造路径对象（从 agent.cfg 读取键 'workdir'，缺失时得到 None 或 文本 '/app'）。
        workdir = Path(agent.cfg.get("workdir") or "/app")
        # cap：本次允许的最大输出 token 数；此处设为 从 agent.cfg 读取键 文本 'image_max_bytes'，缺失时得到 None。
        cap = agent.cfg.get("image_max_bytes")
        # limit：本次操作上限；此处设为 按 type(cap) 是同一对象 int 且 cap 大于 0 选择两个候选值之一。
        limit = min(cap, MAX_BYTES) if type(cap) is int and cap > 0 else MAX_BYTES
        # 将 调用 _store（agent.h, 调用 local_data（url, workdir） 得到的结果） 得到的结果 返回给调用方；本函数到此结束。
        return _store(agent.h, local_data(url, workdir, agent.h, limit))

    # 将 调用 _replace（agent.items, agent.provider.name） 得到的结果 返回给调用方；本函数到此结束。
    return _replace(agent.items, agent.provider.name, freeze)


# outgoing：发送前将会话图片引用展开为目标协议需要的字节表示。
# 参数 agent：当前 Agent 实例。
# 参数 provider：模型协议适配器。
def outgoing(agent: Any, provider: str) -> list[dict[str, Any]]:
    # encoded：encoded；此处设为 空字典。
    encoded: dict[str, str] = {}

    # expand：展开；封装图片冻结与出站展开中的这一处理环节。
    # 参数 url：目标 URL。
    def expand(url: str) -> str | None:
        # 分支条件：调用 url.startswith（PREFIX） 得到的结果 不成立。
        if not url.startswith(PREFIX):
            # 将 空值 None 返回给调用方；本函数到此结束。
            return None
        # 分支条件：url 属于 encoded。
        if url in encoded:
            # 将 encoded 中 url 对应的部分 返回给调用方；本函数到此结束。
            return encoded[url]
        # digest：拆解响应；此处设为 url 中 len(PREFIX): 对应的部分。
        digest = url[len(PREFIX):]
        # folder：项目目录；此处设为 由 agent.h / DIRECTORY 计算得到的值。
        folder = agent.h / DIRECTORY
        # 分支条件：检查整个文本是否符合规则：re（'[0-9a-f]{64}', digest） 不成立 或 调用 folder.is_symlink 得到的结果 或 调用 (folder / digest).is_…。
        if not re.fullmatch("[0-9a-f]{64}", digest) or folder.is_symlink() or (folder / digest).is_symlink():
            # 抛出 调用 ValueError（文本 'invalid image snapshot.'） 得到的结果，让上层按错误路径处理。
            raise ValueError("invalid image snapshot.")
        # data：本次读写的数据；此处设为 调用 _read（由 folder / digest 计算得到的值, MAX_BYTES） 得到的结果。
        data = _read(folder / digest, MAX_BYTES)
        # 分支条件：把摘要转为可保存的十六进制文本：hashlib.sha256(data) 不等于 digest。
        if hashlib.sha256(data).hexdigest() != digest:
            # 抛出 调用 ValueError（文本 'image snapshot has changed.'） 得到的结果，让上层按错误路径处理。
            raise ValueError("image snapshot has changed.")
        # 更新 encoded[url]，写入 按变量插值得到的文本。
        encoded[url] = f"data:{image_mime(data)};base64,{base64.b64encode(data).decode('ascii')}"
        # 将 encoded 中 url 对应的部分 返回给调用方；本函数到此结束。
        return encoded[url]

    # 将 调用 _replace（agent.items, provider） 得到的结果 返回给调用方；本函数到此结束。
    return _replace(agent.items, provider, expand)
